// /btw against a fake pi. Run by tests/btw.test.ts in its own process: mock.module is process-wide (see subagent.check.ts).
import { expect, mock, test } from "bun:test";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";

const AGENT = fs.mkdtempSync(path.join(os.tmpdir(), "btw-"));
process.on("exit", () => fs.rmSync(AGENT, { recursive: true, force: true }));
mock.module("@earendil-works/pi-coding-agent", () => ({ getAgentDir: () => AGENT, getMarkdownTheme: () => ({}), convertToLlm: (m: any) => m }));
mock.module("@earendil-works/pi-tui", () => ({ Markdown: class { constructor(public text: string) {} } }));
const { default: btw, mustWait, transcript, withoutHidden } = await import("../extensions/btw.ts");
const profile = (o: object) => fs.writeFileSync(path.join(AGENT, "harness-profile.json"), JSON.stringify(o));
const tick = () => new Promise((r) => setTimeout(r, 5));

test("only a local engine without a measured second stream waits", () => {
	profile({ provider: "ciru", streams: 8 });
	expect(mustWait({ model: { provider: "ciru" } })).toBe(false);
	expect(mustWait({ model: { provider: "anthropic" } })).toBe(false);
	expect(mustWait({ model: { provider: "osmos" } })).toBe(true); // local, but the count is for another engine
	profile({ provider: "ciru" });
	expect(mustWait({ model: { provider: "ciru" } })).toBe(true);
});

test("transcript: starts as last sent, goes on with what came since; another history is taken from the session", () => {
	const s = [1, 2, 3].map((timestamp) => ({ timestamp }));
	const sent = [{ timestamp: 1, pruned: true }, { timestamp: 2 }];
	expect(transcript(s, sent)).toEqual([...sent, s[2]]);
	expect(transcript(s, [])).toBe(s);
	expect(transcript(s, [{ timestamp: 7 }])).toBe(s); // compacted, or another branch
	expect(transcript([s[0]], sent)).toEqual([s[0]]);
});

test("tools pi hides from its own requests are left out, everything else is untouched", () => {
	const m = [{ role: "system", content: "p", toolsAdded: [{ name: "read" }, { name: "antigravity" }] }, { role: "user" }, { role: "system", toolsRemoved: [{ name: "antigravity" }] }];
	expect(withoutHidden(m, ["antigravity"])).toEqual([{ role: "system", content: "p", toolsAdded: [{ name: "read" }] }, { role: "user" }, { role: "system" }] as any);
	expect(withoutHidden(m)).toBe(m);
});

function harness(reply: any, idle = true) {
	const h: any = { on: {}, entries: [], notes: [], usage: [], calls: [] };
	let free!: () => void;
	const gate = new Promise<void>((r) => { free = r; });
	btw({
		on: (e: string, f: any) => { h.on[e] = f; }, registerEntryRenderer() {}, registerCommand: (_n: string, c: any) => { h.cmd = c.handler; },
		appendEntry: (_t: string, d: any) => h.entries.push(d), appendUsage: (u: any) => h.usage.push(u),
	} as any);
	const ctx: any = {
		mode: "tui", model: { provider: "ciru", id: "m" }, thinkingLevel: "medium", isIdle: () => idle, waitForIdle: () => gate, getSystemPromptOptions: () => ({ hiddenTools: [] }),
		ui: { notify: (m: string) => h.notes.push(m), setWidget: (_k: string, w: any) => { h.widget = w; } },
		sessionManager: { buildSessionProjection: () => ({ messages: [{ role: "system", timestamp: 1 }, { role: "user", timestamp: 2 }] }) },
		modelRegistry: { streamSimple: (...a: any[]) => { h.calls.push(a); return { result: async () => reply }; } },
	};
	return Object.assign(h, { free, ask: (q: string) => h.cmd(q, ctx) });
}
const ok = { content: [{ type: "text", text: "42" }], stopReason: "stop", usage: { input: 1 } };

test("the request is the transcript plus one message, with the run's thinking level and no session id", async () => {
	const h = harness(ok);
	await h.ask("why?");
	await tick();
	const [, context, options] = h.calls[0];
	expect(context.messages.map((m: any) => m.role)).toEqual(["system", "user", "user"]);
	expect(context.messages[2].content[0].text).toEndWith("why?");
	expect(options.reasoning).toBe("medium");
	expect("sessionId" in options).toBe(false);
	expect(h.entries).toEqual([{ question: "why?", answer: "42" }]);
	expect(h.usage).toHaveLength(1);
	expect(h.widget).toBeUndefined();
});

test("one slot: waits for the run, one question at a time, bare /btw cancels", async () => {
	const h = harness(ok, false);
	await h.ask("a");
	await tick();
	expect(h.calls).toHaveLength(0);
	expect(h.widget[0]).toContain("waiting");
	await h.ask("b");
	expect(h.notes.at(-1)).toContain("Still on the last");
	await h.ask("");
	expect(h.widget).toBeUndefined();
	h.free();
	await tick();
	expect(h.calls).toHaveLength(0); // canceled while it waited
	await h.ask("c");
	await tick();
	expect(h.entries).toEqual([{ question: "c", answer: "42" }]);
});

test("an error or a reply without text is reported, not shown as an answer", async () => {
	const h = harness({ content: [], stopReason: "error", errorMessage: "context overflow" });
	await h.ask("a");
	await tick();
	expect(h.entries).toEqual([]);
	expect(h.notes).toEqual(["btw failed: context overflow"]);
	const t = harness({ content: [{ type: "toolCall", name: "bash" }], stopReason: "toolUse" });
	await t.ask("a");
	await tick();
	expect(t.notes[0]).toContain("no answer in text");
});
