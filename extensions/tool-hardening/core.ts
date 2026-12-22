// Pure helpers for tool-hardening: argument normalization, loud missing-arg errors, edit/image
// formatting, and background-safe POSIX shell execution (adapted from huggingface/oppi findings).
import { spawn, spawnSync } from "node:child_process";
import { closeSync, existsSync, fstatSync, ftruncateSync, mkdirSync, openSync, readdirSync, readFileSync, readSync, statSync, unlinkSync, writeFileSync } from "node:fs";
import { join } from "node:path";

export const DEFAULT_TIMEOUT_S = positiveNum("HARNESS_BASH_TIMEOUT", positiveNum("PI_BASH_TIMEOUT", 300));
export const MAX_TIMEOUT_S = 24 * 3600;

/**
 * Cap a bash call's timeout against the remaining trial budget (when HARNESS_TRIAL_TIMEOUT_S is set)
 * so a late sleep/build wakes the agent with a wrap-up margin instead of letting Harbor kill the container.
 */
export function clampToTrialBudget(timeoutS: number, trialTimeoutS: number, elapsedS: number): number {
	if (!(trialTimeoutS > 0)) return timeoutS;
	const remainingS = trialTimeoutS - Math.max(0, elapsedS);
	if (remainingS <= 0) return Math.min(timeoutS, 15);
	const reserveS = Math.min(120, Math.max(45, Math.round(trialTimeoutS * 0.15)));
	const cap = remainingS > reserveS + 15 ? Math.floor(remainingS - reserveS) : Math.max(15, Math.floor(remainingS * 0.5));
	return Math.min(timeoutS, cap);
}
export const EDIT_SNIPPET_CHARS = positiveNum("HARNESS_EDIT_SNIPPET_CHARS", 800);
export const KILL_GRACE_MS = 2_000;
const MAX_OUTPUT_BYTES = 2 * 1024 ** 3; // on disk, checked once a second: only a runaway loop gets here
const MAX_READ_BYTES = 2 * 1024 * 1024; // cap in-memory read so a runaway command cannot OOM the session
const HEAD_BYTES = 512 * 1024;
const TAIL_BYTES = 1536 * 1024;
const SIGINT_BIT = 1n << 1n; // signal 2 -> bit 1 of Linux /proc/<pid>/status SigIgn mask

function positiveNum(envName: string, fallback: number): number {
	const v = Number(process.env[envName]);
	return Number.isFinite(v) && v > 0 ? v : fallback;
}

export const PATH_ALIASES: Record<string, string> = {
	file_path: "path",
	filePath: "path",
	filename: "path",
	file: "path",
	absolute_path: "path",
};

export const EDIT_FIELD_ALIASES: Record<string, string> = {
	old_string: "oldText",
	new_string: "newText",
	old_str: "oldText",
	new_str: "newText",
	old: "oldText",
	new: "newText",
};

export function aliasArgs(args: unknown, map: Record<string, string>): unknown {
	if (!args || typeof args !== "object" || Array.isArray(args)) return args;
	const out: Record<string, unknown> = { ...(args as Record<string, unknown>) };
	for (const [from, to] of Object.entries(map)) {
		if (from in out && !(to in out)) out[to] = out[from];
		if (from in out) delete out[from];
	}
	return out;
}

export function coerceNumericFields(args: unknown, fields: string[]): unknown {
	if (!args || typeof args !== "object" || Array.isArray(args)) return args;
	const out = args as Record<string, unknown>;
	for (const field of fields) {
		const v = out[field];
		if (typeof v === "string" && /^\d+(\.\d+)?$/.test(v.trim())) out[field] = Number(v.trim());
	}
	return out;
}

