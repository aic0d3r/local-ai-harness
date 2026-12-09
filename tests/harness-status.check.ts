// runs in its own process, started by tests/harness-status.test.ts: ten test files mock the same bare specifier in one
// process, and CI linked this extension's FooterComponent against another file's getAgentDir-only mock
// (harness-status: the footer names the model pi selected; a pack osmos serves beside DeepSeek is not DeepSeek)
import { expect, mock, test } from "bun:test";

mock.module("@earendil-works/pi-coding-agent", () => ({ getAgentDir: () => "/tmp", FooterComponent: class { render() { return []; } } }));
mock.module("@earendil-works/pi-tui", () => ({ truncateToWidth: (s: string) => s, visibleWidth: (s: string) => s.replace(/\x1b\[[0-9;]*m/g, "").length }));
const { footerLabel, updateHint, lengthHint, orderStatuses, packStatuses } = await import("../extensions/harness-status/index.ts");

test("engine update hint: the saved line's versions, only for the engine in use, none when current", () => {
	const saved = { engine: "strata", line: "strata v0.2.22 → v0.2.23 · notes: https://x" };
	expect(updateHint(saved, "strata")).toBe("↑ strata v0.2.22 → v0.2.23");
	expect(updateHint(saved, "gufo")).toBeUndefined();
	expect(updateHint({ engine: "strata", line: "" }, "strata")).toBeUndefined();
	expect(updateHint(undefined, "strata")).toBeUndefined();
});

test("footer label: only the engine's primary model uses model_label + weights; secondary models keep their /model name", () => {
	const osmos = { model_label: "DeepSeek-V4.1-Flash (osmos-evo)" };
	const halogen = { model_label: "Qwen3.8-Flash-Next (halogen .hgn)" };
	expect(footerLabel({ id: "osmos-osmos-evo", name: "DeepSeek-V4.1-Flash (osmos-evo)" }, osmos, "stock")).toBe("DeepSeek-V4.1-Flash (osmos-evo) · stock");
	expect(footerLabel({ id: "osmos-inkling-2-mini", name: "inkling-2-mini (osmos)" }, osmos, "stock")).toBe("inkling-2-mini (osmos)");
	expect(footerLabel({ id: "osmos-qwen38-ud-iq3_xxs", name: "qwen38-ud-iq3_xxs (osmos)" }, osmos, "stock")).toBe("qwen38-ud-iq3_xxs (osmos)");
	expect(footerLabel({ id: "halogen-qwen3.8-flash-next", name: "halogen Qwen3.8-Flash-Next" }, halogen, "abliterated")).toBe("Qwen3.8-Flash-Next (halogen .hgn) · abliterated");
	expect(footerLabel({ id: "halogen-flint", name: "halogen-flint (halogen)" }, halogen, "stock")).toBe("halogen-flint (halogen)");
});

test("footer statuses: quota first, lint/sidecar hidden until /footer, whole items wrap instead of truncating", () => {
	const st = new Map([["halogen", "h"], ["prompt-lint", "lint"], ["speed", "s"], ["pi-usage", "q"], ["sidecar", "sc"]]);
	expect(orderStatuses(st, false)).toEqual({ shown: ["q", "s", "h"], hidden: 2 });
	expect(orderStatuses(st, true).shown).toEqual(["q", "s", "h", "lint", "sc"]);
	const plain = (l: string[]) => l.map((x) => x.replace(/\x1b\[[0-9;]*m/g, ""));
	expect(plain(packStatuses(["aaaa", "bbbb", "cccc"], 12))).toEqual(["aaaa │ bbbb", "cccc"]);
});

test("output-cap notice: says the turn was cut off mid-thought and how to fix it, Flash-Next without /tune", () => {
	const m = { usage: { output: 8192 }, content: [{ type: "thinking", thinking: "..." }] };
	expect(lengthHint(m)).toBe('Reply cut off at the 8192-token output cap while still thinking. Raise it with /tune maxTokens <n> or lower the thinking level, then say "continue".');
	expect(lengthHint({ ...m, content: [{ type: "text", text: "partial" }] })).not.toContain("thinking.");
	expect(lengthHint({ ...m, model: "halogen-qwen3.8-flash-next" })).toContain("Flash-Next caps output at 8192");
	expect(lengthHint({ ...m, model: "halogen-qwen4-35b-a3b" })).toContain("/tune maxTokens");
});
