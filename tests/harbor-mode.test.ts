// run: bun test tests/harbor-mode.test.ts
import { expect, test } from "bun:test";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { BudgetTracker, buildHarborPrompt, hasEnoughSourceFiles, LoopTracker, prepareSearchCodeArgs, shouldRecoverLength } from "../harness_harbor/harbor-mode/core.ts";

test("buildHarborPrompt stays compact, static, and gates search_code on semble availability", () => {
	const without = buildHarborPrompt("/app", { timeoutS: 300, maxOutputChars: 12_000, hasSemble: false });
	expect(without).toContain("Tools: bash, read, edit, write.");
	expect(without).toContain("Working directory: /app");
	expect(without).not.toContain("search_code");
	expect(without).not.toContain("serena");
	expect(without).toContain("may not see packages you installed");
	expect(without.length).toBeLessThan(1_800); // oppi v2's prompt plus our no-outside-copies and grader-env rules

	const withSemble = buildHarborPrompt("/app", { timeoutS: 300, maxOutputChars: 12_000, hasSemble: true });
	expect(withSemble).toContain("Tools: bash, read, edit, write, search_code.");
	expect(withSemble).toContain("search_code: semantic code search");
	expect(withSemble).not.toContain("serena");
});

test("prepareSearchCodeArgs normalizes aliases and fails loud on missing query", () => {
	expect(prepareSearchCodeArgs({ q: "webhook retry", dir: "src", limit: "7" })).toEqual({
		query: "webhook retry",
		path: "src",
		top_k: 7,
	});
	expect(() => prepareSearchCodeArgs({ path: "." })).toThrow(/missing required argument "query"/);
});

test("BudgetTracker fires once each at 50%, 75% and 90% and stays silent when disabled", () => {
	const off = new BudgetTracker(0, 1_000);
	expect(off.check(999_999)).toBeNull();

	const t = new BudgetTracker(1000, 0);
	expect(t.check(400_000)).toBeNull();
	expect(t.check(520_000)).toContain("simplest approach");
	expect(t.check(700_000)).toBeNull(); // one-shot
	const w75 = t.check(760_000);
	expect(w75).toContain("time budget:");
	expect(w75).toContain("wrap up exploration");
	expect(t.check(800_000)).toBeNull(); // one-shot
	const w90 = t.check(910_000);
	expect(w90).toContain("time budget:");
	expect(w90).toContain("stop exploring");
	expect(t.check(950_000)).toBeNull(); // one-shot

	// a long tool call that jumps past several marks gets only the latest note
	const late = new BudgetTracker(1000, 0);
	expect(late.check(920_000)).toContain("stop exploring");
	expect(late.check(990_000)).toBeNull();
	expect(late.remainingRatio(900_000)).toBeCloseTo(0.1, 5);
	expect(off.remainingRatio(999_999)).toBe(1);
});

test("shouldRecoverLength triggers only on completed length stops with no tool calls, capped at 2", () => {
	const hit = { outcome: "completed", message: { stopReason: "length" }, toolResults: [] };
	expect(shouldRecoverLength(hit, 0)).toBe(true);
	expect(shouldRecoverLength(hit, 1)).toBe(true);
	expect(shouldRecoverLength(hit, 2)).toBe(false);
	expect(shouldRecoverLength({ ...hit, toolResults: [{}] }, 0)).toBe(false);
	expect(shouldRecoverLength({ outcome: "completed", message: { stopReason: "stop" }, toolResults: [] }, 0)).toBe(false);
	expect(shouldRecoverLength({ outcome: "error", message: { stopReason: "length" }, toolResults: [] }, 0)).toBe(false);
});

test("LoopTracker nudges on 3 identical failures and on thrashing across varied failing calls", () => {
	const loop = new LoopTracker(3);
	expect(loop.observe("bash", { command: "make" }, true, "err: missing foo")).toBeNull();
	expect(loop.observe("bash", { command: "make" }, true, "err: missing foo")).toBeNull();
	const nudge = loop.observe("bash", { command: "make" }, true, "err: missing foo");
	expect(nudge).toContain("failed 3 times in a row");
	expect(loop.observe("bash", { command: "make" }, false, "ok")).toBeNull();
	expect(loop.observe("bash", { command: "make" }, true, "err: missing foo")).toBeNull();

	// Thrashing: varied commands failing 5 times inside the 8-call window
	const thrash = new LoopTracker(3, 8, 5);
	for (let i = 0; i < 4; i++) expect(thrash.observe("bash", { command: `try ${i}` }, true, `err ${i}`)).toBeNull();
	expect(thrash.observe("bash", { command: "try 4" }, true, "err 4")).toContain("5 of the last 8 tool calls failed");
	// Resets window after nudging so it doesn't spam the very next turn
	expect(thrash.observe("bash", { command: "try 5" }, true, "err 5")).toBeNull();
});

test("hasEnoughSourceFiles gates search_code on real repos and skips vendored dirs", () => {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hm-walk-"));
	try {
		expect(hasEnoughSourceFiles(dir, 5)).toBe(false);
		fs.mkdirSync(path.join(dir, "node_modules", "pkg"), { recursive: true });
		for (let i = 0; i < 10; i++) fs.writeFileSync(path.join(dir, "node_modules", "pkg", `m${i}.js`), "");
		expect(hasEnoughSourceFiles(dir, 5)).toBe(false); // vendored files ignored
		fs.mkdirSync(path.join(dir, "src"), { recursive: true });
		for (let i = 0; i < 4; i++) fs.writeFileSync(path.join(dir, "src", `a${i}.py`), "");
		expect(hasEnoughSourceFiles(dir, 5)).toBe(false);
		fs.writeFileSync(path.join(dir, "src", "a4.go"), "");
		expect(hasEnoughSourceFiles(dir, 5)).toBe(true);
	} finally {
		fs.rmSync(dir, { recursive: true, force: true });
	}
});
