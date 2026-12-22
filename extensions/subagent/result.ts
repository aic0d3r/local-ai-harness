/**
 * Pure helpers of the subagent tool (no pi imports: unit-tested on their own, as confine.ts is).
 */

/** The exit code the parent reports for a child pi that ended with `code` (null when a signal killed it). 124 = timed out. */
export const exitCodeOf = (code: number | null, timedOut: boolean): number => (timedOut ? 124 : (code ?? 1));

/** True when a finished subagent produced an error, was aborted or cut off, or exited 0 with no output tokens and no text. */
export const isEmptyOrFailed = (
	exitCode: number,
	stopReason: string | undefined,
	turns: number,
	outputTokens: number,
	finalOutput: string,
): boolean =>
	exitCode !== 0 ||
	stopReason === "error" ||
	stopReason === "aborted" ||
	stopReason === "length" ||
	turns === 0 ||
	(outputTokens === 0 && !finalOutput.trim());

/** What goes into stderr when the child died without an exit code (the OOM killer, a crash): it must not read as a clean run. */
export const killedNote = (code: number | null, sig: string | null, timedOut: boolean): string =>
	!timedOut && code === null ? `\n[subagent was killed (${sig})]` : "";

/** A chain step's task with every {previous} replaced by the prior step's output (a function: `$&` in the output stays text). */
export const withPrevious = (task: string, previous: string): string => task.replace(/\{previous\}/g, () => previous);

/** CIRU MASTERCLASS v6.1 preset -> default parallel subagents when `parallel` is "auto". */
const CIRU_PRESET_WORKERS: Record<string, number> = { balanced: 4, interactive: 2, "long-1m": 2, "64gb": 2 };

/** Parallel tasks run at once: the `./harness config -> parallel` number, else the active CIRU MASTERCLASS preset's
 *  default, else max(1, streams - 1) from `./harness tune` (capped at 4 on osmos to avoid SSD/RAM contention), else 4 when unprobed. */
export const workersFor = (pref: unknown, streams: unknown, ciruPreset?: unknown, engine?: unknown): number => {
	const n = (v: unknown) => (Number.isInteger(v) && (v as number) >= 1 ? (v as number) : 0);
	const p = typeof ciruPreset === "string" ? CIRU_PRESET_WORKERS[ciruPreset] : 0;
	const auto = n(streams) ? Math.max(1, n(streams) - 1) : 4;
	return n(pref) || p || (engine === "osmos" ? Math.min(4, auto) : auto);
};

/** One-line parallel performance suffix: worker count, wall time, aggregate output tok/s, and prefix-cache hit %. */
export const formatParallelPerf = (
	usage: { input: number; output: number; cacheRead: number },
	wallMs: number | undefined,
	workers?: number,
): string => {
	if (!wallMs || wallMs <= 0) return "";
	const s = wallMs / 1000;
	const parts: string[] = [];
	if (workers && workers > 1) parts.push(`${workers}w`);
	parts.push(`${s.toFixed(1)}s`);
	if (usage.output > 0) parts.push(`${(usage.output / s).toFixed(1)} t/s agg`);
	const prompt = usage.input + usage.cacheRead;
	if (prompt > 0 && usage.cacheRead > 0) parts.push(`${Math.round((usage.cacheRead / prompt) * 100)}% cache`);
	return parts.join(" · ");
};

/** Live parallel progress header: done/total, running count, elapsed time, and thinking level. */
export const formatParallelLive = (
	done: number,
	running: number,
	total: number,
	wallMs?: number,
	thinkingLevel?: string,
): string => {
	const parts = [`${done}/${total} done, ${running} running`];
	if (wallMs && wallMs >= 1000) {
		const sec = Math.floor(wallMs / 1000);
		parts.push(sec >= 60 ? `${Math.floor(sec / 60)}m${String(sec % 60).padStart(2, "0")}s` : `${sec}s`);
	}
	if (thinkingLevel) parts.push(`thinking:${thinkingLevel}`);
	return parts.join(" · ");
};

const THINKING_ORDER = ["off", "minimal", "low", "medium", "high", "xhigh"] as const;

/** Agent frontmatter `thinking:` can only lower thinking below the session level, never escalate it. */
export const capThinking = (agentThinking?: string, sessionThinking?: string): string | undefined => {
	if (!agentThinking) return sessionThinking;
	if (!sessionThinking) return agentThinking;
	const a = THINKING_ORDER.indexOf(agentThinking as (typeof THINKING_ORDER)[number]);
	const s = THINKING_ORDER.indexOf(sessionThinking as (typeof THINKING_ORDER)[number]);
	return a >= 0 && s >= 0 ? THINKING_ORDER[Math.min(a, s)] : sessionThinking;
};
