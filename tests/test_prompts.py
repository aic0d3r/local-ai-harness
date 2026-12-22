"""python3 tests/test_prompts.py - the wizard's and the shell's questions: a typo in a long menu asks again (it used to pick
option 1), Esc closes the settings menu, a long question wraps inside a 40-column terminal, Ctrl-C/Ctrl-D/Esc cancel the
shell prompt, and with no terminal the default is taken and said."""
import builtins, contextlib, fcntl, io, os, pty, re, select, struct, subprocess, sys, tempfile, termios, time, types

os.environ["PI_CODING_AGENT_DIR"] = tempfile.mkdtemp()  # isolate from the user's real harness-tuned.json
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "setup"))
import harness as h

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


class Tty:
    def isatty(self):
        return True


class NoTty:
    def isatty(self):
        return False


@contextlib.contextmanager
def fake(stdin, keys=None, inputs=None):
    """Swap stdin, key(), input() and gum lookup for the test; restored afterwards."""
    saved = sys.stdin, h.key, builtins.input, h.shutil.which
    sys.stdin = stdin
    if keys is not None:
        it = iter(keys)
        h.key = lambda: next(it)
    if inputs is not None:
        it2 = iter(inputs)
        builtins.input = lambda prompt="": next(it2)
    h.shutil.which = lambda c, *a, **k: None  # no gum: the plain prompts
    try:
        yield
    finally:
        sys.stdin, h.key, builtins.input, h.shutil.which = saved


def run_menu(options, esc=None, keys=None, inputs=None):
    buf = io.StringIO()
    with fake(Tty(), keys=keys, inputs=inputs), contextlib.redirect_stdout(buf):
        try:
            return h.choose("Which?", options, False, esc=esc), buf.getvalue()
        except SystemExit as e:
            return ("exit", e.code), buf.getvalue()


ten = [f"option {i}" for i in range(1, 11)]

# a typo in a menu of 10 asks again; a real number picks; Enter picks the first
r, out = run_menu(ten, inputs=["abc", "99", "3"])
assert r == "option 3" and "type 1-10" in out, (r, out)
r, _ = run_menu(ten, inputs=[""])
assert r == "option 1", r
# Esc in the long menu cancels, or returns the menu's own answer (settings: done)
r, _ = run_menu(ten, inputs=["\x1b"])
assert r == ("exit", 130), r
r, _ = run_menu(ten, esc="done", inputs=["\x1b"])
assert r == "done", r
print("ok: long menus re-ask on a typo; Esc cancels, or closes the settings menu")

# short menus: a bad key says what works and asks again; Esc closes the settings menu
r, out = run_menu(["a", "b", "c"], keys=["x", "2"])
assert r == "b" and "type 1-3" in out, (r, out)
r, _ = run_menu(["a", "b", "c"], esc="done", keys=["\x1b"])
assert r == "done", r
r, _ = run_menu(["a", "b", "c"], keys=["\x1b"])
assert r == ("exit", 130), r
print("ok: short menus hint on a bad key; Esc closes settings")

# Esc in a submenu goes back one level (returns BACK) instead of quitting; the top level still closes quietly
r, out = run_menu(["a", "b"], esc=h.BACK, keys=["\x1b"])
assert r is h.BACK, r
assert "Esc = back" in out, out
r, out = run_menu(["a", "b"], esc="done", keys=["\x1b"])
assert r == "done" and "Esc = done" in out, (r, out)
# a submenu that is not in back mode still cancels (the wizard is unchanged)
r, _ = run_menu(["a", "b"], keys=["\x1b"])
assert r == ("exit", 130), r
print("ok: Esc = back in submenus, Esc = done at the top, cancels elsewhere")

# gum exits 1 for Esc and 130 for Ctrl-C: 1 goes back, 130 still quits everything
class FakeGum:
    def __init__(self, code):
        self.returncode, self.stdout = code, ""


gum_kwargs = []
for code, expect in ((1, h.BACK), (130, ("exit", 130))):
    buf = io.StringIO()
    real_run = h.subprocess.run
    try:
        with fake(Tty()), contextlib.redirect_stdout(buf):
            h.shutil.which = lambda c, *a, **k: "/usr/bin/gum"  # after fake(): it hides gum on entry
            h.subprocess.run = lambda *a, **k: gum_kwargs.append(k) or FakeGum(code)
            try:
                got = h.choose("Which?", ["a", "b"], False, esc=h.BACK)
            except SystemExit as e:
                got = ("exit", e.code)
    finally:
        h.subprocess.run = real_run
    assert got == expect, (code, got)
