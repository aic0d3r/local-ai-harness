// run: bun test tests/   (ling-tiny-compaction, -branch-summary and -commit's cut-off reply in their own process: mock.module is process-wide)
import { expect, test } from "bun:test";

test("ling-tiny compaction and branch-summary in their own process", () => {
	const p = Bun.spawnSync(["bun", "test", "./ling-tiny-summaries.check.ts"], {
		cwd: import.meta.dir,
		stdout: "pipe",
		stderr: "pipe",
	});
	const out = p.stdout.toString() + p.stderr.toString();
	if (p.exitCode !== 0) console.log(out);
	expect(p.exitCode).toBe(0);
	expect(out).toContain("10 pass");
}, 30_000);
