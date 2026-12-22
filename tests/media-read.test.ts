// run: bun test tests/media-read.test.ts
import { expect, test } from "bun:test";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import mediaRead, { injectMediaIntoPayload, keepNewest, mediaSpecForPath, type MediaEntry } from "../extensions/media-read.ts";

const mkStore = (...entries: MediaEntry[]) => new Map(entries.map((e) => [e.id, e]));

const vid = (id: string, path = "clip.mp4"): MediaEntry => ({
	id,
	path,
	kind: "video",
	mimeType: "video/mp4",
	format: "mp4",
	bytes: 12,
	data: "AAAA",
});

const aud = (id: string, path = "voice.wav"): MediaEntry => ({
	id,
	path,
	kind: "audio",
	mimeType: "audio/wav",
	format: "wav",
	bytes: 8,
	data: "BBBB",
});

test("mediaSpecForPath detects video and audio, ignores text/images", () => {
	expect(mediaSpecForPath("demo.mp4")).toEqual({ kind: "video", mimeType: "video/mp4", format: "mp4" });
	expect(mediaSpecForPath("VOICE.WAV")).toEqual({ kind: "audio", mimeType: "audio/wav", format: "wav" });
	expect(mediaSpecForPath("shot.png")).toBeUndefined();
	expect(mediaSpecForPath("README.md")).toBeUndefined();
});

test("injects video_url and input_audio after contiguous tool messages (OpenAI)", () => {
	const store = mkStore(vid("m1"), aud("m2"));
	const payload = {
		model: "qwen4-q4",
		messages: [
			{ role: "user", content: "inspect both" },
			{ role: "assistant", content: null, tool_calls: [{ id: "c1" }, { id: "c2" }] },
			{ role: "tool", tool_call_id: "c1", content: "Loaded video [media:m1]" },
			{ role: "tool", tool_call_id: "c2", content: "Loaded audio [media:m2]" },
		],
	};
	const out = injectMediaIntoPayload(payload, store, 2) as any;
	expect(out.messages).toHaveLength(5);
	expect(out.messages[4].role).toBe("user");
	expect(out.messages[4].content[1]).toEqual({
		type: "video_url",
		video_url: { url: "data:video/mp4;base64,AAAA" },
	});
	expect(out.messages[4].content[2]).toEqual({
		type: "input_audio",
		input_audio: { data: "BBBB", format: "wav" },
	});
});

test("prunes older media past maxMedia cap", () => {
	const store = mkStore(vid("m1", "old.mp4"), vid("m2", "new.mp4"));
	const payload = {
		messages: [
			{ role: "tool", tool_call_id: "c1", content: "Loaded [media:m1]" },
			{ role: "assistant", content: "saw old" },
			{ role: "tool", tool_call_id: "c2", content: "Loaded [media:m2]" },
		],
	};
	const out = injectMediaIntoPayload(payload, store, 1) as any;
	expect(out.messages).toHaveLength(4);
	expect(out.messages[1].role).toBe("assistant"); // old.mp4 was NOT injected
	expect(out.messages[3].role).toBe("user");
	expect(out.messages[3].content[0].text).toContain("new.mp4");
});

test("injects inlineData into the existing Gemini functionResponse user turn and ignores model turns", () => {
	const store = mkStore(vid("m1"));
	const payload = {
		contents: [
			{ role: "model", parts: [{ text: "earlier [media:m1]" }] },
			{ role: "user", parts: [{ functionResponse: { name: "read_media", response: { text: "[media:m1]" } } }] },
		],
	};
	const out = injectMediaIntoPayload(payload, store, 2) as any;
	expect(out.contents).toHaveLength(2);
	expect(out.contents[0].parts).toHaveLength(1);
	expect(out.contents[1].role).toBe("user");
	expect(out.contents[1].parts).toHaveLength(3);
	expect(out.contents[1].parts[2]).toEqual({ inlineData: { mimeType: "video/mp4", data: "AAAA" } });
});

test("returns undefined when no active markers exist", () => {
	const store = mkStore(vid("m1"));
	expect(injectMediaIntoPayload({ messages: [{ role: "user", content: "hello" }] }, store)).toBeUndefined();
});

test("read_media says so when the model's API cannot carry the file, instead of claiming it is attached", async () => {
	const dir = mkdtempSync(join(tmpdir(), "media-"));
	writeFileSync(join(dir, "a.mp4"), "x");
	let tool: any;
	mediaRead({ registerTool: (t: any) => (tool = t), on() {} } as any);
	const read = (api: string) => tool.execute("c", { path: "a.mp4" }, undefined, undefined, { cwd: dir, model: { api } });
	try {
		for (const api of ["anthropic-messages", "openai-responses", "openai-codex-responses", "bedrock-converse-stream", "mistral-conversations"]) {
			const r = await read(api);
			expect(r.isError).toBe(true);
			expect(r.content[0].text).toContain(api);
			expect(r.content[0].text).not.toContain("[media:");
		}
		for (const api of ["openai-completions", "google-generative-ai", "google-vertex"])
			expect((await read(api)).content[0].text).toContain("[media:");
	} finally {
		rmSync(dir, { recursive: true, force: true });
	}
});

test("keeps only the newest max files in memory (insertion order is transcript order)", () => {
	const store = mkStore(vid("m1"), vid("m2"), vid("m3"));
	keepNewest(store, 2);
	expect([...store.keys()]).toEqual(["m2", "m3"]);
	keepNewest(store, 0);
	expect(store.size).toBe(0);
});
