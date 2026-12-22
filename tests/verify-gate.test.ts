// run: bun test tests/verify-gate.test.ts
import { expect, test } from "bun:test";
import verifyGate, { VerifyTracker } from "../extensions/verify-gate.ts";

test("source edits arm the gate, test/build commands disarm it, docs and plain shell do not", () => {
	const t = new VerifyTracker();
	t.observe("edit", { path: "README.md" });
	expect(t.dirty).toBe(false);
	t.observe("write", { path: "src/a.py" });
	expect(t.dirty).toBe(true);
	t.observe("bash", { command: "ls -la && cat src/a.py" });
	expect(t.dirty).toBe(true);
	t.observe("bash", { command: "cd repo && python -m pytest -q tests/" });
	expect(t.dirty).toBe(false);
	t.observe("edit", { path: "src/a.py" });
	t.observe("bash", { command: 'python3 -c "from calc import add; assert add(2, 3) == 5"' });
	expect(t.dirty).toBe(false);
	t.observe("edit", { path: "pkg/x.go" });
	t.observe("bash", { command: "go test ./..." });
	expect(t.dirty).toBe(false);
	// Serena edits source through its own tools (relative_path), so they arm the gate too
	t.observe("mcp__serena__replace_symbol_body", { relative_path: "src/b.py", name_path: "f" });
	expect(t.dirty).toBe(true);
	t.observe("bash", { command: "pytest -q" });
	t.observe("mcp__serena__rename_symbol", { relative_path: "README.md" });
	expect(t.dirty).toBe(false);
	t.observe("mcp__serena__find_symbol", { relative_path: "src/a.py" });
	expect(t.dirty).toBe(false);
});

function harness() {
	const handlers: Record<string, Function> = {};
	verifyGate({ on: (e: string, h: Function) => (handlers[e] = h) } as any);
	return handlers;
}

test("edits and test runs made inside codemode count", () => {
	let h = harness();
	h.tool_result({ toolName: "edit", input: { path: "a.ts" }, parentToolCallId: "c1" });
	expect(h.agent_before_settle({ outcome: "completed" }, { hasUI: false })?.continue).toBe(true);
	h = harness();
	h.tool_result({ toolName: "edit", input: { path: "a.ts" } });
	h.tool_result({ toolName: "bash", input: { command: "bun test" }, parentToolCallId: "c1" });
	expect(h.agent_before_settle({ outcome: "completed" }, { hasUI: false })).toBeUndefined();
});

test("fires once in headless runs after an unverified edit, never with a UI or after a check", () => {
	let h = harness();
	h.tool_result({ toolName: "edit", input: { path: "a.ts" } });
	expect(h.agent_before_settle({ outcome: "completed" }, { hasUI: true })).toBeUndefined(); // interactive
	const r = h.agent_before_settle({ outcome: "completed" }, { hasUI: false });
	expect(r.continue).toBe(true);
	expect(r.entries[0].content).toContain("run the relevant tests");
	// the continuation it asked for is a new agent run: another unverified edit must still not re-fire it (live loop bug)
	h.tool_result({ toolName: "edit", input: { path: "a.ts" } });
	expect(h.agent_before_settle({ outcome: "completed" }, { hasUI: false })).toBeUndefined();

	h = harness();
	h.tool_result({ toolName: "edit", input: { path: "a.ts" } });
	h.tool_result({ toolName: "bash", input: { command: "bun test" } });
	expect(h.agent_before_settle({ outcome: "completed" }, { hasUI: false })).toBeUndefined(); // verified: fast path
	h.tool_result({ toolName: "edit", input: { path: "b.ts" } });
	expect(h.agent_before_settle({ outcome: "aborted" }, { hasUI: false })).toBeUndefined(); // aborted runs end as they are
});