/** Fail loud before schema validation when a required parameter is missing, listing every accepted param. */
export function requireArgs(tool: string, args: unknown, params: Record<string, string>, required: string[]): unknown {
	if (!args || typeof args !== "object" || Array.isArray(args)) return args;
	const given = args as Record<string, unknown>;
	const missing = required.filter((name) => given[name] === undefined);
	if (missing.length === 0) return args;
	const unknown = Object.keys(given).filter((k) => !(k in params));
	const expected = Object.entries(params)
		.map(([name, type]) => `${name} (${type}${required.includes(name) ? ", required" : ", optional"})`)
		.join(", ");
	throw new Error(
		`${tool}: missing required argument ${missing.map((m) => `"${m}"`).join(", ")}.` +
			(unknown.length ? ` Unknown argument ${unknown.map((u) => `"${u}"`).join(", ")}.` : "") +
			` ${tool} takes: ${expected}.`,
	);
}

export function prepareReadArgs(args: unknown): unknown {
	const aliased = coerceNumericFields(
		aliasArgs(args, { ...PATH_ALIASES, start_line: "offset", line: "offset", lines: "limit", max_lines: "limit" }),
		["offset", "limit"],
	);
	return requireArgs("read", aliased, { path: "string", offset: "first line, 1-based", limit: "number of lines" }, ["path"]);
}

export function prepareWriteArgs(args: unknown): unknown {
	const aliased = aliasArgs(args, { ...PATH_ALIASES, contents: "content", text: "content", data: "content" });
	return requireArgs("write", aliased, { path: "string", content: "string" }, ["path", "content"]);
}

export function prepareEditArgs(args: unknown, basePrepare?: (a: unknown) => unknown): unknown {
	let out = aliasArgs(args, PATH_ALIASES) as Record<string, unknown>;
	out = aliasArgs(out, EDIT_FIELD_ALIASES) as Record<string, unknown>;
	if (out && Array.isArray(out.edits)) {
		out = { ...out, edits: out.edits.map((e) => aliasArgs(e, EDIT_FIELD_ALIASES)) };
	}
	if (out && !Array.isArray(out.edits) && typeof out.oldText === "string" && typeof out.newText === "string") {
		const { oldText, newText, ...rest } = out;
		out = { ...rest, edits: [{ oldText, newText }] };
	}
	const prepared = basePrepare ? basePrepare(out) : out;
	return requireArgs("edit", prepared, { path: "string", edits: "list of {oldText, newText}" }, ["path", "edits"]);
}

export function prepareBashArgs(args: unknown): unknown {
	const aliased = coerceNumericFields(
		aliasArgs(args, { cmd: "command", script: "command", timeout_seconds: "timeout", timeoutSeconds: "timeout", timeout_sec: "timeout" }),
		["timeout"],
	);
	return requireArgs("bash", aliased, { command: "string", timeout: "seconds" }, ["command"]);
}

