/**
 * Active engine profile, written by `./harness use|setup` to <agent dir>/harness-profile.json.
 * Extensions import { profile, isMain } from "./harness-profile/index.ts" instead of assuming halogen.
 * No file = the legacy halogen defaults, so old installs behave exactly as before.
 */
import * as fs from "node:fs";
import * as path from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";

const EVENTS_MAX_BYTES = 4 << 20;
/** One JSON line per sidecar/NPU/guard event in <agent dir>/harness-events.jsonl (scripts/usage-stats.py, session-audit.sh read it). Never throws. */
export const ev = (o: object) => {
	try {
		const p = path.join(getAgentDir(), "harness-events.jsonl");
		if ((fs.statSync(p, { throwIfNoEntry: false })?.size ?? 0) > EVENTS_MAX_BYTES) {
			const raw = fs.readFileSync(p, "utf8");
			const tail = raw.slice(-(EVENTS_MAX_BYTES >> 1));
			const cut = tail.indexOf("\n");
			const tmp = `${p}.${process.pid}.tmp`;
			fs.writeFileSync(tmp, cut >= 0 ? tail.slice(cut + 1) : tail);
			fs.renameSync(tmp, p);
		}
		fs.appendFileSync(p, JSON.stringify({ t: new Date().toISOString(), cwd: process.cwd(), sid: (globalThis as any).__harnessSid, ...o }) + "\n");
	} catch {}
};

export interface Profile { engine: string; provider: string; model: string; sidecarUrl: string; npu: boolean; npuUrl: string; streams?: number }
const LEGACY: Profile = { engine: "halogen", provider: "halogen", model: "halogen-qwen3.8-flash-next", sidecarUrl: "http://127.0.0.1:8090", npu: true, npuUrl: "http://127.0.0.1:8731" };

export const profile = (): Profile => {
	try { return { ...LEGACY, ...JSON.parse(fs.readFileSync(path.join(getAgentDir(), "harness-profile.json"), "utf8")) }; } catch { return LEGACY; }
};
/** false when the user opted out of the ling-tiny sidecar, or on halogen by default: its extensions then do nothing */
export const sidecarOn = (): boolean => {
	try {
		const v = fs.readFileSync(path.join(getAgentDir(), "harness-sidecar"), "utf8").trim();
		if (v) return v !== "0";
	} catch {}
	return profile().engine !== "halogen"; // saved by setup.sh / the wizard; absent = off on halogen, on elsewhere
};
/** Saved weights answer (setup.sh / `./harness config` -> weights): "stock" | "abliterated"; absent = stock.
 *  The uncensored build removes the model's instinct to push back, which is what the
 *  tool-result firewall in auto-guard.ts compensates for — extensions read it here. */
