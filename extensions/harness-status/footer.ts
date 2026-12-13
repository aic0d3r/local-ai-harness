// Custom pill-based footer renderer for harness-status.
// Layout:
//   Row 1: cwd (branch)                         Model Name  Thinking
//   Row 2: warm amber -> orange -> red gradient hairline
//   Row 3: [~62.3k/81.9k [████████░░] ~76%] [⧉ 93%] [⚡ 108 t/s] [Focused for 13:54]
import { truncateToWidth, visibleWidth } from "@earendil-works/pi-tui";

export interface FooterState {
	cwd: string;
	branch?: string;
	modelLabel: string;
	thinking?: string;
	contextTokens?: number | null;
	contextWindow?: number;
	contextPercent?: number | null;
	cacheHitPercent?: number;
	tps?: number;
	pfTps?: number;
	halogenKv?: number;
	halogenRun?: number;
	halogenWait?: number;
	turnSeconds?: number;
	lastTurn?: string;
	inputTokens?: number;
	outputTokens?: number;
	cost?: number;
	statuses: Map<string, string>;
	full: boolean;
}

const RESET = "\x1b[0m";
const BOLD = "\x1b[1m";
const UNBOLD = "\x1b[22m";
const PILL_BG = "\x1b[48;2;28;31;38m";
const ALERT_BG = "\x1b[48;2;64;36;24m";
const FG_PRIMARY = "\x1b[38;2;232;236;242m";
const FG_MUTED = "\x1b[38;2;142;150;166m";
const FG_DIM = "\x1b[38;2;104;112;128m";
const FG_AMBER = "\x1b[38;2;234;179;78m";
const FG_RED = "\x1b[38;2;235;98;88m";
const FG_BAR_OK = "\x1b[38;2;156;166;180m";
const FG_BAR_TRACK = "\x1b[38;2;62;68;80m";

// Strip ANSI from external extension status strings so they never reset a pill's background.
export const stripAnsi = (s: string) => s.replace(/\x1b\[[0-9;]*m/g, "");
const cleanText = (s: string) => stripAnsi(s).replace(/[\r\n\t]/g, " ").replace(/ +/g, " ").trim();

export const fmtK = (n: number) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(Math.round(n)));

export const fmtTurn = (totalSeconds: number) => {
	const s = Math.max(0, Math.floor(totalSeconds));
	const m = Math.floor(s / 60);
	const r = s % 60;
	return m > 0 ? `${m}m${String(r).padStart(2, "0")}s` : `${r}s`;
};

const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);

export const formatCwd = (cwd: string, home = process.env.HOME) =>
	home && cwd.startsWith(home) ? `~${cwd.slice(home.length)}` : cwd;

// Keep the tail of a path when space is tight so repo name stays visible.
const fitLeftPath = (pathStr: string, branch: string | undefined, maxW: number): string => {
	if (maxW <= 0) return "";
	const suffix = branch ? ` (${branch})` : "";
	const full = pathStr + suffix;
	if (full.length <= maxW) {
		return branch ? `${FG_MUTED}${pathStr}${FG_DIM} (${branch})${RESET}` : `${FG_MUTED}${pathStr}${RESET}`;
	}
	if (suffix.length + 2 < maxW) {
		const keep = maxW - suffix.length - 1;
		const tail = `…${pathStr.slice(-keep)}`;
		return `${FG_MUTED}${tail}${FG_DIM}${suffix}${RESET}`;
	}
	return `${FG_MUTED}${truncateToWidth(full, maxW, "…")}${RESET}`;
};

export const renderTopRow = (state: FooterState, width: number): string => {
	if (width <= 0) return "";
	const think = state.thinking && state.thinking !== "off" ? cap(state.thinking) : "";
	const rightRaw = think
		? `${BOLD}${FG_PRIMARY}${state.modelLabel}${UNBOLD}${FG_MUTED}  ${think}${RESET}`
		: `${BOLD}${FG_PRIMARY}${state.modelLabel}${UNBOLD}${RESET}`;
	const rightW = visibleWidth(rightRaw);
	if (rightW >= width) return truncateToWidth(rightRaw, width, "…") + RESET;

	const maxLeft = Math.max(0, width - rightW - 2);
	const left = maxLeft >= 6 ? fitLeftPath(formatCwd(state.cwd), state.branch, maxLeft) : "";
	const gap = Math.max(1, width - visibleWidth(left) - rightW);
	return truncateToWidth(left + " ".repeat(gap) + rightRaw, width, "");
};

