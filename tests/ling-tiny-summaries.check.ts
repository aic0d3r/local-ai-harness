import { expect, mock, test } from "bun:test";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";

const agentDir = fs.mkdtempSync(path.join(os.tmpdir(), "tiny-sum-"));
process.on("exit", () => fs.rmSync(agentDir, { recursive: true, force: true }));
fs.writeFileSync(path.join(agentDir, "harness-profile.json"), JSON.stringify({ engine: "halogen", provider: "halogen", model: "m", sidecarUrl: "http://127.0.0.1:8090", npu: false, npuUrl: "http://127.0.0.1:8731" }));
fs.writeFileSync(path.join(agentDir, "harness-sidecar"), "1\n");

mock.module("@earendil-works/pi-coding-agent", () => ({
	getAgentDir: () => agentDir,
	convertToLlm: (msgs: any[]) => msgs,
	serializeConversation: (msgs: any[]) => msgs.map((m) => String(m.text ?? JSON.stringify(m.content))).join("\n"),
}));
mock.module("@earendil-works/pi-ai", () => ({ uuidv7: () => "uuid-1" }));
globalThis.fetch = (async () => ({ ok: true })) as any; // the sidecar's health check: the fake registry below stands in for the sidecar

const compactExt = (await import("../extensions/ling-tiny-compaction.ts")).default;
const branchExt = (await import("../extensions/ling-tiny-branch-summary.ts")).default;
const commitExt = (await import("../extensions/ling-tiny-commit.ts")).default;
const { ev } = await import("../extensions/harness-profile/index.ts");

const bind = (ext: any, event: string) => {
	let fn: any;
	ext({ on: (e: string, h: any) => { if (e === event) fn = h; } } as any);
	return fn;
};

const onCompact = bind(compactExt, "session_before_compact");
const onTree = bind(branchExt, "session_before_tree");

const mkCtx = (provider: string, complete: any, entries: any[] = []) => ({
	model: { provider },
	modelRegistry: { find: () => ({ id: "ling3.0-tiny" }), complete },
	sessionManager: { getEntries: () => entries },
	ui: { notify: () => {} },
});

test("compaction: bypasses non-main providers", async () => {
	let called = false;
	const res = await onCompact(
		{ preparation: { messagesToSummarize: [{ text: "hi" }], turnPrefixMessages: [], tokensBefore: 100, firstKeptEntryId: "e1" }, signal: new AbortController().signal },
		mkCtx("anthropic", async () => { called = true; return { content: [{ type: "text", text: "x" }] }; }),
	);
	expect(res).toBeUndefined();
	expect(called).toBe(false);
});

test("compaction: truncates transcripts over 420k chars and returns expected shape", async () => {
	let sent = "";
	const big = "HEAD-" + "a".repeat(50_000) + "MIDDLE-DROP" + "b".repeat(400_000) + "-TAIL";
	const res = await onCompact(
		{ preparation: { messagesToSummarize: [{ text: big }], turnPrefixMessages: [], tokensBefore: 99000, firstKeptEntryId: "k1", previousSummary: "prev" }, signal: new AbortController().signal },
		mkCtx("halogen", async (_m: any, req: any) => {
			sent = req.messages[0].content[0].text;
			return { content: [{ type: "text", text: "handoff summary" }], usage: { input: 500, output: 50 } };
		}),
	);
	expect(sent).toContain("HEAD-");
	expect(sent).toContain("-TAIL");
	expect(sent).toContain("[...middle truncated to fit the sidecar window...]");
	expect(sent).not.toContain("MIDDLE-DROP");
	expect(res).toEqual({ compaction: { summary: "handoff summary", firstKeptEntryId: "k1", tokensBefore: 99000, usage: { input: 500, output: 50 } } });
});

test("compaction: /compact <text> reaches the sidecar", async () => {
	let sent = "";
	await onCompact(
		{ preparation: { messagesToSummarize: [{ text: "hi" }], turnPrefixMessages: [], tokensBefore: 10, firstKeptEntryId: "k1" }, customInstructions: "keep the API details", signal: new AbortController().signal },
		mkCtx("halogen", async (_m: any, req: any) => { sent = req.messages[0].content[0].text; return { content: [{ type: "text", text: "s" }] }; }),
	);
	expect(sent).toContain("handoff document");
	expect(sent).toContain("The user also asked: keep the API details");
});

test("compaction: falls back cleanly on empty or thrown sidecar response", async () => {
	const evObj = { preparation: { messagesToSummarize: [{ text: "x" }], turnPrefixMessages: [], tokensBefore: 10, firstKeptEntryId: "k1" }, signal: new AbortController().signal };
	expect(await onCompact(evObj, mkCtx("halogen", async () => ({ content: [{ type: "text", text: "   " }] })))).toBeUndefined();
	expect(await onCompact(evObj, mkCtx("halogen", async () => { throw new Error("sidecar 500"); }))).toBeUndefined();
});

test("a sidecar reply that errored, was aborted or was cut off is not used as a summary", async () => {
	const compaction = { preparation: { messagesToSummarize: [{ text: "x" }], turnPrefixMessages: [], tokensBefore: 10, firstKeptEntryId: "k1" }, signal: new AbortController().signal };
	const tree = { preparation: { entriesToSummarize: [{ id: "n1" }], oldLeafId: "n1", targetId: "n0", userWantsSummary: true }, signal: new AbortController().signal };
	const full = [{ id: "n1", message: { role: "user", content: [{ type: "text", text: "hi" }] } }];
	for (const stopReason of ["error", "aborted", "length"]) {
		const partial = async () => ({ content: [{ type: "text", text: "half a summ" }], stopReason });
		expect(await onCompact(compaction, mkCtx("halogen", partial))).toBeUndefined();
		expect(await onTree(tree, mkCtx("halogen", partial, full))).toBeUndefined();
	}
});

