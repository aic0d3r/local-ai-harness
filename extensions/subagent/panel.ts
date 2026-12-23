/**
 * One line per running subagent above the editor: name, elapsed time, current tool. Display only, the model never sees it.
 * Redrawn once a second, not per event: 8 streaming children must not each repaint the terminal.
 */
export type Live = { agent: string; task: string; start: number; activity?: string; stop?: () => void };

const live = new Set<Live>();
let ui: any;
let color = false;
let timer: ReturnType<typeof setInterval> | undefined;

const elapsed = (ms: number) => {
	const s = Math.floor(ms / 1000);
	return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m${String(s % 60).padStart(2, "0")}s`;
};

export function lines(agents: Iterable<Live>, now: number, width: number): string[] {
	return [...agents].map((a) => {
		const head = `● ${a.agent} ${elapsed(now - a.start)}  `;
		// child output: control characters must not reach the terminal
		const what = [...(a.activity ?? a.task).replace(/[\s\x00-\x1f\x7f-\x9f]+/g, " ").trim()], room = Math.max(10, width - head.length - 4);
		return head + (what.length > room ? what.slice(0, room - 1).join("") + "…" : what.join(""));
	});
}

/** What an assistant message is about to do: its last tool call, or undefined for a plain reply. */
export function activityOf(message: any): string | undefined {
	const call = Array.isArray(message?.content) ? message.content.findLast((b: any) => b?.type === "toolCall") : undefined;
	if (!call) return;
	const a = call.arguments ?? {};
	return `${call.name} ${String(a.command ?? a.path ?? a.file_path ?? a.pattern ?? a.query ?? a.code ?? "").slice(0, 200)}`;
}

function draw() {
	try {
		const out = lines(live, Date.now(), process.stdout.columns || 80);
		ui?.setWidget("subagents", out.length ? out.map((l) => (color ? ui.theme.fg("muted", l) : l)) : undefined);
	} catch {
		/* the session was replaced under a running child: its ui is gone */
	}
}

/** Where to draw; called at the start of every subagent call. */
export const attach = (ctx: any) => {
	ui = ctx.hasUI ? ctx.ui : undefined;
	color = ctx.mode === "tui";
};

export function track(agent: string, task: string): Live {
	const a: Live = { agent, task, start: Date.now() };
	live.add(a);
	if (!ui) return a;
	draw();
	timer ??= setInterval(draw, 1000);
	(timer as any).unref?.();
	return a;
}

/** `/stop-agent`: end one running subagent; its siblings and the call go on. */
export async function stopAgent(ctx: any) {
	const agents = [...live].filter((a) => a.stop);
	if (!agents.length) return ctx.ui.notify("No subagent is running", "info");
	let pick: Live | undefined = agents[0];
	if (agents.length > 1) {
		const rows = lines(agents, Date.now(), 76).map((l, i) => `${i + 1}. ${l.slice(2)}`); // numbered: two scouts can look the same
		pick = agents[rows.indexOf(await ctx.ui.select("Stop which subagent?", rows))];
	}
	if (!pick) return;
	if (!live.has(pick)) return ctx.ui.notify(`${pick.agent} had already finished`, "info");
	pick.stop?.();
	ctx.ui.notify(`Stopping ${pick.agent}`, "info");
}

export function untrack(a: Live) {
	live.delete(a);
	if (!live.size) {
		clearInterval(timer);
		timer = undefined;
	}
	draw();
}