# yes/no goes through gum too
real_run = h.subprocess.run
try:
    with fake(Tty()), contextlib.redirect_stdout(io.StringIO()):
        h.shutil.which = lambda c, *a, **k: "/usr/bin/gum"
        h.subprocess.run = lambda *a, **k: gum_kwargs.append(k) or types.SimpleNamespace(returncode=0, stdout="Yes\n")
        assert h.ask_yn("Download it?") is True
finally:
    h.subprocess.run = real_run
assert len(gum_kwargs) == 3, gum_kwargs
# gum draws its menu on stderr: capturing it left a blank menu (673095f)
assert all("stderr" not in k and not k.get("capture_output") for k in gum_kwargs), gum_kwargs
print("ok: gum Esc (1) goes back, gum Ctrl-C (130) quits, gum's menu reaches the terminal")

# all menus (short, long, or titled) use uniform gum choose (arrow keys, single Esc = back, real headers)
calls, replies = [], iter(["option 7\n"])
real_run = h.subprocess.run
try:
    with fake(Tty()), contextlib.redirect_stdout(io.StringIO()) as buf:
        h.shutil.which = lambda c, *a, **k: "/usr/bin/gum"
        h.subprocess.run = lambda a, **k: calls.append(a) or types.SimpleNamespace(returncode=0, stdout=next(replies))
        assert h.choose("Which?", ten, False, esc=h.BACK) == "option 7"
        assert [c[1] for c in calls] == ["choose"] and "Esc = back" in buf.getvalue(), (calls, buf.getvalue())
        calls.clear(); replies = iter(["option 2\n"])
        assert h.choose("Which?", ten[:9], False) == "option 2" and calls[0][1] == "choose"
        calls.clear(); replies = iter(["option 3\n"])
        assert h.choose("Which?", ["title", *ten], False, headers=["title"]) == "option 3" and calls[0][1] == "choose"
finally:
    h.subprocess.run = real_run
print("ok: all menus use uniform gum choose (arrow keys, single Esc, headers)")

# the config submenus return BACK instead of exiting, and write nothing when they do
buf = io.StringIO()
with fake(Tty(), keys=["\x1b"], inputs=["\x1b"]), contextlib.redirect_stdout(buf):  # Strata's menu is past 9 rows: a line prompt
    assert h.ask_model("strata", back=True) is h.BACK, "ask_model did not go back"
buf = io.StringIO()
with fake(Tty(), keys=["\x1b"]), contextlib.redirect_stdout(buf):
    assert h.ask_weights("halogen", back=True) is h.BACK, "ask_weights did not go back"
print("ok: model and weights submenus go back")

# the question: headline first, detail under it
assert h.question_text("Run it? ~2x faster commits, holds GPU memory.") == "Run it?\n  ~2x faster commits, holds GPU memory.", h.question_text("x? y")
assert h.question_text("Continue?") == "Continue?"
# a trailing question mark is the headline's end, not the whole sentence (this used to be one long wrapped line)
assert h.head_detail("Download it? ~124 GB into /m, 900 GB free") == ("Download it?", "~124 GB into /m, 900 GB free")
assert h.head_detail("No question mark here") == ("No question mark here", "")
print("ok: question split into headline and detail")

# every question in the wizard keeps a one-line headline: gum cuts a header off at the window edge instead of wrapping it
import ast
_tree = ast.parse(open(os.path.join(ROOT, "setup", "harness.py")).read())
_wide = []
for _n in ast.walk(_tree):
    if isinstance(_n, ast.Call) and isinstance(_n.func, ast.Name) and _n.func.id in ("choose", "ask_yn", "ask_once"):
        _i = 0 if _n.func.id != "ask_once" else 1
        if len(_n.args) > _i:
            _a = _n.args[_i]
            if isinstance(_a, ast.Constant) and isinstance(_a.value, str) and "{" not in _a.value:
                _head = h.head_detail(_a.value)[0]
                if len(_head) > 62:
                    _wide.append((_n.lineno, _head))
