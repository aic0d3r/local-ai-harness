import { expect, mock, test } from "bun:test";
import * as fs from "node:fs";
import * as path from "node:path";

const agentDir = fs.mkdtempSync("/tmp/uiux-agent-");
delete process.env.IMPECCABLE_BIN;
delete process.env.IMPECCABLE_HOOK_DISABLED;
mock.module("@earendil-works/pi-coding-agent", () => ({ getAgentDir: () => agentDir }));
const uiUxGuard = (await import("../extensions/ui-ux-guard.ts")).default;

const wire = (execImpl: any) => {
	let handler: any;
	uiUxGuard({
		on: (_e: string, fn: any) => { handler = fn; },
		exec: execImpl,
	} as any);
	return handler;
};

test("uses getAgentDir() for the default impeccable detector path and handles exit code 2", async () => {
	const calls: [string, string[]][] = [];
	const handler = wire(async (cmd: string, args: string[]) => {
		calls.push([cmd, args]);
		return {
			code: 2,
			stdout: JSON.stringify([{ antipattern: "contrast", name: "Low contrast", description: "too faint", file: "src/App.tsx", line: 12 }]),
		};
	});
	const res = await handler({ toolName: "edit", input: { path: "src/App.tsx" }, content: [{ type: "text", text: "ok" }] }, { cwd: "/work" });
	expect(calls).toEqual([[path.join(agentDir, "skills", "impeccable", "scripts", "impeccable"), ["detect", "--json", "/work/src/App.tsx"]]]);
	expect(res?.content?.[1]?.text).toContain("1 finding(s)");
	expect(res?.content?.[1]?.text).toContain("contrast (line 12)");
});

test("deduplicates repeat findings across edits in one session", async () => {
	const finding = [{ antipattern: "contrast", name: "Low contrast", description: "too faint", file: "src/App.tsx", line: 12 }];
	const handler = wire(async () => ({ code: 2, stdout: JSON.stringify(finding) }));
	const first = await handler({ toolName: "write", input: { path: "src/App.tsx" }, content: [{ type: "text", text: "ok" }] }, { cwd: "/work" });
	const second = await handler({ toolName: "edit", input: { path: "src/App.tsx" }, content: [{ type: "text", text: "ok" }] }, { cwd: "/work" });
	expect(first?.content?.[1]?.text).toContain("contrast");
	expect(second).toBeUndefined();
});

test("skips non-UI files and node_modules paths", async () => {
	let ran = 0;
	const handler = wire(async () => { ran++; return { code: 0, stdout: "[]" }; });
	expect(await handler({ toolName: "edit", input: { path: "src/util.ts" }, content: [{ type: "text", text: "ok" }] }, { cwd: "/work" })).toBeUndefined();
	expect(await handler({ toolName: "write", input: { path: "node_modules/pkg/a.css" }, content: [{ type: "text", text: "ok" }] }, { cwd: "/work" })).toBeUndefined();
	expect(ran).toBe(0);
});
