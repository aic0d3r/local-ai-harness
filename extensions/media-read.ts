// media-read: native video/audio input for multimodal models without waiting for pi core support
// (issue #3200). Registers `read_media` for video/audio files, blocks `read` from dumping binary
// garbage for those extensions, and injects the media into `before_provider_request` payloads
// (OpenAI Chat Completions `video_url` / `input_audio`, and Gemini `inlineData`).
// Media bytes stay in memory (not session JSONL) and only the newest PI_MAX_HISTORY_MEDIA (default 2)
// items are sent per request; older ones remain as text stubs, and only those newest ones stay in memory.
// shortcut: in-memory store is cleared on session restart, so re-read a file after resuming a session.

import { readFileSync, statSync } from "node:fs";
import { extname, resolve } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export type MediaKind = "video" | "audio";
export type MediaSpec = { kind: MediaKind; mimeType: string; format: string };
export type MediaEntry = MediaSpec & { id: string; path: string; bytes: number; data: string };

const MEDIA_TYPES: Record<string, MediaSpec> = {
	".mp4": { kind: "video", mimeType: "video/mp4", format: "mp4" },
	".webm": { kind: "video", mimeType: "video/webm", format: "webm" },
	".mov": { kind: "video", mimeType: "video/quicktime", format: "mov" },
	".mkv": { kind: "video", mimeType: "video/x-matroska", format: "mkv" },
	".avi": { kind: "video", mimeType: "video/x-msvideo", format: "avi" },
	".wav": { kind: "audio", mimeType: "audio/wav", format: "wav" },
	".mp3": { kind: "audio", mimeType: "audio/mpeg", format: "mp3" },
	".ogg": { kind: "audio", mimeType: "audio/ogg", format: "ogg" },
	".flac": { kind: "audio", mimeType: "audio/flac", format: "flac" },
	".m4a": { kind: "audio", mimeType: "audio/mp4", format: "m4a" },
	".aac": { kind: "audio", mimeType: "audio/aac", format: "aac" },
};

const MAX_MB = Number(process.env.PI_MAX_MEDIA_MB ?? 25);
const MAX_HISTORY_MEDIA = Number(process.env.PI_MAX_HISTORY_MEDIA ?? 2);
const MARKER_RE = /\[media:([a-z0-9_-]+)\]/g;
// pi's api names whose request payloads injectMediaIntoPayload can write: any other sends nothing
const MEDIA_APIS = new Set(["openai-completions", "google-generative-ai", "google-vertex"]);

export function mediaSpecForPath(filePath: string): MediaSpec | undefined {
	return MEDIA_TYPES[extname(filePath).toLowerCase()];
}

function extractMarkerIds(value: unknown): string[] {
	const text = typeof value === "string" ? value : JSON.stringify(value ?? "");
	const ids: string[] = [];
	for (const m of text.matchAll(MARKER_RE)) ids.push(m[1]);
	return ids;
}

function toOpenAIPart(entry: MediaEntry) {
	if (entry.kind === "video") {
		return { type: "video_url", video_url: { url: `data:${entry.mimeType};base64,${entry.data}` } };
	}
	return { type: "input_audio", input_audio: { data: entry.data, format: entry.format } };
}

function toGeminiPart(entry: MediaEntry) {
	return { inlineData: { mimeType: entry.mimeType, data: entry.data } };
}

function selectActiveIds(idGroups: string[][], store: Map<string, MediaEntry>, max: number): Set<string> {
	const active = new Set<string>();
	if (!(max > 0)) return active;
	for (let i = idGroups.length - 1; i >= 0 && active.size < max; i--) {
		for (let j = idGroups[i].length - 1; j >= 0 && active.size < max; j--) {
			const id = idGroups[i][j];
			if (store.has(id)) active.add(id);
		}
	}
	return active;
}

/** The store keeps the newest max entries: every file read in a session used to stay in memory (base64) until pi exited. */
export function keepNewest(store: Map<string, MediaEntry>, max = MAX_HISTORY_MEDIA) {
	while (store.size > max) store.delete(store.keys().next().value!);
}