// Warm amber (#db9e26) -> burnt orange (#d96826) -> crimson (#c23a30) hairline.
export const renderGradientRule = (width: number): string => {
	if (width <= 0) return "";
	const stops: [number, number, number][] = [
		[219, 158, 38],
		[217, 104, 38],
		[194, 58, 48],
	];
	const step = width > 80 ? 2 : 1;
	let out = "";
	for (let i = 0; i < width; i += step) {
		const t = width <= 1 ? 0 : i / (width - 1);
		const seg = t < 0.5 ? 0 : 1;
		const u = seg === 0 ? t * 2 : (t - 0.5) * 2;
		const a = stops[seg], b = stops[seg + 1];
		const r = Math.round(a[0] + (b[0] - a[0]) * u);
		const g = Math.round(a[1] + (b[1] - a[1]) * u);
		const bl = Math.round(a[2] + (b[2] - a[2]) * u);
		const n = Math.min(step, width - i);
		out += `\x1b[38;2;${r};${g};${bl}m${"─".repeat(n)}`;
	}
	return out + RESET;
};

const pill = (inner: string, alert = false) => `${alert ? ALERT_BG : PILL_BG} ${inner} ${RESET}`;

const renderContextPill = (state: FooterState, width: number): string => {
	const win = state.contextWindow;
	const tok = state.contextTokens;
	if (!win || tok == null) return pill(`${FG_MUTED}ctx —`);

	const pct = Math.max(0, Math.min(100, state.contextPercent ?? (tok / win) * 100));
	const barLen = width < 72 ? 6 : 10;
	const filled = Math.round((pct / 100) * barLen);
	const fillColor = pct >= 90 ? FG_RED : pct >= 75 ? FG_AMBER : FG_BAR_OK;
	const pctColor = pct >= 90 ? FG_RED : pct >= 75 ? FG_AMBER : FG_MUTED;
	const bar = `${fillColor}${"█".repeat(filled)}${FG_BAR_TRACK}${"░".repeat(barLen - filled)}`;
	const inner = `${FG_PRIMARY}~${fmtK(tok)}/${fmtK(win)} ${FG_DIM}[${bar}${FG_DIM}] ${pctColor}~${Math.round(pct)}%`;
	return pill(inner);
};

// Keys already rendered as dedicated pills or handled explicitly so we never duplicate them.
const HANDLED_KEYS = new Set(["speed", "halogen", "turn-timer", "prompt-lint", "engine-update", "sidecar"]);

