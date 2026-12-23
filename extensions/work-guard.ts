// work-guard: mechanical enforcement of three AGENTS.md rules that were skipped in session 01a13cd3:
//  1. source edits go through edit/write/serena, not bash (python open().write, sed -i, heredoc redirects)
//  2. ui-ux-work skill must be read before the first UI-file edit (only when that skill is installed)
//  3. committing UI changes with no screenshot viewed since the last UI edit shows the user a reminder (no block), once per burst
// Off switch: WORK_GUARD_DISABLED=1.
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { type ExtensionAPI, getAgentDir } from "@earendil-works/pi-coding-agent";
import { ev, quotedAt } from "./harness-profile/index.ts";
// same event log as the other extensions; scripts/usage-stats.py counts it

const SRC = "(go|py|ts|tsx|js|jsx|mjs|rs|c|h|cpp|java|kt|swift|rb|php|css|scss|html|vue|svelte|astro|lua|sh)";
// shortcut: regex heuristics on the command string; a determined agent can dodge them, the goal is stopping habit.
const IN_PLACE = [
	/\bsed\s+(-[a-zA-Z]*i|--in-place)[^;&|\n]*/g,
	/\bperl\s+(-[a-zA-Z]*p[a-zA-Z]*i|-[a-zA-Z]*i)[^;&|\n]*/g,
];
// python opening a file for writing, or .write_text on one: the target is a literal (1, 3) or a variable (2, 4). No bare
// `.write(` rule: a heredoc comment saying `# don't call .write(` was blocked as a source edit.
const PY_WRITE = /\bopen\(\s*(?:['"]([^'"]+)['"]|(\w+))\s*,\s*['"][wa]\+?['"]|(?:\bPath\(\s*['"]([^'"]+)['"]\s*\)|\b(\w+))\.write_text\(/g;
// a shell redirect or tee into a source file; counted only where the > or tee is not quoted text
const REDIRECT = new RegExp(`(>>?|\\btee\\s+(-a\\s+)?)\\s*["']?(?!/tmp/|/var/tmp/|/dev/)[^\\s"'|;&]*\\.${SRC}\\b`, "g");
// [\\/]: tool paths use backslashes on native Windows
export const UI_PATH = /\.(css|scss|sass|less|html|vue|svelte|astro|tsx|jsx)$|(^|[\\/])(gui|ui|views?|components?|pages?|widgets?|screens?)[\\/]/i;
export const SKILL = /ui-ux-work[\\/]SKILL\.md$/;
const IMAGE = /\.(png|jpe?g|webp|gif)$/i;

// rule 2 points at a skill file; the installer ships none, so without it the guard stays silent instead of blocking every UI edit
export const skillInstalled = (dir: string = getAgentDir()) => fs.existsSync(path.join(dir, "skills", "ui-ux-work", "SKILL.md"));

const TMP = [process.env.TMPDIR || os.tmpdir(), "/tmp", "/var/tmp"].map((d) => d.replace(/[\\/]+$/, "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
const IN_TMP = new RegExp(`^(${TMP})([\\\\/]|$)`);
// a `cd /tmp` (or /var/tmp, TMPDIR) before the edit: the work happens in scratch space, wherever the session started. Not "the command
// mentions /tmp": `cp src/app.py /tmp/app.py.orig && sed -i s/a/b/ src/app.py` is the backup habit this rule exists for.
// shortcut: a later `cd` back to the project is not followed, upgrade when an agent actually writes that
const CD_TMP = new RegExp(`(^|[;&|]\\s*)cd\\s+["']?(${TMP})(/|["'\\s;&]|$)`);
// heredoc bodies are data, not commands the agent is about to run
const stripHeredocs = (cmd: string) => cmd.replace(/<<-?['"]?(\w+)['"]?[\s\S]*?\n\1\b/g, "<<heredoc");

// quoted text is data (a grep pattern, a commit message, an echo), so `grep "sed -i" f` is not a sed edit; the sed and perl rules
// look at the command with quotes emptied. When the command runs a string (sh -c, eval, xargs) the quotes are the program, keep them.
// The redirect rule reads the quotes itself: a quoted target (> "a.py") is still a file.
const runsString = /\b(ba|z|da)?sh\s+-\w*c\b|\beval\b|\bxargs\b/;
// a quoted bare file name stays readable (sed -i "s/a/b/" "x.md")
const emptyQuotes = (s: string) => s.replace(/'[^']*'|"(?:[^"\\]|\\.)*"/g, (q) => (/^.[\w.\/~-]+\.\w+.$/.test(q) ? q.slice(1, -1) : '""'));

const IS_SRC = new RegExp(`\\.${SRC}$`);
const isSource = (file: string) => IS_SRC.test(file) && !IN_TMP.test(file);

// sed -i / perl -pi is fine when every file it names is a doc, config or scratch file; a target we can't read ($f, xargs, no
// extension) still counts as source
const editsInPlace = (segment: string): boolean => {
	const files = segment.trim().split(/\s+/).slice(1).filter((t) => !t.startsWith("-") && t !== '""' && !/^s([|\/#,]).*\1/.test(t));
	return !files.length || files.some((t) => isSource(t) || !(IN_TMP.test(t) || /\.\w+$/.test(t)));
};

// p = "x.py"; open(p, "w") is the usual patch script. A variable with no literal value here (a function argument, a loop)
// counts when the script names any source file.
const pyWritesSource = (code: string): boolean =>
	[...code.matchAll(PY_WRITE)].some(([, lit, v, pathLit, pathVar]) => {
		const literal = lit ?? pathLit;
		if (literal) return isSource(literal);
		const values = [...code.matchAll(new RegExp(`\\b${v ?? pathVar}\\s*=\\s*(?:[\\w.]*Path\\(\\s*)?['"]([^'"]+)['"]`, "g"))];
		const names = values.length ? values : [...code.matchAll(/['"]([^'"\s]+)['"]/g)];
		return names.some(([, name]) => isSource(name));
	});

// exported for tests: does this bash command edit project source (as opposed to build/test/run)?
export const blocksBashEdit = (cmd: string, cwd = ""): boolean => {
	if (IN_TMP.test(cwd)) return false; // scratch work, wherever the session started
	// a variable the same command fills from mktemp (H=$(mktemp -d); ... > $H/x.py) is a temp path: read as /tmp
	for (const [, v] of cmd.matchAll(/\b(\w+)=\$\(mktemp\b/g)) cmd = cmd.replace(new RegExp(`\\$\\{?${v}\\}?(?=/)`, "g"), "/tmp");
	if (CD_TMP.test(cmd)) return false;
	const runsPython = /^\s*python3?\b/.test(cmd) || /(^|\||&&|;)\s*python3?\s/.test(cmd);
	// text quoted in a sed pattern or a heredoc body is data, not an edit: only python actually being run may match that rule
	const probe = runsPython ? cmd : stripHeredocs(cmd);
	const runs = runsString.test(probe);
	const bare = runs ? probe : emptyQuotes(probe);
	return IN_PLACE.some((r) => [...bare.matchAll(r)].some(([segment]) => runs || editsInPlace(segment)))
		|| (runsPython && pyWritesSource(probe))
		|| [...probe.matchAll(REDIRECT)].some((m) => runs || !quotedAt(probe, m.index!));
};

export default function workGuard(pi: ExtensionAPI) {
	let skillRead = false;
	let uiDirty = false; // a UI file edited since the last render viewed

	// pi attaches the image itself to the result, so codemode image(), playwright screenshots and
	// any other image-returning tool count as a render too, not just read on a *.png path.
	// One-shot per commit: warn once per UI-edit burst, otherwise refinement loops nag on every commit.
	pi.on("tool_result", async (event: any) => {
		if (process.env.WORK_GUARD_DISABLED) return;
		if ((event.content ?? []).some((b: any) => b?.type === "image")) uiDirty = false;
	});

	pi.on("tool_call", async (event: any, ctx: any) => {
		if (process.env.WORK_GUARD_DISABLED) return;
		const { toolName, input } = event;
		const p = typeof input?.path === "string" ? input.path : "";

		if (toolName === "read") {
			if (SKILL.test(p)) skillRead = true;
			if (IMAGE.test(p)) uiDirty = false;
			return;
		}
		if (toolName === "bash" && typeof input?.command === "string") {
			if (blocksBashEdit(input.command, ctx.cwd ?? "")) {
				ev({ c: "work-guard", k: "bash-edit" });
				return { block: true, reason: "Don't edit source via bash (python/sed/redirect). Use the edit tool, or Serena (replace_symbol_body, insert_after_symbol, rename_symbol) for symbol work. Bash is for build/test/run. If this wasn't a source edit, rephrase the command." };
			}
			return;
		}
		if ((toolName === "edit" || toolName === "write") && UI_PATH.test(p)) {
			if (!skillRead && skillInstalled()) {
				ev({ c: "work-guard", k: "skill-first" });
				return { block: true, reason: "UI change: read ~/.pi/agent/skills/ui-ux-work/SKILL.md first (AGENTS.md MUST), then retry this edit." };
			}
			uiDirty = true;
		}
		if (toolName === "commit" && uiDirty) {
			uiDirty = false; // once per burst of UI edits
			ev({ c: "work-guard", k: "no-render" });
			ctx.ui?.notify("UI files changed since the last render viewed: committing unseen. If a render is impossible, say so.", "warning");
		}
	});
}
