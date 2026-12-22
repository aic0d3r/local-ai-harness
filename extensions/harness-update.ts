/**
 * harness-update: once-a-day check for a new harness release (vX.Y.Z tag the checkout
 * does not contain), and `/harness-update` to apply it. Never auto-applies: notice only;
 * the command is fast-forward-only, refuses on a dirty tree, and rolls back if the
 * refresh fails. Unreleased master commits are not offered. Repo path comes from the
 * harness-repo marker that setup.sh writes.
 */
import { execFile } from "node:child_process";
import * as fs from "node:fs";
import * as path from "node:path";
import { promisify } from "node:util";
import { type ExtensionAPI, getAgentDir } from "@earendil-works/pi-coding-agent";

const run = promisify(execFile);
const AGENT_DIR = getAgentDir();
// not "harness-update-check": that file holds setup.sh's halogen-update answer (1/0) and this stamp wiped it
const STAMP = path.join(AGENT_DIR, "harness-update-stamp");
const STAR_FLAG = path.join(AGENT_DIR, "harness-star");
const STAR_SESSIONS = path.join(AGENT_DIR, "harness-star-sessions");
const STAR_REPO = "aic0d3r/local-ai-harness";
const DAY = 24 * 3600 * 1000;

const git = (repo: string, ...a: string[]) => run("git", ["-C", repo, ...a], { timeout: 5000 }).then((r) => r.stdout.trim());
const repoPath = () => {
	try { return fs.readFileSync(path.join(AGENT_DIR, "harness-repo"), "utf8").trim() || null; } catch { return null; }
};
// newest release tag this checkout does not contain yet (n = commits it adds), or null
type Release = { tag: string; n: number } | null;
const newRelease = async (repo: string): Promise<Release> => {
	await git(repo, "fetch", "--quiet", "--tags");
	const tag = (await git(repo, "tag", "--list", "v*", "--sort=-v:refname")).split("\n")[0];
	if (!tag) return null;
	const n = Number(await git(repo, "rev-list", "--count", `HEAD..${tag}`));
	return n > 0 ? { tag, n } : null;
};

// Windows installs with setup.ps1 (adopts the running engine). Linux runs `harness refresh`, which re-installs for the
// engine the wizard saved; a bare setup.sh with no terminal would assume halogen and wire its NPU extensions onto any box.
export const installer = (repo: string, platform: string = process.platform, agentDir: string = AGENT_DIR): [string, string[]] => {
	if (platform !== "win32") return ["bash", [path.join(repo, "harness"), "refresh"]];
	const args = ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path.join(repo, "setup.ps1"), "-Yes"];
	try {
		const prof = JSON.parse(fs.readFileSync(path.join(agentDir, "harness-profile.json"), "utf8"));
		// remote Strata/Maya/gufo profiles are saved as engine "custom" with the real provider in prof.provider
		const engine = prof?.engine === "custom" ? prof?.provider : prof?.engine;
		if (["strata", "maya", "gufo"].includes(engine)) {
			args.push("-Engine", engine);
			const models = JSON.parse(fs.readFileSync(path.join(agentDir, "models.json"), "utf8"));
			const raw = models?.providers?.[prof.provider || engine]?.baseUrl;
			if (typeof raw === "string" && raw) args.push("-Url", raw.replace(/\/v1\/?$/, ""));
		}
	} catch {}
	return ["powershell", args];
};

const why = (e: any) => String(e?.stderr || e?.message || e).slice(0, 300);
// surface CLI tools older than the newly pulled tested-versions.json right after /harness-update
const staleToolsNote = async (repo: string): Promise<string> => {
	const script = path.join(repo, "setup", "versions.py");
	if (!fs.existsSync(script)) return "";
	try {
		const { stdout } = await run("python3", [script, "stale", path.join(AGENT_DIR, "mcp.json"), "--cli-only"], { timeout: 4000 });
		const items = stdout.trim().split("\n").filter(Boolean).map((l) => {
			const [tool, have, need] = l.split("\t");
			return tool && have && need ? `${tool} ${have} → ${need}` : "";
		}).filter(Boolean);
		return items.length ? ` Outdated CLI tools: ${items.join(", ")} (run ./harness config or ./setup.sh --install-tools).` : "";
	} catch { return ""; }
};
// ff-only to the release tag + installer; throws on a dirty tree. A failed refresh goes back to the old commit and re-installs it.
const apply = async (repo: string, { tag, n }: { tag: string; n: number }) => {
	if (await git(repo, "status", "--porcelain")) throw new Error(`${repo} has uncommitted changes: commit or stash, then retry`);
	const old = await git(repo, "rev-parse", "HEAD");
	await run("git", ["-C", repo, "merge", "--ff-only", "--quiet", tag], { timeout: 60000 });
	const [cmd, args] = installer(repo);
	try {
		await run(cmd, args, { timeout: 300000 });
	} catch (e) {
		try {
			// --keep, not --hard: the refresh can take minutes, and an edit made meanwhile must not be erased
			await git(repo, "reset", "--keep", "--quiet", old);
		} catch (kept) {
			throw new Error(`refresh failed on ${tag} and the checkout is still on it: not rolled back to ${old.slice(0, 7)}, so your edits stay (${why(kept).split("\n")[0]}). Refresh error: ${why(e)}`);
		}
		await run(cmd, args, { timeout: 300000 }).catch(() => {});
		throw new Error(`refresh failed on ${tag}, rolled back to ${old.slice(0, 7)}: ${why(e)}`);
	}
	const stale = await staleToolsNote(repo);
	return `updated to ${tag} (${n} commit${n > 1 ? "s" : ""}) and refreshed the install. Restart pi to load changed extensions.${stale}`;
};
const fail = (e: any) => `harness-update failed: ${why(e)}`;

