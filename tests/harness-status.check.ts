// runs in its own process, started by tests/harness-status.test.ts: ten test files mock the same bare specifier in one
// process, and CI once linked this extension against another file's getAgentDir-only mock
// (harness-status: the footer names the model pi selected; a pack osmos serves beside DeepSeek is not DeepSeek)
import { expect, mock, test } from "bun:test";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";

const AGENT = fs.mkdtempSync(path.join(os.tmpdir(), "hs-agent-"));
fs.writeFileSync(path.join(AGENT, "harness-update-check"), "1\n");
fs.writeFileSync(path.join(AGENT, "harness-sidecar"), "1\n");
process.on("exit", () => fs.rmSync(AGENT, { recursive: true, force: true }));
mock.module("@earendil-works/pi-coding-agent", () => ({ getAgentDir: () => AGENT }));
mock.module("@earendil-works/pi-tui", () => ({ truncateToWidth: (s: string) => s, visibleWidth: (s: string) => s.replace(/\x1b\[[0-9;]*m/g, "").length }));
const { default: harnessStatus, footerLabel, updateHint, lengthHint, isLocalModel, cloudTps, sumBranchUsage } = await import("../extensions/harness-status/index.ts");
const { fmtK, renderCustomFooter, renderGradientRule, stripAnsi } = await import("../extensions/harness-status/footer.ts");

test("background checks: no update check without a UI, and one that outlives its session does not crash pi", async () => {
	let release!: () => void;
	const gate = new Promise<void>((r) => (release = r));
	const realFetch = globalThis.fetch;
	globalThis.fetch = (async () => { await gate; throw new Error("down"); }) as any;
	const on: Record<string, any> = {};
	let execs = 0, stale = false;
	harnessStatus({ on: (e: string, h: any) => (on[e] = h), registerCommand() {}, exec: async () => { execs++; await gate; return { code: 0 }; } } as any);
	const ui = { setStatus() {}, notify() {}, theme: { fg: (_c: string, t: string) => t } };
	// as pi does: every access through an ended session's ctx throws
	const ctx = (hasUI: boolean) => ({ hasUI, model: { provider: "halogen", id: "m" }, sessionManager: {}, get ui() { if (stale) throw new Error("This extension ctx is stale"); return ui; } });
	try {
		await on.session_start({}, ctx(false));
		expect(execs).toBe(0);
		await on.session_shutdown({}, ctx(false));
		const live = ctx(true);
		await on.session_start({}, live);
		expect(execs).toBe(1);
		await on.session_shutdown({}, live);
		stale = true;
		release();
		await new Promise((r) => setTimeout(r, 20)); // an unhandled rejection from poll, scPoll or the check fails the test here
	} finally {
		globalThis.fetch = realFetch;
	}
});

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
	expect(footerLabel({ id: "osmos-osmos-evo-1214-s", name: "osmos-evo-1214-s (osmos)" }, osmos, "abliterated")).toBe("osmos-evo-1214-s (osmos)");
	expect(footerLabel({ id: "osmos-ud-iq1_m-1214", name: "ud-iq1_m-1214 (osmos)" }, osmos, "stock")).toBe("ud-iq1_m-1214 (osmos)");
	expect(footerLabel({ id: "osmos-ud-q2_k_xl-1214", name: "ud-q2_k_xl-1214 (osmos)" }, osmos, "stock")).toBe("ud-q2_k_xl-1214 (osmos)");
	expect(footerLabel({ id: "osmos-osmos-evo-1214", name: "osmos-evo-1214 (osmos)" }, osmos, "stock")).toBe("osmos-evo-1214 (osmos)");
	expect(footerLabel({ id: "osmos-nemochonk-nano", name: "nemochonk-nano (osmos)" }, osmos, "stock")).toBe("nemochonk-nano (osmos)");
	expect(footerLabel({ id: "osmos-nemochonk-nano-liberated", name: "nemochonk-nano-liberated (osmos)" }, osmos, "stock")).toBe("nemochonk-nano-liberated (osmos)");
	expect(footerLabel({ id: "osmos-nemochonk-nano-liberated-q1", name: "nemochonk-nano-liberated-q1 (osmos)" }, osmos, "stock")).toBe("nemochonk-nano-liberated-q1 (osmos)");
	expect(footerLabel({ id: "osmos-nemochonk-flash", name: "nemochonk-flash (osmos)" }, osmos, "stock")).toBe("nemochonk-flash (osmos)");
	expect(footerLabel({ id: "osmos-muse-glimmer-1.5", name: "muse-glimmer-1.5 (osmos)" }, osmos, "stock")).toBe("muse-glimmer-1.5 (osmos)");
	expect(footerLabel({ id: "osmos-inkling-2-mini", name: "inkling-2-mini (osmos)" }, osmos, "stock")).toBe("inkling-2-mini (osmos)");
	expect(footerLabel({ id: "osmos-qwen38-ud-iq3_xxs", name: "qwen38-ud-iq3_xxs (osmos)" }, osmos, "stock")).toBe("qwen38-ud-iq3_xxs (osmos)");
	expect(footerLabel({ id: "halogen-qwen3.8-flash-next", name: "halogen Qwen3.8-Flash-Next" }, halogen, "abliterated")).toBe("Qwen3.8-Flash-Next (halogen .hgn) · abliterated");
	expect(footerLabel({ id: "halogen-flint", name: "halogen-flint (halogen)" }, halogen, "stock")).toBe("halogen-flint (halogen)");
});

