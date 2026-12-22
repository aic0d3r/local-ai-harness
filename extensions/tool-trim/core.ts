// Pure helpers for tool-trim. Rules: never touch short output, never drop the head or the tail
// (errors and final results live there), and the full text is always recoverable from a file.

const ANSI = /\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g;
const maxChars = (() => {
	const v = Number(process.env.TOOL_TRIM_MAX_CHARS);
	return Number.isFinite(v) && v >= 2_000 ? v : 16_000;
})();
export const LIMITS = { chars: maxChars, lines: 400, head: 60, tail: 140, lineChars: 2_000 };

export function clean(text: string): string {
	// carriage-return progress bars: keep only the last frame of each line
	const noCr = text.replace(ANSI, "").split("\n").map((l) => (l.includes("\r") ? l.split("\r").filter(Boolean).pop() ?? "" : l));
	const out: string[] = [];
	for (let i = 0; i < noCr.length; ) {
		let j = i;
		while (j + 1 < noCr.length && noCr[j + 1] === noCr[i]) j++;
		const n = j - i + 1;
		out.push(noCr[i]);
		if (n >= 3) out.push(`[previous line repeated ${n - 1} more times]`);
		else for (let k = 1; k < n; k++) out.push(noCr[i]);
		i = j + 1;
	}
	return out.join("\n");
}

/** Returns the text to show, plus whether the middle was cut (caller must save the original then). */
export function trim(text: string, savedTo: string): { text: string; cut: boolean } {
	let lineCut = false; // a cut line needs the saved original as much as cut middle lines do
	const lines = clean(text).split("\n").map((l) => (l.length > LIMITS.lineChars ? (lineCut = true, `${l.slice(0, LIMITS.lineChars)} [line cut, ${l.length} chars; full original output: ${savedTo}]`) : l));
	const joined = lines.join("\n");
	if (lines.length <= LIMITS.lines && joined.length <= LIMITS.chars) return { text: joined, cut: lineCut };
	const markerFor = (omitted: number) =>
		`[tool-trim: ${omitted} middle lines omitted of ${lines.length}; full output: ${savedTo} (grep -n PATTERN ${savedTo} or sed -n 'START,ENDp' ${savedTo})]`;
	// Start from the head/tail limits and shrink until lines plus the marker fit the character limit too.
	let h = Math.min(LIMITS.head, lines.length);
	let t = Math.min(LIMITS.tail, lines.length - h);
	if (h + t >= lines.length) {
		h = Math.max(1, Math.min(h, Math.ceil(lines.length / 2)));
		t = Math.min(lines.length - h, Math.ceil(lines.length / 2));
	}
	const size = (a: number, b: number) => lines.slice(0, a).join("\n").length + (a && b ? 1 : 0) + (b ? lines.slice(lines.length - b).join("\n").length : 0);
	const reserve = markerFor(lines.length).length + 1;
	while (h + t > 1 && size(h, t) > LIMITS.chars - reserve) {
		if (h >= t && h > 1) h--;
		else if (t > 1) t--;
		else if (h > 1) h--;
		else t--;
	}
	const omitted = lines.length - h - t;
	if (omitted <= 0) return { text: joined.slice(0, LIMITS.chars) + ` [cut; full original output: ${savedTo}]`, cut: true };
	return { text: [...lines.slice(0, h), markerFor(omitted), ...lines.slice(lines.length - t)].join("\n"), cut: true };
}

// Commands whose output the agent already bounded itself, or that read a saved full output back.
export const BOUNDED = /\|\s*(head|tail)\b|^\s*(head|tail)\b|^\s*sed\s+-n\b|pi-out\//;

/** Head+tail trim for unbounded `read` calls that exceed `maxChars` (file is already on disk, so no copy needed). */
export function trimRead(text: string, maxChars: number, filePath: string): { text: string; cut: boolean } {
	if (maxChars < 2_000 || text.length <= maxChars) return { text, cut: false };
	const lines = text.split("\n");
	const markerFor = (omitted: number) =>
		`[tool-trim: ${omitted} middle lines omitted of ${lines.length} from ${filePath}; use read with offset/limit to view specific sections]`;
	const reserve = markerFor(lines.length).length + 2;
	const budget = maxChars - reserve;
	if (lines.length <= 2 || budget < 200) {
		const half = Math.max(100, Math.floor(budget / 2));
		return {
			text: `${text.slice(0, half)}\n[tool-trim: truncated ${text.length} chars from ${filePath}; use read with offset/limit]\n${text.slice(-half)}`,
			cut: true,
		};
	}
	const headBudget = Math.floor(budget * 0.4);
	const tailBudget = budget - headBudget;
	let h = 0;
	let hLen = 0;
	while (h < lines.length && hLen + lines[h].length + 1 <= headBudget) {
		hLen += lines[h].length + 1;
		h++;
	}
	let t = 0;
	let tLen = 0;
	while (t < lines.length - h && tLen + lines[lines.length - 1 - t].length + 1 <= tailBudget) {
		tLen += lines[lines.length - 1 - t].length + 1;
		t++;
	}
	const omitted = lines.length - h - t;
	if (omitted <= 0) {
		const half = Math.max(100, Math.floor(budget / 2));
		return {
			text: `${text.slice(0, half)}\n[tool-trim: truncated ${text.length} chars from ${filePath}; use read with offset/limit]\n${text.slice(-half)}`,
			cut: true,
		};
	}
	return {
		text: [...lines.slice(0, h), markerFor(omitted), ...lines.slice(lines.length - t)].join("\n"),
		cut: true,
	};
}
