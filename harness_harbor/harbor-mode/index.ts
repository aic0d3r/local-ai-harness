// harbor-mode: headless benchmark layer loaded only by the Harbor adapter (not installed into
// daily ~/.pi/agent/extensions/). Replaces Pi's default prompt with a ~230-token static prompt
// (dropping Pi self-docs to cut fixed per-call cost), advertises `semble` only when present on
// PATH, and appends late-stage time-budget and soft 3x doom-loop notices without mutating history.
import { spawnSync } from "node:child_process";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { BudgetTracker, buildHarborPrompt, LoopTracker } from "./core.ts";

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

export default function harborMode(pi: ExtensionAPI) {
	const timeoutS = posNum("HARNESS_BASH_TIMEOUT", posNum("PI_BASH_TIMEOUT", 300));
	const maxOutputChars = posNum("TOOL_TRIM_MAX_CHARS", 12_000);
	const trialTimeoutS = posNum("HARNESS_TRIAL_TIMEOUT_S", 0);
	// Probed once at startup so the system prompt stays byte-identical across every turn.
	const hasSemble = probeSemble();
	const initCwd = process.cwd();
	const budget = new BudgetTracker(trialTimeoutS);
	const loop = new LoopTracker(3);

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
