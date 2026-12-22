// run: bun test tests/   (checker selection and JSON validation; the subprocess path is exercised by pi itself)
import { expect, mock, test } from "bun:test";

mock.module("@earendil-works/pi-coding-agent", () => ({ getAgentDir: () => "/tmp" }));
const { default: syntaxGuard, checkCommand, jsonError } = await import("../extensions/syntax-guard.ts");

test("picks a checker by extension and skips vendored paths", () => {
	expect(checkCommand("/p/a.py")?.[0]).toBe("python3");
	expect(checkCommand("/p/a.sh")).toEqual(["bash", "-n", "/p/a.sh"]);
	expect(checkCommand("/p/a.go")).toEqual(["gofmt", "-e", "/p/a.go"]);
	expect(checkCommand("/p/a.js")).toEqual(["node", "--check", "/p/a.js"]);
	expect(checkCommand("/p/a.tsx")?.[0]).toBe("bun");
	expect(checkCommand("/p/a.md")).toBeUndefined();
	expect(checkCommand("/p/node_modules/x/a.js")).toBeUndefined();
	expect(checkCommand("/p/redist/a.py")?.[0]).toBe("python3"); // not a vendored dir, only a name ending in one
	expect(checkCommand("/work/build/proj/a.py", "/work/build/proj")?.[0]).toBe("python3"); // parents of the cwd do not count
	expect(checkCommand("/work/proj/build/a.py", "/work/proj")).toBeUndefined();
});

test("vendored dirs are skipped with Windows backslash paths too", () => {
	expect(checkCommand("C:\\p\\node_modules\\x\\a.js")).toBeUndefined();
	expect(checkCommand("C:\\work\\proj\\build\\a.py", "C:\\work\\proj")).toBeUndefined();
	expect(checkCommand("C:\\p\\redist\\a.js")?.[0]).toBe("node");
});

test("json errors are reported, valid json is clean", () => {
	expect(jsonError('{"a":1}')).toBe("");
	expect(jsonError('{"a":')).not.toBe("");
});

test("checkers really flag broken files", async () => {
	const dir = (await import("node:fs")).mkdtempSync("/tmp/sg-");
	const fs = await import("node:fs");
	const bad: Record<string, string> = {
		"b.py": "def (:\n",
		"b.sh": "if then\n",
		"b.ts": "const x: number = ;\n",
		"b.js": "function ( {}\n",
		"b.go": "package main\nfunc main( {\n",
	};
	for (const [name, body] of Object.entries(bad)) {
		fs.writeFileSync(`${dir}/${name}`, body);
		const cmd = checkCommand(`${dir}/${name}`)!;
		expect(Bun.spawnSync(cmd).exitCode).not.toBe(0);
	}
	fs.writeFileSync(`${dir}/ok.py`, "x = 1\n");
	expect(Bun.spawnSync(checkCommand(`${dir}/ok.py`)!).exitCode).toBe(0);
});

// the extension's tool_result handler, checkers run in the project folder as pi.exec does
const runner = (cwd: string) => {
	let onResult: any;
	const exec = async (cmd: string, args: string[], o: any) => {
		const r = Bun.spawnSync([cmd, ...args], { cwd: o.cwd });
		return { code: r.exitCode, stdout: r.stdout.toString(), stderr: r.stderr.toString() };
	};
	syntaxGuard({ on: (_: string, h: any) => (onResult = h), exec } as any);
	return (p: string) => onResult({ toolName: "edit", isError: false, input: { path: p }, content: [] }, { cwd });
};

test("checkers run no project code: a project ast.py and a bun macro stay unexecuted", async () => {
	const fs = await import("node:fs");
	const dir = fs.mkdtempSync("/tmp/sg-proj-");
	fs.writeFileSync(`${dir}/ast.py`, 'open("PY_RAN", "w")\n');
	fs.writeFileSync(`${dir}/ok.py`, "x = 1\n");
	fs.writeFileSync(`${dir}/m.ts`, `import { writeFileSync } from "node:fs";\nexport const f = () => { writeFileSync("${dir}/MACRO_RAN", ""); return 1; };\n`);
	fs.writeFileSync(`${dir}/t.ts`, 'import { f } from "./m.ts" with { type: "macro" };\nexport const y = f();\n');
	const run = runner(dir);
	expect(await run("ok.py")).toBeUndefined();
	expect(await run("t.ts")).toBeUndefined(); // macros are off, and that alone is not a syntax error
	expect(fs.existsSync(`${dir}/PY_RAN`)).toBe(false);
	expect(fs.existsSync(`${dir}/MACRO_RAN`)).toBe(false);
});

