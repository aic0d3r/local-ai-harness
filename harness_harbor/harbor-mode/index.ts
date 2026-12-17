// harbor-mode: headless benchmark layer loaded only by the Harbor adapter (not installed into
// daily ~/.pi/agent/extensions/). Replaces Pi's default prompt with a ~230-token static prompt
// (dropping Pi self-docs to cut fixed per-call cost), registers a compact `search_code` tool
// backed by `semble` ONLY when `semble` is on PATH, and appends late-stage time-budget and soft
// 3x doom-loop notices without mutating history.
import { spawn, spawnSync } from "node:child_process";
import * as os from "node:os";
import * as path from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { BudgetTracker, buildHarborPrompt, hasEnoughSourceFiles, LoopTracker, prepareSearchCodeArgs } from "./core.ts";

const SEARCH_TIMEOUT_MS = 25_000;
const SEARCH_MAX_CHARS = 6_000;

function posNum(name: string, fallback: number): number {
	const v = Number(process.env[name]);
	return Number.isFinite(v) && v > 0 ? v : fallback;
}

function probeSemble(): boolean {
	if (process.env.HARNESS_HARBOR_NO_SEMBLE === "1") return false;
	try {
		return spawnSync("semble", ["--version"], { timeout: 2_000, stdio: "ignore" }).status === 0;
	} catch {
		return false;
	}
}

function runSemble(query: string, target: string, topK: number, cwd: string, signal?: AbortSignal): Promise<{ text: string; isError: boolean }> {
	return new Promise((resolve) => {
		const env = { ...process.env };
		// Ensure semble has a writable cache directory even inside read-only $HOME sandboxes.
		if (!env.XDG_CACHE_HOME) env.XDG_CACHE_HOME = path.join(os.tmpdir(), "semble-cache");
		const args = ["search", "-k", String(topK), "--max-snippet-lines", "12", "--format", "text", query, target];
		const child = spawn("semble", args, { cwd, env, stdio: ["ignore", "pipe", "pipe"] });
		let out = "";
		let err = "";
		child.stdout.on("data", (d) => { out += d.toString("utf8"); });
		child.stderr.on("data", (d) => { err += d.toString("utf8"); });
		const timer = setTimeout(() => { try { child.kill("SIGKILL"); } catch {} }, SEARCH_TIMEOUT_MS);
		const onAbort = () => { try { child.kill("SIGKILL"); } catch {} };
		signal?.addEventListener("abort", onAbort, { once: true });
		child.once("error", (e) => {
			clearTimeout(timer);
			signal?.removeEventListener("abort", onAbort);
			resolve({ text: `search_code failed: ${e.message}`, isError: true });
		});
		child.once("close", (code) => {
			clearTimeout(timer);
			signal?.removeEventListener("abort", onAbort);
			const body = out.trim();
			if (code !== 0 && !body) {
				resolve({ text: `search_code failed (exit ${code}): ${err.trim() || "no output"}`, isError: true });
				return;
			}
			if (!body) {
				resolve({ text: `No matches for "${query}" in ${target}.`, isError: false });
				return;
			}
			const trimmed = body.length > SEARCH_MAX_CHARS ? `${body.slice(0, SEARCH_MAX_CHARS)}\n[... search results cut]` : body;
			resolve({ text: trimmed, isError: false });
		});
	});
}

export default function harborMode(pi: ExtensionAPI) {
	const timeoutS = posNum("HARNESS_BASH_TIMEOUT", posNum("PI_BASH_TIMEOUT", 300));
	const maxOutputChars = posNum("TOOL_TRIM_MAX_CHARS", 12_000);
	const trialTimeoutS = posNum("HARNESS_TRIAL_TIMEOUT_S", 0);
	const initCwd = process.cwd();
	// Probed once at startup so the system prompt and tool schemas stay byte-identical across turns.
	// Only expose search_code when there is a real codebase (>=20 source files), keeping small TB tasks at 4 tools.
	const hasSemble = probeSemble() && (process.env.HARNESS_HARBOR_FORCE_SEMBLE === "1" || hasEnoughSourceFiles(initCwd));
	const budget = new BudgetTracker(trialTimeoutS);
	const loop = new LoopTracker(3);

	if (hasSemble) {
		pi.registerTool({
			name: "search_code",
			label: "search_code",
			description: "Semantic code search by concept or symbol name. Returns top matching file:line snippets.",
			parameters: {
				type: "object",
				properties: {
					query: { type: "string" },
					path: { type: "string" },
					top_k: { type: "number" },
				},
				required: ["query"],
			} as any,
			prepareArguments: (args: unknown) => prepareSearchCodeArgs(args),
			async execute(_id: string, params: { query: string; path?: string; top_k?: number }, signal: AbortSignal | undefined, _onUpdate: unknown, ctx: any) {
				const cwd = ctx?.cwd || initCwd;
				const target = params.path ? path.resolve(cwd, params.path) : cwd;
				const topK = Math.max(1, Math.min(12, Math.round(params.top_k ?? 5)));
				const r = await runSemble(params.query, target, topK, cwd, signal);
				return { content: [{ type: "text" as const, text: r.text }], details: { query: params.query, target }, isError: r.isError } as any;
			},
		});
	}

	pi.on("before_agent_start", (event: any, ctx: any) => {
		const options = event.systemPromptOptions ?? {};
		const cwd = String(options.cwd ?? ctx?.cwd ?? initCwd);
		return {
			systemPrompt: buildHarborPrompt(cwd, {
				timeoutS,
				maxOutputChars,
				hasSemble,
				contextFiles: options.contextFiles ?? [],
			}),
		};
	});

	pi.on("tool_result", async (event: any) => {
		if (event.parentToolCallId) return;
		const blocks: any[] = Array.isArray(event.content) ? event.content : [];
		const text = blocks
			.filter((b) => b?.type === "text" && typeof b.text === "string")
			.map((b) => b.text)
			.join("\n");

		const notes: string[] = [];
		const loopNote = loop.observe(String(event.toolName ?? ""), event.input, !!event.isError, text);
		if (loopNote) notes.push(loopNote);
		const budgetNote = budget.check();
		if (budgetNote) notes.push(budgetNote);
		if (notes.length === 0) return;

		return {
			content: [...blocks, { type: "text" as const, text: notes.join("\n") }],
		};
	});
}