assert not _wide, _wide
print("ok: every question headline fits one line")

# no terminal: the default is taken and the output says which answer it was
buf = io.StringIO()
with fake(NoTty()), contextlib.redirect_stdout(buf):
    assert h.ask_yn("Start it?", True) is True
    assert h.choose("Which?", ["a", "b"], False) == "a"
assert "Start it? -> yes (no terminal: default)" in buf.getvalue() and "Which? -> a (no terminal: default)" in buf.getvalue(), buf.getvalue()
print("ok: no terminal takes the default and says so")


def pty_run(argv, cols, keys=(), env_extra=None):
    """Run argv on a real pseudo-terminal of `cols` columns, send the keys one by one, return (exit code, plain output)."""
    m, s = pty.openpty()
    fcntl.ioctl(s, termios.TIOCSWINSZ, struct.pack("HHHH", 24, cols, 0, 0))

    def controlling():  # the pty becomes the controlling terminal, so Ctrl-C reaches the child
        os.setsid()
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    env = {k: v for k, v in os.environ.items() if k not in ("COLUMNS", "LINES")}  # COLUMNS would override the size
    env.update(env_extra or {})
    p = subprocess.Popen(argv, stdin=s, stdout=s, stderr=s, preexec_fn=controlling, env=env, close_fds=True)
    os.close(s)
    out, t0, sent = b"", time.time(), 0
    while time.time() - t0 < 8:
        if sent < len(keys) and time.time() - t0 > 0.6 + 0.4 * sent:
            os.write(m, keys[sent]); sent += 1
        if select.select([m], [], [], 0.1)[0]:
            try:
                out += os.read(m, 4096)
            except OSError:
                break
        elif p.poll() is not None:
            break
    rc = p.poll()
    if rc is None:  # printed already but not reaped yet: give the exit a moment, do not call that a hang
        try:
            rc = p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            rc = "hung"
    return rc, ANSI.sub("", out.decode(errors="replace")).replace("\r", "")


# the real yes/no in a 40-column terminal: no line runs past the edge, and Enter takes the default (yes)
PY_YN = ("import sys; sys.path.insert(0, sys.argv[1]); import harness as h; h.shutil.which = lambda c, *a, **k: None\n"
         "print('ANSWER', h.ask_yn(sys.argv[2], True))")
long_q = "Run the ling-tiny sidecar? ~2x faster commits and compaction, holds about 8 GiB of GPU memory (No = the main model writes them)."
rc, out = pty_run([sys.executable, "-c", PY_YN, os.path.join(ROOT, "setup"), long_q], 40, keys=(b"\r",),
                  env_extra={"PI_CODING_AGENT_DIR": "/tmp/prompt-test-agent"})
assert rc == 0 and "ANSWER True" in out, (rc, out)
for line in out.splitlines():
    assert len(line) <= 40, (len(line), line)
assert "(Enter = yes, Esc cancels)" in out, out
print("ok: a long question wraps inside 40 columns")

# inside ./harness config, Esc at a yes/no answers No (back to the menu) instead of quitting everything
PY_YN_MENU = PY_YN.replace("print(", "h.IN_MENU = True; print(", 1)
rc, out = pty_run([sys.executable, "-c", PY_YN_MENU, os.path.join(ROOT, "setup"), "Restart gufo?"], 80, keys=(b"\x1b",),
                  env_extra={"PI_CODING_AGENT_DIR": "/tmp/prompt-test-agent"})
assert rc == 0 and "ANSWER False" in out and "Esc = no" in out, (rc, out)
print("ok: Esc at a yes/no in the settings menu answers No")

# a maximized window must not give very long lines: the wrap stops at 78 columns even in a 200-column terminal
rc, out = pty_run([sys.executable, "-c", PY_YN, os.path.join(ROOT, "setup"), long_q], 200, keys=(b"\r",),
                  env_extra={"PI_CODING_AGENT_DIR": "/tmp/prompt-test-agent"})
assert rc == 0 and "ANSWER True" in out, (rc, out)
longest = max(len(line) for line in out.splitlines())
assert longest <= 78, (longest, out)
print("ok: a wide terminal still wraps at 78 columns")