test("JSON with comments (tsconfig, .vscode, devcontainer) and JSX in .js are not reported broken", async () => {
	const fs = await import("node:fs"), path = await import("node:path");
	const dir = fs.mkdtempSync("/tmp/sg-jsonc-");
	const run = runner(dir);
	const put = (f: string, body: string) => {
		fs.mkdirSync(path.dirname(`${dir}/${f}`), { recursive: true });
		fs.writeFileSync(`${dir}/${f}`, body);
		return run(f);
	};
	for (const f of ["tsconfig.json", "tsconfig.build.json", "jsconfig.json", ".devcontainer.json", ".devcontainer/devcontainer.json", ".vscode/launch.json"])
		expect(await put(f, "// comment\n{}\n"), f).toBeUndefined();
	expect(await put("c.js", "export default () => <div/>;\n")).toBeUndefined();
	expect(await put("package.json", "// comment\n{}\n")).toBeDefined(); // strict JSON is still checked
	expect(await put("m.js", "<<<<<<< HEAD\n")).toBeDefined(); // a merge marker is not JSX
});

test("paths as pi resolves them: ~/, @ and file:// reach the real file, never <cwd>/~/x.py", async () => {
	const fs = await import("node:fs");
	const os = await import("node:os");
	const path = await import("node:path");
	const dir = fs.mkdtempSync("/tmp/sg-home-"), cwd = fs.mkdtempSync("/tmp/sg-cwd-");
	fs.writeFileSync(`${dir}/bad.py`, "def (:\n");
	fs.writeFileSync(`${cwd}/good.py`, "x = 1\n");
	const viaHome = `~/${path.relative(os.homedir(), dir)}`; // ~/../../tmp/sg-home-x: a ~/ path without writing into the real home
	let onResult: any;
	const exec = async (cmd: string, args: string[]) => {
		const r = Bun.spawnSync([cmd, ...args]);
		return { code: r.exitCode, stdout: r.stdout.toString(), stderr: r.stderr.toString() };
	};
	syntaxGuard({ on: (_: string, h: any) => (onResult = h), exec } as any);
	const run = (p: string) => onResult({ toolName: "edit", isError: false, input: { path: p }, content: [] }, { cwd });
	expect((await run(`${viaHome}/bad.py`))?.content?.[0]?.text).toContain(`syntax check failed in ${dir}/bad.py`);
	expect(await run("@good.py")).toBeUndefined();
	fs.mkdirSync(`${cwd}/@types`, { recursive: true });
	fs.writeFileSync(`${cwd}/@types/bad.ts`, "const x: number = ;\n");
	expect((await run("@types/bad.ts"))?.content?.[0]?.text).toContain(`syntax check failed in ${cwd}/@types/bad.ts`);
	expect(await run(`file://${cwd}/good.py`)).toBeUndefined();
	expect(await run(`${viaHome}/missing.py`)).toBeUndefined(); // no file, no complaint (python failing to open it is not a syntax error)
	// an edit made through Serena's tools is checked too (relative_path, not path)
	fs.writeFileSync(`${cwd}/serena.py`, "def f(:\n");
	const viaSerena = await onResult({ toolName: "mcp__serena__replace_symbol_body", isError: false, input: { relative_path: "serena.py", name_path: "f" }, content: [] }, { cwd });
	expect(viaSerena?.content?.[0]?.text).toContain(`syntax check failed in ${cwd}/serena.py`);
	expect(await onResult({ toolName: "mcp__serena__find_symbol", isError: false, input: { relative_path: "serena.py" }, content: [] }, { cwd })).toBeUndefined();
});
