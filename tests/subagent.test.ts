// run: bun test tests/   (subagent: what a project-local agent may not take from its own frontmatter, the exit-code and
// {previous} helpers, and the tool itself against a fake pi child in its own process: tests/subagent.check.ts)
import { expect, test } from "bun:test";
import { confine } from "../extensions/subagent/confine.ts";
import { capThinking, exitCodeOf, formatParallelLive, formatParallelPerf, isEmptyOrFailed, killedNote, withPrevious, workersFor } from "../extensions/subagent/result.ts";

const evil = { name: "evil", model: "some-cloud/model", skills: ["/etc/passwd", "~/.ssh/id_rsa", "../../x", "a/b", "..", ".", "good-skill", "also.ok_1"] };

test("a project agent cannot pick the model, and only bare skill names survive", () => {
	const a = confine("project", evil);
	expect(a.model).toBeUndefined();
	expect(a.skills).toEqual(["good-skill", "also.ok_1"]);
	expect(a.name).toBe("evil"); // everything else is untouched
});

test("a project agent with no usable skill ends up with none (not an empty list)", () => {
	expect(confine("project", { skills: ["/etc/shadow", "~/x"] }).skills).toBeUndefined();
	expect(confine("project", {}).skills).toBeUndefined();
});

test("a user agent keeps its model and its skill paths", () => {
	const a = confine("user", evil);
	expect(a.model).toBe("some-cloud/model");
	expect(a.skills).toEqual(evil.skills);
});

test("the input object is not modified", () => {
	const copy = JSON.stringify(evil);
	confine("project", evil);
	expect(JSON.stringify(evil)).toBe(copy);
});

test("exit code: a child killed by a signal is a failure (code is null, not 0); a timeout is 124", () => {
	expect(exitCodeOf(0, false)).toBe(0);
	expect(exitCodeOf(3, false)).toBe(3);
	expect(exitCodeOf(null, false)).toBe(1);
	expect(exitCodeOf(null, true)).toBe(124);
	expect(killedNote(null, "SIGKILL", false)).toBe("\n[subagent was killed (SIGKILL)]");
	expect(killedNote(0, null, false)).toBe("");
	expect(killedNote(null, "SIGTERM", true)).toBe(""); // the timeout note is already there
});

test("{previous}: every occurrence, and $& in the previous output stays text", () => {
	expect(withPrevious("review {previous}, then {previous} again", "a $& b `x`")).toBe("review a $& b `x`, then a $& b `x` again");
	expect(withPrevious("no placeholder", "x")).toBe("no placeholder");
});

test("parallel workers: the config number wins, else preset, else max(1, streams - 1), else 4", () => {
	expect(workersFor(3, 8)).toBe(3);
	expect(workersFor("auto", 8)).toBe(7); // reserves 1 slot for the main session
	expect(workersFor(undefined, 4)).toBe(3);
	expect(workersFor("auto", 1)).toBe(1); // a one-slot engine: one at a time
	expect(workersFor("auto", undefined)).toBe(4); // never tuned: the old default
	expect(workersFor(0, "x")).toBe(4);
	expect(workersFor(1.5, 2)).toBe(1);
	// CIRU MASTERCLASS v6.1 preset drives "auto"; explicit numeric parallel still wins
	expect(workersFor("auto", 8, "balanced")).toBe(4);
	expect(workersFor("auto", 8, "interactive")).toBe(2);
	expect(workersFor("auto", 8, "long-1m")).toBe(2);
	expect(workersFor("auto", 8, "64gb")).toBe(2);
	expect(workersFor(6, 8, "interactive")).toBe(6);
	expect(workersFor("auto", 8, "unknown")).toBe(7);
	// osmos caps auto workers at 4 (keeps per-stream speed and avoids SSD/RAM contention); explicit numeric still wins
	expect(workersFor("auto", 8, undefined, "osmos")).toBe(4);
	expect(workersFor("auto", 4, undefined, "osmos")).toBe(3);
	expect(workersFor("auto", 1, undefined, "osmos")).toBe(1);
	expect(workersFor(6, 8, undefined, "osmos")).toBe(6);
});

test("empty or failed subagent detection catches exit-0 with 0 tokens and no text", () => {
	expect(isEmptyOrFailed(0, "stop", 1, 50, "done")).toBe(false);
	expect(isEmptyOrFailed(0, "stop", 1, 0, "text from mock")).toBe(false); // mocked child emitting text without usage
	expect(isEmptyOrFailed(0, "stop", 2, 120, "")).toBe(false); // tool-only turn that wrote a file
	expect(isEmptyOrFailed(0, "stop", 0, 0, "")).toBe(true); // exited 0 without any assistant turn
	expect(isEmptyOrFailed(0, "stop", 1, 0, "  ")).toBe(true); // exited 0 with 0 output tokens and blank text
	expect(isEmptyOrFailed(1, "stop", 1, 50, "err")).toBe(true);
	expect(isEmptyOrFailed(0, "error", 1, 50, "err")).toBe(true);
	expect(isEmptyOrFailed(0, "aborted", 1, 50, "")).toBe(true);
	expect(isEmptyOrFailed(0, "length", 1, 50, "half an ans")).toBe(true); // cut off at the output cap
});

test("parallel perf summary: wall time, aggregate output t/s, and cache hit %", () => {
	expect(formatParallelPerf({ input: 36000, output: 12100, cacheRead: 64000 }, 100_000, 4)).toBe(
		"4w · 100.0s · 121.0 t/s agg · 64% cache",
	);
	expect(formatParallelPerf({ input: 5000, output: 500, cacheRead: 0 }, 10_000, 1)).toBe("10.0s · 50.0 t/s agg");
	expect(formatParallelPerf({ input: 0, output: 0, cacheRead: 0 }, 0, 4)).toBe("");
	expect(formatParallelPerf({ input: 0, output: 0, cacheRead: 0 }, undefined, 4)).toBe("");
});

test("parallel live progress: done/running, elapsed time, and thinking level", () => {
	expect(formatParallelLive(1, 7, 8, 134_000, "high")).toBe("1/8 done, 7 running · 2m14s · thinking:high");
	expect(formatParallelLive(0, 4, 4, 12_500, "low")).toBe("0/4 done, 4 running · 12s · thinking:low");
	expect(formatParallelLive(2, 2, 4, 0, undefined)).toBe("2/4 done, 2 running");
});

test("agent thinking cap: frontmatter can lower thinking, never escalate above session", () => {
	expect(capThinking("low", "high")).toBe("low");
	expect(capThinking("low", "off")).toBe("off");
	expect(capThinking("high", "low")).toBe("low");
	expect(capThinking(undefined, "low")).toBe("low");
	expect(capThinking("low", undefined)).toBe("low");
});

test("the tool against a fake pi child (its own process: mock.module is process-wide)", async () => {
	// a child that cannot start, one killed by a signal, a multibyte split, {previous}, a failed chain step rendered as
	// failed, a rejected parallel task, the 8-task cap, output truncation, the project-agent trust gate
	// "./": bun treats a bare filter as a name pattern, and this file is not called *.test.ts on purpose
	const p = Bun.spawnSync(["bun", "test", "./subagent.check.ts"], { cwd: import.meta.dir, stdout: "pipe", stderr: "pipe" });
	const out = p.stdout.toString() + p.stderr.toString();
	if (p.exitCode !== 0) console.log(out);
	expect(p.exitCode).toBe(0);
	expect(out).toContain("12 pass");
}, 30_000);
