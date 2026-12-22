// run: bun test tests/tool-hardening.test.ts
import { expect, test } from "bun:test";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import {
	clampToTrialBudget,
	closestMatch,
	compactDiff,
	EDIT_SNIPPET_CHARS,
	editFailureNote,
	formatEditResult,
	labelImageBlocks,
	prepareBashArgs,
	prepareEditArgs,
	prepareReadArgs,
	prepareWriteArgs,
	runBashForPi,
	runPosixShell,
	shellEnv,
} from "../extensions/tool-hardening/core.ts";

const isAlive = (pid: number) => {
	try {
		process.kill(pid, 0);
		return true;
	} catch {
		return false;
	}
};

test("shellEnv sets AGENT=1 and NO_COLOR=1, drops FORCE_COLOR/CLICOLOR_FORCE, keeps TERM, and writes fallback gitconfig", () => {
	const env = shellEnv({ TERM: "xterm-256color", FORCE_COLOR: "1", CLICOLOR_FORCE: "1", PATH: "/usr/bin" });
	expect(env.AGENT).toBe("1");
	expect(env.NO_COLOR).toBe("1");
	expect(env.FORCE_COLOR).toBeUndefined();
	expect(env.CLICOLOR_FORCE).toBeUndefined();
	expect(env.TERM).toBe("xterm-256color");
	expect(env.GIT_CONFIG_GLOBAL).toBeUndefined();

	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "th-git-"));
	try {
		const withGit = shellEnv({ HOME: "/tmp/fakehome", PATH: "/usr/bin" }, dir);
		expect(withGit.GIT_CONFIG_GLOBAL).toBe(path.join(dir, "gitconfig"));
		const cfg = fs.readFileSync(withGit.GIT_CONFIG_GLOBAL!, "utf8");
		expect(cfg).toContain("name = agent");
		expect(cfg).toContain("path = /tmp/fakehome/.gitconfig");
		// existing GIT_CONFIG_GLOBAL is preserved
		const custom = shellEnv({ HOME: "/tmp/fakehome", GIT_CONFIG_GLOBAL: "/custom/gitconfig" }, dir);
		expect(custom.GIT_CONFIG_GLOBAL).toBe("/custom/gitconfig");
	} finally {
		fs.rmSync(dir, { recursive: true, force: true });
	}
});

test("clampToTrialBudget leaves normal sessions alone and reserves wrap-up margin late in a trial", () => {
	expect(clampToTrialBudget(300, 0, 500)).toBe(300); // daily mode: disabled
	// overfull-hbox case: 750s trial, command launched at 514s with default 300s timeout -> capped to 123s (113s reserve)
	expect(clampToTrialBudget(300, 750, 514)).toBe(123);
	// early in a 750s trial: 300s default untouched
	expect(clampToTrialBudget(300, 750, 0)).toBe(300);
	// short 240s trial: 300s default capped to 195s (45s reserve)
	expect(clampToTrialBudget(300, 240, 0)).toBe(195);
	// inside reserve window: halved down to min 15s
	expect(clampToTrialBudget(300, 750, 650)).toBe(50);
	expect(clampToTrialBudget(300, 750, 740)).toBe(15);
	expect(clampToTrialBudget(10, 750, 740)).toBe(10);
});

test("edit failure names every missing edit with its closest lines", () => {
	const file = "def f(x):\n\treturn x + 1\n\ndef g(y):\n    return y * 2\n";
	const msg = "Could not find edits[0] in a.py. The oldText must match exactly including all whitespace and newlines.";
	const note = editFailureNote(msg, file, [
		{ oldText: "def f(x):\n    return x + 1", newText: "" }, // indentation differs
		{ oldText: "def g(y):", newText: "" }, // present: not listed
		{ oldText: "totally absent line", newText: "" },
	])!;
	expect(note).toContain("the file is unchanged");
	expect(note).toContain("edits[0] not found. The same lines are there with different indentation");
	expect(note).toContain("1| def f(x):");
	expect(note).not.toContain("edits[1] not found");
	expect(note).toContain("edits[2] not found. No similar lines");
	expect(editFailureNote("some other error", file, [])).toBeUndefined();
	expect(closestMatch(file, "def g(y):\n    return y * 3")).toContain("Closest lines (1/2");
});

