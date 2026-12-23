// todo: the agent's plan, pinned above the editor and ticked off as it works. `/todos` hides or shows it.
// Kept cheap on purpose: one small declaration, one-line results, no prompt injection, nothing registered in headless runs
// (nobody would see it), and the closing update ends the run instead of paying for one more model reply.
// State lives in the tool results' `details` (never sent to the model), so /tree, /fork and resume restore the right list.
// Off switch: TODO_DISABLED=1.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export type Item = { text: string; done: boolean };
const SHOWN = 4; // open items in the panel
const FINAL_TEXT = 80; // characters that make the text beside the last update a closing summary, not "marking it done"

/** The list after one call. Throws, changing nothing, on a number that is not in the list. */
export function apply(list: Item[], items?: string[], done: number[] = []): Item[] {
	const kept = new Set(list.filter((i) => i.done).map((i) => i.text)); // a re-plan keeps what was finished
	const next = items ? items.map((text) => ({ text, done: kept.has(text) })) : list.map((i) => ({ ...i }));
	for (const n of done) {
		if (!next[n - 1]) throw new Error(`No item ${n}: the list has ${next.length}.`);
		next[n - 1].done = true;
	}
	return next;
}

const openItems = (list: Item[]) => list.flatMap((i, n) => (i.done ? [] : [`${n + 1}. ${i.text}`]));

export function summary(list: Item[]): string {
	const open = openItems(list);
	return `${list.length - open.length}/${list.length} done.${open.length ? ` Next: ${open[0]}` : ""}`;
}

/** Panel lines: a count, the last finished item, the current one and a few after it. */
export function panel(list: Item[], width: number, fg = (_color: string, s: string) => s): string[] {
	const cut = (s: string) => {
		const c = [...s.replace(/[\s\x00-\x1f\x7f-\x9f]+/g, " ")], w = Math.max(10, width - 6);
		return c.length > w ? c.slice(0, w - 1).join("") + "…" : c.join("");
	};
	const open = list.filter((i) => !i.done), last = list.findLast((i) => i.done);
	return [
		fg("muted", `Todo ${list.length - open.length}/${list.length}`),
		...(last ? [fg("dim", `✓ ${cut(last.text)}`)] : []),
		...open.slice(0, SHOWN).map((i, n) => (n ? fg("muted", `○ ${cut(i.text)}`) : fg("accent", `▸ ${cut(i.text)}`))),
		...(open.length > SHOWN ? [fg("dim", `  +${open.length - SHOWN} more`)] : []),
	];
}

const textOf = (m: any): string =>
	Array.isArray(m?.content) ? m.content.filter((b: any) => b?.type === "text").map((b: any) => b.text).join("").trim() : "";

export default function todo(pi: ExtensionAPI) {
	if (process.env.TODO_DISABLED === "1" || process.env.PI_SUBAGENT === "1") return;
	let list: Item[] = [], hidden = false;
	let used = false, reminded = false; // since the user's last prompt
	let lastText = "";

	const draw = (ctx: any) => {
		const color = ctx.mode === "tui" ? (c: any, s: string) => ctx.ui.theme.fg(c, s) : undefined; // RPC hosts get plain text
		ctx.ui.setWidget("todo", hidden || !list.length ? undefined : panel(list, process.stdout.columns || 80, color));
	};
	const restore = (ctx: any) => {
		list = [];
		for (const e of ctx.sessionManager.getBranch()) {
			const m = e.type === "message" ? e.message : undefined;
			if (m?.role === "toolResult" && m.toolName === "todo" && Array.isArray(m.details?.items)) list = m.details.items;
		}
		if (list.every((i) => i.done)) list = [];
		draw(ctx);
	};

	pi.on("session_start", (_event: any, ctx: any) => {
		if (!ctx.hasUI) return;
		pi.registerTool({
			name: "todo",
			label: "Todo",
			exposure: "model-only", // a call from a codemode script leaves no tool result to restore the list from
			description:
				"Plan the user sees, only for tasks of 3+ steps. Call it beside your next real tool call, never alone. Send the last `done` in the same response as your final summary. No arguments: show the list.",
			parameters: {
				type: "object",
				properties: {
					items: { type: "array", items: { type: "string" }, description: "short steps in order; replaces the list" },
					done: { type: "array", items: { type: "integer" }, description: "finished item numbers, from 1" },
				},
			} as any,
			// the panel has the items: one short row in the transcript instead of the raw arguments
			renderCall: (a: any, theme: any) => ({
				render: (w: number) => [theme.fg("toolTitle", (a?.items ? `todo: plan of ${a.items.length}` : a?.done ? `todo: done ${a.done}` : "todo").slice(0, w))],
				invalidate() {},
			}),
			async execute(_id: string, p: any, _signal: any, _onUpdate: any, c: any) {
				list = apply(list, p.items, p.done);
				used = true;
				draw(c);
				const finished = list.length > 0 && list.every((i) => i.done);
				return {
					content: [{ type: "text", text: p.items || p.done ? summary(list) : openItems(list).join("\n") || "Nothing open." }],
					details: { items: list },
					// pi skips the follow-up model call only when no other tool ran beside this one
					...(finished && p.done && lastText.length >= FINAL_TEXT ? { terminate: true } : {}),
				};
			},
		} as any);
		restore(ctx);
	});
	pi.on("session_tree", (_event: any, ctx: any) => { if (ctx.hasUI) restore(ctx); });
	pi.on("before_agent_start", () => { used = reminded = false; });
	pi.on("message_end", (event: any) => { if (event.message?.role === "assistant") lastText = textOf(event.message); });

	// One reminder per prompt, and only when this run worked from the list: a stale list must not cost a request on every
	// later prompt. A reply that ends with a question is waiting for the user.
	pi.on("agent_before_settle", (event: any, ctx: any) => {
		const open = openItems(list);
		if (!ctx.hasUI || !used || reminded || !open.length || event.outcome !== "completed" || lastText.endsWith("?")) return;
		reminded = true;
		return {
			entries: [...(event.entries ?? []), {
				type: "custom_message", customType: "todo", display: false,
				content: `Still open in todo: ${open.join("; ")}. Finish them, or mark them done if they are. If you are blocked, say why and stop.`,
			}],
			continue: true,
		} as any;
	});
	pi.on("agent_settled", (_event: any, ctx: any) => {
		if (ctx.hasUI && list.length && list.every((i) => i.done)) { list = []; draw(ctx); }
	});

	pi.registerCommand("todos", {
		description: "Hide or show the agent's todo list",
		handler: async (_args: string, ctx: any) => {
			hidden = !hidden;
			draw(ctx);
			ctx.ui.notify(hidden ? "Todo list hidden" : list.length ? "Todo list shown" : "No open todos", "info");
		},
	});
}
