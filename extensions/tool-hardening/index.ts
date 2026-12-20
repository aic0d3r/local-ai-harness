// tool-hardening: wraps Pi's four built-in tools (bash, read, edit, write) with trajectory-proven
// reliability fixes (adapted from huggingface/oppi findings) while keeping Pi's schemas, renderers,
// and tool-trim/syntax-guard/taint-gate hooks intact:
//  - all:   accepts common cross-harness arg aliases (file_path, cmd, old_string, timeoutSeconds...)
//           and fails loud with every expected parameter when a required arg is missing.
//  - edit:  returns the changed lines (capped at 3,000 chars) instead of bare "success", cutting re-reads.
//  - read:  labels returned images with their file path so parallel image reads stay unambiguous.
//  - write: reports line and byte counts.
//  - bash:  default 300s timeout (HARNESS_BASH_TIMEOUT) and file-backed stdio on POSIX so background
//           jobs (`&`, nohup, setsid) neither die of SIGPIPE nor get killed when a foreground call times out.
// Off switch: TOOL_HARDENING_DISABLED=1.
import { existsSync, readFileSync } from "node:fs";
import * as path from "node:path";
import {
	createBashToolDefinition,
	createEditToolDefinition,
	createReadToolDefinition,
	createWriteToolDefinition,
	type ExtensionAPI,
	getAgentDir,
} from "@earendil-works/pi-coding-agent";
import {
	clampToTrialBudget,
	countLines,
	DEFAULT_TIMEOUT_S,
	editFailureNote,
	formatBashResult,
	formatEditResult,
	labelImageBlocks,
	MAX_TIMEOUT_S,
	prepareBashArgs,
	prepareEditArgs,
	prepareReadArgs,
	prepareWriteArgs,
	runPosixShell,
} from "./core.ts";
import { wrapBash } from "../harness-profile/index.ts";

export default function toolHardening(pi: ExtensionAPI) {
	if (process.env.TOOL_HARDENING_DISABLED) return;

	const initCwd = process.cwd();
	const outDir = path.join(getAgentDir(), "pi-out");
	const trialTimeoutS = (() => {
		const v = Number(process.env.HARNESS_TRIAL_TIMEOUT_S);
		return Number.isFinite(v) && v > 0 ? v : 0;
	})();
	const startedMs = Date.now();

	const originalRead = createReadToolDefinition(initCwd);
	pi.registerTool({
		...originalRead,
		description: "Read a text file (up to 2000 lines or 50KB; use offset/limit for more) or an image, returned with its path.",
		prepareArguments(args: unknown) {
			const prepared = prepareReadArgs(args);
			return originalRead.prepareArguments ? originalRead.prepareArguments(prepared) : prepared;
		},
		async execute(id, params, signal, onUpdate, ctx) {
			const result = await originalRead.execute(id, params, signal, onUpdate, ctx);
			return { ...result, content: labelImageBlocks(result.content as any[], params.path) };
		},
	});

	const originalEdit = createEditToolDefinition(initCwd);
	pi.registerTool({
		...originalEdit,
		description: "Edit one file by exact replacement. Each edits[].oldText must match once and not overlap; batch edits to one file in one call. Returns changed lines.",
		parameters: {
			type: "object",
			properties: {
				path: { type: "string" },
				edits: {
					type: "array",
					items: {
						type: "object",
						properties: { oldText: { type: "string" }, newText: { type: "string" } },
						required: ["oldText", "newText"],
					},
				},
			},
			required: ["path", "edits"],
		} as any,
		prepareArguments(args: unknown) {
			return prepareEditArgs(args, originalEdit.prepareArguments?.bind(originalEdit));
		},
		async execute(id, params, signal, onUpdate, ctx) {
			let result;
			try {
				result = await originalEdit.execute(id, params, signal, onUpdate, ctx);
			} catch (err) {
				const message = err instanceof Error ? err.message : String(err);
				let note: string | undefined;
				try {
					const p = String(params.path).replace(/^~(?=\/)/, process.env.HOME ?? "~");
					note = editFailureNote(message, readFileSync(path.resolve(ctx?.cwd ?? initCwd, p), "utf8"), params.edits);
				} catch {} // unreadable file: Pi's own error stands
				if (note) throw new Error(note);
				throw err;
			}
			const formatted = formatEditResult(params.path, params.edits?.length ?? 1, (result.details as any)?.diff);
			return formatted ? { ...result, content: [{ type: "text" as const, text: formatted }] } : result;
		},
	});

	const originalWrite = createWriteToolDefinition(initCwd);
	pi.registerTool({
		...originalWrite,
		prepareArguments(args: unknown) {
			const prepared = prepareWriteArgs(args);
			return originalWrite.prepareArguments ? originalWrite.prepareArguments(prepared) : prepared;
		},
		async execute(id, params, signal, onUpdate, ctx) {
			const result = await originalWrite.execute(id, params, signal, onUpdate, ctx);
			const content = params.content ?? "";
			const lines = countLines(content);
			return {
				...result,
				content: [{ type: "text" as const, text: `Wrote ${params.path} (${lines} line${lines === 1 ? "" : "s"}, ${Buffer.byteLength(content)} bytes).` }],
			};
		},
	});

	const originalBash = createBashToolDefinition(initCwd);
	pi.registerTool({
		...originalBash,
		description: `Run a bash command in the working directory and return combined stdout/stderr. Default timeout ${DEFAULT_TIMEOUT_S}s unless timeout is passed; background jobs (cmd > log 2>&1 &) survive completion and timeouts.`,
		prepareArguments(args: unknown) {
			const prepared = prepareBashArgs(args);
			return originalBash.prepareArguments ? originalBash.prepareArguments(prepared) : prepared;
		},
		async execute(id, params, signal, onUpdate, ctx) {
			const requested = params.timeout;
			if (requested !== undefined && (!Number.isFinite(requested) || requested <= 0)) {
				throw new Error(`Invalid timeout ${requested}: give a positive number of seconds (default ${DEFAULT_TIMEOUT_S}, max ${MAX_TIMEOUT_S}).`);
			}
			const rawTimeoutS = Math.min(requested ?? DEFAULT_TIMEOUT_S, MAX_TIMEOUT_S);
			const timeoutS = clampToTrialBudget(rawTimeoutS, trialTimeoutS, (Date.now() - startedMs) / 1000);
			// On native Windows, delegate to Pi's Git Bash backend with the default timeout applied.
			if (process.platform === "win32") {
				return originalBash.execute(id, { ...params, timeout: timeoutS }, signal, onUpdate, ctx);
			}
			const cwd = ctx?.cwd || initCwd;
			if (!existsSync(cwd)) throw new Error(`Working directory does not exist: ${cwd}`);
			const wrappedCommand = wrapBash(params.command, cwd, id);
			const run = await runPosixShell(wrappedCommand, cwd, timeoutS, outDir, {
				signal,
				onProgress: onUpdate
					? (tail) => onUpdate({ content: [{ type: "text", text: tail }], details: { seconds: 0 } } as any)
					: undefined,
			});
			const { text, isError } = formatBashResult(run, timeoutS);
			return {
				content: [{ type: "text" as const, text }],
				details: { exitCode: run.exitCode, timedOut: run.timedOut, seconds: run.seconds },
				isError,
			} as any;
		},
	});
}