export const weights = (): string => {
	try { return fs.readFileSync(path.join(getAgentDir(), "harness-weights"), "utf8").trim() || "stock"; } catch { return "stock"; }
};
// ---- outside content: text written by somebody else (network, another machine) ----
// shared by auto-guard (optional NPU screen) and taint-gate (confirm risky actions afterwards)
const NET_TOOL = /^(webfetch|websearch|fetch|fetch_url|read_url|browser|list_mcp_resources|read_mcp_resource|list_mcp_resource_templates)$/;
const NET_MCP = /^mcp__(ddg|jina|firecrawl|exa|brave|tavily|perplexity|context7|playwright|browserless|http)[_t]/;
/** bash that pulled bytes from elsewhere: its stdout carries remote text. git may carry options first (-C dir, -c k=v). */
const NET_BASH = /\b(curl|wget|lynx|httpie|ssh|scp|rsync|git(?:\s+(?:-[Cc]|--git-dir|--work-tree|--namespace)\s+(?:"[^"]*"|'[^']*'|[^\s"';&|])+|\s+(?!-[Cc]\s)-(?:"[^"]*"|'[^']*'|[^\s"';&|])+)*\s+(clone|fetch|pull)|npm\s+(view|show|info)|pip(?:3)?\s+download|docker\s+pull|gh\s+(issue|pr|api|gist|release|search|repo\s+(view|clone)|run\s+view))\b|https?:\/\//i;

/** semble indexes the local project, or clones the git repo it is given: then its hits are a stranger's text. */
const SEMBLE = /^mcp__semble[_t]/;
const REMOTE_REPO = /^\s*(?:[a-z+]+:\/\/|[\w.-]+@[\w.-]+:)/i;

/** A codemode script that calls a network tool or a network bash command. */
const CODE_NET = /tools\s*(?:\.\s*['"]?|\[\s*['"])((?:mcp__(?:ddg|jina|firecrawl|exa|brave|tavily|perplexity|context7|playwright|browserless|http)[_t])|webfetch|websearch|fetch|fetch_url|read_url|browser|list_mcp_resources|read_mcp_resource|list_mcp_resource_templates)/i;
const CODE_BASH = /tools\s*\.\s*['"]?bash['"]?\s*\(/i;

// options that take the next word as their value; every other word on a curl/wget line is a URL to it, a bare host too.
// An option missing here makes its value count as a URL: the line is then not local, the safe side.
const FETCH_VALUE = {
	curl: /^-[a-zA-Z]*[odHXuAebcFTwxmrKDECYyzPtUQ]$|^--(output|data(-raw|-binary|-urlencode|-ascii)?|header|request|user(-agent)?|referer|cookie(-jar)?|form|upload-file|write-out|proxy|max-time|connect-timeout|retry|range|config|json|output-dir|dump-header|cert|key|cacert)$/,
	wget: /^-[a-zA-Z]*[OoaiPTtwUeY]$|^--(output-document|output-file|header|user-agent|post-data|post-file|method|body-data|user|password|tries|timeout)$/,
};
const LOOPBACK = /^(?:https?:\/\/)?(localhost|127\.0\.0\.1|\[::1\])(?::\d+)?(?:[/?#)`]|$)/i;

// options that can send a localhost URL somewhere else: a proxy, a remap, or a config file that may hold either
const FETCH_REROUTE = {
	curl: /^-[a-zA-Z]*[xK]|^--(preproxy|proxy(1\.0)?($|=)|socks|connect-to|resolve|config)/,
	wget: /^-[a-zA-Z]*e|^--(execute|config)/,
};
const PROXY_ENV = /\b(https?|all|ftp)_proxy=/i;

/** True only when every curl/wget segment in probe fetches from localhost/loopback alone (not ?localhost in a remote URL, not a
 *  remote host beside a local one, quoted or bare). */
export const isLocalOnlyFetch = (probe: string) => {
	const segs = probe.split(/[|;&\n]+/).filter((s) => /\b(curl|wget)\b/i.test(s));
	if (segs.length === 0 || PROXY_ENV.test(probe)) return false;
	return segs.every((s) => {
		const words = (s.match(/(?:"(?:[^"\\]|\\.)*"|'[^']*'|[^\s"'])+/g) ?? []).map((w) => w.replace(/^(["'])([\s\S]*)\1$/, "$2"));
		const at = words.findIndex((w) => /(?:^|[/=(`])(curl|wget)$/i.test(w));
		if (at < 0) return false; // the fetch sits inside a quoted $( ): not proven local
		const tool = /wget$/i.test(words[at]) ? "wget" : "curl";
		const takesValue = FETCH_VALUE[tool];
		const urls: string[] = [];
		for (let i = at + 1; i < words.length; i++) {
			const w = words[i];
			if (/^\d*[<>]/.test(w)) { if (/^\d*[<>]+$/.test(w)) i++; } // a redirection and its file
			else if (w.startsWith("-")) { if (FETCH_REROUTE[tool].test(w)) return false; if (takesValue.test(w)) i++; }
			else urls.push(w);
		}
		return urls.length > 0 && urls.every((u) => LOOPBACK.test(u));
	});
};

/** Bash that pulled bytes from elsewhere: its stdout carries remote text. A localhost-only curl/wget is local. */
function bashFetchesOutside(cmd: string): boolean {
	if (!NET_BASH.test(cmd)) return false;
	return cmd.split(/[|;&\n]+/).some((s) => {
		if (!NET_BASH.test(s) && !/https?:\/\//i.test(s)) return false;
		if (!/\b(curl|wget)\b/i.test(s)) return true;
		return !isLocalOnlyFetch(s);
	});
}

/** Is this tool result outside content? Local file reads and project greps are not. */
export function isOutsideContent(toolName: string, input: any): boolean {
	if (NET_TOOL.test(toolName) || NET_MCP.test(toolName)) return true;
	if (SEMBLE.test(toolName)) return REMOTE_REPO.test(String(input?.repo ?? ""));
	if (toolName === "bash") return bashFetchesOutside(String(input?.command ?? ""));
	if (toolName === "codemode") {
		const code = String(input?.code ?? "");
		if (CODE_NET.test(code)) return true;
		if (/mcp__semble[_t]/.test(code) && /["'`](?:[a-z+]+:\/\/|[\w.-]+@[\w.-]+:)/i.test(code)) return true;
		if (CODE_BASH.test(code) && bashFetchesOutside(code)) return true;
	}
	return false;
}

/** Did a subagent's run call a network tool? What it fetched comes back to the parent as the subagent's answer, so the
 *  answer is outside content. `details` is the subagent tool result's details ({results: [{messages: [...]}]}). */
export function subagentSawOutside(details: any): boolean {
	for (const r of Array.isArray(details?.results) ? details.results : [])
		for (const m of Array.isArray(r?.messages) ? r.messages : [])
			if (m?.role === "assistant")
				for (const p of Array.isArray(m.content) ? m.content : [])
					if (p?.type === "toolCall" && isOutsideContent(String(p.name ?? ""), p.arguments)) return true;
	return false;
}

// shortcut: a `<<WORD` written inside a quoted string is taken for a heredoc too; that only makes the gate stricter
const HEREDOC = /(?<!<)<<(?!<)-?[ \t]*\\?(["']?)([A-Za-z_]\w*)\1[^\n]*\n([\s\S]*?)^[ \t]*\2$/gm;

/** The command cut at each heredoc body's start and end. Quotes pair within a piece only: the apostrophe in a body's
 *  "Don't" opens no string over the commands that follow. */
export const heredocSplit = (s: string): string[] => {
	const cuts = [0];
	for (const m of s.matchAll(HEREDOC)) cuts.push(m.index! + m[0].indexOf("\n") + 1, m.index! + m[0].length);
	return cuts.map((c, i) => s.slice(c, cuts[i + 1]));
};

/** Is idx inside a quoted span? A quoted `rm` or `>` is data (grep pattern, commit message) unless the command runs a string.
 *  Shared by taint-gate and work-guard. */
export const quotedAt = (s: string, idx: number) => {
	for (const piece of heredocSplit(s)) {
		if (idx < piece.length) return quotedIn(piece, idx);
		idx -= piece.length;
	}
	return false;
};
const quotedIn = (s: string, idx: number) => {
	let q: string | null = null;
	for (let i = 0; i < idx; i++) {
		const c = s[i];
		if (q === "'") {
			if (c === "'") q = null;
			continue;
		}
		if (c === "\\") {
			i++;
			continue;
		}
		if (q === '"') {
			if (c === '"') q = null;
			continue;
		}
		// a comment's apostrophe (# don't) opens no string
		if (c === "#" && (i === 0 || /[\s;&|(]/.test(s[i - 1]))) {
			const nl = s.indexOf("\n", i);
			if (nl < 0) break;
			i = nl;
		} else if (c === "'" || c === '"') q = c;
	}
	return q !== null;
};

/** true when the session's model is the local engine this harness was set up for (false on cloud hybrid turns) */
export const isMain = (ctx: any): boolean => ctx?.model?.provider === profile().provider;

// Local inference providers vs cloud providers (cloud models hide server-side thinking before first delta or batch
// multi-step ACP usage, making client-side t/s and prefill rates misleading).
const LOCAL_PROVIDERS = new Set(["halogen", "strata", "gufo", "llamacpp", "llamacpp-tiny", "llama-server", "vllm", "ollama", "osmos", "ciru", "kyojin", "lmstudio"]);
const LOCAL_HOST = /^https?:\/\/(localhost|127(?:\.\d{1,3}){3}|\[::1\]|0\.0\.0\.0)(?::\d+)?(?:\/|$)/i;
export const isLocalModel = (m?: { provider?: string; baseUrl?: string } | null): boolean =>
	!!m && (LOCAL_PROVIDERS.has(m.provider ?? "") || (typeof m.baseUrl === "string" && LOCAL_HOST.test(m.baseUrl)));

export type BashWrapFn = (command: string, cwd: string, callId?: string) => string;
/** Shared bash command wrapper (e.g. taint-gate bwrap) stored on globalThis so separate extension bundles see it. */
export const setBashWrap = (fn: BashWrapFn | null) => { (globalThis as any).__harnessBashWrap = fn; };
export const getBashWrap = (): BashWrapFn | null => (globalThis as any).__harnessBashWrap ?? null;
/** taint-gate's taint, for the subagent extension: a child started while tainted gets PI_TAINTED=1. globalThis for the same reason. */
export const markTainted = (on: boolean) => { (globalThis as any).__harnessTainted = on; };
// /taint-gate off lasts one session and only the gate knows it: it says so here, and a child is not started tainted
export const setGateOff = (off: boolean) => { (globalThis as any).__harnessGateOff = off; };
export const isTainted = (): boolean => !!(globalThis as any).__harnessTainted && !(globalThis as any).__harnessGateOff;
export const wrapBash = (command: string, cwd: string, callId?: string): string => {
	const fn = getBashWrap();
	return fn ? fn(command, cwd, callId) : command;
};

// Serena edits a file through its own tools: the same checks (syntax-guard, verify-gate) have to see them too
const SERENA_EDIT = /^mcp__serena(?:__|t_?)(replace_symbol_body|insert_after_symbol|insert_before_symbol|replace_content|rename_symbol|safe_delete_symbol)$/;
/** The path an editing tool changed: edit/write, or a Serena edit (relative_path, or path). */
export const editedPath = (toolName: string, input: any): string | undefined => {
	if (toolName === "edit" || toolName === "write") return typeof input?.path === "string" ? input.path : undefined;
	if (!SERENA_EDIT.test(toolName)) return undefined;
	return typeof input?.relative_path === "string" ? input.relative_path : typeof input?.path === "string" ? input.path : undefined;
};

// pi loads every extensions/<dir>/index.ts; this one only tags events with the session id, on globalThis since each
// extension may get its own copy of this module. scripts/harness-events.py splits two sessions in one dir by it.
export default function (pi: any) {
	pi.on("session_start", async (_e: any, ctx: any) => { (globalThis as any).__harnessSid = ctx.sessionManager?.getSessionId?.(); });
}