test("output-cap notice: says the turn was cut off mid-thought and how to fix it, Flash-Next without /tune", () => {
	const m = { usage: { output: 8192 }, content: [{ type: "thinking", thinking: "..." }] };
	expect(lengthHint(m)).toBe('Reply cut off at the 8192-token output cap while still thinking. Raise it with /tune maxTokens <n> or lower the thinking level, then say "continue".');
	expect(lengthHint({ ...m, content: [{ type: "text", text: "partial" }] })).not.toContain("thinking.");
	expect(lengthHint({ ...m, model: "halogen-qwen3.8-flash-next" })).toContain("Flash-Next caps output at 8192");
	expect(lengthHint({ ...m, model: "halogen-qwen4-35b-a3b" })).toContain("/tune maxTokens");
});

test("custom footer: 3-row pill layout, gradient rule, alerts, live turn timer, and /footer full wrap", () => {
	const base = {
		cwd: "/home/u/coding/local-ai-harness",
		branch: "main",
		modelLabel: "Qwen4 35B A3B",
		thinking: "low",
		contextTokens: 62_300,
		contextWindow: 81_920,
		contextPercent: 76,
		cacheHitPercent: 93,
		tps: 108,
		pfTps: 1400,
		lastTurn: "14s",
		inputTokens: 12_000,
		outputTokens: 3_400,
		cost: 0.12,
		statuses: new Map([["prompt-lint", "prompt-lint: 2 new findings, run /trim"], ["sidecar", "sidecar on"]]),
		full: false,
	};
	const lines = renderCustomFooter(base, 120);
	expect(lines).toHaveLength(3);
	const plain = lines.map(stripAnsi);
	expect(plain[0]).toContain("(main)");
	expect(plain[0]).toContain("Qwen4 35B A3B  Low");
	expect(plain[1]).toBe("─".repeat(120));
	expect(lines[1]).toContain("\x1b[38;2;");
	expect(plain[2]).toContain("~62.3k/81.9k [████████░░] ~76%");
	expect(plain[2]).toContain("lint 2 (/trim)");
	expect(plain[2]).toContain("cache 93%");
	expect(plain[2]).toContain("108 t/s · pf 1.4k/s");
	expect(plain[2]).toContain(" 14s ");
	expect(plain[2]).not.toContain("/footer");
	expect(plain[2]).not.toContain("Focused for");
	expect(plain[2].length).toBeLessThanOrEqual(120);

	// Narrow compact drops prefill from speed pill
	const narrow = renderCustomFooter({ ...base, statuses: new Map() }, 80).map(stripAnsi);
	expect(narrow[2]).toContain("108 t/s");
	expect(narrow[2]).not.toContain("pf 1.4k/s");

	// Live turn timer ticks while running
	const working = renderCustomFooter({ ...base, turnSeconds: 75, statuses: new Map() }, 100).map(stripAnsi);
	expect(working[2]).toContain(" 1m15s ");

	// Full mode expands pf, tokens/cost, sidecar and wraps across rows at narrow width
	const full = renderCustomFooter({ ...base, full: true }, 64).map(stripAnsi);
	expect(full.length).toBeGreaterThan(3);
	expect(full.slice(2).join(" ")).toContain("sidecar on");
	expect(full.slice(2).join(" ")).toContain("pf 1.4k/s");
	expect(full.slice(2).join(" ")).toContain("↑12.0k ↓3.4k $0.12");
	expect(stripAnsi(renderGradientRule(40))).toBe("─".repeat(40));

	// 1M+ context windows format as M (not 1000.0k), and cloud models without tps omit the speed pill
	expect(fmtK(1_000_000)).toBe("1M");
	expect(fmtK(1_500_000)).toBe("1.5M");
	const cloud = renderCustomFooter({ ...base, contextTokens: 378_100, contextWindow: 1_000_000, contextPercent: 38, tps: undefined, pfTps: undefined, statuses: new Map([["agy-usage", "ACP ≈ 5503 in / 255 out · cache 0% · 4 calls"]]) }, 120).map(stripAnsi);
	expect(cloud[2]).toContain("~378.1k/1M");
	expect(cloud[2]).not.toContain("t/s");
	expect(cloud[2]).not.toContain("ACP");
});