# shell prompt: Enter takes the default, y answers; Esc+Enter, Ctrl-C and Ctrl-D cancel (exit 130); no terminal aborts
SH = ["bash", "-c", f"source {os.path.join(ROOT, 'scripts', 'lib-prompt.sh')}; prompt_yn 'download now?' n 'about 4 GB'; echo rc=$?"]
rc, out = pty_run(SH, 80, keys=(b"y\r",))
assert rc == 0 and "rc=0" in out and "about 4 GB" in out, (rc, out)
rc, out = pty_run(SH, 80, keys=(b"\r",))
assert rc == 0 and "rc=1" in out, (rc, out)
for keys in [(b"\x1b\r",), (b"\x03",), (b"\x04",)]:
    rc, out = pty_run(SH, 80, keys=keys)
    assert rc == 130 and "cancelled" in out and "rc=" not in out, (keys, rc, out)
r = subprocess.run(SH, stdin=subprocess.DEVNULL, capture_output=True, text=True)
assert r.returncode == 1 and "aborted" in r.stderr, (r.returncode, r.stderr)
print("ok: shell prompt: default, answers, cancel on Esc / Ctrl-C / Ctrl-D, aborts with no terminal")

# pick_rows (./harness prune): space ticks/unticks, arrows/j/k move, Enter on nothing returns [], Esc backs out or cancels
PY_PICK = ("import json, sys; sys.path.insert(0, sys.argv[1]); import tui\n"
           "esc = tui.BACK if sys.argv[2] == 'back' else None\n"
           "kw = json.loads(sys.argv[4]) if len(sys.argv) > 4 else {}\n"
           "r = tui.pick_rows('Delete which?', json.loads(sys.argv[3]), esc=esc, **kw)\n"
           "print('PICKED', 'BACK' if r is tui.BACK else json.dumps(r))")
rows_json = '["everything (10 GB)", "gufo: set A (6 GB)", "osmos: set B (4 GB)"]'
rc, out = pty_run([sys.executable, "-c", PY_PICK, os.path.join(ROOT, "setup"), "", rows_json], 80,
                  keys=(b"\x1b[B", b" ", b"\x1b[B", b" ", b"\x1b[A", b" ", b"\r"))
assert rc == 0 and 'PICKED ["osmos: set B (4 GB)"]' in out, (rc, out)
rc, out = pty_run([sys.executable, "-c", PY_PICK, os.path.join(ROOT, "setup"), "", rows_json], 80, keys=(b"\r",))
assert rc == 0 and "PICKED []" in out and "nothing ticked" in out, (rc, out)
rc, out = pty_run([sys.executable, "-c", PY_PICK, os.path.join(ROOT, "setup"), "back", rows_json], 80, keys=(b"\x1b",))
assert rc == 0 and "PICKED BACK" in out, (rc, out)
rc, out = pty_run([sys.executable, "-c", PY_PICK, os.path.join(ROOT, "setup"), "", rows_json], 80, keys=(b"\x1b[B \x1b[B \r",))
assert rc == 0 and 'PICKED ["gufo: set A (6 GB)", "osmos: set B (4 GB)"]' in out, (rc, out)
# wide + ANSI-colored rows stay in checkbox mode (clipped with '…'), never falling back to numbered input
wide_json = __import__("json").dumps(["everything \033[1;31m(200.0 GB)\033[0m", "gufo: " + "x" * 95 + " \033[33m(40.0 GB)\033[0m"])
rc, out = pty_run([sys.executable, "-c", PY_PICK, os.path.join(ROOT, "setup"), "", wide_json], 80, keys=(b"\x1b[B \r",))
assert rc == 0 and "pick numbers" not in out and "\u2026" in out and 'PICKED ["gufo: ' in out, (rc, out)
# live summary: ticked count, their total, and free now -> free after (sizes in bytes)
sizes_json = __import__("json").dumps({"sizes": [10**10, 6 * 10**9, 4 * 10**9], "free": 100 * 10**9})
rc, out = pty_run([sys.executable, "-c", PY_PICK, os.path.join(ROOT, "setup"), "", rows_json, sizes_json], 80,
                  keys=(b"\x1b[B ", b"\r"))
