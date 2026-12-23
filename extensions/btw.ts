// btw: `/btw <question>` asks the session's model something on the side, also while the agent works. The question and its
// answer show in the transcript but never enter the conversation. Bare `/btw` cancels the one in flight.
// Cheap because the request is the main run's own transcript (same system prompt, tools, thinking level) plus one message, so
// the engine reuses the cached prefix. On a local engine without a second slot it waits until the run is over: there it would
// stall the run and push out its cache.
import * as piAgent from "@earendil-works/pi-coding-agent"; // namespace import: the tests mock only part of it
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Markdown } from "@earendil-works/pi-tui";
import { isLocalModel, isMain, profile } from "./harness-profile/index.ts";

/** Must this question wait for the run? Cloud models have room; a local engine only with 2+ streams measured by `./harness tune`. */
export const mustWait = (ctx: any): boolean => isLocalModel(ctx.model) && !(isMain(ctx) && (profile().streams ?? 1) >= 2);

/** The session's transcript with its start as it was last sent: image-prune edits old messages per request, not in the session. */
export function transcript(session: any[], sent: any[]): any[] {
	const n = sent.length;
	return n && n <= session.length && sent[n - 1].timestamp === session[n - 1].timestamp ? [...sent, ...session.slice(n)] : session;
}

/** pi drops the tools a `prepareLoadout` hides from each request after extensions saw it. Declaring one of them here would change
 *  the start of the prompt and miss the whole cache (13.6k tokens on Opus with the antigravity bridge installed). */
export function withoutHidden(messages: any[], hidden: string[] = []): any[] {
	if (!hidden.length) return messages;
	return messages.map((m) => {
		if (m.role !== "system") return m;
		const out = { ...m };
		for (const k of ["toolsAdded", "toolsRemoved"]) {
			if (!out[k]) continue;
			out[k] = out[k].filter((t: any) => !hidden.includes(t.name));
			if (!out[k].length) delete out[k];
		}
		return out;
	});
}

const ask = (question: string) =>
	`Side question from the user. Answer it briefly from what you already know, in text only: do not call tools and do not continue the task. A tool result "No result provided" means that call is still running.\n\n${question}`;

export default function btw(pi: ExtensionAPI) {
	if (process.env.PI_SUBAGENT === "1") return;
	let sent: any[] = [];
	let current: AbortController | undefined;

	// already pi's private copy of the messages, so keeping it costs no second one
	pi.on("context_with_system", (event: any) => { sent = event.messages; });
	pi.on("session_shutdown", () => current?.abort());
	pi.registerEntryRenderer("btw", (entry: any) => new Markdown(`**btw: ${entry.data.question}**\n\n${entry.data.answer}`, 1, 1, piAgent.getMarkdownTheme()));

	async function answer(question: string, ctx: any, signal: AbortSignal) {
		if (mustWait(ctx) && !ctx.isIdle()) {
			ctx.ui.setWidget("btw", ["btw: waiting for the run to finish (/btw cancels)"]);
			await ctx.waitForIdle();
			if (signal.aborted) return;
		}
		ctx.ui.setWidget("btw", ["btw: answering (/btw cancels)"]);
		const messages = withoutHidden(transcript(ctx.sessionManager.buildSessionProjection().messages, sent), ctx.getSystemPromptOptions().hiddenTools);
		const level = ctx.thinkingLevel;
		// no sessionId: Anthropic message threads and Codex sockets are keyed by it, and this must not continue the main run's
		const reply: any = await ctx.modelRegistry.streamSimple(
			ctx.model,
			{ messages: piAgent.convertToLlm([...messages, { role: "user", content: [{ type: "text", text: ask(question) }], timestamp: Date.now() }] as any) },
			{ signal, reasoning: level === "off" ? undefined : level },
		).result();
		if (signal.aborted) return;
		if (reply.usage) pi.appendUsage({ kind: "btw", provider: reply.provider, model: reply.model, usage: reply.usage } as any);
		const text = reply.content.filter((b: any) => b.type === "text").map((b: any) => b.text).join("\n").trim();
		if (reply.stopReason === "error" || !text) return ctx.ui.notify(`btw failed: ${reply.errorMessage || "the model gave no answer in text"}`, "error");
		pi.appendEntry("btw", { question, answer: reply.stopReason === "length" ? `${text}\n\n(cut off)` : text });
		if (ctx.mode !== "tui") ctx.ui.notify(`btw: ${text}`, "info"); // other hosts do not draw the entry
	}

	pi.registerCommand("btw", {
		description: "Ask a side question without adding it to the conversation (no text: cancel)",
		handler: async (args: string, ctx: any) => {
			const question = args.trim();
			if (!question) {
				ctx.ui.notify(current ? "btw canceled" : "Usage: /btw <question>", "info");
				current?.abort();
				current = undefined;
				return ctx.ui.setWidget("btw", undefined);
			}
			if (current) return ctx.ui.notify("Still on the last side question; /btw alone cancels it", "warning");
			if (!ctx.model) return ctx.ui.notify("No model selected", "warning");
			const mine = (current = new AbortController());
			// not awaited: the editor stays free while it is answered
			void answer(question, ctx, mine.signal)
				.catch((e) => { if (!mine.signal.aborted) ctx.ui.notify(`btw failed: ${e?.message ?? e}`, "error"); })
				.finally(() => {
					if (current !== mine) return; // canceled, and maybe a newer question owns the row
					current = undefined;
					if (!mine.signal.aborted) ctx.ui.setWidget("btw", undefined);
				})
				.catch(() => {}); // the session was replaced meanwhile: its ui is gone
		},
	});
}