test("sumBranchUsage: deduplicates antigravity ACP running estimates and keeps normal providers exact", () => {
	const agy = sumBranchUsage([
		{ type: "message", message: { role: "user" } },
		{ type: "message", message: { role: "assistant", provider: "antigravity", usage: { input: 6868, output: 2650, cacheRead: 0 } } },
		{ type: "message", message: { role: "assistant", provider: "antigravity", usage: { input: 6868, output: 2704, cacheRead: 0 } } },
		{ type: "message", message: { role: "assistant", provider: "antigravity", usage: { input: 0, output: 0, cacheRead: 0 } } },
		{ type: "message", message: { role: "assistant", provider: "antigravity", usage: { input: 12166, output: 44506, cacheRead: 135623 } } },
	]);
	expect(agy.input).toBe(12166);
	expect(agy.output).toBe(44506);
	expect(Math.round(agy.cacheHitPercent!)).toBe(92);

	// Unfinished turn without cacheRead > 0 keeps only the latest running estimate
	const estOnly = sumBranchUsage([
		{ type: "message", message: { role: "assistant", provider: "antigravity", usage: { input: 5503, output: 32, cacheRead: 0 } } },
		{ type: "message", message: { role: "assistant", provider: "antigravity", usage: { input: 5503, output: 255, cacheRead: 0 } } },
	]);
	expect(estOnly.input).toBe(5503);
	expect(estOnly.output).toBe(255);

	// Non-antigravity providers sum normally
	const norm = sumBranchUsage([
		{ type: "message", message: { role: "assistant", provider: "ciru", usage: { input: 1000, output: 200, cacheRead: 9000 } } },
		{ type: "message", message: { role: "assistant", provider: "ciru", usage: { input: 1000, output: 300, cacheRead: 0 } } },
	]);
	expect(norm.input).toBe(2000);
	expect(norm.output).toBe(500);
	expect(Math.round(norm.cacheHitPercent!)).toBe(82);
});

