// syntax-guard: after every edit/write, run a fast single-file syntax check and append the error to
// that tool result, so a broken edit is fixed on the next turn instead of discovered by a later run.
// Syntax only (no type or lint pass): cheap, no project config, no false positives from missing deps.
// A missing checker or a checker crash is silent. Off switch: SYNTAX_GUARD_DISABLED=1.
import { resolve } from "node:path";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { ev } from "./harness-profile/index.ts";
// same event log as the other extensions; scripts/usage-stats.py counts it

const PY = "import ast,sys; ast.parse(open(sys.argv[1]).read(), sys.argv[1])";
// shortcut: bun's transpiler is the TS/JS parser; node --check handles plain JS everywhere (including containers without bun).
// no checker may run project code: bun expands macros even without bundling, python would import a project ast.py (-I)
const BUN = ["bun", "build", "--no-bundle", "--no-macros"];
const NODE = ["node", "--check"];
const CHECKS: Record<string, string[]> = {
	py: [process.platform === "win32" ? "python" : "python3", "-I", "-c", PY], // python3 is only the Store stub on Windows
	sh: ["bash", "-n"],
	bash: ["bash", "-n"],
	go: ["gofmt", "-e"],
	ts: BUN, tsx: BUN, mts: BUN, jsx: BUN,
	js: NODE, mjs: NODE, cjs: NODE,
};
const SKIP_PATH = /(^|[\\/])(node_modules|dist|build|vendor)[\\/]/; // whole directory names, matched below the session cwd

// these take comments (JSONC), so JSON.parse would call a valid one broken
const JSONC = /(^|[\\/])(((tsconfig|jsconfig)[^\\/]*|\.?devcontainer)\.json|\.vscode[\\/][^\\/]*\.json)$/i;

// full command to syntax-check this file, or undefined when its type has no checker
export function checkCommand(file: string, cwd = ""): string[] | undefined {
	if (SKIP_PATH.test(cwd ? path.relative(cwd, file) : file)) return;
	const ext = file.split(".").pop()?.toLowerCase() ?? "";
	const base = ext === "json" ? undefined : CHECKS[ext];
	return base && [...base, file];
}

export function jsonError(text: string): string {
	try { JSON.parse(text); return ""; } catch (e) { return String((e as Error).message); }
}

export default function syntaxGuard(pi: ExtensionAPI) {
	pi.on("tool_result", async (event, ctx) => {
		if (process.env.SYNTAX_GUARD_DISABLED) return;
		if (event.toolName !== "edit" && event.toolName !== "write") return;
		if (event.isError) return;
		const target = event.input.path;
		if (typeof target !== "string") return;
		// the file pi wrote: pi >= 1.11 keeps a leading @ (@types/global.d.ts), while pi <= 1.10 stripped it;
		// both expand ~/ and decode file:// (<cwd>/~/x.py does not exist, and python failing to open it read as a syntax error)
		const resolveTarget = (raw: string) => {
			const expanded = raw.replace(/^~(?=\/|$)/, os.homedir());
			return resolve(ctx.cwd, expanded.startsWith("file://") ? fileURLToPath(expanded) : expanded);
		};
		let file: string;
		try {
			file = resolveTarget(target);
			if (!fs.existsSync(file) && target.startsWith("@")) file = resolveTarget(target.slice(1));
		} catch {
			return;
		}
		if (!fs.existsSync(file)) return;

		let err = "";
		try {
			if (/\.json$/i.test(file) && !JSONC.test(file) && !SKIP_PATH.test(path.relative(ctx.cwd, file))) {
				err = jsonError(fs.readFileSync(file, "utf8"));
			} else {
				const cmd = checkCommand(file, ctx.cwd);
				if (!cmd) return;
				const { code, stdout, stderr } = await pi.exec(cmd[0], cmd.slice(1), { cwd: ctx.cwd, timeout: 15_000 });
				// code 127/ENOENT-style failures (checker not installed) must stay silent
				if (code === 0 || code === 127) return;
				// bun prints the transpiled source to stdout on success only, so errors are in stderr
				err = (stderr || stdout).replace(/\x1b\[[0-9;]*m/g, "").trim();
				// not syntax errors: a file that uses a macro (it parsed), and JSX in .js, which node cannot read
				if (/^error: Macros are disabled/m.test(err) || (/\.js$/i.test(file) && /^SyntaxError: Unexpected token '<'$/m.test(err))) return;
			}
		} catch {
			return; // a broken or missing checker must never eat a good edit
		}
		ev({ c: "syntax-guard", error: !!err });
		if (!err) return;

		return {
			content: [
				...event.content,
				{ type: "text" as const, text: `syntax check failed in ${file}\n${err.slice(0, 800)}\nFix it before moving on.` },
			],
		};
	});
}
