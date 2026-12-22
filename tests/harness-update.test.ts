// run: bun test tests/   (temp origin + clone; no network, no real harness touched)
import { expect, mock, test } from "bun:test";
import { execFileSync } from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "hu-"));
const agent = path.join(tmp, "agent");
const origin = path.join(tmp, "origin.git");
const work = path.join(tmp, "work");
const clone = path.join(tmp, "clone");
fs.mkdirSync(agent);
const sh = (cwd: string, ...a: string[]) => execFileSync("git", a, { cwd, stdio: "pipe" }).toString();
const commit = (msg: string) => {
	fs.writeFileSync(path.join(work, "f"), msg);
	sh(work, "add", "-A");
	sh(work, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", msg);
	sh(work, "push", "-q", "origin", "HEAD");
};
const release = (msg: string, tag: string) => {
	commit(msg);
	sh(work, "tag", tag);
	sh(work, "push", "-q", "origin", tag);
};
sh(tmp, "init", "-q", "--bare", "-b", "main", origin);
sh(tmp, "clone", "-q", origin, work);
// stands in for `harness refresh`: fails on the "bad" release, so the rollback has something to undo.
// <tmp>/edit names a tracked file to change (once) while it runs, as a user with the repo open would
fs.writeFileSync(path.join(work, "harness"), "#!/bin/sh\nd=\"$(dirname \"$0\")\"; touch \"$d/setup-ran\"\n[ -f \"$d/../edit\" ] && { printf '\\nmine\\n' >> \"$d/$(cat \"$d/../edit\")\"; rm \"$d/../edit\"; }\n! grep -qx bad \"$d/f\"\n");
fs.writeFileSync(path.join(work, "notes"), "n\n");
release("one", "v1.0.0");
sh(tmp, "clone", "-q", origin, clone);
fs.writeFileSync(path.join(agent, "harness-repo"), clone + "\n");
fs.writeFileSync(path.join(agent, "harness-star"), "already\n"); // keep update tests isolated; star nudge tested below

mock.module("@earendil-works/pi-coding-agent", () => ({ getAgentDir: () => agent }));
const { default: ext } = await import("../extensions/harness-update.ts");

const handlers: Record<string, any> = {};
const cmds: Record<string, any> = {};
ext({ on: (n: string, h: any) => (handlers[n] = h), registerCommand: (n: string, o: any) => (cmds[n] = o.handler) } as any);
const notes: string[] = [];
const ctx = { hasUI: true, ui: { notify: (m: string) => notes.push(m) } };
const stamp = path.join(agent, "harness-update-stamp");
const start = async (c: any = ctx) => {
	await handlers.session_start({}, c);
	await handlers.before_agent_start({}, c);
};

test("session_start alone skips checks so RPC hosts do not drop notifications", async () => {
	fs.rmSync(stamp, { force: true });
	notes.length = 0;
	await handlers.session_start({}, ctx);
	expect(notes).toEqual([]);
	expect(fs.existsSync(stamp)).toBe(false);
});

test("headless run (hasUI: false) skips update check without writing stamp", async () => {
	fs.rmSync(stamp, { force: true });
	notes.length = 0;
	await start({ ...ctx, hasUI: false });
	expect(notes).toEqual([]);
	expect(fs.existsSync(stamp)).toBe(false);
});

test("quiet when up to date, writes stamp", async () => {
	await start();
	expect(notes).toEqual([]);
	expect(fs.existsSync(stamp)).toBe(true);
});

test("unreleased master commits are not offered", async () => {
	commit("wip");
	fs.utimesSync(stamp, 0, 0);
	await start();
	expect(notes).toEqual([]);
});

test("notice when a new release is out (stamp stale), no pull", async () => {
	release("two", "v1.1.0");
	fs.utimesSync(stamp, 0, 0);
	await start();
	expect(notes.at(-1)).toContain("harness v1.1.0 is out");
	expect(fs.existsSync(path.join(clone, "setup-ran"))).toBe(false);
});

test("fresh stamp skips the check", async () => {
	notes.length = 0;
	await start();
	expect(notes).toEqual([]);
});

test("dirty tree refuses", async () => {
	fs.writeFileSync(path.join(clone, "dirty"), "x");
	await cmds["harness-update"]("", ctx);
	expect(notes.at(-1)).toContain("uncommitted");
	fs.rmSync(path.join(clone, "dirty"));
});

test("command fast-forwards to the tag and runs `harness refresh`", async () => {
	await cmds["harness-update"]("", ctx);
	expect(notes.at(-1)).toContain("updated to v1.1.0 (2 commits)");
	expect(fs.readFileSync(path.join(clone, "f"), "utf8")).toBe("two");
	expect(fs.existsSync(path.join(clone, "setup-ran"))).toBe(true);
	fs.rmSync(path.join(clone, "setup-ran"));
	await cmds["harness-update"]("", ctx);
	expect(notes.at(-1)).toContain("latest release");
});

test("failed refresh rolls back to the old commit and re-installs it", async () => {
	const before = sh(clone, "rev-parse", "HEAD");
	release("bad", "v1.2.0");
	await cmds["harness-update"]("", ctx);
	expect(notes.at(-1)).toContain("refresh failed on v1.2.0, rolled back to");
	expect(sh(clone, "rev-parse", "HEAD")).toBe(before);
	expect(fs.readFileSync(path.join(clone, "f"), "utf8")).toBe("two");
	fs.rmSync(path.join(clone, "setup-ran"));
	expect(sh(clone, "status", "--porcelain")).toBe("");
});

test("an edit made while the refresh ran survives the rollback", async () => {
	const before = sh(clone, "rev-parse", "HEAD");
	const edit = path.join(tmp, "edit");
	// a file the release leaves alone: rolled back around the edit
	fs.writeFileSync(edit, "notes");
	await cmds["harness-update"]("", ctx);
	expect(notes.at(-1)).toContain("refresh failed on v1.2.0, rolled back to");
	expect(sh(clone, "rev-parse", "HEAD")).toBe(before);
	expect(fs.readFileSync(path.join(clone, "notes"), "utf8")).toContain("mine");
	sh(clone, "checkout", "-q", "notes");
	fs.rmSync(path.join(clone, "setup-ran"));
	// a file the release changed: nothing to roll back around, so it stays where it is and says so
	fs.writeFileSync(edit, "f");
	await cmds["harness-update"]("", ctx);
	expect(notes.at(-1)).toContain("refresh failed on v1.2.0 and the checkout is still on it: not rolled back");
	expect(sh(clone, "rev-parse", "HEAD")).not.toBe(before);
	expect(fs.readFileSync(path.join(clone, "f"), "utf8")).toContain("mine");
	fs.rmSync(path.join(clone, "setup-ran"));
	sh(clone, "reset", "-q", "--hard", before.trim()); // the temp clone, for the tests below
});

test("HARNESS_AUTOUPDATE=1 applies at startup", async () => {
	release("three", "v1.3.0");
	fs.utimesSync(stamp, 0, 0);
	process.env.HARNESS_AUTOUPDATE = "1";
	await start();
	delete process.env.HARNESS_AUTOUPDATE;
	expect(notes.at(-1)).toContain("updated to v1.3.0");
	expect(fs.readFileSync(path.join(clone, "f"), "utf8")).toBe("three");
});

test("HARNESS_NO_UPDATE_CHECK=1: no daily fetch, no stamp", async () => {
	fs.rmSync(stamp, { force: true });
	notes.length = 0;
	process.env.HARNESS_NO_UPDATE_CHECK = "1";
	await start();
	delete process.env.HARNESS_NO_UPDATE_CHECK;
	expect(notes).toEqual([]);
	expect(fs.existsSync(stamp)).toBe(false);
});

test("Windows re-installs with setup.ps1 -Yes (preserving engine/url), everything else with `harness refresh`", async () => {
	const { installer } = await import("../extensions/harness-update.ts");
	expect(installer("/r", "linux")).toEqual(["bash", [path.join("/r", "harness"), "refresh"]]);
	const [cmd, args] = installer("/r", "win32");
	expect(cmd).toBe("powershell");
	expect(args.slice(-3)).toEqual(["-File", path.join("/r", "setup.ps1"), "-Yes"]);

	const winAgent = fs.mkdtempSync(path.join(tmp, "win-agent-"));
	fs.writeFileSync(path.join(winAgent, "harness-profile.json"), JSON.stringify({ engine: "gufo", provider: "gufo" }));
	fs.writeFileSync(path.join(winAgent, "models.json"), JSON.stringify({ providers: { gufo: { baseUrl: "http://192.168.1.20:8080/v1" } } }));
	const [, savedArgs] = installer("/r", "win32", winAgent);
	expect(savedArgs).toContain("-Yes");
	expect(savedArgs).toContain("-Engine");
	expect(savedArgs[savedArgs.indexOf("-Engine") + 1]).toBe("gufo");
	expect(savedArgs[savedArgs.indexOf("-Url") + 1]).toBe("http://192.168.1.20:8080");

	const mayaAgent = fs.mkdtempSync(path.join(tmp, "win-maya-"));
	fs.writeFileSync(path.join(mayaAgent, "harness-profile.json"), JSON.stringify({ engine: "maya", provider: "maya" }));
	fs.writeFileSync(path.join(mayaAgent, "models.json"), JSON.stringify({ providers: { maya: { baseUrl: "http://10.0.0.5:8080/v1" } } }));
	const [, mayaArgs] = installer("/r", "win32", mayaAgent);
	expect(mayaArgs[mayaArgs.indexOf("-Engine") + 1]).toBe("maya");
	expect(mayaArgs[mayaArgs.indexOf("-Url") + 1]).toBe("http://10.0.0.5:8080");

	const remoteAgent = fs.mkdtempSync(path.join(tmp, "win-remote-"));
	fs.writeFileSync(path.join(remoteAgent, "harness-profile.json"), JSON.stringify({ engine: "custom", provider: "strata", url: "http://172.16.1.9:8080" }));
	fs.writeFileSync(path.join(remoteAgent, "models.json"), JSON.stringify({ providers: { strata: { baseUrl: "http://172.16.1.9:8080/v1" } } }));
	const [, remoteArgs] = installer("/r", "win32", remoteAgent);
	expect(remoteArgs[remoteArgs.indexOf("-Engine") + 1]).toBe("strata");
	expect(remoteArgs[remoteArgs.indexOf("-Url") + 1]).toBe("http://172.16.1.9:8080");
});

test("star nudge fires once on the 3rd completed session and honors HARNESS_NO_STAR", async () => {
	const starFlag = path.join(agent, "harness-star");
	const starSessions = path.join(agent, "harness-star-sessions");
	const done = async (c: any = ctx, stopReason = "stop") => {
		await start(c);
		await handlers.agent_end({ messages: [{ stopReason }] }, c);
	};
	fs.rmSync(starFlag, { force: true });
	fs.rmSync(starSessions, { force: true });
	fs.writeFileSync(stamp, ""); // fresh update stamp so only star nudge runs
	notes.length = 0;

	const ci = process.env.CI;
	process.env.CI = ""; // CI runners set it; maybeStarNudge skips the nudge under CI
	process.env.HARNESS_NO_STAR = "1";
	await done();
	delete process.env.HARNESS_NO_STAR;
	expect(notes).toEqual([]);
	expect(fs.existsSync(starSessions)).toBe(false);

	// headless runs (no UI), prompt-only starts, and error/aborted turns do not count or spend the flag
	await done({ ...ctx, hasUI: false });
	await start();
	await handlers.agent_end({ messages: [{ stopReason: "error" }] }, ctx);
	await handlers.agent_end({ messages: [{ stopReason: "aborted" }] }, ctx);
	expect(notes).toEqual([]);
	expect(fs.existsSync(starSessions)).toBe(false);
	expect(fs.existsSync(starFlag)).toBe(false);

	// sessions 1 and 2 stay quiet; 2nd reply in same session does not double-count; 3rd either nudges or records 'already'
	await handlers.agent_end({ messages: [{ stopReason: "stop" }] }, ctx);
	await handlers.agent_end({ messages: [{ stopReason: "stop" }] }, ctx);
	expect(fs.readFileSync(starSessions, "utf8").trim()).toBe("1");
	await done();
	expect(notes).toEqual([]);
	expect(fs.readFileSync(starSessions, "utf8").trim()).toBe("2");

	// an update notice in the same session suppresses the star nudge
	release("star-skip", "v1.3.1");
	fs.utimesSync(stamp, 0, 0);
	await done();
	expect(notes.at(-1)).toContain("harness v1.3.1 is out");
	expect(fs.readFileSync(starSessions, "utf8").trim()).toBe("2");
	expect(fs.existsSync(starFlag)).toBe(false);

	await done();
	expect(fs.existsSync(starFlag)).toBe(true);
	expect(fs.existsSync(starSessions)).toBe(false);
	const state = fs.readFileSync(starFlag, "utf8").trim();
	if (state === "nudged") expect(notes.at(-1)).toContain("github.com/aic0d3r/local-ai-harness");
	else expect(state).toBe("already");

	// 4th session never repeats
	const before = notes.length;
	await done();
	expect(notes.length).toBe(before);

	// 'later' from setup's "Not now" still triggers the one-time 3rd-session nudge
	fs.writeFileSync(starFlag, "later\n");
	fs.writeFileSync(starSessions, "2\n");
	await done();
	expect(fs.readFileSync(starFlag, "utf8").trim()).not.toBe("later");
	expect(fs.existsSync(starSessions)).toBe(false);
	if (ci === undefined) delete process.env.CI;
	else process.env.CI = ci;
});

test("/harness-update appends outdated CLI tools hint when versions.py reports stale CLIs", async () => {
	fs.rmSync(path.join(clone, "setup-ran"), { force: true });
	fs.mkdirSync(path.join(work, "setup"), { recursive: true });
	fs.writeFileSync(
		path.join(work, "setup", "versions.py"),
		'import sys\nif sys.argv[1:2] == ["stale"]:\n    print("serena-agent\\t1.7.0\\t2.1.0\\tuv tool upgrade serena-agent")\n',
	);
	release("four", "v1.4.0");
	await cmds["harness-update"]("", ctx);
	expect(notes.at(-1)).toContain("updated to v1.4.0");
	expect(notes.at(-1)).toContain("Outdated CLI tools: serena-agent 1.7.0 → 2.1.0");
});

test("a subagent child registers nothing: no parallel fetch/merge/refresh, no unseen star nudge", () => {
	const seen: string[] = [];
	process.env.PI_SUBAGENT = "1";
	try {
		ext({ on: (n: string) => seen.push(n), registerCommand: (n: string) => seen.push(n) } as any);
	} finally {
		delete process.env.PI_SUBAGENT;
	}
	expect(seen).toEqual([]);
});
