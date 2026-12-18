// run: bun test tests/harbor-mode.test.ts
import { expect, test } from "bun:test";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { BudgetTracker, buildHarborPrompt, hasEnoughSourceFiles, LoopTracker, prepareSearchCodeArgs } from "../harness_harbor/harbor-mode/core.ts";

test("buildHarborPrompt stays compact, static, and gates search_code on semble availability", () => {
	const without = buildHarborPrompt("/app", { timeoutS: 300, maxOutputChars: 12_000, hasSemble: false });
	expect(without).toContain("Tools: bash, read, edit, write.");
	expect(without).toContain("Working directory: /app");
	expect(without).not.toContain("search_code");
	expect(without).not.toContain("serena");
	expect(without.length).toBeLessThan(1_600); // oppi v2's prompt plus our no-outside-copies rule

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
