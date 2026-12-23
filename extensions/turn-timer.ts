// turn-timer: per-turn elapsed wall time in the footer. pi has no built-in
// turn duration display (opencode does) - this closes that gap.
// Shows a ticking clock while the agent works, then freezes the final duration.
// A run of HARNESS_NOTIFY_SECS (default 30, 0 = off) or longer also ends with a desktop notification.

/** The terminal's own notification: OSC 99 on kitty (only while its window is unfocused), OSC 777 on Ghostty, WezTerm, foot.
 *  shortcut: nothing shows inside tmux, wrap it in tmux passthrough when somebody asks. */
export function notification(body: string, kitty: boolean): string {
	const b = body.replace(/[\x00-\x1f\x7f-\x9f;]/g, " "); // a folder name must not end the sequence early
	return kitty ? `\x1b]99;o=unfocused;pi: ${b}\x1b\\` : `\x1b]777;notify;pi;${b}\x07`;
}

export default function turnTimer(pi: import("@earendil-works/pi-coding-agent").ExtensionAPI) {
	let start: number | null = null;
	let last: string | null = null;
	let iv: ReturnType<typeof setInterval> | null = null;

	const fmt = (s: number) => {
		const m = Math.floor(s / 60);
		const r = s % 60;
		return m > 0 ? `${m}m${String(r).padStart(2, "0")}s` : `${r}s`;
	};

	pi.on("session_start", async (_event, ctx) => {
		if (iv) clearInterval(iv);
		// unref: the 1s tick must not keep the process alive after the agent loop
		// ends (pi -p hung indefinitely at exit without this)
		iv = setInterval(() => {
			if (start !== null) {
				last = fmt(Math.round((Date.now() - start) / 1000));
				ctx.ui.setStatus("turn-timer", ctx.ui.theme.fg("muted", `\u23f1 ${last}`));
			}
		}, 1000);
		(iv as any).unref?.();
	});

	pi.on("session_shutdown", async () => {
		if (iv) {
			clearInterval(iv);
			iv = null;
		}
	});

	pi.on("before_agent_start", async () => {
		start = Date.now();
	});

	// agent_settled, not agent_end: retries/compaction can continue after agent_end (pi >= 1.1 adds `aborted`)
	pi.on("agent_settled", async (event: any, ctx) => {
		const secs = start === null ? 0 : Math.round((Date.now() - start) / 1000);
		if (start !== null) last = fmt(secs);
		start = null;
		const min = Number(process.env.HARNESS_NOTIFY_SECS ?? 30);
		// tui only: in RPC mode stdout is the protocol
		if (ctx.mode === "tui" && !event?.aborted && min > 0 && secs >= min)
			process.stdout.write(notification(`Done in ${last} (${process.cwd().split(/[\\/]/).pop()})`, !!process.env.KITTY_WINDOW_ID));
		if (last) ctx.ui.setStatus("turn-timer", ctx.ui.theme.fg("muted", `\u23f1 ${last}${event?.aborted ? " (aborted)" : ""}`));
	});
}
