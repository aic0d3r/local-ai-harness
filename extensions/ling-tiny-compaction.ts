/**
 * Ling-3.0-tiny compaction extension
 *
 * Routes /compact (manual and auto) summarization to Ling-3.0-tiny on the local
 * llama-server at :8090 instead of the session's main model. On this box the
 * 27B main model would prefill the session at ~250 t/s while tiny runs ~2100 t/s,
 * so compaction drops from minutes to seconds. Falls back to default compaction
 * if tiny's provider is missing or the call fails.
 *
 * Install: ./setup.sh (needs extensions/harness-profile/ next to it)
 */

import { convertToLlm, type ExtensionAPI, serializeConversation } from "@earendil-works/pi-coding-agent";
import { isMain, sidecarOn } from "./harness-profile/index.ts";
import { tinySummary } from "./harness-profile/tiny.ts";

export default function (pi: ExtensionAPI) {
	if (!sidecarOn()) return; // opted out (./setup.sh --no-sidecar): the main model does this work
	pi.on("session_before_compact", async (event, ctx) => {
		// local halogen only: the sidecar offload is pointless for cloud models
		if (!isMain(ctx)) return;
		const { preparation, signal, customInstructions } = event;
		const { messagesToSummarize, turnPrefixMessages, tokensBefore, firstKeptEntryId, previousSummary } = preparation;
		const allMessages = [...messagesToSummarize, ...turnPrefixMessages];
		const r = await tinySummary(pi, ctx, {
			c: "compaction",
			start: `Compacting with ling3.0-tiny: ${allMessages.length} messages (~${tokensBefore.toLocaleString()} tokens)...`,
			ours: `You are the context-compaction service for a coding agent. Summarize this session into a handoff document for the next turn. Capture:

1. Project goal and current state (what exists, what works)
2. Every file created/modified with its purpose and key exports/functions
3. Bugs encountered and their resolutions
4. Verification status: which checks passed, which failed
5. Exact next steps for continuation
6. Critical constraints and API details future turns must know

Be precise with names and paths; do not invent anything not present in the session.${previousSummary ? `\n\nPrevious session summary for context:\n${previousSummary}` : ""}`,
			custom: customInstructions, // /compact <text>
			text: serializeConversation(convertToLlm(allMessages)),
			maxTokens: 4096,
			signal,
		});
		return r && { compaction: { summary: r.summary, firstKeptEntryId, tokensBefore, usage: r.usage } };
	});
}
