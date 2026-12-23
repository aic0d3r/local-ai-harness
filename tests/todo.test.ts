// run: bun test tests/todo.test.ts   (todo list, subagent panel, done notification)
import { expect, test } from "bun:test";
import todo, { apply, panel, summary } from "../extensions/todo.ts";
import { activityOf, lines } from "../extensions/subagent/panel.ts";
import { notification } from "../extensions/turn-timer.ts";

test("apply: numbers tick items, a re-plan keeps finished ones, a bad number changes nothing", () => {
	const a = apply([], ["read", "fix", "test"]);
	const b = apply(a, undefined, [1]);
	expect(a[0].done).toBe(false);
	expect(summary(b)).toBe("1/3 done. Next: 2. fix");
	expect(summary(apply(b, ["read", "fix it", "test"]))).toBe("1/3 done. Next: 2. fix it");
	expect(() => apply(b, undefined, [2, 9])).toThrow("No item 9");
	expect(() => apply(b, undefined, [0])).toThrow();
	expect(b[1].done).toBe(false);
});

test("panel: last finished, current, next ones, a count for the rest; long and multi-line items stay one row", () => {
	const list = apply([], ["a", "b", "x".repeat(200), "two\nlines", "e", "f", "g"], [1]);
	const p = panel(list, 40);
	expect(p[0]).toBe("Todo 1/7");
	expect(p.slice(1, 3)).toEqual(["✓ a", "▸ b"]);
	expect(p[4]).toBe("○ two lines");
	expect(p.at(-1)).toBe("  +2 more");
	expect(p.every((l) => l.length <= 40 && !l.includes("\n"))).toBe(true);
});

function harness(hasUI = true, branch: any[] = []) {
	const h: Record<string, any> = {};
	let tool: any, widget: any;
	todo({ on: (e: string, f: any) => { h[e] = f; }, registerTool: (t: any) => { tool = t; }, registerCommand: () => {} } as any);
	const ctx = { hasUI, mode: "rpc", ui: { setWidget: (_k: string, w: any) => { widget = w; } }, sessionManager: { getBranch: () => branch } };
	h.session_start({}, ctx);
	h.before_agent_start();
	return {
		tool: () => tool,
		widget: () => widget,
		say: (text: string) => h.message_end({ message: { role: "assistant", content: [{ type: "text", text }] } }),
		call: (p: any) => tool.execute("c", p, undefined, undefined, ctx),
		settle: (outcome = "completed") => h.agent_before_settle({ outcome, entries: [] }, ctx),
		settled: () => h.agent_settled({}, ctx),
	};
}

test("headless runs declare no tool", () => expect(harness(false).tool()).toBeUndefined());

test("one reminder per prompt, none for an unused list, a question or an abort", async () => {
	const h = harness();
	expect(h.settle()).toBeUndefined();
	await h.call({ items: ["a", "b"] });
	expect(h.settle("aborted")).toBeUndefined();
	h.say("Which one do you want?");
	expect(h.settle()).toBeUndefined();
	h.say("Stopping.");
	expect(h.settle()?.entries[0].content).toContain("1. a; 2. b");
	expect(h.settle()).toBeUndefined();
	const old = [{ type: "message", message: { role: "toolResult", toolName: "todo", details: { items: [{ text: "old", done: false }] } } }];
	const r = harness(true, old);
	expect(r.widget()).toEqual(["Todo 0/1", "▸ old"]); // restored on resume
	expect(r.settle()).toBeUndefined(); // but not nagged about
});

test("the closing update ends the run only beside a real summary; the panel then clears", async () => {
	const h = harness();
	await h.call({ items: ["a", "b"], done: [1] });
	h.say("Marking it done.");
	expect((await h.call({ done: [2] })).terminate).toBeUndefined();
	h.say("Fixed the parser and added a regression test for it. All 14 tests pass, nothing else changed.");
	expect((await h.call({ done: [2] })).terminate).toBe(true);
	h.settled();
	expect(h.widget()).toBeUndefined();
});

test("subagent panel: one clean row per agent, activity from the last tool call", () => {
	const msg = { content: [{ type: "text", text: "x" }, { type: "toolCall", name: "bash", arguments: { command: "ls\n\x1b]0;evil\x07" } }] };
	expect(activityOf(msg)).toStartWith("bash ls");
	expect(activityOf({ content: [{ type: "text", text: "done" }] })).toBeUndefined();
	const [a, b] = lines([{ agent: "scout", task: "t", start: 0, activity: activityOf(msg) }, { agent: "worker", task: "y".repeat(300), start: 0 }], 75_000, 60);
	expect(a).toStartWith("● scout 1m15s  bash ls");
	expect(a).not.toMatch(/[\x00-\x1f]/);
	expect(b.length).toBeLessThanOrEqual(60);
});

test("notification: a folder name cannot break out of the escape sequence", () => {
	expect(notification("a;b\x07\x1bc", false)).toBe("\x1b]777;notify;pi;a b  c\x07");
	expect(notification("ok", true)).toBe("\x1b]99;o=unfocused;pi: ok\x1b\\");
});
