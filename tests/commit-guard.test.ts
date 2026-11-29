// run: bun test tests/   (imports the exported pure helpers; needs pi's node_modules resolvable)
import { expect, mock, test } from "bun:test";

// pi is not installed in the repo: stub it so the pure helpers can load
mock.module("@earendil-works/pi-coding-agent", () => ({ getAgentDir: () => "/tmp" }));
const { isDirectCommit, tidyMessage, CLOUD_NO_SIDECAR, SIDECAR_DOWN } = await import("../extensions/ling-tiny-commit.ts");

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