test("arg aliases normalize cross-harness names and coerce numeric strings", () => {
	expect(prepareReadArgs({ file_path: "a.ts", start_line: "10", max_lines: "50" })).toEqual({
		path: "a.ts",
		offset: 10,
		limit: 50,
	});
	expect(prepareWriteArgs({ filename: "b.txt", contents: "hello" })).toEqual({
		path: "b.txt",
		content: "hello",
	});
	expect(prepareEditArgs({ filePath: "c.ts", old_string: "foo", new_string: "bar" })).toEqual({
		path: "c.ts",
		edits: [{ oldText: "foo", newText: "bar" }],
	});
	expect(prepareEditArgs({ path: "c.ts", edits: [{ old_str: "a", new_str: "b" }] })).toEqual({
		path: "c.ts",
		edits: [{ oldText: "a", newText: "b" }],
	});
	expect(prepareBashArgs({ cmd: "echo ok", timeoutSeconds: "45" })).toEqual({
		command: "echo ok",
		timeout: 45,
	});
});

test("missing required args fail loud with unknown and expected params", () => {
	expect(() => prepareReadArgs({ wrong: 1 })).toThrow(
		/read: missing required argument "path"\. Unknown argument "wrong"\. read takes: path \(string, required\), offset/,
	);
	expect(() => prepareBashArgs({ bogus: "ls" })).toThrow(
		/bash: missing required argument "command"\. Unknown argument "bogus"\. bash takes: command \(string, required\), timeout/,
	);
	expect(() => prepareEditArgs({ path: "a.ts" })).toThrow(/edit: missing required argument "edits"/);
	expect(() => prepareWriteArgs({ path: "a.ts" })).toThrow(/write: missing required argument "content"/);
});

test("edit result formats compact new-file-numbered diff and caps huge diffs", () => {
	const raw = [
		" 1 ctx0",
		" 2 ctx1",
		"-3 old1",
		"+3 new1",
		"+4 new2",
		" 4 ctx2",
		" 5 ctx3",
	].join("\n");
	const compact = compactDiff(raw);
	expect(compact).not.toContain("old1");
	expect(compact).not.toContain("ctx0");
	expect(compact).not.toContain("ctx3");
	expect(compact).toContain(" 2 ctx1");
	expect(compact).toContain("+3 new1");
	expect(compact).toContain("+4 new2");
	expect(compact).toContain(" 5 ctx2"); // renumbered from old line 4 to new line 5

	const short = formatEditResult("a.ts", 2, raw);
	expect(short).toContain("Edited a.ts (2 replacements)");
	expect(short).toContain("+3 new1");
	expect(formatEditResult("a.ts", 1, "")).toBeUndefined();

	const huge = formatEditResult("a.ts", 1, `+1 ${"x".repeat(EDIT_SNIPPET_CHARS + 500)}`)!;
	expect(huge).toContain("diff cut; read the file to see the rest");
	expect(huge.length).toBeLessThan(EDIT_SNIPPET_CHARS + 200);
});

test("read image blocks are labeled with their file path", () => {
	const blocks = [
		{ type: "text", text: "Read image file [image/png]" },
		{ type: "image", data: "abc" },
	];
	expect(labelImageBlocks(blocks, "docs/shot.png")[0].text).toBe("Image docs/shot.png [image/png]");
	// pi >= 1.11 already includes the file path in read's image text: leave it untouched without double-labeling
	expect(labelImageBlocks([{ type: "text", text: "Read image file docs/shot.png [image/png]" }], "docs/shot.png")[0].text).toBe(
		"Read image file docs/shot.png [image/png]",
	);
	expect(labelImageBlocks([{ type: "text", text: "plain file body" }], "a.txt")[0].text).toBe("plain file body");
});

test("runPosixShell captures output, exit code, and keeps background jobs alive without SIGPIPE", async () => {
	if (process.platform === "win32") return;
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "th-"));
	let bgPid = 0;
	try {
		const ok = await runPosixShell("echo hello && echo err >&2", dir, 10, dir);
		expect(ok.exitCode).toBe(0);
		expect(ok.timedOut).toBe(false);
		expect(ok.output).toContain("hello");
		expect(ok.output).toContain("err");

		const fail = await runPosixShell("echo bad; exit 7", dir, 10, dir);
		expect(fail.exitCode).toBe(7);

		// Background process with no stdout redirect: must neither block return nor die of SIGPIPE
		const bg = await runPosixShell("sleep 15 & echo $!", dir, 10, dir);
		expect(bg.exitCode).toBe(0);
		bgPid = Number(bg.output.trim().split("\n").pop());
		expect(bgPid).toBeGreaterThan(0);
		expect(isAlive(bgPid)).toBe(true);
	} finally {
		if (bgPid > 0) try { process.kill(bgPid, "SIGKILL"); } catch {}
		fs.rmSync(dir, { recursive: true, force: true });
	}
});

