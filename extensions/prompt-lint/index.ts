// prompt-lint: flags instruction fluff that piles up over time, without a model and without touching the prompt.
//  - stale: mcp__<server>__<tool> references to servers that are missing or disabled in mcp.json (or tools that
//    server doesn't have), and backticked ~/ or / paths that don't exist
//  - duplicate: the same rule, near word-for-word, in two loaded files (or a file and a skill description)
//  - budget: AGENTS.md files + APPEND_SYSTEM over 10% of the cold prompt (system prompt + tool declarations)
// Sources: loaded AGENTS.md files, APPEND_SYSTEM.md, skill descriptions (report only), and the repo's
// config/ templates when pi runs inside the harness repo. /trim shows the report, then walks each finding:
// deletable blocks get delete / skip / ignore; report-only ones (hard rules, budget, skills) get hand-to-agent /
// skip / ignore. Deletions are written with a .bak, then /reload is offered; handed-off findings go to the agent
// as one prompt. Ignored ids live in prompt-lint-ignore.json and are hidden everywhere. Lines with
// MUST/NEVER/"hard rule" are never auto-deleted. At the first prompt of a session a footer line appears only
// for findings /trim hasn't shown yet.
// Off switch: PROMPT_LINT_DISABLED=1.
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { type ExtensionAPI, getAgentDir } from "@earendil-works/pi-coding-agent";
import { appendSource, applyDeletions, type Block, budget, type Finding, lint, type Source, tok } from "./core.ts";
import { ev } from "../harness-profile/index.ts";

const AGENT = getAgentDir();
const SEEN = path.join(AGENT, "prompt-lint-seen.json");
const IGNORE = path.join(AGENT, "prompt-lint-ignore.json");
const home = (p: string) => (p.startsWith("~/") ? path.join(os.homedir(), p.slice(2)) : p);
const pretty = (p: string) => (p.startsWith(os.homedir() + path.sep) ? "~" + p.slice(os.homedir().length) : p);
const read = (p: string) => { try { return fs.readFileSync(p, "utf8"); } catch { return null; } };
const json = (p: string) => { try { return JSON.parse(fs.readFileSync(p, "utf8")); } catch { return {}; } };

function servers(cwd: string): Record<string, boolean> {
	const out: Record<string, boolean> = {};
	// a project entry may only override `enabled` (pi docs/mcp.md), so merge global then project
	for (const f of [path.join(AGENT, "mcp.json"), path.join(cwd, ".pi", "mcp.json")])
		for (const [k, v] of Object.entries<any>(json(f).mcpServers ?? {})) out[k] = v?.enabled ?? out[k] ?? true;
	return out;
}

function gather(pi: ExtensionAPI, opts: any, systemPrompt: string, trusted = false) {
	const cwd = opts?.cwd ?? process.cwd();
	const files = new Map<string, string>(); // source name -> path on disk
	const sources: Source[] = [];
	const addFile = (p: string, group: string) => {
		const text = read(p);
		if (text == null || files.has(pretty(p))) return;
		files.set(pretty(p), p);
		sources.push({ name: pretty(p), text, editable: true, group });
	};
	for (const f of opts?.contextFiles ?? []) addFile(f.path, "live");
	if (opts?.appendSystemPrompt) addFile(appendSource(cwd, trusted, AGENT, fs.existsSync), "live"); // only the file pi loads
	for (const s of opts?.skills ?? []) if (!s.disableModelInvocation) sources.push({ name: `skill:${s.name}`, text: s.description ?? "", editable: false, group: "live" });
	const repo = read(path.join(AGENT, "harness-repo"))?.trim();
	if (repo && (cwd + path.sep).startsWith(repo + path.sep)) for (const t of ["AGENTS.md", "APPEND_SYSTEM.md"]) addFile(path.join(repo, "config", t), "template");

	const all = pi.getAllTools();
	const hidden = new Set(opts?.hiddenTools ?? []), active = new Set(pi.getActiveTools());
	const declared = all.filter((t: any) => active.has(t.name) && !hidden.has(t.name));
	const toolChars = JSON.stringify(declared.map((t: any) => ({ name: t.name, description: t.description, parameters: t.parameters }))).length;
	const instrChars = (opts?.contextFiles ?? []).reduce((n: number, f: any) => n + (f.content?.length ?? 0), 0) + (opts?.appendSystemPrompt?.length ?? 0);
	const coldChars = systemPrompt.length + toolChars;
	const findings: Finding[] = lint(sources, { servers: servers(cwd), tools: all.map((t: any) => t.name), exists: (p) => fs.existsSync(home(p)) });
	const b = budget(instrChars, coldChars);
	if (b) findings.push(b);
	const muted = ids(IGNORE);
	findings.splice(0, findings.length, ...findings.filter((f) => !muted.has(f.id)));
	return { sources, files, findings, instrChars, coldChars, toolChars, tools: declared.length };
}

const ids = (p: string): Set<string> => { const j = json(p); return new Set(Array.isArray(j) ? j : []); };
const seen = () => ids(SEEN);

function handoffPrompt(found: Finding[], files: Map<string, string>): string {
	const list = found.map((f) => `- ${f.kind}: ${f.line ? `${files.get(f.source) ?? f.source}:${f.line}` : files.get(f.source) ?? f.source} - ${f.msg}`);
	return [
		"/trim (prompt-lint) flagged these in my always-loaded instructions; fix them with the smallest edits:",
		...list,
		"",
		"Rules: stale lines -> delete or point at what exists now. Duplicates -> keep one copy. Budget -> condense wording, or move rarely-needed sections into a skill.",
		"Skill findings refer to the skill's SKILL.md description. Lines with MUST/NEVER/hard rule: show me the change and ask before editing.",
	].join("\n");
}

