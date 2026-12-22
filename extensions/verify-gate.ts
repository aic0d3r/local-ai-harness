// verify-gate: in headless runs (pi -p, subagents), when the agent changed source code after its last test or build
// run and is about to finish, ask once to run a check first. Interactive sessions skip it (the user is there), and
// so does a run that already verified, so it costs nothing on the fast path. A lighter cousin of harbor-mode's
// finish gate: no requirement checklist or file review, only "you never ran your change".
// Off switch: VERIFY_GATE_DISABLED=1.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { editedPath } from "./harness-profile/index.ts";

export const VERIFY_MESSAGE =
	"You changed code after your last test or build run. Before you finish, run the relevant tests (or a quick check of the change) and fix any failure. Then finish with a short summary.";

const SRC = /\.(go|py|ts|tsx|js|jsx|mjs|cjs|rs|c|h|cc|cpp|hpp|java|kt|swift|rb|php|cs|scala|lua|sh|zig|vue|svelte)$/i;
// shortcut: a command-name heuristic; an unusual test runner leaves the gate armed (one extra check), add it here when seen.
const CHECK =
	/\b(pytest|unittest|tox|nox|npm (run )?(test|build)|pnpm (run )?(test|build)|yarn (test|build)|bun (test|run build)|vitest|jest|mocha|go (test|build|vet)|cargo (test|build|check)|make\b|ctest|mvn|gradle|tsc\b|mypy|ruff check|python3? -c|python3? [^|;&]*\.py|node [^|;&]*\.(m?js)|bash -n|zig (build|test))/;

/** Tracks whether source changed since the last test/build command. */
export class VerifyTracker {
	dirty = false;
	observe(toolName: string, input: any): void {
		const file = editedPath(toolName, input);
		if (file !== undefined && SRC.test(file)) this.dirty = true;
		else if (toolName === "bash" && CHECK.test(String(input?.command ?? ""))) this.dirty = false;
	}
}

export default function verifyGate(pi: ExtensionAPI) {
	if (process.env.VERIFY_GATE_DISABLED === "1") return;
	const tracker = new VerifyTracker();
	// Once per process: a headless run is one task, and the continuation this gate asks for starts a new agent run,
	// so resetting on agent_start would re-fire it forever.
	let fired = false;
	pi.on("tool_result", (event: any) => {
		tracker.observe(String(event.toolName ?? ""), event.input); // calls made from codemode scripts count too
	});
	pi.on("agent_before_settle", (event: any, ctx: any) => {
		if (ctx?.hasUI || fired || !tracker.dirty || event.outcome !== "completed") return;
		fired = true;
		return {
			entries: [{ type: "custom_message", customType: "verify-gate", content: VERIFY_MESSAGE, display: true }],
			continue: true,
		};
	});
}
