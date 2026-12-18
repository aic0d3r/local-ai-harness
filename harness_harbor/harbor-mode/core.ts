// Pure helpers for harbor-mode: minimal static benchmark prompt (~230 tokens),
// append-only wall-clock budget warnings (75% / 90%), and soft doom-loop nudges.
import * as fs from "node:fs";
import * as path from "node:path";

const SKIP_DIRS = new Set([".git", "node_modules", "dist", "build", "vendor", "__pycache__", ".venv", "venv", "target"]);
const CODE_EXT = /\.(py|ts|tsx|mts|js|jsx|mjs|cjs|go|rs|java|kt|c|cc|cpp|h|hpp|cs|rb|php|swift|ml|mli|scala|ex|exs|sh)$/i;

/** Fast capped walk: true as soon as `minFiles` source files are found under `root` (skips vendored/build dirs). */
export function hasEnoughSourceFiles(root: string, minFiles = 20, maxEntries = 2_000): boolean {
	let found = 0;
	let visited = 0;
	const stack = [root];
	while (stack.length > 0 && visited < maxEntries) {
		const dir = stack.pop()!;
		let entries: fs.Dirent[];
		try {
			entries = fs.readdirSync(dir, { withFileTypes: true });
		} catch {
			continue;
		}
		for (const e of entries) {
			if (++visited > maxEntries) return false;
			if (e.isDirectory()) {
				if (!SKIP_DIRS.has(e.name) && !e.name.startsWith(".")) stack.push(path.join(dir, e.name));
			} else if (e.isFile() && CODE_EXT.test(e.name)) {
				if (++found >= minFiles) return true;
			}
		}
	}
	return false;
}

export interface HarborPromptOptions {
	timeoutS: number;
	maxOutputChars: number;
	hasSemble: boolean;
	contextFiles?: { path: string; content: string }[];
}

export function buildHarborPrompt(cwd: string, opts: HarborPromptOptions): string {
	const normCwd = cwd.replace(/\\/g, "/");
	const toolList = opts.hasSemble ? "bash, read, edit, write, search_code" : "bash, read, edit, write";
	const lines = [
		"You are an autonomous coding agent working in a terminal. No one will answer questions: work until the task is completely done, verify the result, then reply with a short summary.",
		"",
		`Tools: ${toolList}.`,
		`- bash: each call runs in a fresh shell in ${normCwd} (cd does not carry over). Commands stop after ${opts.timeoutS}s unless you pass timeout (seconds). Output over ${opts.maxOutputChars} chars keeps its head and tail and saves the full log to a file.`,
		"- Run tests and builds in the foreground, with a larger timeout if they need it, so you see their result. Only servers and daemons go in the background: nohup CMD > /tmp/NAME.log 2>&1 & . They keep running after you finish.",
		"- read: view a file or an image. Use it rather than cat, head or sed, and read a whole section at once rather than many small slices.",
		"- edit: exact-text replacements in one file; batch multiple edits to the same file in one call. Results include the changed lines and immediate syntax checks.",
		"- write: create or overwrite a file.",
		"- When calls do not depend on each other (reads, searches), make them together in one response.",
	];
	if (opts.hasSemble) {
		lines.push("- search_code: semantic code search to locate relevant files/symbols in unfamiliar repos before grepping.");
	}
	lines.push(
		"",
		"Use the facts the task and its files give you (dates, versions, paths, data) over your own assumptions. Before you finish, reread the task and check that every requirement it states (names, signatures, files, formats, outputs) is met. Do not copy or diff against another copy of the project's code (pip download, site-packages, upstream repos, git history): solve the task from the code in front of you.",
	);

	const parts = [lines.join("\n")];
	for (const file of opts.contextFiles ?? []) {
		parts.push(`Instructions from ${file.path}:\n${file.content}`);
	}
	parts.push(`Working directory: ${normCwd}`);
	return parts.join("\n\n");
}

function fmtDuration(seconds: number): string {
	const s = Math.max(0, Math.round(seconds));
	if (s < 60) return `${s}s`;
	const m = Math.floor(s / 60);
	const rem = s % 60;
	return rem === 0 ? `${m}m` : `${m}m${String(rem).padStart(2, "0")}s`;
}

