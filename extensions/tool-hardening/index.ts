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
	formatEditResult,
	labelImageBlocks,
	MAX_TIMEOUT_S,
	prepareBashArgs,
	prepareEditArgs,
	prepareReadArgs,
	prepareWriteArgs,
	runBashForPi,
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

	// shellPath/shellCommandPrefix from settings.json: pi only applies them to its own bash tool, and this override replaces it
	const bashSettings = () => {
		const s: any = {};
		for (const f of [path.join(getAgentDir(), "settings.json"), path.join(initCwd, ".pi", "settings.json")]) {
			try {
				Object.assign(s, JSON.parse(readFileSync(f, "utf8")));
			} catch {}
		}
		return {
			shellPath: typeof s.shellPath === "string" && s.shellPath ? s.shellPath.replace(/^~(?=\/)/, process.env.HOME ?? "~") : undefined,
			commandPrefix: typeof s.shellCommandPrefix === "string" && s.shellCommandPrefix ? s.shellCommandPrefix : undefined,
		};
	};

	const originalBash = createBashToolDefinition(initCwd);
	pi.registerTool({
		...originalBash,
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
			const settings = bashSettings();
			// On native Windows, delegate to Pi's Git Bash backend with the default timeout applied.
			if (process.platform === "win32") return createBashToolDefinition(initCwd, settings).execute(id, { ...params, timeout: timeoutS }, signal, onUpdate, ctx);
			const cwd = ctx?.cwd || initCwd;
			if (!existsSync(cwd)) throw new Error(`Working directory does not exist: ${cwd}`);
			// pi's own tool: its truncation and structured result, shell env, settings and prefix stay; only the process runner and the sandbox wrap are ours
			const tool = createBashToolDefinition(initCwd, {
				...settings,
				operations: { exec: (command, c, o) => runBashForPi(command, c, outDir, { onData: o.onData, signal: o.signal, timeout: o.timeout, env: o.env }) },
				spawnHook: ({ command, cwd: c, env }) => ({ command: wrapBash(command, c, id), cwd: c, env }),
			});
			return tool.execute(id, { ...params, timeout: timeoutS }, signal, onUpdate, ctx);
		},
	});
}
