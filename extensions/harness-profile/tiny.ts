/**
 * The ling-tiny sidecar's summary call, shared by ling-tiny-compaction (/compact) and ling-tiny-branch-summary (/tree).
 * -> { summary, usage }, or undefined on any failure: pi then runs its own summarizer with the main model.
 */
import { uuidv7 } from "@earendil-works/pi-ai";
import { ev, profile } from "./index.ts";

const MODEL = "ling3.0-tiny";
// the sidecar window is 131k tokens (~3.9 chars/tok); an oversized prompt 400s llama.cpp and falls back to the slow main
// model, which is exactly what long sessions must not pay: keep the head and the tail instead
const CAP = 420_000;

/** Does the sidecar answer /health? When not, start its user unit through pi (the unit is installed, not enabled: nothing
 *  starts it at boot) and wait up to 30 s. start=false only looks. -> false when it still does not answer. */
export async function ensureSidecar(pi: any, notify: (m: string, l?: string) => any, start = true): Promise<boolean> {
	const up = async () => { try { return (await fetch(`${profile().sidecarUrl}/health`, { signal: AbortSignal.timeout(2000) })).ok; } catch { return false; } };
	if (await up()) return true;
	if (!start || typeof pi?.exec !== "function") return false;
	notify("Sidecar down, starting ling-tiny.service...", "info");
	try { if ((await pi.exec("systemctl", ["--user", "start", "ling-tiny.service"])).code !== 0) return false; } catch { return false; }
	for (let i = 0; i < 60; i++) { if (await up()) return true; await new Promise((r) => setTimeout(r, 500)); }
	return false;
}

export async function tinySummary(pi: any, ctx: any, o: {
	c: string; // the event's name in harness-events.jsonl, and the word in the notices
	start: string; // the notice once the sidecar is found
	ours: string; // our instructions
	custom?: string; // the user's (/compact <text>, /tree's custom prompt): appended, or in place of ours with replace
	replace?: boolean;
	text: string; // the serialized conversation
	maxTokens: number;
	signal: AbortSignal;
}): Promise<{ summary: string; usage: any } | undefined> {
	const what = o.c.replace("_", " ");
	const model = ctx.modelRegistry.find("llamacpp-tiny", MODEL);
	if (!model) {
		ev({ c: o.c, ok: false, why: "no-provider" });
		ctx.ui.notify(`[${MODEL}] provider not found, using default ${what}`, "warning");
		return;
	}
	// the first use after a reboot finds the unit stopped: start it here too, as the commit tool does
	if (!(await ensureSidecar(pi, (m, l) => ctx.ui.notify(m, l)))) {
		ev({ c: o.c, ok: false, why: "sidecar-down" });
		ctx.ui.notify(`[${MODEL}] sidecar down and could not be started (journalctl --user -u ling-tiny), using default ${what}`, "warning");
		return;
	}
	ctx.ui.notify(o.start, "info");
	const text = o.text.length > CAP ? `${o.text.slice(0, 40_000)}\n[...middle truncated to fit the sidecar window...]\n${o.text.slice(-(CAP - 40_000))}` : o.text;
	const ask = !o.custom ? o.ours : o.replace ? o.custom : `${o.ours}\n\nThe user also asked: ${o.custom}`;
	const t0 = Date.now();
	try {
		const response = await ctx.modelRegistry.complete(
			model,
			{ messages: [{ role: "user", content: [{ type: "text", text: `${ask}\n\n<conversation>\n${text}\n</conversation>` }], timestamp: Date.now() }] },
			{ maxTokens: o.maxTokens, signal: o.signal, cacheRetention: "none", sessionId: uuidv7() },
		);
		const summary = response.content.filter((c: any) => c.type === "text").map((c: any) => c.text).join("\n");
		// complete() reports a failed or cut-off reply in the message rather than throwing: part of a summary is not one
		const bad = response.stopReason === "error" ? String(response.errorMessage || "error") : response.stopReason === "aborted" ? "aborted"
			: response.stopReason === "length" ? "cut off" : summary.trim() ? "" : "empty";
		if (bad) {
			ev({ c: o.c, ok: false, ms: Date.now() - t0, why: bad.slice(0, 120) });
			if (!o.signal.aborted) ctx.ui.notify(`${MODEL} ${what} was ${bad === "cut off" || bad === "empty" ? bad : `no use (${bad})`}, using default`, "warning");
			return;
		}
		ev({ c: o.c, ok: true, ms: Date.now() - t0, tokIn: response.usage?.input, tokOut: response.usage?.output });
		return { summary, usage: response.usage };
	} catch (error) {
		const message = error instanceof Error ? error.message : String(error);
		ev({ c: o.c, ok: false, ms: Date.now() - t0, why: message.slice(0, 120) });
		ctx.ui.notify(`${MODEL} ${what} failed: ${message}, using default`, "error");
	}
}