assert rc == 0 and "1 ticked \u00b7 6.0 GB \u00b7 free 100.0 GB \u2192 106.0 GB" in out, (rc, out)
print("ok: pick_rows ticks/unticks with space, handles empty Enter, Esc back, batched keys, wide/colored rows and the live size total")

# choose() with gum: wide and ANSI-colored rows stay in arrow mode (clipped with '…') and map back to the exact original option
wide_opt = "reclaim        \033[33m678.0 GB\033[0m  \033[2m" + "x" * 210 + "\033[0m"
assert h.tui.fits(["\033[33m" + "a" * 198 + "\033[0m"])  # ANSI escapes do not count toward visible width
real_run = h.subprocess.run
gum_seen = []
try:
    with fake(Tty()), contextlib.redirect_stdout(io.StringIO()):
        h.shutil.which = lambda c, *a, **k: "/usr/bin/gum"
        def fake_gum(cmd, **kw):
            gum_seen.append(cmd)
            # gum prints the plain (ANSI-stripped) text of the chosen row
            plain = h.tui._ANSI.sub("", cmd[-1])
            return types.SimpleNamespace(returncode=0, stdout=plain + "\n")
        h.subprocess.run = fake_gum
        got = h.choose("Change which setting?", ["── upkeep", "other", wide_opt], False, esc="done", headers=["── upkeep"])
finally:
    h.subprocess.run = real_run
assert got == wide_opt and gum_seen and "\u2026" in gum_seen[0][-1], (got, gum_seen)
print("ok: choose keeps gum on wide/ANSI rows and maps plain output back to the exact option")

# choose() with section headers on a real PTY: arrows jump right over headers (never selectable)
PY_HDR = ("import sys; sys.path.insert(0, sys.argv[1]); import tui\n"
          "opts = ['Pick an engine instead', '── models', 'Model A', 'Model B', '── tools', 'config']\n"
          "r = tui.choose('Which model?', opts, False, esc=tui.BACK, headers=['── models', '── tools'], start='Model A')\n"
          "print('CHOSEN', 'BACK' if r is tui.BACK else r)")
# Up from Model A skips '── models' straight to 'Pick an engine instead'
rc, out = pty_run([sys.executable, "-c", PY_HDR, os.path.join(ROOT, "setup")], 80, keys=(b"\x1b[A", b"\r"))
assert rc == 0 and "CHOSEN Pick an engine instead" in out and "> ── models" not in out and "> ── tools" not in out, (rc, out)
# Down twice from Model A -> Model B -> skips '── tools' straight to 'config'
rc, out = pty_run([sys.executable, "-c", PY_HDR, os.path.join(ROOT, "setup")], 80, keys=(b"\x1b[B", b"\x1b[B", b"\r"))
assert rc == 0 and "CHOSEN config" in out and "> ── models" not in out and "> ── tools" not in out, (rc, out)
# Esc backs out cleanly
rc, out = pty_run([sys.executable, "-c", PY_HDR, os.path.join(ROOT, "setup")], 80, keys=(b"\x1b",))
assert rc == 0 and "CHOSEN BACK" in out, (rc, out)
print("ok: choose skips section headers on arrow keys in a real PTY")

# setup UX: notice splits notes URL, OK: gets ✓ under StepTracker, summary_row keeps ·-items whole, update_offer preserves CIRU version
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    h.tui.notice("CIRU · Ciru CROWN Q8-class befa0be → a760efe · notes: https://huggingface.co/ciruai/Qwen4-35B-A3B-Ciru-CROWN/commits/main")
assert buf.getvalue() == "CIRU · Ciru CROWN Q8-class befa0be → a760efe\n  notes: https://huggingface.co/ciruai/Qwen4-35B-A3B-Ciru-CROWN/commits/main\n", buf.getvalue()
assert h.tui.format_sub_prefix("OK: CIRU befa0be → a760efe, validated and pinned") == "  ✓ CIRU befa0be → a760efe, validated and pinned"
row = h.tui.summary_row("extras", ["preset balanced ·", "sidecar off ·", "voice off ·", "update check on ·", "bench sharing ask", "(change: ./harness config)"], 80)
assert "bench sharing ask" in row, row  # never split mid-phrase across lines
import upkeep as _upkeep
real_eu, real_ou, real_pref = _upkeep.engine_update, _upkeep.offer_upgrade, _upkeep.common.update_pref
try:
    _upkeep.common.update_pref = lambda: "1"
    _upkeep.engine_update = lambda e: "CIRU · Ciru CROWN Q8-class befa0be → a760efe · notes: https://example.com"
    _upkeep.offer_upgrade = lambda e, m, deferred=False: deferred is True
    with fake(Tty()):
        assert _upkeep.update_offer("ciru") == "CIRU · Ciru CROWN Q8-class befa0be → a760efe"