// one-time nudge on the 3rd pi session if setup/bench never showed the prompt; shares harness-star with the CLI
const maybeStarNudge = async (ctx: { ui: { notify: (m: string, level: "info" | "error") => void } }) => {
	if (process.env.HARNESS_NO_STAR || process.env.CI) return;
	if (fs.existsSync(STAR_FLAG) && fs.readFileSync(STAR_FLAG, "utf8").trim() !== "later") return;
	let count = 0;
	try { count = Number(fs.readFileSync(STAR_SESSIONS, "utf8").trim()) || 0; } catch { /* first session */ }
	count += 1;
	if (count < 3) {
		try { fs.writeFileSync(STAR_SESSIONS, `${count}\n`); } catch { /* read-only agent dir */ }
		return;
	}
	try {
		await run("gh", ["api", `user/starred/${STAR_REPO}`], { timeout: 3000 });
		fs.writeFileSync(STAR_FLAG, "already\n");
		fs.rmSync(STAR_SESSIONS, { force: true });
		return;
	} catch { /* gh missing, not authed, not starred, or offline */ }
	try {
		fs.writeFileSync(STAR_FLAG, "nudged\n");
		fs.rmSync(STAR_SESSIONS, { force: true });
	} catch { /* ignore */ }
	ctx.ui.notify(`Enjoying local-ai-harness? Star it on GitHub: https://github.com/${STAR_REPO}`, "info");
};

export default function (pi: ExtensionAPI) {
	// a subagent child is a full pi too: N children would fetch, merge and refresh at once, and spend the star nudge unseen
	if (process.env.PI_SUBAGENT === "1") return;
	let updateChecked = false;
	let starChecked = false;
	let notified = false;
	pi.on("session_start", async () => { updateChecked = false; starChecked = false; notified = false; });
	// first prompt only: RPC hosts (Paseo) subscribe per turn and drop notifications emitted during session_start
	pi.on("before_agent_start", async (_e, ctx) => {
		if (updateChecked || !ctx.hasUI) return; // headless runs (print/json) would spend the daily stamp unseen
		updateChecked = true;
		const repo = repoPath();
		if (repo && process.env.HARNESS_NO_UPDATE_CHECK !== "1") { // opt-out: no daily git fetch
			let fresh = false;
			try {
				fresh = Date.now() - fs.statSync(STAMP).mtimeMs < DAY;
			} catch { /* no stamp yet */ }
			if (!fresh) {
				try {
					const rel = await newRelease(repo);
					fs.writeFileSync(STAMP, "");
					if (rel) {
						notified = true;
						// opt-in only: HARNESS_AUTOUPDATE=1 applies instead of just notifying
						if (process.env.HARNESS_AUTOUPDATE !== "1") ctx.ui.notify(`harness ${rel.tag} is out: run /harness-update`, "info");
						else try { ctx.ui.notify(await apply(repo, rel), "info"); } catch (e) { ctx.ui.notify(fail(e), "error"); }
					}
				} catch { /* offline, no upstream, not a repo: stay silent, retry next start */ }
			}
		}
	});
	// star nudge waits for a completed reply so it never delays a prompt and stays inside Paseo's active turn
	pi.on("agent_end", async (e, ctx) => {
		if (starChecked || notified || !ctx.hasUI) return;
		const last = (e as { messages?: { stopReason?: string }[] })?.messages?.at(-1);
		if (last?.stopReason === "error" || last?.stopReason === "aborted") return;
		starChecked = true;
		await maybeStarNudge(ctx);
	});

	pi.registerCommand("harness-update", {
		description: "Update the harness repo to the latest release and refresh the install for your saved engine",
		handler: async (_args, ctx) => {
			const repo = repoPath();
			if (!repo) return ctx.ui.notify("no harness-repo marker: run ./setup.sh once from the repo", "error");
			try {
				const rel = await newRelease(repo);
				ctx.ui.notify(rel ? await apply(repo, rel) : "harness already on the latest release", "info");
			} catch (e) {
				ctx.ui.notify(fail(e), "error");
			}
		},
	});
}
