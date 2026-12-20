// run: bun test tests/   (imports the exported pure helper; needs pi's node_modules resolvable)
import { expect, mock, test } from "bun:test";

// pi is not installed in the repo: stub it so the helper can load and log to /tmp
mock.module("@earendil-works/pi-coding-agent", () => ({ getAgentDir: () => "/tmp" }));
process.env.PI_MAX_HISTORY_IMAGES = "1"; // read once at module load, so set it before the import
process.env.PI_IMAGE_PRUNE_AT = "2";
const { ImagePruner, pruneImages, default: imagePrune } = await import("../extensions/image-prune.ts");

const img = (data: string) => ({ content: [{ type: "image", data }] });

test("keeps the newest images, stubs the older ones", () => {
	const r = pruneImages([img("a"), img("b"), img("c")], 2);
	expect(r.dropped).toBe(1);
	expect(r.messages[0].content[0].type).toBe("text");
	expect(r.messages[1].content[0]).toEqual({ type: "image", data: "b" });
	expect(r.messages[2].content[0]).toEqual({ type: "image", data: "c" });
});

test("drops a re-read of the same image, keeps the newest copy", () => {
	const r = pruneImages([img("same"), img("same")], 20);
	expect(r.dropped).toBe(1);
	expect(r.messages[0].content[0].type).toBe("text");
	expect(r.messages[1].content[0].type).toBe("image");
});

test("under the cap nothing changes", () => {
	const msgs = [img("a"), img("b")];
	const r = pruneImages(msgs, 20);
	expect(r.changed).toBe(false);
	expect(r.messages[0]).toBe(msgs[0]);
});

test("text-only transcripts and mixed content are left alone", () => {
	const msgs = [{ content: "plain string" }, { content: [{ type: "text", text: "hi" }] }, { content: [{ type: "text", text: "t" }, { type: "image", data: "a" }] }];
	const r = pruneImages(msgs, 1);
	expect(r.dropped).toBe(0);
	expect(r.messages[0]).toBe(msgs[0]);
	expect(r.messages[2].content[1].type).toBe("image");
});

test("ImagePruner prunes in sticky batches so intermediate turns keep an identical KV-cache prefix", () => {
	const pruner = new ImagePruner(2, 4);
	// Up to pruneAt (4), nothing is touched
	const m4 = [img("1"), img("2"), img("3"), img("4")];
	expect(pruner.prune(m4).changed).toBe(false);

	// 5th image crosses pruneAt -> drops 1..3, keeps 4..5
	const m5 = [...m4, img("5")];
	const r5 = pruner.prune(m5);
	expect(r5.kept).toBe(2);
	expect(r5.dropped).toBe(3);
	expect(r5.newlyDropped).toBe(3);
	expect(r5.messages[2].content[0].type).toBe("text");
	expect(r5.messages[3].content[0]).toEqual({ type: "image", data: "4" });

	// 6th and 7th images stay under pruneAt (live = 3, 4 <= 4) -> prefix through msg 5 stays identical!
	const m6 = [...m5, img("6")];
	const r6 = pruner.prune(m6);
	expect(r6.newlyDropped).toBe(0);
	expect(r6.dropped).toBe(3);
	expect(r6.messages[3].content[0]).toEqual({ type: "image", data: "4" });
	expect(r6.messages[4].content[0]).toEqual({ type: "image", data: "5" });
	expect(r6.messages[5].content[0]).toEqual({ type: "image", data: "6" });

	const m7 = [...m6, img("7")];
	expect(pruner.prune(m7).newlyDropped).toBe(0);

	// 8th image crosses pruneAt again (live = 5 > 4) -> drops 4..6, keeps 7..8
	const m8 = [...m7, img("8")];
	const r8 = pruner.prune(m8);
	expect(r8.newlyDropped).toBe(3);
	expect(r8.kept).toBe(2);
	expect(r8.messages[5].content[0].type).toBe("text");
	expect(r8.messages[6].content[0]).toEqual({ type: "image", data: "7" });
});

test("the context hook logs batch prunes once, and returns nothing when under the threshold", async () => {
	const { readFileSync, rmSync } = await import("node:fs");
	rmSync("/tmp/harness-events.jsonl", { force: true });
	const handlers: Record<string, any> = {};
	imagePrune({ on: (e: string, h: any) => { handlers[e] = h; } } as any);
	expect(await handlers.context({ messages: [img("a"), img("b")] })).toBeUndefined(); // 2 <= pruneAt (2): untouched
	expect(await handlers.context({ messages: [img("a"), img("b"), img("c")] })).toMatchObject({ messages: expect.any(Array) });
	expect(JSON.parse(readFileSync("/tmp/harness-events.jsonl", "utf8").trim())).toMatchObject({ c: "image-prune", kept: 1, dropped: 2 });
	// Next turn stays sticky without logging a new drop
	expect(await handlers.context({ messages: [img("a"), img("b"), img("c"), img("d")] })).toMatchObject({ messages: expect.any(Array) });
	expect(readFileSync("/tmp/harness-events.jsonl", "utf8").trim().split("\n")).toHaveLength(1);
});
