// run: bun test tests/   (imports the exported pure helpers; needs pi's node_modules resolvable)
import { expect, mock, test } from "bun:test";

import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

// pi is not installed in the repo: stub it so the pure helpers can load. Its own agent dir with the sidecar on:
// without a profile the default is halogen, where the sidecar is off and the commit tool never registers
const AGENT = fs.mkdtempSync(path.join(os.tmpdir(), "commit-guard-"));
fs.writeFileSync(path.join(AGENT, "harness-sidecar"), "1\n");
mock.module("@earendil-works/pi-coding-agent", () => ({ getAgentDir: () => AGENT }));
mock.module("@earendil-works/pi-ai", () => ({ uuidv7: () => "uuid-1" })); // harness-profile/tiny.ts (the shared sidecar start) imports it
const { default: commitExt, isDirectCommit, tidyMessage, CLOUD_NO_SIDECAR, SIDECAR_DOWN } = await import("../extensions/ling-tiny-commit.ts");
const { profile } = await import("../extensions/harness-profile/index.ts");

test("isDirectCommit", () => {
	expect(isDirectCommit("git commit -m x")).toBe(true);
	expect(isDirectCommit("git -c a=b commit -am x")).toBe(true);
	expect(isDirectCommit("git log -- src/commit.ts")).toBe(false);
	expect(isDirectCommit("echo 'git commit'")).toBe(false);
	expect(isDirectCommit("cat <<EOF\ngit commit\nEOF")).toBe(false);
	expect(isDirectCommit("git commit --amend --no-edit")).toBe(false);
});

test("local sidecar-down hands the message to the user; cloud asks the model for `message` in house style", () => {
	expect(SIDECAR_DOWN).toContain("Ask the user");
	expect(CLOUD_NO_SIDECAR).not.toContain("Ask the user");
	expect(CLOUD_NO_SIDECAR).toContain("`message`");
	expect(CLOUD_NO_SIDECAR).toContain("72");
});

test("tidyMessage splits long subject", () => {
	const m = tidyMessage("Fix thing. " + "word ".repeat(30));
	expect(m.split("\n")[0].length).toBeLessThanOrEqual(72);
});

test("tidyMessage never leaves the clause's comma or semicolon at the end of the subject", () => {
	for (const sep of [", and", "; "]) {
		const subject = tidyMessage(`Add retry to the fetcher for transient errors in sync worker${sep} log each attempt with delay`).split("\n")[0];
		expect(subject).toBe("Add retry to the fetcher for transient errors in sync worker");
	}
});

test("tidyMessage falls back to a word break when there is no sentence or clause boundary", () => {
	const m = tidyMessage("Add retry logic to the HTTP client so transient network failures on upload requests recover quickly");
	const [subject, , body] = m.split("\n");
	expect(subject.length).toBeLessThanOrEqual(72);
	expect(`${subject} ${body}`).toBe("Add retry logic to the HTTP client so transient network failures on upload requests recover quickly");
});

test("tidyMessage cuts at a clause boundary, not mid-phrase", () => {
	const m = tidyMessage("Add prefill speed to harness-status footer and drop the idle zero run text");
	expect(m.split("\n")[0]).toBe("Add prefill speed to harness-status footer");
});

test("the commit tool gets pi's ctx as the 5th argument: a local session with the sidecar down starts it and reports SIDECAR_DOWN", async () => {
	let tool: any;
	const calls: string[] = [];
	const pi: any = { on() {}, registerCommand() {}, registerTool: (t: any) => (tool = t),
		exec: async (cmd: string, args: string[]) => (calls.push(cmd), { code: cmd === "systemctl" ? 1 : 0, stdout: "x", stderr: "" }) };
	commitExt(pi);
	const realFetch = globalThis.fetch;
	globalThis.fetch = (() => Promise.reject(new Error("down"))) as any; // the sidecar health check
	try {
		const ctx = { model: { provider: profile().provider }, ui: { notify() {} } };
		const out = await tool.execute("id", {}, new AbortController().signal, undefined, ctx);
		expect(out.content[0].text).toBe(SIDECAR_DOWN);
		expect(calls).toContain("systemctl");
	} finally { globalThis.fetch = realFetch; }
});

