// turn-timer: per-turn elapsed wall time in the footer. pi has no built-in
// turn duration display (opencode does) - this closes that gap.
// Shows a ticking clock while the agent works, then freezes the final duration.
// A run of HARNESS_NOTIFY_SECS (default 30, 0 = off) or longer also ends with a desktop notification,
// and so does a question the agent has been waiting on for 10 s; that one stays up until it is answered.

/** The terminal's own notification, for ssh, macOS and a Linux without notify-send: OSC 99 on kitty (only while its window is
 *  unfocused), OSC 777 on Ghostty, WezTerm, foot. Not the first choice: Ghostty takes it down after 3 s, tmux swallows it. */
export function notification(body: string, kitty: boolean): string {
	const b = body.replace(/[\x00-\x1f\x7f-\x9f;]/g, " "); // a folder name must not end the sequence early
	return kitty ? `\x1b]99;o=unfocused;pi: ${b}\x1b\\` : `\x1b]777;notify;pi;${b}\x07`;
}

const WAITING_MS = 10_000; // answered sooner, you were there: no notification (also for pickers you opened yourself)
const minSecs = () => Number(process.env.HARNESS_NOTIFY_SECS ?? 30);
/** -> the desktop notification's id, when there is one to close. `stay`: on screen until closed. */
async function notify(pi: any, what: string, stay = false): Promise<string | undefined> {
	const body = `${what} (${process.cwd().split(/[\\/]/).pop()})`;
	if (process.platform === "linux" && !process.env.SSH_CONNECTION) {
		try {
			const r = await pi.exec("notify-send", ["-p", "-a", "pi", "-u", stay ? "critical" : "normal", "--", "pi", body], { timeout: 5000 });
			if (r.code === 0) return r.stdout.trim();
		} catch { /* not installed, or no desktop */ }
	}
	process.stdout.write(notification(body, !!process.env.KITTY_WINDOW_ID));
}

export default function turnTimer(pi: import("@earendil-works/pi-coding-agent").ExtensionAPI) {
	let start: number | null = null;
	let last: string | null = null;
	let iv: ReturnType<typeof setInterval> | null = null;
	let waiting: ReturnType<typeof setTimeout> | undefined;
	let popup: Promise<string | undefined> | undefined;
	const answered = async () => {
		clearTimeout(waiting);
		const p = popup;
		popup = undefined;
		const id = await p; // it may still be on its way up
		if (id) await pi.exec("gdbus", ["call", "--session", "--dest", "org.freedesktop.Notifications", "--object-path", "/org/freedesktop/Notifications", "--method", "org.freedesktop.Notifications.CloseNotification", id], { timeout: 5000 }).catch(() => {});
	};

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

	pi.on("ui_prompt_start", (_event, ctx) => {
		clearTimeout(waiting);
		// tui only, here and below: RPC hosts such as Paseo have their own notifications, and stdout is the protocol there
		if (ctx.mode !== "tui" || start === null || !(minSecs() > 0)) return;
		waiting = setTimeout(() => { popup = notify(pi, "Waiting for your answer", true); }, WAITING_MS);
		(waiting as any).unref?.();
	});
	pi.on("ui_prompt_end", answered);

	pi.on("session_shutdown", async () => {
		if (iv) {
			clearInterval(iv);
			iv = null;
		}
		await answered();
	});

	pi.on("before_agent_start", async () => {
		start = Date.now();
	});

	// agent_settled, not agent_end: retries/compaction can continue after agent_end (pi >= 1.1 adds `aborted`)
	pi.on("agent_settled", async (event: any, ctx) => {
		const secs = start === null ? 0 : Math.round((Date.now() - start) / 1000);
		if (start !== null) last = fmt(secs);
		start = null;
		if (ctx.mode === "tui" && !event?.aborted && minSecs() > 0 && secs >= minSecs()) void notify(pi, `Done in ${last}`);
		if (last) ctx.ui.setStatus("turn-timer", ctx.ui.theme.fg("muted", `\u23f1 ${last}${event?.aborted ? " (aborted)" : ""}`));
	});
}