export const buildPills = (state: FooterState, width: number): { primary: string[]; secondary: string[]; fullOnlyCount: number } => {
	const primary: string[] = [renderContextPill(state, width)];
	const secondary: string[] = [];
	let fullOnlyCount = 0;

	// Urgent alerts always surface right after context.
	const lint = state.statuses.get("prompt-lint");
	if (lint) {
		const m = cleanText(lint).match(/(\d+)\s+new finding/i);
		const label = m ? `⚠ ${m[1]} lint (/trim)` : `⚠ ${cleanText(lint)}`;
		primary.push(pill(`${FG_AMBER}${label}`, true));
	}
	const upd = state.statuses.get("engine-update");
	if (upd) primary.push(pill(`${FG_AMBER}${cleanText(upd)}`, true));

	// Cache hit % pill.
	if (state.cacheHitPercent != null && Number.isFinite(state.cacheHitPercent)) {
		primary.push(pill(`${FG_MUTED}⧉ ${FG_PRIMARY}${Math.round(state.cacheHitPercent)}%`));
	}

	// Speed pill: decode + prefill (drops prefill below 90 cols in compact mode).
	const showPf = state.pfTps && (state.full || width >= 90);
	if (state.tps != null && state.tps > 0) {
		const pf = showPf ? `${FG_DIM} · pf ${FG_PRIMARY}${fmtK(state.pfTps!)}/s` : "";
		primary.push(pill(`${FG_MUTED}⚡ ${FG_PRIMARY}${fmtK(state.tps)} t/s${pf}`));
	} else if (showPf) {
		primary.push(pill(`${FG_MUTED}⚡ pf ${FG_PRIMARY}${fmtK(state.pfTps!)}/s`));
	}

	// Task timer pill: live elapsed duration while working, frozen final duration once settled.
	const extTimer = state.statuses.get("turn-timer");
	const settledTurn = state.lastTurn || (extTimer ? cleanText(extTimer).replace(/^⏱\s*/, "") : undefined);
	if (state.turnSeconds != null) {
		primary.push(pill(`${FG_AMBER}⏱ ${fmtTurn(state.turnSeconds)}`));
	} else if (settledTurn) {
		primary.push(pill(`${FG_MUTED}⏱ ${FG_PRIMARY}${settledTurn}`));
	}

	// Halogen KV/queue pill (secondary in compact, always shown in full).
	if (state.halogenKv != null || state.halogenRun || state.halogenWait) {
		const parts = [
			state.halogenKv != null ? `kv ${Math.round(state.halogenKv)}%` : "",
			state.halogenRun ? `${state.halogenRun} run` : "",
			state.halogenWait ? `${state.halogenWait} wait` : "",
		].filter(Boolean);
		if (parts.length) secondary.push(pill(`${FG_MUTED}${parts.join(" · ")}`));
	}

	// Remaining external statuses (e.g. pi-usage), ordered with pi-usage first.
	const extra = [...state.statuses]
		.filter(([k, v]) => v && !HANDLED_KEYS.has(k))
		.sort(([a], [b]) => (a === "pi-usage" ? -1 : b === "pi-usage" ? 1 : a.localeCompare(b)));
	for (const [, raw] of extra) {
		const txt = cleanText(raw).replace(/^⚡\s*/, "");
		if (txt) secondary.push(pill(`${FG_MUTED}${txt}`));
	}

	// Full-only housekeeping pills.
	const fullExtras: string[] = [];
	if (state.inputTokens || state.outputTokens || state.cost) {
		const parts = [
			state.inputTokens ? `↑${fmtK(state.inputTokens)}` : "",
			state.outputTokens ? `↓${fmtK(state.outputTokens)}` : "",
			state.cost ? `$${state.cost.toFixed(2)}` : "",
		].filter(Boolean);
		if (parts.length) fullExtras.push(pill(`${FG_MUTED}${parts.join(" ")}`));
	}
	const sidecar = state.statuses.get("sidecar");
	if (sidecar) fullExtras.push(pill(`${FG_MUTED}${cleanText(sidecar)}`));

	if (state.full) {
		secondary.push(...fullExtras);
	} else {
		fullOnlyCount = fullExtras.length;
	}

	return { primary, secondary, fullOnlyCount };
};

export const renderPillRows = (state: FooterState, width: number): string[] => {
	if (width <= 0) return [""];
	const { primary, secondary, fullOnlyCount } = buildPills(state, width);
	const all = [...primary, ...secondary];

	if (state.full) {
		const rows: string[] = [];
		let cur = "";
		for (const p of all) {
			const next = cur ? `${cur} ${p}` : p;
			if (cur && visibleWidth(next) > width) {
				rows.push(cur);
				cur = p;
			} else {
				cur = next;
			}
		}
		if (cur) rows.push(cur);
		return rows.map((r) => truncateToWidth(r, width, "…") + RESET);
	}

	// Compact mode: single fixed row, priority-fit pills, optional +N (/footer) hint if room.
	const placed: string[] = [];
	let used = 0;
	let dropped = fullOnlyCount;
	for (const p of all) {
		const pw = visibleWidth(p);
		const add = placed.length ? pw + 1 : pw;
		if (used + add <= width) {
			placed.push(p);
			used += add;
		} else {
			dropped++;
		}
	}
	if (dropped > 0) {
		const longHint = pill(`${FG_DIM}+${dropped} (/footer)`);
		const shortHint = pill(`${FG_DIM}+${dropped}`);
		for (const hint of [longHint, shortHint]) {
			const hw = visibleWidth(hint);
			if (used + (placed.length ? 1 : 0) + hw <= width) {
				placed.push(hint);
				break;
			}
		}
	}
	return [truncateToWidth(placed.join(" "), width, "…") + RESET];
};

export const renderCustomFooter = (state: FooterState, width: number): string[] => [
	renderTopRow(state, width),
	renderGradientRule(width),
	...renderPillRows(state, width),
];
