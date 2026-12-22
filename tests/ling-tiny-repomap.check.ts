import { expect, mock, test } from "bun:test";
import * as crypto from "node:crypto";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";

const fakeHome = os.homedir();
const agentDir = path.join(fakeHome, ".pi", "agent");
fs.mkdirSync(agentDir, { recursive: true });
fs.writeFileSync(path.join(agentDir, "harness-profile.json"), JSON.stringify({ engine: "halogen", provider: "halogen", model: "halogen-qwen3.8-flash-next", sidecarUrl: "http://127.0.0.1:8090", npu: false, npuUrl: "http://127.0.0.1:8731" }));
fs.writeFileSync(path.join(agentDir, "harness-sidecar"), "1\n");

mock.module("@earendil-works/pi-coding-agent", () => ({ getAgentDir: () => agentDir }));
mock.module("@earendil-works/pi-ai", () => ({ uuidv7: () => "uuid-1" }));
globalThis.fetch = (async () => ({ ok: true })) as any; // the sidecar's health check: the fake registry below stands in for the sidecar

const repomap = (await import("../extensions/ling-tiny-repomap.ts")).default;

const setupHandlers = (lsOutput: () => string) => {
	const handlers: Record<string, any> = {};
	repomap({
		on: (e: string, fn: any) => { handlers[e] = fn; },
		registerCommand: () => {},
		exec: async (cmd: string, args: string[]) => {
			if (cmd === "git" && args[0] === "ls-files") return { code: 0, stdout: lsOutput() };
			if (cmd === "head") throw new Error("must not spawn head subprocess");
			return { code: 0, stdout: "" };
		},
	} as any);
	return handlers;
};
const setupHandler = (lsOutput: () => string) => setupHandlers(lsOutput).before_agent_start;

test("resumed session keeps cached repo_map even when new files changed git ls-files", async () => {
	const repo = path.join(fakeHome, "proj-a");
	fs.mkdirSync(repo, { recursive: true });
	fs.writeFileSync(path.join(repo, "a.ts"), "export const answer = 42;\n");
	const origCwd = process.cwd();
	process.chdir(repo);
	try {
		let files = "a.ts\n";
		let seenPrompt = "";
		const before1 = setupHandler(() => files);
		const opts1: any = { sections: {} };
		await before1({ systemPromptOptions: opts1 }, {
			model: { provider: "halogen" },
			sessionManager: { getBranch: () => [] },
			modelRegistry: {
				find: () => ({ id: "ling3.0-tiny" }),
				complete: async (_m: any, req: any) => {
					seenPrompt = req.messages[0].content[0].text;
					return { content: [{ type: "text", text: "cached map body" }], usage: {} };
				},
			},
			ui: { notify: () => {} },
		});
		expect(opts1.sections.repo_map).toContain("cached map body");
		expect(seenPrompt).toContain("export const answer = 42;");

		// Simulate committing a new file and resuming via `pi -c`
		files = "a.ts\nb.ts\n";
		const before2 = setupHandler(() => files);
		const opts2: any = { sections: {} };
		await before2({ systemPromptOptions: opts2 }, {
			model: { provider: "halogen" },
			sessionManager: { getBranch: () => [{ type: "message", message: { role: "assistant" } }] },
			modelRegistry: { find: () => ({ id: "ling3.0-tiny" }), complete: async () => { throw new Error("must not rebuild on resume"); } },
			ui: { notify: () => {} },
		});
		expect(opts2.sections.repo_map).toContain("cached map body");

		// Original repomap.sum must keep the old hash rather than claiming the stale map covers b.ts, and cache lives under getAgentDir()
		const oldHash = crypto.createHash("sha1").update("a.ts\n").digest("hex");
		expect(fs.existsSync(path.join(fakeHome, ".pi", "repomaps"))).toBe(false);
		const cacheDirs = fs.readdirSync(path.join(agentDir, "repomaps"));
		expect(cacheDirs.length).toBe(1);
		expect(fs.readFileSync(path.join(agentDir, "repomaps", cacheDirs[0], "repomap.sum"), "utf8").trim()).toBe(oldHash);
	} finally {
		process.chdir(origCwd);
	}
});