export function labelImageBlocks<T extends { type?: string; text?: string }>(blocks: T[], filePath: string): T[] {
	return blocks.map((b) =>
		b.type === "text" && typeof b.text === "string" && b.text.startsWith("Read image file [")
			? { ...b, text: b.text.replace(/^Read image file \[/, `Image ${filePath} [`) }
			: b,
	);
}

/**
 * Cut Pi's diff to what the model does not already have: `+` lines and 1 line of context on each side,
 * renumbered to the new file (dropping `-` lines the model already sent as oldText).
 */
export function compactDiff(diff: string, limit = EDIT_SNIPPET_CHARS): string {
	let shift = 0;
	const lines = diff
		.split("\n")
		.filter((line) => line !== "")
		.map((line) => {
			const m = /^([ +-])(\s*)(\d+)( .*|)$/.exec(line);
			if (!m) return line;
			if (m[1] === "+") shift++;
			else if (m[1] === "-") shift--;
			else return ` ${String(Number(m[3]) + shift).padStart(m[2].length + m[3].length, " ")}${m[4]}`;
			return line;
		});
	const kind = (line: string) => (line.startsWith("+") ? "+" : line.startsWith("-") ? "-" : " ");
	const keep = lines.map((line, i) => {
		const k = kind(line);
		if (k === "+") return true;
		if (k === "-" || /^\s+\.\.\.\s*$/.test(line)) return false;
		const changed = (j: number) => j >= 0 && j < lines.length && kind(lines[j]) !== " ";
		return changed(i - 1) || changed(i + 1);
	});
	const out: string[] = [];
	let gap = false;
	lines.forEach((line, i) => {
		if (!keep[i]) {
			gap = out.length > 0;
			return;
		}
		if (gap && kind(line) !== "+" && out[out.length - 1] !== "...") out.push("...");
		gap = false;
		out.push(line);
	});
	let text = out.join("\n");
	if (text.length > limit) {
		const cut = text.lastIndexOf("\n", limit);
		text = `${text.slice(0, cut > limit / 2 ? cut : limit)}\n[... diff cut; read the file to see the rest]`;
	}
	return text;
}

export function formatEditResult(filePath: string, editCount: number, diff?: string): string | undefined {
	if (!diff) return undefined;
	const header = `Edited ${filePath} (${editCount} replacement${editCount === 1 ? "" : "s"}).`;
	const snippet = compactDiff(diff);
	return snippet ? `${header} New lines (+):\n${snippet}` : header;
}

const lineKey = (line: string) => line.trim().replace(/\s+/g, " ");

/** Best window of file lines for an edit's oldText (whitespace ignored), numbered as in the file (ported from oppi v2). */
export function closestMatch(content: string, oldText: string, maxLines = 12): string | undefined {
	const fileLines = content.split("\n");
	const want = oldText.replace(/\n$/, "").split("\n");
	const keys = want.map(lineKey);
	const anchor = keys.findIndex((k) => k.length >= 3);
	if (anchor === -1) return undefined;
	let best = -1;
	let bestScore = 0;
	for (let i = 0; i < fileLines.length; i++) {
		if (lineKey(fileLines[i]) !== keys[anchor]) continue;
		const start = i - anchor;
		let score = 0;
		for (let j = 0; j < keys.length; j++) if (start + j >= 0 && start + j < fileLines.length && lineKey(fileLines[start + j]) === keys[j]) score++;
		if (score > bestScore) [best, bestScore] = [start, score];
	}
	if (best === -1) {
		// no exact anchor line: a renamed or rewrapped line still contains its first 40 chars
		const needle = keys[anchor].slice(0, 40);
		const at = fileLines.findIndex((line) => lineKey(line).includes(needle));
		if (at === -1) return undefined;
		best = Math.max(0, at - anchor);
	}
	const from = Math.max(0, best);
	const to = Math.min(fileLines.length, from + Math.min(Math.max(want.length, 3), maxLines));
	const width = String(to).length;
	const shown = fileLines.slice(from, to).map((line, k) => `${String(from + k + 1).padStart(width, " ")}| ${line.replace(/\t/g, "→\t")}`);
	const why =
		bestScore === keys.length && bestScore > 0
			? "The same lines are there with different indentation or spacing"
			: `Closest lines (${bestScore}/${keys.length} lines match ignoring whitespace)`;
	return `${why}, lines ${from + 1}-${to} (tabs shown as →):\n${shown.join("\n")}`;
}

/** Pi names only the first missing oldText; list every missing one with its closest lines. Undefined = nothing to add. */
export function editFailureNote(message: string, content: string, edits: unknown): string | undefined {
	if (!/Could not find/.test(message) || !Array.isArray(edits)) return undefined;
	const text = content.replace(/\r\n/g, "\n");
	const strip = (s: string) => s.replace(/[ \t]+$/gm, "");
	const notes: string[] = [];
	edits.forEach((edit: any, i: number) => {
		const oldText = String(edit?.oldText ?? "").replace(/\r\n/g, "\n");
		if (!oldText || text.includes(oldText) || strip(text).includes(strip(oldText))) return;
		const hint = closestMatch(text, oldText);
		notes.push(`edits[${i}] not found.${hint ? ` ${hint}` : " No similar lines in the file; read it again."}`);
	});
	return notes.length ? `${message} No edit was applied; the file is unchanged.\n${notes.join("\n")}` : undefined;
}

export function countLines(text: string): number {
	return text === "" ? 0 : text.split("\n").length - (text.endsWith("\n") ? 1 : 0);
}

// ---- POSIX background-safe shell execution ----

function groupMembers(pgid: number): number[] {
	if (existsSync("/proc/self/stat")) {
		const pids: number[] = [];
		for (const entry of readdirSync("/proc")) {
			if (!/^\d+$/.test(entry)) continue;
			try {
				const stat = readFileSync(`/proc/${entry}/stat`, "utf8");
				const fields = stat.slice(stat.lastIndexOf(")") + 2).split(" ");
				if (Number(fields[2]) === pgid) pids.push(Number(entry));
			} catch {}
		}
		return pids;
	}
	const ps = spawnSync("ps", ["-A", "-o", "pid=,pgid="], { encoding: "utf8" });
	return (ps.stdout || "")
		.split("\n")
		.map((line) => line.trim().split(/\s+/).map(Number))
		.filter(([pid, group]) => group === pgid && pid > 0)
		.map(([pid]) => pid);
}

/** Non-interactive shells run `&` jobs with SIGINT ignored, and SIG_IGN survives exec (Linux; elsewhere false). */
function isBackgroundJob(pid: number): boolean {
	try {
		const status = readFileSync(`/proc/${pid}/status`, "utf8");
		const mask = /SigIgn:\s*([0-9a-f]+)/.exec(status)?.[1];
		return mask !== undefined && (BigInt(`0x${mask}`) & SIGINT_BIT) !== 0n;
	} catch {
		return false;
	}
}

const sendSignal = (pid: number, sig: NodeJS.Signals) => {
	try {
		process.kill(pid, sig);
	} catch {}
};

async function stopForeground(pgid: number, exited: () => boolean, graceMs = KILL_GRACE_MS): Promise<void> {
	sendSignal(-pgid, "SIGINT");
	const deadline = Date.now() + graceMs;
	while (!exited() && Date.now() < deadline) await new Promise((r) => setTimeout(r, 50));
	// shortcut: macOS lacks /proc/<pid>/status SigIgn, so only the SIGINT grace protects `&` jobs there
	for (const pid of groupMembers(pgid)) if (!isBackgroundJob(pid)) sendSignal(pid, "SIGKILL");
	sendSignal(pgid, "SIGKILL");
}

/** Background jobs keep writing to the unlinked output file, which nobody reads: empty it whenever it passes the cap, until the last job ends. */
function capLeftovers(fd: number, pgid: number, maxBytes: number): void {
	const alive = () => {
		try {
			process.kill(-pgid, 0);
			return true;
		} catch (e: any) {
			return e.code === "EPERM";
		}
	};
	if (!alive()) return closeSync(fd);
	// shortcut: a setsid job leaves the group and nothing watches once pi exits; both only matter for a job with no redirect that floods
	const timer = setInterval(() => {
		try {
			if (fstatSync(fd).size > maxBytes) ftruncateSync(fd, 0);
		} catch {}
		if (alive()) return;
		clearInterval(timer);
		closeSync(fd);
	}, 1000);
	timer.unref();
}

function readRange(fd: number, offset: number, length: number): string {
	const buf = Buffer.alloc(length);
	let done = 0;
	while (done < length) {
		const n = readSync(fd, buf, done, length - done, offset + done);
		if (n <= 0) break;
		done += n;
	}
	return buf.subarray(0, done).toString("utf8");
}

export interface ShellRun {
	exitCode: number | null;
	signal: NodeJS.Signals | null;
	timedOut: boolean;
	aborted: boolean;
	flooded: boolean; // stopped because its output passed the cap
	seconds: number;
	output: string;
}

let runSeq = 0;

/**
 * Clean non-color agent shell env so test runners emit compact output without breaking TERM-sensitive tools.
 * When `outDir` is given and GIT_CONFIG_GLOBAL is unset, provides a fallback git identity before including
 * the user's real gitconfig so user settings always win while bare containers never fail `git commit`.
 */
export function shellEnv(base: NodeJS.ProcessEnv = process.env, outDir?: string): NodeJS.ProcessEnv {
	const env: NodeJS.ProcessEnv = { ...base };
	delete env.FORCE_COLOR;
	delete env.CLICOLOR_FORCE;
	if (!env.AGENT) env.AGENT = "1";
	if (!env.NO_COLOR) env.NO_COLOR = "1";
	if (outDir && !env.GIT_CONFIG_GLOBAL) {
		try {
			mkdirSync(outDir, { recursive: true, mode: 0o700 });
			const file = join(outDir, "gitconfig");
			const home = (env.HOME || "/root").replace(/[\r\n]/g, "");
			const xdg = env.XDG_CONFIG_HOME ? env.XDG_CONFIG_HOME.replace(/[\r\n]/g, "") : "";
			const real = [xdg ? join(xdg, "git", "config") : join(home, ".config", "git", "config"), join(home, ".gitconfig")];
			const includes = real.map((p) => `[include]\n\tpath = ${p}\n`).join("");
			writeFileSync(file, `[user]\n\tname = agent\n\temail = agent@localhost\n${includes}`, { mode: 0o600 });
			env.GIT_CONFIG_GLOBAL = file;
		} catch {}
	}
	return env;
}

/**
 * Run a bash command with file-backed stdout/stderr so background jobs (`&`, nohup, setsid)
 * neither block completion nor die of SIGPIPE, and survive foreground timeouts.
 */
export async function runPosixShell(
	command: string,
	cwd: string,
	timeoutS: number,
	outDir: string,
	opts?: {
		signal?: AbortSignal;
		onProgress?: (tail: string) => void;
		onData?: (chunk: Buffer) => void;
		env?: NodeJS.ProcessEnv;
		killGraceMs?: number;
		maxOutputBytes?: number;
	},
): Promise<ShellRun> {
	mkdirSync(outDir, { recursive: true, mode: 0o700 });
	const outputFile = join(outDir, `bash-${process.pid}-${Date.now()}-${++runSeq}.log`);
	const maxBytes = opts?.maxOutputBytes ?? MAX_OUTPUT_BYTES;
	const fd = openSync(outputFile, "a", 0o600); // append: after a truncate a job writes from 0 again, not past a hole
	const started = Date.now();
	const child = spawn("bash", ["-c", command], { cwd, detached: true, stdio: ["ignore", fd, fd], env: shellEnv(opts?.env ?? process.env, outDir) });

	let exited = false;
	let timedOut = false;
	let aborted = false;
	let flooded = false;
	const done = new Promise<{ code: number | null; sig: NodeJS.Signals | null }>((resolve, reject) => {
		child.once("error", reject);
		child.once("exit", (code, sig) => {
			exited = true;
			resolve({ code, sig });
		});
	});

	const pgid = child.pid as number;
	const timer = setTimeout(() => {
		timedOut = true;
		void stopForeground(pgid, () => exited, opts?.killGraceMs ?? KILL_GRACE_MS);
	}, timeoutS * 1000);

	// stop a command that floods the disk; stream new output to onData, and the last 4 KB to onProgress
	let lastSize = 0;
	let sent = 0;
	const pump = () => {
		try {
			const sz = fstatSync(fd).size;
			if (!opts?.onData || sz <= sent) return;
			const readFd = openSync(outputFile, "r");
			try {
				for (; sent < sz; ) {
					const n = Math.min(sz - sent, 1 << 20);
					const buf = Buffer.alloc(n);
					let got = 0;
					while (got < n) {
						const r = readSync(readFd, buf, got, n - got, sent + got);
						if (r <= 0) break;
						got += r;
					}
					sent += got;
					opts.onData(buf.subarray(0, got));
					if (got < n) break;
				}
			} finally {
				closeSync(readFd);
			}
		} catch {}
	};
	const poll = setInterval(() => {
		try {
			const sz = fstatSync(fd).size;
			if (sz > maxBytes && !flooded) {
				flooded = true;
				void stopForeground(pgid, () => exited, opts?.killGraceMs ?? KILL_GRACE_MS);
			}
			if (!opts?.onProgress || sz <= lastSize) return;
			lastSize = sz;
			const readFd = openSync(outputFile, "r");
			try {
				const start = Math.max(0, sz - 4096);
				opts.onProgress(readRange(readFd, start, sz - start));
			} finally {
				closeSync(readFd);
			}
		} catch {}
	}, opts?.onData ? 200 : 1000);
	const stream = opts?.onData ? setInterval(pump, 150) : undefined; // progressive: the UI shows output while it runs

	const onAbort = () => {
		aborted = true;
		sendSignal(-pgid, "SIGKILL");
	};
	opts?.signal?.addEventListener("abort", onAbort, { once: true });

	try {
		const { code, sig } = await done;
		let output = "";
		if (opts?.onData) {
			pump(); // everything since the last poll, in full: the caller (pi) cuts or saves it
		} else {
			const size = statSync(outputFile).size;
			const readFd = openSync(outputFile, "r");
			try {
				if (size <= MAX_READ_BYTES) {
					output = readRange(readFd, 0, size);
				} else {
					const omitted = size - HEAD_BYTES - TAIL_BYTES;
					output =
						readRange(readFd, 0, HEAD_BYTES) +
						`\n[tool-hardening: ${omitted} bytes omitted from huge ${(size / (1024 * 1024)).toFixed(1)} MiB output]\n` +
						readRange(readFd, size - TAIL_BYTES, TAIL_BYTES);
				}
			} finally {
				closeSync(readFd);
			}
		}
		return { exitCode: code, signal: sig, timedOut, aborted, flooded, seconds: (Date.now() - started) / 1000, output };
	} finally {
		clearTimeout(timer);
		clearInterval(poll);
		if (stream) clearInterval(stream);
		opts?.signal?.removeEventListener("abort", onAbort);
		// Unlinking while a background job holds the fd keeps the inode alive until it exits, leaking zero files.
		try {
			unlinkSync(outputFile);
		} catch {}
		capLeftovers(fd, pgid, maxBytes);
	}
}

/** Pi's BashOperations.exec on this machine: pi's own tool keeps the truncation, structured result, env and shell settings.
 *  Chunks go to onData. Throws the errors pi knows: "aborted", "timeout:<s>"; a flood returns exit code 1 with a note. */
export async function runBashForPi(
	command: string,
	cwd: string,
	outDir: string,
	opts: { onData: (chunk: Buffer) => void; signal?: AbortSignal; timeout?: number; env?: NodeJS.ProcessEnv },
): Promise<{ exitCode: number }> {
	const limit = opts.timeout && opts.timeout > 0 ? opts.timeout : DEFAULT_TIMEOUT_S;
	const run = await runPosixShell(command, cwd, limit, outDir, { signal: opts.signal, env: opts.env, onData: opts.onData });
	if (run.aborted) throw new Error("aborted");
	if (run.timedOut) {
		opts.onData(Buffer.from("\n[background jobs it started are still running. Pass a larger timeout (seconds) or run in the background (nohup CMD > /tmp/NAME.log 2>&1 &).]"));
		throw new Error(`timeout:${limit}`);
	}
	if (run.flooded) {
		opts.onData(Buffer.from("\n[stopped: it printed over 2 GiB. Filter the output (| tail -n 100) or redirect it to a file you watch.]"));
		return { exitCode: 1 };
	}
	if (run.exitCode !== null) return { exitCode: run.exitCode };
	const sig = run.signal ? ({ SIGHUP: 1, SIGINT: 2, SIGQUIT: 3, SIGILL: 4, SIGTRAP: 5, SIGABRT: 6, SIGKILL: 9, SIGSEGV: 11, SIGPIPE: 13, SIGALRM: 14, SIGTERM: 15 } as Record<string, number>)[run.signal] ?? 9 : 1;
	return { exitCode: 128 + sig };
}
