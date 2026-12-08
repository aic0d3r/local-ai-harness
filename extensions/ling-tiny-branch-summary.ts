/**
 * Ling-3.0-tiny branch-summary extension
 *
 * Hooks session_before_tree: when navigating branches with /tree, summarize
 * the entries being abandoned (entriesToSummarize) with Ling-3.0-tiny instead
 * of the main model. Same economics as compaction: prefill-shaped job.
 * Falls back to pi's default branch summarization on any failure.
 */

import { convertToLlm, type ExtensionAPI, serializeConversation } from "@earendil-works/pi-coding-agent";
import { isMain, sidecarOn } from "./harness-profile/index.ts";
import { tinySummary } from "./harness-profile/tiny.ts";

export default function (pi: ExtensionAPI) {
	if (!sidecarOn()) return; // opted out (./setup.sh --no-sidecar): the main model does this work
	pi.on("session_before_tree", async (event, ctx) => {
		// local halogen only: the sidecar offload is pointless for cloud models
		if (!isMain(ctx)) return;
		const { preparation, signal } = event;
		const { entriesToSummarize, oldLeafId, targetId, userWantsSummary, customInstructions, replaceInstructions } = preparation;
		// pi fires this on every /tree move and uses a summary only when the user asked for one
		if (!userWantsSummary || !entriesToSummarize?.length) return;
		const byId = new Map((ctx.sessionManager.getEntries() as any[]).map((x: any) => [x.id, x]));
		const messages = entriesToSummarize.map((s: any) => (byId.get(s.id) ?? s).message).filter(Boolean); // stubs come content-stripped
		const r = await tinySummary(pi, ctx, {
			c: "branch_summary",
			start: `Branch summary with ling3.0-tiny: ${entriesToSummarize.length} entries...`,
			ours: `You are the branch-summarization service for a coding agent. The user is navigating back to an earlier point in the session (${targetId}), abandoning the branch that ended at ${oldLeafId}. Summarize what was attempted in the abandoned branch so future turns keep the context without re-reading it. Capture:

1. What the branch was trying to do
2. What was actually changed (files, commands, results)
3. Why it is being abandoned or left (failed, superseded, unfinished)
4. Anything a future session should NOT redo

Be precise with names and paths; do not invent anything not present.`,
			custom: customInstructions,
			replace: replaceInstructions,
			text: serializeConversation(convertToLlm(messages)), // tool results capped at 2000 chars, as pi's own summaries do
			maxTokens: 3072,
			signal,
		});
		return r && { summary: r };
	});
}