finally:
    _upkeep.engine_update, _upkeep.offer_upgrade, _upkeep.common.update_pref = real_eu, real_ou, real_pref
print("ok: setup UX polish (notice URL split, OK -> ✓, extras wrapping, CIRU update_offer label)")

# ./harness use UX matches setup: single 'about to' + Continue?, compact install_extensions, numbered StepTracker headers
saved_use = {n: getattr(h, n) for n in ("detect", "plan_start", "prepare_start", "bring_up", "install_extensions", "finish", "ask_yn", "active", "measured", "sidecar_up")}
try:
    asked_use, calls_use = [], []
    h.detect = lambda: {"engines": [{"engine": "gufo", "port": 8080, "models": ["qwen4"]}]}
    h.active = lambda: {"engine": "gufo"}
    h.measured = lambda e, m: True
    h.sidecar_up = lambda: False
    h.plan_start = lambda e, r, ask_start=True, ask=True, upgrade="": calls_use.append(f"plan ask={ask}") or {"stop": ["gufo"], "download": False, "weights": None}
    h.prepare_start = lambda p, r, say=lambda k: None: say("stop") or calls_use.append("prep") or True
    h.bring_up = lambda d, e, p, y, mod="", esc=None: calls_use.append(f"up {e}") or (e, "ciru-m")
    h.install_extensions = lambda e, extra=(), verbose=True, show_ok=True, launch=True: calls_use.append(f"ext v={verbose} l={launch}") or True
    h.finish = lambda e, m, nt, launch=False, share=False: calls_use.append(f"fin {e} nt={nt}")
    h.ask_yn = lambda q, d=False, notes=(): asked_use.append(q) or True
    buf = io.StringIO()
    with fake(Tty()), contextlib.redirect_stdout(buf):
        h.cmd_use(types.SimpleNamespace(target="ciru", yes=False, no_tune=True, verbose=False))
    out = buf.getvalue()
    assert asked_use == ["Continue?"], asked_use  # one confirmation, not separate Stop + Start questions
    assert "about to" in out and "1. update pi extensions, providers, skills" in out and "2. stop gufo" in out and "3. start CIRU" in out, out
    assert "[1/3] update pi extensions, providers, skills" in out and "[2/3] stop gufo" in out and "[3/3] start CIRU" in out and "✓ done (" in out, out
    assert calls_use == ["plan ask=False", "ext v=False l=False", "prep", "up ciru", "fin ciru nt=True"], calls_use
    # declining Continue? stops/starts nothing
    asked_use.clear(); calls_use.clear()
    h.ask_yn = lambda q, d=False, notes=(): asked_use.append(q) or False
    try:
        with fake(Tty()), contextlib.redirect_stdout(io.StringIO()):
            h.cmd_use(types.SimpleNamespace(target="ciru", yes=False, no_tune=True, verbose=False))
        raise AssertionError("should have exited")
    except SystemExit as e:
        assert str(e) == "nothing changed" and calls_use == ["plan ask=False"], (e, calls_use)
    # --yes skips Continue?; already-running skips Continue? too
    asked_use.clear(); calls_use.clear()
    with fake(Tty()), contextlib.redirect_stdout(io.StringIO()):
        h.cmd_use(types.SimpleNamespace(target="ciru", yes=True, no_tune=True, verbose=False))
    assert asked_use == [] and calls_use == ["plan ask=False", "ext v=False l=False", "prep", "up ciru", "fin ciru nt=True"], (asked_use, calls_use)
finally:
    for n, f in saved_use.items():
        setattr(h, n, f)
print("ok: ./harness use matches setup UX (about to + Continue?, compact setup.sh, StepTracker)")