test("commit: a message cut off at the token limit is not committed", async () => {
	const git: string[] = [];
	let tool: any;
	commitExt({
		on() {}, registerCommand() {}, registerTool: (t: any) => (tool = t),
		exec: async (_c: string, args: string[]) => { git.push(args[0]); return { code: 0, stdout: args.includes("--stat") ? "a.ts | 1 +" : "", stderr: "" }; },
	} as any);
	const health = globalThis.fetch;
	globalThis.fetch = (async () => ({ ok: true, json: async () => ({ choices: [{ message: { content: "Add a thing\n\nBecause the" }, finish_reason: "length" }] }) })) as any;
	try {
		const r = await tool.execute("id", {}, undefined, undefined, { model: { provider: "halogen" }, ui: { notify() {} } });
		expect(r.content[0].text).toContain("cut off");
		expect(git).not.toContain("commit");
	} finally {
		globalThis.fetch = health;
	}
});

test("branch summary: hydrates stubs, truncates over 420k, and returns summary shape", async () => {
	let sent = "";
	const bigText = "BHEAD-" + "x".repeat(450_000) + "-BTAIL";
	const full = [
		{ id: "n1", message: { role: "user", content: [{ type: "text", text: bigText }] } },
		{ id: "n2", message: { role: "assistant", content: [{ type: "toolCall", name: "edit", arguments: { path: "a.ts" } }] } },
	];
	const res = await onTree(
		{ preparation: { entriesToSummarize: [{ id: "n1" }, { id: "n2" }], oldLeafId: "n2", targetId: "n0", userWantsSummary: true }, signal: new AbortController().signal },
		mkCtx("halogen", async (_m: any, req: any) => {
			sent = req.messages[0].content[0].text;
			return { content: [{ type: "text", text: "abandoned branch notes" }], usage: { input: 300, output: 40 } };
		}, full),
	);
	expect(sent).toContain("BHEAD-");
	expect(sent).toContain('"name":"edit"');
	expect(sent).toContain("[...middle truncated to fit the sidecar window...]");
	expect(res).toEqual({ summary: { summary: "abandoned branch notes", usage: { input: 300, output: 40 } } });
});

test("branch summary: bypasses non-main provider and falls back on empty/throw", async () => {
	const evObj = { preparation: { entriesToSummarize: [{ id: "n1" }], oldLeafId: "n1", targetId: "n0", userWantsSummary: true }, signal: new AbortController().signal };
	const full = [{ id: "n1", message: { role: "user", content: [{ type: "text", text: "hi" }] } }];
	expect(await onTree(evObj, mkCtx("openai", async () => { throw new Error("must not call"); }, full))).toBeUndefined();
	expect(await onTree(evObj, mkCtx("halogen", async () => ({ content: [{ type: "text", text: "" }] }), full))).toBeUndefined();
	expect(await onTree(evObj, mkCtx("halogen", async () => { throw new Error("timeout"); }, full))).toBeUndefined();
});

test("branch summary: no summary asked, no sidecar call; a custom prompt is added, or replaces ours", async () => {
	const full = [{ id: "n1", message: { role: "user", content: [{ type: "text", text: "hi" }] } }];
	const prep = { entriesToSummarize: [{ id: "n1" }], oldLeafId: "n1", targetId: "n0" };
	const signal = new AbortController().signal;
	let sent = "";
	const complete = async (_m: any, req: any) => { sent = req.messages[0].content[0].text; return { content: [{ type: "text", text: "s" }] }; };
	expect(await onTree({ preparation: { ...prep, userWantsSummary: false }, signal }, mkCtx("halogen", async () => { throw new Error("must not call"); }, full))).toBeUndefined();
	await onTree({ preparation: { ...prep, userWantsSummary: true, customInstructions: "focus on the parser" }, signal }, mkCtx("halogen", complete, full));
	expect(sent).toContain("branch-summarization service");
	expect(sent).toContain("The user also asked: focus on the parser");
	await onTree({ preparation: { ...prep, userWantsSummary: true, customInstructions: "only list files", replaceInstructions: true }, signal }, mkCtx("halogen", complete, full));
	expect(sent).not.toContain("branch-summarization service");
	expect(sent.startsWith("only list files")).toBe(true);
});

test("harness-events.jsonl rotates past 4 MiB while keeping newest valid lines", () => {
	const log = path.join(agentDir, "harness-events.jsonl");
	const line = JSON.stringify({ t: "2026-01-01T00:00:00Z", c: "pad", pad: "x".repeat(1000) }) + "\n";
	fs.writeFileSync(log, line.repeat(4300)); // > 4 MiB
	ev({ c: "after-rotate", ok: true });
	const size = fs.statSync(log).size;
	expect(size).toBeLessThan(3 << 20);
	const lines = fs.readFileSync(log, "utf8").trim().split("\n");
	expect(() => JSON.parse(lines[0])).not.toThrow();
	expect(JSON.parse(lines.at(-1)!).c).toBe("after-rotate");
});
