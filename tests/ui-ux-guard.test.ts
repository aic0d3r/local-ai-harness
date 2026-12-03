// run: bun test tests/   (ui-ux-guard runs in its own process: mock.module is process-wide)
import { expect, test } from "bun:test";

test("ui-ux-guard in its own process (mock.module is process-wide)", () => {
	const p = Bun.spawnSync(["bun", "test", "./ui-ux-guard.check.ts"], { cwd: import.meta.dir, stdout: "pipe", stderr: "pipe" });
	const out = p.stdout.toString() + p.stderr.toString();
	if (p.exitCode !== 0) console.log(out);
	expect(p.exitCode).toBe(0);
	expect(out).toContain("3 pass");
}, 30_000);
