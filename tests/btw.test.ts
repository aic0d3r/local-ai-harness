// run: bun test tests/   (/btw runs in its own process: the checks are in btw.check.ts)
import { expect, test } from "bun:test";

test("/btw: request shape, waiting on a one-slot engine, cancel, failures", () => {
	const p = Bun.spawnSync(["bun", "test", "./btw.check.ts"], { cwd: import.meta.dir, stdout: "pipe", stderr: "pipe" });
	if (p.exitCode !== 0) console.log(p.stdout.toString() + p.stderr.toString());
	expect(p.exitCode).toBe(0);
}, 30_000);
