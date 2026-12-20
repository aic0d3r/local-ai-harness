// harbor-mode: headless benchmark layer loaded only by the Harbor adapter (not installed into
// daily ~/.pi/agent/extensions/). Replaces Pi's default prompt with a ~230-token static prompt
// (dropping Pi self-docs to cut fixed per-call cost), registers a compact `search_code` tool
// backed by `semble` ONLY when `semble` is on PATH, and appends late-stage time-budget and soft
// 3x doom-loop notices without mutating history.
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import {
	BudgetTracker,
	buildHarborPrompt,
	hasEnoughSourceFiles,
	LENGTH_RECOVERY_MESSAGE,
	LoopTracker,
	prepareSearchCodeArgs,
	shouldRecoverLength,
} from "./core.ts";

// Ported from ompi's OMPI_FINISH_GATE. Board data: 19 of 29 sampled Qwen4 pi DeepSWE fails passed >=90% of tests.
export const FINISH_GATE_MESSAGE =
	"Before you finish: reread the task and list every requirement it states (names, signatures, files, formats, behaviours, outputs, edge cases) as a checklist. Check each one against your work, and write or run a quick test wherever you can. A bug report often names one symptom of several: read the rest of each file you changed and check its other functions for the same kind of mistake (inverted conditions, off-by-one, wrong separator or case), with a quick check of each. Find bugs by reading and testing this code, not by comparing it with another copy of the project (pip download, site-packages, upstream repos or git history). Fix anything that is not met. Then finish with a short summary.";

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

/** Task containers often have no git identity, so `git commit` fails; add a fallback the real configs still override (from oppi). */
function gitIdentityFallback(): void {
	try {
		const has = (key: string) => spawnSync("git", ["config", "--get", key], { encoding: "utf8", timeout: 5_000 }).stdout?.trim();
		if (process.env.GIT_CONFIG_GLOBAL || process.env.GIT_AUTHOR_NAME || has("user.email") || has("user.name")) return;
		if (spawnSync("git", ["--version"], { timeout: 5_000 }).status !== 0) return;
		const home = process.env.HOME || "/root";
		const real = [process.env.XDG_CONFIG_HOME ? path.join(process.env.XDG_CONFIG_HOME, "git", "config") : path.join(home, ".config", "git", "config"), path.join(home, ".gitconfig")];
		const dir = path.join(os.tmpdir(), "local-ai-harness");
		mkdirSync(dir, { recursive: true });
		const file = path.join(dir, "gitconfig");
		writeFileSync(file, `[user]\n\tname = agent\n\temail = agent@localhost\n${real.map((p) => `[include]\n\tpath = ${p}\n`).join("")}`);
		process.env.GIT_CONFIG_GLOBAL = file; // bash tool children inherit process.env
	} catch {}
}

export default function harborMode(pi: ExtensionAPI) {
	gitIdentityFallback();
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

	// Recover when a response hits max_tokens mid-thinking/writing with no tool call (otherwise Pi stops the trial).
	let lengthRecoveries = 0;
	pi.on("turn_end", (event: any) => {
		if (!shouldRecoverLength(event, lengthRecoveries)) return;
		lengthRecoveries++;
		return {
			entries: [
				...(event.entries ?? []),
				{ type: "custom_message", customType: "length-recovery", content: LENGTH_RECOVERY_MESSAGE, display: false },
			],
			continue: true,
		};
	});

	// Optional finish gate (HARNESS_FINISH_GATE=1): the first time the run would settle normally, ask once for a requirement check.
	if (/^(1|true|yes|on)$/i.test(process.env.HARNESS_FINISH_GATE ?? "")) {
		let gated = false; // one pi process = one Harbor trial
		pi.on("agent_before_settle", (event: any) => {
			if (gated || event.outcome !== "completed" || budget.remainingRatio() < 0.15) return;
			gated = true;
			return {
				entries: [
					...(event.entries ?? []),
					{ type: "custom_message", customType: "finish-gate", content: FINISH_GATE_MESSAGE, display: true },
				],
				continue: true,
			};
		});
	}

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