export function injectMediaIntoPayload(
	payload: Record<string, unknown>,
	store: Map<string, MediaEntry>,
	maxMedia = MAX_HISTORY_MEDIA,
): Record<string, unknown> | undefined {
	if (!payload || typeof payload !== "object" || store.size === 0) return undefined;

	// OpenAI-compatible Chat Completions (llama.cpp, vLLM, OpenAI, OpenRouter, ...)
	if (Array.isArray(payload.messages)) {
		const msgs = payload.messages as Array<Record<string, unknown>>;
		const perMsgIds = msgs.map((m) => (m?.role === "tool" ? extractMarkerIds(m.content) : []));
		const active = selectActiveIds(perMsgIds, store, maxMedia);
		if (active.size === 0) return undefined;

		const out: Array<Record<string, unknown>> = [];
		const pending: MediaEntry[] = [];
		const seen = new Set<string>();

		const flushPending = () => {
			if (pending.length === 0) return;
			const parts: unknown[] = [{
				type: "text",
				text: `Attached media from read_media (${pending.map((e) => e.path).join(", ")}):`,
			}];
			for (const entry of pending) parts.push(toOpenAIPart(entry));
			out.push({ role: "user", content: parts });
			pending.length = 0;
		};

		for (let i = 0; i < msgs.length; i++) {
			const msg = msgs[i];
			// Keep contiguous role="tool" runs intact before inserting the adjacent user message.
			if (msg?.role !== "tool") flushPending();
			out.push(msg);
			for (const id of perMsgIds[i]) {
				if (active.has(id) && !seen.has(id)) {
					seen.add(id);
					pending.push(store.get(id)!);
				}
			}
		}
		flushPending();
		return { ...payload, messages: out };
	}

	// Google Gemini GenerateContent
	if (Array.isArray(payload.contents)) {
		const contents = payload.contents as Array<Record<string, unknown>>;
		const perTurnIds = contents.map((c) => (c?.role !== "model" ? extractMarkerIds(c?.parts) : []));
		const active = selectActiveIds(perTurnIds, store, maxMedia);
		if (active.size === 0) return undefined;

		const out: Array<Record<string, unknown>> = [];
		const seen = new Set<string>();
		for (let i = 0; i < contents.length; i++) {
			const turn = contents[i];
			const entries: MediaEntry[] = [];
			for (const id of perTurnIds[i]) {
				if (active.has(id) && !seen.has(id)) {
					seen.add(id);
					entries.push(store.get(id)!);
				}
			}
			if (entries.length > 0 && turn?.role === "user" && Array.isArray(turn.parts)) {
				// Function responses already live in a user turn: append media parts inline to avoid consecutive user turns.
				out.push({
					...turn,
					parts: [
						...turn.parts,
						{ text: `Attached media from read_media (${entries.map((e) => e.path).join(", ")}):` },
						...entries.map(toGeminiPart),
					],
				});
			} else {
				out.push(turn);
				if (entries.length > 0) {
					out.push({
						role: "user",
						parts: [
							{ text: `Attached media from read_media (${entries.map((e) => e.path).join(", ")}):` },
							...entries.map(toGeminiPart),
						],
					});
				}
			}
		}
		return { ...payload, contents: out };
	}

	return undefined;
}

export default function mediaRead(pi: ExtensionAPI) {
	const store = new Map<string, MediaEntry>();
	let seq = 0;

	pi.registerTool({
		name: "read_media",
		label: "Read Media",
		description:
			"Read a local video or audio file (.mp4, .webm, .mov, .mkv, .avi, .wav, .mp3, .ogg, .flac, .m4a, .aac) " +
			"and attach it natively to the model request. Use this instead of `read` for video and audio files.",
		parameters: {
			type: "object",
			properties: {
				path: { type: "string", description: "Path to the video or audio file" },
			},
			required: ["path"],
		} as any,
		execute: async (_callId: string, args: { path: string }, _signal: unknown, _onUpdate: unknown, ctx: { cwd?: string; model?: { api?: string } }) => {
			const rawPath = String(args.path ?? "").replace(/^@/, "");
			const absPath = resolve(ctx?.cwd || process.cwd(), rawPath);
			const spec = mediaSpecForPath(absPath);
			if (!spec) {
				return {
					content: [{ type: "text", text: `Unsupported media extension for ${rawPath}. Supported: ${Object.keys(MEDIA_TYPES).join(", ")}` }],
					isError: true,
				};
			}
			const api = ctx?.model?.api;
			if (api && !MEDIA_APIS.has(api)) {
				return {
					content: [{ type: "text", text: `Cannot attach ${rawPath}: the current model's API (${api}) cannot carry ${spec.kind}. read_media works with OpenAI Chat Completions and Gemini models.` }],
					isError: true,
				};
			}
			let size: number;
			try {
				size = statSync(absPath).size;
			} catch (err) {
				return {
					content: [{ type: "text", text: `Cannot read ${rawPath}: ${(err as Error).message}` }],
					isError: true,
				};
			}
			const maxBytes = MAX_MB * 1024 * 1024;
			if (size > maxBytes) {
				return {
					content: [{ type: "text", text: `${rawPath} is ${(size / (1024 * 1024)).toFixed(1)} MB, over the ${MAX_MB} MB limit (PI_MAX_MEDIA_MB).` }],
					isError: true,
				};
			}
			const data = readFileSync(absPath).toString("base64");
			// the time keeps ids apart across restarts: a resumed session's old [media:m1] must not name a file read after it
			const id = `m${Date.now().toString(36)}-${++seq}`;
			store.set(id, { ...spec, id, path: rawPath, bytes: size, data });
			keepNewest(store);
			return {
				content: [{
					type: "text",
					text: `Loaded ${spec.kind} ${rawPath} (${spec.mimeType}, ${(size / 1024).toFixed(1)} KB) [media:${id}]. The ${spec.kind} is attached to the next message.`,
				}],
				details: { id, kind: spec.kind, mimeType: spec.mimeType, bytes: size, path: rawPath },
			};
		},
	});

	pi.on("tool_call", async (event) => {
		if (event.toolName !== "read") return;
		const p = (event.input as { path?: string } | undefined)?.path;
		if (typeof p === "string" && mediaSpecForPath(p)) {
			return {
				block: true,
				reason: "Use read_media for video/audio files so the media is sent natively instead of raw binary.",
			};
		}
	});

	pi.on("before_provider_request", (event) => {
		return injectMediaIntoPayload(event.payload as Record<string, unknown>, store);
	});
}