test("speed pill: small prompts keep the last prefill rate, a model switch clears it, cloud shows decode and first-token time", async () => {
	const on: Record<string, any[]> = {};
	let footer: any, now = Date.now();
	const realNow = Date.now;
	Date.now = () => now;
	const ctx: any = { hasUI: false, model: { provider: "ciru", id: "pf-test" }, sessionManager: {}, ui: {
		setStatus() {}, notify() {}, theme: { fg: (_c: string, t: string) => t },
		setFooter: (f: any) => (footer = f({ requestRender() {} }, {}, {})),
	} };
	harnessStatus({ on: (e: string, h: any) => (on[e] ??= []).push(h), registerCommand() {}, exec: async () => ({ code: 0 }) } as any);
	const emit = async (e: string, arg: any = {}) => { for (const h of on[e] ?? []) await h(arg, ctx); };
	const reply = async (input: number) => {
		await emit("turn_start");
		now += 1000;
		for (let i = 0; i < 3; i++) await emit("message_update", { assistantMessageEvent: { type: "text_delta" } });
		now += 1000;
		await emit("message_end", { message: { role: "assistant", provider: "ciru", model: "pf-test", stopReason: "stop", usage: { input, output: 100 } } });
	};
	const pills = () => stripAnsi(footer.render(120)[2]);
	try {
		await emit("session_start");
		ctx.hasUI = true; // only the footer: no update check
		await emit("session_start");
		await reply(1400);
		expect(pills()).toContain("100 t/s · pf 1.4k/s");
		await reply(40);
		expect(pills()).toContain("100 t/s · pf 1.4k/s");
		ctx.model = { provider: "anthropic", id: "cloud" };
		await emit("model_select", { model: ctx.model });
		expect(pills()).not.toContain("/s");

		const cloud = async (api: string, types: string[], output: number, reasoning: number) => {
			const message = { role: "assistant", provider: "anthropic", api, stopReason: "stop", usage: { input: 9, output, reasoning } };
			await emit("turn_start");
			for (const type of types) { now += 500; await emit("message_update", { message, assistantMessageEvent: { type } }); }
			await emit("message_end", { message });
		};
		await cloud("agy-bridge", ["text_delta", "text_delta", "text_delta", "text_delta"], 300, 0);
		expect(pills()).not.toContain("t/s");
		// 5 s of hidden thinking is neither counted nor timed: 300 visible tokens in 1.5 s
		await cloud("anthropic-messages", ["thinking_delta", ...Array(10).fill("thinking_delta"), "text_start", "text_delta", "text_delta", "toolcall_delta"], 1300, 1000);
		expect(pills()).toContain("200 t/s · first 0.5s");
		await cloud("anthropic-messages", ["text_start", "text_delta"], 4, 0); // too short: rate kept, wait updated
		expect(pills()).toContain("200 t/s · first 1.0s");
		await cloud("anthropic-messages", ["text_delta", "text_delta", "thinking_delta", "text_delta", "text_delta"], 900, 100);
		expect(pills()).toContain("200 t/s");
	} finally {
		await emit("session_shutdown");
		footer?.dispose();
		Date.now = realNow;
	}
});

test("cloudTps: skips short and bursty replies, counts z.ai's misreported reasoning tokens", () => {
	expect(cloudTps("anthropic", { output: 746, reasoning: 57 }, 3873, 100)).toBeCloseTo(177.9, 1);
	expect(cloudTps("anthropic", { output: 4 }, 5, 0)).toBeUndefined();
	expect(cloudTps("deepseek", { output: 300 }, 750, 20)).toBe(400); // a fast model's whole answer
	expect(cloudTps("deepseek", { output: 300 }, 300, 20)).toBeUndefined();
	expect(cloudTps("openrouter", { output: 1000, reasoning: 0 }, 4913, 4723)).toBeUndefined();
	expect(cloudTps("zai", { output: 835, reasoning: 834 }, 11_300, 96)).toBeCloseTo(73.9, 1);
});

test("isLocalModel: true for local engines and loopback baseUrls, false for cloud providers", () => {
	expect(isLocalModel({ provider: "ciru" })).toBe(true);
	expect(isLocalModel({ provider: "halogen" })).toBe(true);
	expect(isLocalModel({ provider: "custom", baseUrl: "http://127.0.0.1:9999/v1" })).toBe(true);
	expect(isLocalModel({ provider: "custom", baseUrl: "http://localhost:8080/v1" })).toBe(true);
	expect(isLocalModel({ provider: "antigravity" })).toBe(false);
	expect(isLocalModel({ provider: "anthropic" })).toBe(false);
	expect(isLocalModel({ provider: "openrouter", baseUrl: "https://openrouter.ai/api/v1" })).toBe(false);
	expect(isLocalModel(undefined)).toBe(false);
});
