// run: bun test tests/   (ling-tiny-repomap runs in its own process: mock.module and HOME are isolated)
import { expect, test } from "bun:test";
import * as fs from "node:fs";

test("ling-tiny-repomap in its own process (mock.module is process-wide)", () => {
	const fakeHome = fs.mkdtempSync("/tmp/repomap-home-");
	try {
		const p = Bun.spawnSync(["bun", "test", "./ling-tiny-repomap.check.ts"], {
			cwd: import.meta.dir,
			env: { ...process.env, HOME: fakeHome },
			stdout: "pipe",
			stderr: "pipe",
		});
		const out = p.stdout.toString() + p.stderr.toString();
		if (p.exitCode !== 0) console.log(out);
		expect(p.exitCode).toBe(0);
		expect(out).toContain("3 pass");
	} finally {
		fs.rmSync(fakeHome, { recursive: true, force: true });
	}
}, 30_000);