# gum ask_yn echoes "> yes", format_sub_prefix aligns 6-space notes, run_indented collapses repeated fetch progress on a PTY
real_run = h.subprocess.run
try:
    with fake(Tty()), contextlib.redirect_stdout(io.StringIO()) as buf:
        h.shutil.which = lambda c, *a, **k: "/usr/bin/gum"
        h.subprocess.run = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="Yes\n")
        assert h.ask_yn("Continue?", True) is True
        assert "> yes\n" in buf.getvalue(), buf.getvalue()
finally:
    h.subprocess.run = real_run
assert h.tui.format_sub_prefix("      keeping your local edits: host.py") == "    keeping your local edits: host.py"
# run_indented on a real PTY: collapses repeated fetch progress in place, groups osmos 'have' lines, formats 'ok' as ✓
PY_IND = ("import os, sys; sys.path.insert(0, sys.argv[1]); import tui\n"
          "home = os.path.expanduser('~')\n"
          "lines = ['the files:', "
          "f'  have   s1  {home}/m/.hf/a/s1.gguf', f'  have   s2  {home}/m/.hf/a/s2.gguf', "
          "'  fetch  p1  org/repo/patches/dense-Q5_K.gguf (4.3 GB)', "
          "f'  ok   {home}/m: 250 GB free, 4 GB to fetch', "
          "'  0.32 / 37.99 GB (  0.8%)   19.7 MB/s  ETA  31.8 min', "
          "'  0.55 / 37.99 GB (  1.5%)   17.4 MB/s  ETA  35.9 min', 'done']\n"
          "tui.run_indented([sys.executable, '-c', 'import sys; print(chr(10).join(sys.argv[1:]))', *lines])")
m, s = pty.openpty()
fcntl.ioctl(s, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
p = subprocess.Popen([sys.executable, "-c", PY_IND, os.path.join(ROOT, "setup")], stdin=s, stdout=s, stderr=s, close_fds=True)
os.close(s)
raw = b""
while True:
    if select.select([m], [], [], 2)[0]:
        try:
            chunk = os.read(m, 4096)
            if not chunk:
                break
            raw += chunk
        except OSError:
            break
    elif p.poll() is not None:
        break
os.close(m)
assert p.wait(timeout=5) == 0
raw_txt = raw.decode(errors="replace")
assert "  the files:" in raw_txt and "\r\x1b[K    0.55 / 37.99 GB" in raw_txt and "  done" in raw_txt, repr(raw_txt)
assert "2 files already on disk" in raw_txt and "s1.gguf" not in raw_txt, repr(raw_txt)
assert "fetch  dense-Q5_K.gguf (4.3 GB)" in raw_txt and "~/m: 250 GB free" in raw_txt, repr(raw_txt)
# model_rows: published-only menu skips "measured here with your stock weights" and merges GB + t/s on one line
ds_rows, ds_notes = h.model_rows(["deepseek-1214-s", "deepseek-1214"], "osmos", "",
                                 lambda m: h.engine_model_label("osmos", m).partition(", ")[2])
assert ds_notes == ["GB = download; t/s = decode, ~ = published"], ds_notes
# offer_upgrade defaults to True and names the model when installed engine < *_min
saved_ou = (_upkeep.engine_have, _upkeep.common.engine_model, _upkeep.tui.ask_yn, _upkeep.upgrader)
try:
    seen_ou = []
    _upkeep.engine_have = lambda e: "v0.28.1"
    _upkeep.common.engine_model = lambda e: "deepseek-1214"
    _upkeep.upgrader = lambda e: "/tmp/up"
    _upkeep.tui.ask_yn = lambda q, d=False, notes=(): seen_ou.append((q, d)) or True
    with fake(Tty()), contextlib.redirect_stdout(io.StringIO()):
        assert _upkeep.offer_upgrade("osmos", "osmos v0.28.1 → v0.30.0", deferred=True) is True
    assert seen_ou and seen_ou[0][1] is True and "needed for DeepSeek-V4.1-1214, evo (0.30.0+)" in seen_ou[0][0], seen_ou
finally:
    _upkeep.engine_have, _upkeep.common.engine_model, _upkeep.tui.ask_yn, _upkeep.upgrader = saved_ou
print("ok: osmos/setup UX polish (gum > yes, live progress collapse, concise legend, required-upgrade default)")