test("the commit tool commits only what is staged; with nothing staged, everything", async () => {
	const repo = fs.mkdtempSync(path.join(os.tmpdir(), "commit-repo-"));
	const run = (cmd: string, args: string[], cwd = repo) => {
		const r = spawnSync(cmd, args, { cwd, encoding: "utf8" });
		return { code: r.status ?? 1, stdout: r.stdout, stderr: r.stderr };
	};
	const committed = () => run("git", ["show", "--name-only", "--format=", "HEAD"]).stdout.trim();
	for (const a of [["init", "-q"], ["config", "user.email", "t@example.com"], ["config", "user.name", "t"], ["config", "commit.gpgsign", "false"]]) run("git", a);
	fs.writeFileSync(path.join(repo, "api.py"), "x = 1\n");
	fs.writeFileSync(path.join(repo, "secrets.json"), "{}\n");
	run("git", ["add", "api.py"]);
	let tool: any;
	const pi: any = { on() {}, registerCommand() {}, registerTool: (t: any) => (tool = t),
		exec: async (cmd: string, args: string[], o?: { cwd?: string }) => run(cmd, args, o?.cwd) };
	commitExt(pi);
	const ctx = { model: { provider: "cloud" }, ui: { notify() {} } };
	try {
		expect((await tool.execute("id", { message: "Add api", cwd: repo }, undefined, undefined, ctx)).content[0].text).toContain("Committed");
		expect(committed()).toBe("api.py"); // the untracked secrets.json stayed out
		await tool.execute("id", { message: "Add secrets", cwd: repo }, undefined, undefined, ctx);
		expect(committed()).toBe("secrets.json");
	} finally { fs.rmSync(repo, { recursive: true, force: true }); }
});

test("/commit adds only what the message was written from, and a project's own PROGRESS.md is not skipped", async () => {
	const { stamp } = await import("../extensions/progress-tracker.ts");
	const repo = fs.mkdtempSync(path.join(os.tmpdir(), "commit-repo2-"));
	const run = (cmd: string, args: string[], cwd = repo) => {
		const r = spawnSync(cmd, args, { cwd, encoding: "utf8" });
		return { code: r.status ?? 1, stdout: r.stdout, stderr: r.stderr };
	};
	const committed = () => run("git", ["show", "--name-only", "--format=", "HEAD"]).stdout.trim();
	for (const a of [["init", "-q"], ["config", "user.email", "t@example.com"], ["config", "user.name", "t"], ["config", "commit.gpgsign", "false"]]) run("git", a);
	fs.writeFileSync(path.join(repo, "PROGRESS.md"), "my notes\n");
	run("git", ["add", "PROGRESS.md"]);
	run("git", ["commit", "-qm", "init"]);
	fs.writeFileSync(path.join(repo, "PROGRESS.md"), "my notes, edited\n");
	let tool: any;
	const fakeExec = async (cmd: string, args: string[], o?: { cwd?: string }) => {
		const res = run(cmd, args, o?.cwd);
		if (args.includes("--others")) fs.writeFileSync(path.join(repo, "late.py"), "half done\n"); // appears while the message is being made
		return res;
	};
	const pi: any = { on() {}, registerCommand() {}, registerTool: (t: any) => (tool = t), exec: fakeExec };
	commitExt(pi);
	const ctx = { model: { provider: "cloud" }, ui: { notify() {} } };
	try {
		expect((await tool.execute("id", { message: "Update notes", cwd: repo }, undefined, undefined, ctx)).content[0].text).toContain("Committed");
		expect(committed()).toBe("PROGRESS.md");
		// a checkpoint the harness wrote is left out, even under PI_PROGRESS_FILE
		const prev = process.env.PI_PROGRESS_FILE;
		process.env.PI_PROGRESS_FILE = "PROGRESS.md";
		try {
			const own = "harness checkpoint\n";
			fs.writeFileSync(path.join(repo, "PROGRESS.md"), own);
			stamp(path.join(repo, "PROGRESS.md"), own);
			fs.writeFileSync(path.join(repo, "late.py"), "change\n");
			const out = await tool.execute("id", { message: "x", cwd: repo }, undefined, undefined, ctx);
			expect(out.content[0].text).toContain("Committed");
			expect(committed()).toBe("late.py"); // the harness's own PROGRESS.md stayed out
		} finally {
			if (prev === undefined) delete process.env.PI_PROGRESS_FILE;
			else process.env.PI_PROGRESS_FILE = prev;
		}
	} finally { fs.rmSync(repo, { recursive: true, force: true }); }
});