test("long repo paths past 64 chars and punctuation-only differences do not collide in cache", async () => {
	const parent = path.join(fakeHome, "very-long-organization-parent-folder-that-exceeds-sixty-four-chars");
	const r1 = path.join(parent, "repo-one"), r2 = path.join(parent, "repo-two");
	fs.mkdirSync(r1, { recursive: true });
	fs.mkdirSync(r2, { recursive: true });
	const origCwd = process.cwd();
	try {
		for (const [repo, text] of [[r1, "map one"], [r2, "map two"]] as const) {
			process.chdir(repo);
			const before = setupHandler(() => "x.ts\n");
			const opts: any = { sections: {} };
			await before({ systemPromptOptions: opts }, {
				model: { provider: "halogen" },
				sessionManager: { getBranch: () => [] },
				modelRegistry: { find: () => ({ id: "ling3.0-tiny" }), complete: async () => ({ content: [{ type: "text", text }], usage: {} }) },
				ui: { notify: () => {} },
			});
			expect(opts.sections.repo_map).toContain(text);
		}
		// Re-visit repo one cleanly without hitting repo two's map
		process.chdir(r1);
		const before1b = setupHandler(() => "x.ts\n");
		const opts1b: any = { sections: {} };
		await before1b({ systemPromptOptions: opts1b }, {
			model: { provider: "halogen" },
			sessionManager: { getBranch: () => [] },
			modelRegistry: { find: () => ({ id: "ling3.0-tiny" }), complete: async () => ({ content: [{ type: "text", text: "rebuilt" }], usage: {} }) },
			ui: { notify: () => {} },
		});
		expect(opts1b.sections.repo_map).toContain("map one");

		// short paths that differ only in punctuation (foo-bar vs foo_bar) must also get separate cache entries
		const c1 = path.join(fakeHome, "foo-bar"), c2 = path.join(fakeHome, "foo_bar");
		fs.mkdirSync(c1, { recursive: true });
		fs.mkdirSync(c2, { recursive: true });
		for (const [repo, text] of [[c1, "dash map"], [c2, "underscore map"]] as const) {
			process.chdir(repo);
			const before = setupHandler(() => "x.ts\n");
			const opts: any = { sections: {} };
			await before({ systemPromptOptions: opts }, {
				model: { provider: "halogen" },
				sessionManager: { getBranch: () => [] },
				modelRegistry: { find: () => ({ id: "ling3.0-tiny" }), complete: async () => ({ content: [{ type: "text", text }], usage: {} }) },
				ui: { notify: () => {} },
			});
			expect(opts.sections.repo_map).toContain(text);
		}
	} finally {
		process.chdir(origCwd);
	}
});

test("session_start clears cached in-memory map so switching sessions starts fresh", async () => {
	const repo = path.join(fakeHome, "proj-switch");
	fs.mkdirSync(repo, { recursive: true });
	fs.writeFileSync(path.join(repo, "s.ts"), "export const v = 1;\n");
	const origCwd = process.cwd();
	process.chdir(repo);
	try {
		let files = "s.ts\n";
		let builds = 0;
		const h = setupHandlers(() => files);
		const mkCtx = () => ({
			model: { provider: "halogen" },
			sessionManager: { getBranch: () => [] },
			modelRegistry: {
				find: () => ({ id: "ling3.0-tiny" }),
				complete: async () => ({ content: [{ type: "text", text: `map-${++builds}` }], usage: {} }),
			},
			ui: { notify: () => {} },
		});
		const opts1: any = { sections: {} };
		await h.before_agent_start({ systemPromptOptions: opts1 }, mkCtx());
		expect(opts1.sections.repo_map).toContain("map-1");
		// Switch session with changed files: session_start resets autoFired & section so a fresh map is built
		files = "s.ts\nt.ts\n";
		await h.session_start();
		const opts2: any = { sections: {} };
		await h.before_agent_start({ systemPromptOptions: opts2 }, mkCtx());
		expect(opts2.sections.repo_map).toContain("map-2");
		expect(builds).toBe(2);
	} finally {
		process.chdir(origCwd);
	}
});

test("a cut-off or failed map is neither injected nor cached, so the next session builds it again", async () => {
	const repo = path.join(fakeHome, "proj-cut");
	fs.mkdirSync(repo, { recursive: true });
	const origCwd = process.cwd();
	process.chdir(repo);
	try {
		for (const stopReason of ["length", "error", "aborted", "stop"]) {
			const before = setupHandler(() => "a.ts\n");
			const opts: any = { sections: {} };
			await before({ systemPromptOptions: opts }, {
				model: { provider: "halogen" },
				sessionManager: { getBranch: () => [] },
				modelRegistry: { find: () => ({ id: "ling3.0-tiny" }), complete: async () => ({ content: [{ type: "text", text: `map ending in ${stopReason}` }], stopReason }) },
				ui: { notify: () => {} },
			});
			if (stopReason === "stop") expect(opts.sections.repo_map).toContain("map ending in stop");
			else expect(opts.sections.repo_map).toBeUndefined();
		}
	} finally {
		process.chdir(origCwd);
	}
});

test("non-git folder returns early without waking the sidecar", async () => {
	const dir = path.join(fakeHome, "not-a-git-repo");
	fs.mkdirSync(dir, { recursive: true });
	const origCwd = process.cwd();
	process.chdir(dir);
	try {
		let built = 0;
		const execCalls: string[] = [];
		const handlers: Record<string, any> = {};
		const ext = (await import("../extensions/ling-tiny-repomap.ts")).default;
		ext({
			on: (e: string, fn: any) => { handlers[e] = fn; },
			registerCommand: () => {},
			exec: async (cmd: string, args: string[]) => {
				execCalls.push(`${cmd} ${args.join(" ")}`);
				return { stdout: "", stderr: "", code: 128 };
			},
		} as any);
		const opts: any = { sections: {} };
		await handlers.before_agent_start({ systemPromptOptions: opts }, {
			model: { provider: "halogen" },
			sessionManager: { getBranch: () => [] },
			modelRegistry: { find: () => ({ id: "ling3.0-tiny" }), complete: async () => { built++; return { content: [], usage: {} }; } },
			ui: { notify: () => {} },
		});
		expect(opts.sections.repo_map).toBeUndefined();
		expect(built).toBe(0);
		expect(execCalls.some((c) => c.includes("systemctl"))).toBe(false);
	} finally {
		process.chdir(origCwd);
	}
});