test("runPosixShell stops a command that floods the disk, and caps a background job it leaves behind", async () => {
	if (process.platform === "win32") return;
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "th-fl-"));
	let bgPid = 0;
	try {
		const res = await runPosixShell("yes flood", dir, 20, dir, { killGraceMs: 250, maxOutputBytes: 100_000 });
		expect(res.flooded).toBe(true);
		expect(res.timedOut).toBe(false);
		expect(res.seconds).toBeLessThan(10);
		// a job left in the background holds the unlinked file: it lives on, the file is emptied (seen through its own fd)
		const bg = await runPosixShell("(while :; do head -c 20000 /dev/zero; sleep 0.05; done) & echo $!", dir, 20, dir, { maxOutputBytes: 100_000 });
		expect(bg.flooded).toBe(false);
		bgPid = Number(bg.output.replaceAll("\0", "").trim().split("\n").pop());
		await new Promise((r) => setTimeout(r, 3500)); // ~1.4 MB written
		expect(isAlive(bgPid)).toBe(true);
		if (process.platform === "linux") expect(fs.statSync(`/proc/${bgPid}/fd/1`).size).toBeLessThan(700_000);
	} finally {
		if (bgPid > 0) try { process.kill(bgPid, "SIGKILL"); } catch {}
		fs.rmSync(dir, { recursive: true, force: true });
	}
}, 30_000);

test("runPosixShell timeout stops foreground command while background job survives", async () => {
	if (process.platform === "win32") return;
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "th-to-"));
	let bgPid = 0;
	try {
		const pidFile = path.join(dir, "bg.pid");
		const res = await runPosixShell(`sleep 20 & echo $! > "${pidFile}"; sleep 20`, dir, 0.4, dir, { killGraceMs: 250 });
		expect(res.timedOut).toBe(true);

		bgPid = Number(fs.readFileSync(pidFile, "utf8").trim());
		expect(bgPid).toBeGreaterThan(0);
		// Give any stray signal a moment to land before verifying survival
		await new Promise((r) => setTimeout(r, 100));
		expect(isAlive(bgPid)).toBe(true);
	} finally {
		if (bgPid > 0) try { process.kill(bgPid, "SIGKILL"); } catch {}
		fs.rmSync(dir, { recursive: true, force: true });
	}
});

test("runBashForPi streams the output, passes the env, and reports codes and errors the way pi expects", async () => {
	if (process.platform === "win32") return;
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "th-pi-"));
	const chunks: Buffer[] = [];
	const onData = (b: Buffer) => chunks.push(b);
	const text = () => Buffer.concat(chunks).toString("utf8");
	try {
		expect(await runBashForPi("echo $PI_MODEL; echo err >&2", dir, dir, { onData, env: { ...process.env, PI_MODEL: "m-1" } })).toEqual({ exitCode: 0 });
		expect(text()).toContain("m-1");
		expect(text()).toContain("err");
		expect(await runBashForPi("exit 7", dir, dir, { onData })).toEqual({ exitCode: 7 });
		await expect(runBashForPi("sleep 20", dir, dir, { onData, timeout: 0.3 })).rejects.toThrow(/^timeout:/);
		expect(text()).toContain("background jobs it started are still running");
		const ac = new AbortController();
		setTimeout(() => ac.abort(), 100);
		await expect(runBashForPi("sleep 20", dir, dir, { onData, signal: ac.signal })).rejects.toThrow("aborted");
		chunks.length = 0;
		expect(await runBashForPi("head -c 300000 /dev/zero", dir, dir, { onData })).toEqual({ exitCode: 0 });
		expect(Buffer.concat(chunks).length).toBe(300000); // nothing dropped or doubled between polls
	} finally {
		fs.rmSync(dir, { recursive: true, force: true });
	}
}, 30_000);