export default function promptLint(pi: ExtensionAPI) {
	let checked = false;
	pi.on("session_start", async () => { checked = false; });

	// first prompt only: by then MCP servers have usually connected. Reads files, returns nothing: the prompt is untouched.
	pi.on("before_agent_start", async (event: any, ctx: any) => {
		if (checked || process.env.PROMPT_LINT_DISABLED) return;
		checked = true;
		try {
			const known = seen();
			const fresh = gather(pi, event.systemPromptOptions, ctx.getSystemPrompt(), !!ctx?.isProjectTrusted?.()).findings.filter((f) => !known.has(f.id));
			if (fresh.length) ctx.ui?.setStatus?.("prompt-lint", `prompt-lint: ${fresh.length} new finding${fresh.length > 1 ? "s" : ""}, run /trim`);
		} catch {}
	});

	pi.registerCommand("trim", {
		description: "Check AGENTS.md, APPEND_SYSTEM and skills for stale, duplicate or oversized instructions; offers a diff",
		handler: async (_args, ctx: any) => {
			const g = gather(pi, ctx.getSystemPromptOptions(), ctx.getSystemPrompt(), !!ctx?.isProjectTrusted?.());
			fs.writeFileSync(SEEN, JSON.stringify(g.findings.map((f) => f.id)));
			ctx.ui.setStatus?.("prompt-lint", undefined);

			const size = [
				`instruction files ~${tok(g.instrChars)} tokens of a ~${tok(g.coldChars)}-token cold prompt (tool declarations ~${tok(g.toolChars)} for ${g.tools} tools)`,
				...g.sources.filter((s) => s.editable && s.group === "live").map((s) => `  ${s.name}  ~${tok(s.text.length)}`),
				...g.sources.filter((s) => !s.editable).sort((a, b) => b.text.length - a.text.length).slice(0, 3).filter((s) => s.text.length > 300).map((s) => `  ${s.name} description ~${tok(s.text.length)} (longest skills)`),
			];
			const lines = g.findings.map((f) => `${f.kind.padEnd(10)} ${f.line ? `${f.source}:${f.line}` : f.source}  ${f.msg}${f.del ? "" : f.kind === "budget" ? "" : g.files.has(f.source) ? "  [report only: hard rule]" : "  [report only]"}`);
			ev({ c: "prompt-lint", k: "report", findings: g.findings.length, deletable: g.findings.filter((f) => f.del).length });
			const report = [g.findings.length ? `${g.findings.length} finding(s):` : "no stale or duplicate instructions found", ...lines, "", ...size].join("\n");
			ctx.ui.notify(report, "info");
			if (!ctx.hasUI || !g.findings.length) return;

			// walk the findings one by one
			const dels = new Map<string, Block[]>(), handoff: Finding[] = [], ignored = ids(IGNORE);
			for (const [i, f] of g.findings.entries()) {
				const where = f.line ? `${f.source}:${f.line}` : f.source;
				const preview = f.del ? `\n\n${applyDeletions(g.sources.find((s) => s.name === f.source)!.text, [f.del]).diff}` : "";
				const act = f.del ? "Delete" : "Hand to agent";
				const pick = await ctx.ui.select(`[${i + 1}/${g.findings.length}] ${f.kind}  ${where}\n${f.msg}${preview}`, [act, "Skip", "Ignore forever", "Stop"]);
				if (!pick || pick === "Stop") break;
				if (pick === "Ignore forever") ignored.add(f.id);
				else if (pick === "Hand to agent") handoff.push(f);
				else if (pick === "Delete") dels.set(f.source, [...(dels.get(f.source) ?? []), f.del!]);
			}
			fs.writeFileSync(IGNORE, JSON.stringify([...ignored]));

			const plans = [...dels].map(([name, blocks]) => {
				const before = g.sources.find((s) => s.name === name)!.text;
				return { name, file: g.files.get(name)!, before, ...applyDeletions(before, blocks) };
			});
			const done: string[] = [];
			for (const p of plans) {
				if (read(p.file) !== p.before) { ctx.ui.notify(`${p.name} changed since the check: skipped, run /trim again`, "warning"); continue; }
				if (!fs.existsSync(`${p.file}.bak`)) fs.copyFileSync(p.file, `${p.file}.bak`); // the first trim's copy is the text before any /trim: a second one keeps it
				fs.writeFileSync(p.file, p.text);
				done.push(p.name);
			}
			ev({ c: "prompt-lint", k: "applied", files: done.length, saved: plans.reduce((n, p) => n + p.before.length - p.text.length, 0), handoff: handoff.length });
			if (done.length) ctx.ui.notify(`updated ${done.join(", ")} (.bak kept)`, "info");

			if (handoff.length) {
				// the agent's edits need a /reload too, so don't reload under it
				pi.sendUserMessage(handoffPrompt(handoff, g.files), { deliverAs: "followUp" });
				if (done.length) ctx.ui.notify("run /reload once the agent's edits are done", "info");
			} else if (done.length && (await ctx.ui.confirm("Reload now?", "Trimmed instructions take effect after /reload or in a new session"))) await ctx.reload();
		},
	});
}
