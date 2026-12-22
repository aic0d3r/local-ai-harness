// run: bun test tests/   (tool-trim core: short output untouched, head and tail always kept, noise collapsed)
import { expect, mock, test } from "bun:test";
import { BOUNDED, clean, LIMITS, trim, trimRead } from "../extensions/tool-trim/core.ts";

const lines = (n: number) => Array.from({ length: n }, (_, i) => `line ${i}`).join("\n");

test("short output is returned unchanged", () => {
	const r = trim(lines(50), "/tmp/x");
	expect(r.cut).toBe(false);
	expect(r.text).toBe(lines(50));
});

test("long output keeps the first and last lines and points at the saved original", () => {
	const r = trim(lines(1000), "/tmp/saved.txt");
	expect(r.cut).toBe(true);
	const out = r.text.split("\n");
	expect(out[0]).toBe("line 0");
	expect(out[LIMITS.head - 1]).toBe(`line ${LIMITS.head - 1}`);
	expect(out.at(-1)).toBe("line 999");
	expect(r.text).toContain("/tmp/saved.txt");
	expect(r.text).toContain("grep -n PATTERN /tmp/saved.txt");
	expect(r.text).toContain(`${1000 - LIMITS.head - LIMITS.tail} middle lines omitted`);
});

test("ansi colours, progress frames and repeated lines are collapsed", () => {
	expect(clean("\x1b[31mred\x1b[0m")).toBe("red");
	expect(clean("10%\r50%\r100%")).toBe("100%");
	expect(clean("a\na\na\na\nb")).toBe("a\n[previous line repeated 3 more times]\nb");
	expect(clean("a\na\nb")).toBe("a\na\nb");
});

test("few long lines still honor the character limit", () => {
	const many = Array.from({ length: 100 }, (_, i) => String(i).padStart(4, "0") + "x".repeat(500)).join("\n");
	const r = trim(many, "/tmp/x");
	expect(r.cut).toBe(true);
	expect(r.text.length).toBeLessThanOrEqual(LIMITS.chars);
	expect(r.text).toContain("middle lines omitted of 100");
	expect(r.text).toContain("/tmp/x");
});

test("one huge line is capped, not dropped", () => {
	const r = trim("x".repeat(5000), "/tmp/x");
	expect(r.text.length).toBeLessThan(2200);
	expect(r.text).toContain("line cut, 5000 chars");
	expect(r.cut).toBe(true); // so the caller saves the original, and the marker names the file
	expect(r.text).toContain("/tmp/x");
});

test("a codemode script's own read is left alone: its result goes to the script, not the model", async () => {
	mock.module("@earendil-works/pi-coding-agent", () => ({ getAgentDir: () => "/tmp" }));
	const { default: toolTrim } = await import("../extensions/tool-trim/index.ts");
	const on: Record<string, Function> = {};
	toolTrim({ on: (e: string, f: Function) => (on[e] = f) } as any);
	const read = (extra = {}) => on.tool_result({ toolName: "read", input: { path: "a.txt" }, content: [{ type: "text", text: "x".repeat(3000) }], ...extra });
	await read();
	expect(await read({ parentToolCallId: "p1" })).toBeUndefined();
	expect((await read())?.content[0].text).toContain("unchanged since your earlier read");
});

test("commands that bound their own output are skipped", () => {
	expect(BOUNDED.test("cat big.log | tail -50")).toBe(true);
	expect(BOUNDED.test("go test ./...")).toBe(false);
});

test("trimRead caps huge unbounded reads while keeping head, tail, and offset/limit hint", () => {
	const big = Array.from({ length: 1000 }, (_, i) => `G1 X${i}.0 Y${i}.0 E${i}.12345`).join("\n");
	const r = trimRead(big, 4_000, "/app/model.gcode");
	expect(r.cut).toBe(true);
	expect(r.text.length).toBeLessThanOrEqual(4_000);
	expect(r.text).toContain("G1 X0.0");
	expect(r.text).toContain("G1 X999.0");
	expect(r.text).toContain("/app/model.gcode");
	expect(r.text).toContain("offset/limit");
	expect(trimRead("short", 4_000, "a.txt").cut).toBe(false);
});

test("TOOL_TRIM_NO_SERENA_NUDGE suppresses whole-file nudge and TOOL_TRIM_MAX_READ_CHARS caps unbounded reads", async () => {
	mock.module("@earendil-works/pi-coding-agent", () => ({ getAgentDir: () => "/tmp" }));
	const { default: toolTrim } = await import("../extensions/tool-trim/index.ts");
	const on: Record<string, Function> = {};
	toolTrim({ on: (e: string, f: Function) => (on[e] = f) } as any);

	const prevNudge = process.env.TOOL_TRIM_NO_SERENA_NUDGE;
	const prevCap = process.env.TOOL_TRIM_MAX_READ_CHARS;
	try {
		process.env.TOOL_TRIM_NO_SERENA_NUDGE = "1";
		process.env.TOOL_TRIM_MAX_READ_CHARS = "4000";
		// 7k source file without exceeding cap -> no nudge when TOOL_TRIM_NO_SERENA_NUDGE=1
		process.env.TOOL_TRIM_MAX_READ_CHARS = "10000";
		expect(await on.tool_result({ toolName: "read", input: { path: "big.py" }, content: [{ type: "text", text: "a = 1\n".repeat(1200) }] })).toBeUndefined();

		// 12k unbounded data file -> trimmed down to cap
		process.env.TOOL_TRIM_MAX_READ_CHARS = "4000";
		const res = await on.tool_result({ toolName: "read", input: { path: "data.gcode" }, content: [{ type: "text", text: "G1 X1 Y2\n".repeat(1500) }] });
		expect(res?.content[0].text).toContain("middle lines omitted");
		expect(res?.content[0].text.length).toBeLessThanOrEqual(4000);
		// a trimmed read was not fully seen: an identical reread must not claim the whole content is already in context
		const again = await on.tool_result({ toolName: "read", input: { path: "data.gcode" }, content: [{ type: "text", text: "G1 X1 Y2\n".repeat(1500) }] });
		expect(again?.content[0].text).not.toContain("unchanged since your earlier read");
		expect(again?.content[0].text).toContain("middle lines omitted");

		// Explicit offset/limit slice is never trimmed
		expect(await on.tool_result({ toolName: "read", input: { path: "data.gcode", offset: 1, limit: 500 }, content: [{ type: "text", text: "G1 X1 Y2\n".repeat(1500) }] })).toBeUndefined();
	} finally {
		if (prevNudge === undefined) delete process.env.TOOL_TRIM_NO_SERENA_NUDGE;
		else process.env.TOOL_TRIM_NO_SERENA_NUDGE = prevNudge;
		if (prevCap === undefined) delete process.env.TOOL_TRIM_MAX_READ_CHARS;
		else process.env.TOOL_TRIM_MAX_READ_CHARS = prevCap;
	}
});
