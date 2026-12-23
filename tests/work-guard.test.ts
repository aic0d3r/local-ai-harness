// run: bun test tests/   (guards bash from editing project source; scratch dirs and data text must pass)
import { expect, mock, test } from "bun:test";

const AGENT = (await import("node:fs")).mkdtempSync(`${(await import("node:os")).tmpdir()}/wg-agent-`); // no ui-ux-work skill; events land here
mock.module("@earendil-works/pi-coding-agent", () => ({ getAgentDir: () => AGENT }));
const { blocksBashEdit } = await import("../extensions/work-guard.ts");

const PROJ = "/home/me/proj";

test("blocks source edits routed through bash", () => {
	expect(blocksBashEdit("sed -i s/a/b/ x.go", PROJ)).toBe(true);
	expect(blocksBashEdit("perl -pi -e 's/a/b/' x.go", PROJ)).toBe(true);
	expect(blocksBashEdit("cat > a.go <<'EOF'\npackage x\nEOF", PROJ)).toBe(true);
	expect(blocksBashEdit("echo x >> src/main.ts", PROJ)).toBe(true);
	expect(blocksBashEdit("tee out.py", PROJ)).toBe(true);
	expect(blocksBashEdit("python3 - <<'PY'\nopen('a.go','w').write(s)\nPY", PROJ)).toBe(true);
	expect(blocksBashEdit("python3 -m pathlib -c \"Path('src/a.ts').write_text(s)\"", PROJ)).toBe(true);
	// mentioning /tmp is not working in /tmp: back up to /tmp, then sed -i the project file, is the habit this rule is for
	expect(blocksBashEdit("cp src/app.py /tmp/app.py.orig && sed -i 's/a/b/' src/app.py", PROJ)).toBe(true);
	expect(blocksBashEdit("echo x > /tmp/notes.md; sed -i s/a/b/ main.py", PROJ)).toBe(true);
});

test("python writing a non-source file, or a heredoc that only mentions .write(, is not a source edit", () => {
	expect(blocksBashEdit(`python3 -c "json.dump(c, open('config.json','w'))"`, PROJ)).toBe(false);
	expect(blocksBashEdit(`python3 -c "open('out.txt','w')"`, PROJ)).toBe(false);
	expect(blocksBashEdit("python3 - <<'PY'\n# don't call .write(\nx = 1\nPY", PROJ)).toBe(false);
});

test("python writing a source file through a variable is a source edit", () => {
	for (const c of [
		"python3 - <<'PY'\np='setup/tui.py'; s=open(p).read()\nopen(p,'w').write(s)\nPY",
		"python3 - <<'PY'\np = pathlib.Path(\"a.ts\"); p.write_text(s)\nPY",
		"python3 - <<'PY'\ndef sub(path, a, b):\n    p = pathlib.Path(path); p.write_text(p.read_text().replace(a, b))\nsub('a.sh', 'x', 'y')\nPY",
		"python3 - <<'PY'\nfor f in ['a.py', 'b.py']: open(f, 'w').write(s)\nPY",
		"python3 -c \"open('a.py', 'w', encoding='utf-8').write(s)\"",
	]) expect(blocksBashEdit(c, PROJ), c).toBe(true);
	for (const c of [
		"python3 - <<'PY'\np='config/profiles.json'; json.dump(d, open(p,'w'))\nPY",
		"python3 - <<'PY'\ns=open('a.py').read(); out='report.txt'; open(out,'w').write(s)\nPY",
		"python3 - <<'PY'\np='/tmp/a.py'; open(p,'w').write(s)\nPY",
	]) expect(blocksBashEdit(c, PROJ), c).toBe(false);
});

test("sed -i on docs, config and scratch files passes; a source file or an unreadable target blocks", () => {
	for (const c of ["sed -i 's/a/b/' CHANGELOG.md docs/x.md", "sed -i 's/a/b/' \"x.md\"", "sed -i s/a/b/ config/a.json", "sed -i 's/a/b/' /var/tmp/x.py", "perl -pi -e 's/a/b/' README.md"])
		expect(blocksBashEdit(c, PROJ), c).toBe(false);
	for (const c of ["sed -i 's/a/b/' x.md a.py", "sed -i 's/a/b/' x.md; sed -i 's/a/b/' a.py", "sed -i 's/a/b/' x.md \"a.py\"", "sed -i 's/a/b/' $f", "sed -i 's/a/b/' \"$f\""])
		expect(blocksBashEdit(c, PROJ), c).toBe(true);
});

test("/var/tmp is scratch space too", () => {
	expect(blocksBashEdit("cat > /var/tmp/t.sh <<'EOF'\nx\nEOF", PROJ)).toBe(false);
	expect(blocksBashEdit("cd /var/tmp/audit/repo && sed -i s/a/b/ x.ts", PROJ)).toBe(false);
	expect(blocksBashEdit("sed -i s/a/b/ x.go", "/var/tmp/x")).toBe(false);
	expect(blocksBashEdit("echo x > /var/tmpx/a.py", PROJ)).toBe(true);
});

