// image-prune: every turn re-sends the whole transcript, so each screenshot the agent ever read
// stays in the request for the rest of the session - it keeps costing prefill on the local model
// and eventually a provider refuses the request (DeepInfra: 30 images per request). Prune in
// stepped batches (sticky drops): let live images grow up to PI_IMAGE_PRUNE_AT (default 3x keep,
// min keep+8 = 12 for keep=4), then drop older/duplicate ones down to PI_MAX_HISTORY_IMAGES (4)
// and remember the dropped slots so the prompt prefix stays byte-identical (preserving KV cache)
// until the next batch. The session file keeps every image: `context` is request-local. No-op for
// text-only models. Tune with PI_MAX_HISTORY_IMAGES (0 disables) and PI_IMAGE_PRUNE_AT.
// Savings are logged to harness-events.jsonl (c: "image-prune").

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { ev } from "./harness-profile/index.ts";

const MAX_IMAGES = Number(process.env.PI_MAX_HISTORY_IMAGES ?? 4);
const PRUNE_AT = (() => {
	const v = Number(process.env.PI_IMAGE_PRUNE_AT);
	return Number.isFinite(v) && v >= MAX_IMAGES ? v : Math.max(MAX_IMAGES * 3, MAX_IMAGES + 8);
})();
const STUB = "[image omitted from history: re-read the file if you need to see it again]";

type Block = { type?: string; data?: string; [key: string]: unknown };
type Message = { content?: unknown };

const slotKey = (msgIdx: number, blockIdx: number, data: string) =>
	`${msgIdx}:${blockIdx}:${data.length}:${data.slice(0, 64)}`;

export function pruneImages<T extends Message>(messages: T[], max = MAX_IMAGES): { messages: T[]; changed: boolean; kept: number; dropped: number } {
	let kept = 0;
	let dropped = 0;
	const seen = new Set<string>();
	const out = [...messages];

	for (let i = messages.length - 1; i >= 0; i--) {
		const message = messages[i];
		if (!Array.isArray(message.content)) continue;
		let messageChanged = false;

		const pruned = (message.content as Block[]).map((block) => {
			if (block?.type !== "image") return block;
			const data = typeof block.data === "string" ? block.data : "";
			// Newest copy of an image wins; older copies and everything past the cap become text.
			if (kept >= max || (data !== "" && seen.has(data))) {
				messageChanged = true;
				dropped++;
				return { type: "text", text: STUB };
			}
			kept++;
			if (data !== "") seen.add(data);
			return block;
		});

		if (messageChanged) out[i] = { ...message, content: pruned };
	}

	return { messages: out, changed: dropped > 0, kept, dropped };
}

/**
 * Stepped sticky image pruner: waits until live images exceed `pruneAt`, then drops older and
 * duplicate images down to `keep` and remembers dropped slots so subsequent turns keep an
 * identical KV-cache prefix until the next batch threshold is reached.
 */
export class ImagePruner {
	private dropped = new Set<string>();

	constructor(
		private readonly keep = MAX_IMAGES,
		private readonly pruneAt = Math.max(keep, PRUNE_AT),
	) {}

	reset(): void {
		this.dropped.clear();
	}

	prune<T extends Message>(messages: T[]): { messages: T[]; changed: boolean; kept: number; dropped: number; newlyDropped: number } {
		if (!(this.keep > 0)) return { messages, changed: false, kept: 0, dropped: 0, newlyDropped: 0 };

		let live = 0;
		for (let i = 0; i < messages.length; i++) {
			const content = messages[i]?.content;
			if (!Array.isArray(content)) continue;
			for (let j = 0; j < content.length; j++) {
				const block = content[j] as Block;
				if (block?.type !== "image") continue;
				const data = typeof block.data === "string" ? block.data : "";
				if (!this.dropped.has(slotKey(i, j, data))) live++;
			}
		}

		let newlyDropped = 0;
		if (live > this.pruneAt) {
			let kept = 0;
			const seen = new Set<string>();
			for (let i = messages.length - 1; i >= 0; i--) {
				const content = messages[i]?.content;
				if (!Array.isArray(content)) continue;
				for (let j = content.length - 1; j >= 0; j--) {
					const block = content[j] as Block;
					if (block?.type !== "image") continue;
					const data = typeof block.data === "string" ? block.data : "";
					const key = slotKey(i, j, data);
					if (this.dropped.has(key)) continue;
					if (kept >= this.keep || (data !== "" && seen.has(data))) {
						this.dropped.add(key);
						newlyDropped++;
					} else {
						kept++;
						if (data !== "") seen.add(data);
					}
				}
			}
		}

		if (this.dropped.size === 0) return { messages, changed: false, kept: live, dropped: 0, newlyDropped: 0 };

		let kept = 0;
		let dropped = 0;
		const out = [...messages];
		for (let i = 0; i < messages.length; i++) {
			const content = messages[i]?.content;
			if (!Array.isArray(content)) continue;
			let messageChanged = false;
			const pruned = (content as Block[]).map((block, j) => {
				if (block?.type !== "image") return block;
				const data = typeof block.data === "string" ? block.data : "";
				if (this.dropped.has(slotKey(i, j, data))) {
					messageChanged = true;
					dropped++;
					return { type: "text", text: STUB };
				}
				kept++;
				return block;
			});
			if (messageChanged) out[i] = { ...messages[i], content: pruned };
		}

		return { messages: out, changed: dropped > 0, kept, dropped, newlyDropped };
	}
}

export default function imagePrune(pi: ExtensionAPI) {
	if (!(MAX_IMAGES > 0)) return;
	const pruner = new ImagePruner(MAX_IMAGES, PRUNE_AT);
	for (const e of ["session_start", "session_compact", "session_tree"]) pi.on(e as any, () => { pruner.reset(); });

	pi.on("context", async (event) => {
		const result = pruner.prune(event.messages as Message[]);
		if (!result.changed) return;
		if (result.newlyDropped > 0) ev({ c: "image-prune", k: "request", kept: result.kept, dropped: result.newlyDropped });
		return { messages: result.messages as typeof event.messages };
	});
}