/**
 * Append-only wall-clock budget warnings at 75% and 90% of a trial timeout.
 * Never mutates the system prompt or prior turns, preserving KV prefix cache.
 */
export class BudgetTracker {
	private readonly timeoutMs: number;
	private readonly startedMs: number;
	private warned75 = false;
	private warned90 = false;

	constructor(timeoutS: number, startedMs = Date.now()) {
		this.timeoutMs = Number.isFinite(timeoutS) && timeoutS > 0 ? timeoutS * 1000 : 0;
		this.startedMs = startedMs;
	}

	check(nowMs = Date.now()): string | null {
		if (this.timeoutMs <= 0) return null;
		const elapsed = nowMs - this.startedMs;
		const ratio = elapsed / this.timeoutMs;
		const leftS = Math.max(0, (this.timeoutMs - elapsed) / 1000);
		const totalS = this.timeoutMs / 1000;
		if (ratio >= 0.9 && !this.warned90) {
			this.warned90 = true;
			this.warned75 = true;
			return `[time budget: ~${fmtDuration(leftS)} left of ${fmtDuration(totalS)} — stop exploring and leave your verified solution in a clean state immediately]`;
		}
		if (ratio >= 0.75 && !this.warned75) {
			this.warned75 = true;
			return `[time budget: ~${fmtDuration(leftS)} left of ${fmtDuration(totalS)} — wrap up exploration, apply final fixes, and verify your solution now]`;
		}
		return null;
	}
}

function stableStringify(v: unknown): string {
	if (v === null || typeof v !== "object") return JSON.stringify(v);
	if (Array.isArray(v)) return `[${v.map(stableStringify).join(",")}]`;
	const obj = v as Record<string, unknown>;
	return `{${Object.keys(obj)
		.sort()
		.map((k) => `${JSON.stringify(k)}:${stableStringify(obj[k])}`)
		.join(",")}}`;
}

/**
 * Tracks consecutive identical failing tool calls and returns a soft nudge at `threshold` (default 3).
 * Never aborts the turn (unlike hard-stop guards that prematurely kill recoverable attempts).
 */
export function prepareSearchCodeArgs(args: unknown): { query: string; path?: string; top_k?: number } {
	if (!args || typeof args !== "object" || Array.isArray(args)) {
		throw new Error('search_code: missing required argument "query". search_code takes: query (string, required), path (string, optional), top_k (number, optional).');
	}
	const src = { ...(args as Record<string, unknown>) };
	for (const [from, to] of [
		["q", "query"],
		["search", "query"],
		["dir", "path"],
		["repo", "path"],
		["limit", "top_k"],
		["k", "top_k"],
	] as const) {
		if (from in src && !(to in src)) src[to] = src[from];
		if (from in src) delete src[from];
	}
	if (typeof src.top_k === "string" && /^\d+$/.test(src.top_k.trim())) src.top_k = Number(src.top_k.trim());
	if (typeof src.query !== "string" || !src.query.trim()) {
		throw new Error('search_code: missing required argument "query". search_code takes: query (string, required), path (string, optional), top_k (number, optional).');
	}
	return src as { query: string; path?: string; top_k?: number };
}

export class LoopTracker {
	private lastKey = "";
	private streak = 0;

	constructor(private readonly threshold = 3) {}

	observe(toolName: string, input: unknown, isError: boolean, errorText = ""): string | null {
		if (!isError) {
			this.lastKey = "";
			this.streak = 0;
			return null;
		}
		const head = errorText.trim().slice(0, 160);
		const key = `${toolName}\0${stableStringify(input)}\0${head}`;
		if (key === this.lastKey) {
			this.streak++;
		} else {
			this.lastKey = key;
			this.streak = 1;
		}
		if (this.streak >= this.threshold) {
			return `[loop notice: this identical ${toolName} call failed ${this.streak} times in a row — stop repeating it, inspect the error closely, and try a different approach]`;
		}
		return null;
	}
}
