// run: bun test tests/harbor-mode.test.ts
import { expect, test } from "bun:test";
import { BudgetTracker, buildHarborPrompt, LoopTracker } from "../harness_harbor/harbor-mode/core.ts";

test("buildHarborPrompt stays compact, static, and gates semble mention on availability", () => {
	const without = buildHarborPrompt("/app", { timeoutS: 300, maxOutputChars: 12_000, hasSemble: false });
	expect(without).toContain("Tools: bash, read, edit, write.");
	expect(without).toContain("Working directory: /app");
	expect(without).not.toContain("semble");
	expect(without).not.toContain("serena");
	expect(without.length).toBeLessThan(1_100);

	const withSemble = buildHarborPrompt("/app", { timeoutS: 300, maxOutputChars: 12_000, hasSemble: true });
	expect(withSemble).toContain('semble search "<query>" .');
	expect(withSemble).not.toContain("serena");
});

test("BudgetTracker fires once at 75% and once at 90% and stays silent when disabled", () => {
	const off = new BudgetTracker(0, 1_000);
	expect(off.check(999_999)).toBeNull();

	const t = new BudgetTracker(1000, 0);
	expect(t.check(700_000)).toBeNull();
	const w75 = t.check(760_000);
	expect(w75).toContain("time budget:");
	expect(w75).toContain("wrap up exploration");
	expect(t.check(800_000)).toBeNull(); // one-shot
	const w90 = t.check(910_000);
	expect(w90).toContain("time budget:");
	expect(w90).toContain("stop exploring");
	expect(t.check(950_000)).toBeNull(); // one-shot
});

test("LoopTracker nudges softly at 3 consecutive identical failures and resets on success or change", () => {
	const loop = new LoopTracker(3);
	expect(loop.observe("bash", { command: "make" }, true, "err: missing foo")).toBeNull();
	expect(loop.observe("bash", { command: "make" }, true, "err: missing foo")).toBeNull();
	const nudge = loop.observe("bash", { command: "make" }, true, "err: missing foo");
	expect(nudge).toContain("failed 3 times in a row");
	expect(loop.observe("bash", { command: "make" }, false, "ok")).toBeNull();
	expect(loop.observe("bash", { command: "make" }, true, "err: missing foo")).toBeNull();
});