test("quoted text is data: grep/echo/commit messages that mention sed -i pass, a real sed -i still blocks", () => {
	expect(blocksBashEdit(`grep -n "sed -i" setup.sh`, PROJ)).toBe(false);
	expect(blocksBashEdit(`grep -n -e 'sed -i' -e "perl -pi" src/`, PROJ)).toBe(false);
	expect(blocksBashEdit(`git commit -m "stop sed -i in upgrade scripts"`, PROJ)).toBe(false);
	expect(blocksBashEdit(`echo 'use sed -i here'`, PROJ)).toBe(false);
	expect(blocksBashEdit(`sed -i 's/a/b/' x.go`, PROJ)).toBe(true);
	expect(blocksBashEdit(`sed -i "s/a/b/" x.go`, PROJ)).toBe(true);
	expect(blocksBashEdit(`bash -c "sed -i s/a/b/ x.go"`, PROJ)).toBe(true);
	expect(blocksBashEdit(`find . -name '*.go' | xargs sed -i 's/a/b/'`, PROJ)).toBe(true);
});

test("a redirect inside quotes is data: arrows in commit messages and grep patterns", () => {
	for (const c of [`git commit -m "move helpers -> utils.py"`, `grep -rn "=> index.ts" docs/`, `grep -n 'tee out.py' notes`, `git commit -m 'a > b.py'`])
		expect(blocksBashEdit(c, PROJ), c).toBe(false);
	for (const c of [`bash -c "echo x > a.py"`, `echo "a -> b" > a.py`, `echo x > "a.py"`, "# don't\necho x > a.py", "python3 gen.py > 'a.py'"])
		expect(blocksBashEdit(c, PROJ), c).toBe(true);
});

test("lets scratch work, reads and build/test commands through", () => {
	expect(blocksBashEdit("cd /tmp; python3 - <<'PY'\nopen('p.py','w').write(s)\nPY", PROJ)).toBe(false);
	expect(blocksBashEdit("cd /tmp && sed -i s/a/b/ scratch.py", PROJ)).toBe(false);
	expect(blocksBashEdit("cd /tmpx && sed -i s/a/b/ x.py", PROJ)).toBe(true); // /tmpx is not the temp dir
	expect(blocksBashEdit("sed -i s/a/b/ x.go", "/tmp")).toBe(false);
	// a mktemp'd variable is a temp dir; any other variable is not
	expect(blocksBashEdit("H=$(mktemp -d); git show HEAD:setup/mcp.py > $H/mcp_old.py", PROJ)).toBe(false);
	expect(blocksBashEdit("D=$(mktemp -d) && echo x >> ${D}/a.ts", PROJ)).toBe(false);
	expect(blocksBashEdit("H=$(mktemp -d); echo x > $SRC/a.py", PROJ)).toBe(true);
	expect(blocksBashEdit("echo x > $H/a.py", PROJ)).toBe(true);
	expect(blocksBashEdit("cmd 2>&1 | tail -3", PROJ)).toBe(false);
	expect(blocksBashEdit("node -e 'if (s.length > 72) { throw 1 }' 2>&1 | tail -5", PROJ)).toBe(false);
	expect(blocksBashEdit("curl -s -d '{\"a\":1}' -o /dev/null url/v1/x", PROJ)).toBe(false);
	expect(blocksBashEdit("timeout 12 bash ~/x/scripts/halogen-top.sh 2 2>&1 | tail -3", PROJ)).toBe(false);
	expect(blocksBashEdit("go test ./...", PROJ)).toBe(false);
	expect(blocksBashEdit("sed -n 1,5p a.go", PROJ)).toBe(false);
});

test("the skill-first rule only applies where the skill is installed", async () => {
	const fs = await import("node:fs"), os = await import("node:os"), path = await import("node:path");
	const { skillInstalled } = await import("../extensions/work-guard.ts");
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "wg-"));
	expect(skillInstalled(dir)).toBe(false);
	fs.mkdirSync(path.join(dir, "skills", "ui-ux-work"), { recursive: true });
	fs.writeFileSync(path.join(dir, "skills", "ui-ux-work", "SKILL.md"), "x");
	expect(skillInstalled(dir)).toBe(true);
});

test("commit reminder: a UI edit after the last render warns once; a render in between clears it", async () => {
	const { default: workGuard } = await import("../extensions/work-guard.ts");
	const on: Record<string, any> = {};
	workGuard({ on: (e: string, f: any) => { on[e] = f; } } as any);
	const notes: string[] = [];
	const call = (toolName: string, input: any = {}) => on.tool_call({ toolName, input }, { cwd: PROJ, ui: { notify: (m: string) => notes.push(m) } });
	await call("edit", { path: "src/app.css" });
	await on.tool_result({ content: [{ type: "image" }] });
	await call("commit");
	expect(notes).toEqual([]);
	await call("edit", { path: "src/app.css" }); // edited again after the screenshot: nothing rendered it
	await call("commit");
	await call("commit");
	expect(notes.length).toBe(1);
});

test("UI paths and the skill file match with Windows backslashes too", async () => {
	const { UI_PATH, SKILL } = await import("../extensions/work-guard.ts");
	for (const p of ["src/app.css", "src\\app.css", "C:\\p\\components\\x.ts", "/p/ui/x.ts"]) expect(UI_PATH.test(p)).toBe(true);
	for (const p of ["src/main.ts", "C:\\p\\src\\main.ts", "/p/guide/x.ts"]) expect(UI_PATH.test(p)).toBe(false);
	expect(SKILL.test("/h/.pi/agent/skills/ui-ux-work/SKILL.md")).toBe(true);
	expect(SKILL.test("C:\\Users\\me\\.pi\\agent\\skills\\ui-ux-work\\SKILL.md")).toBe(true);
});
