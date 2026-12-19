"""One-time post-setup star offer: guardrails, silent gh pre-check, gh api PUT, and browser fallback."""
import io, os, sys, tempfile, types, webbrowser

AGENT = tempfile.mkdtemp()
os.environ["PI_CODING_AGENT_DIR"] = AGENT
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "setup"))
import common, harness as h, tui

FLAG = os.path.join(AGENT, "harness-star")


def reset():
    if os.path.exists(FLAG):
        os.remove(FLAG)
    os.environ.pop("HARNESS_NO_STAR", None)
    os.environ.pop("CI", None)


class FakeTTY(io.StringIO):
    def isatty(self):
        return True


def run_with(gh_calls, answer, has_gh=True, tty=True, env=None, open_ok=True):
    reset()
    for k, v in (env or {}).items():
        os.environ[k] = v
    seen, asked, opened = [], [], []
    orig_in, orig_out = sys.stdin, sys.stdout
    orig_which, orig_run, orig_ask, orig_open = h.shutil.which, h.subprocess.run, tui.ask_yn, webbrowser.open
    try:
        if tty:
            sys.stdin, sys.stdout = FakeTTY(), FakeTTY()
        else:
            sys.stdin, sys.stdout = io.StringIO(), io.StringIO()
        h.shutil.which = lambda cmd: "/usr/bin/gh" if (has_gh and cmd == "gh") else None
        def fake_run(cmd, **kw):
            seen.append(cmd)
            rc = gh_calls.pop(0) if gh_calls else 1
            return types.SimpleNamespace(returncode=rc)
        h.subprocess.run = fake_run
        def fake_ask(q, default=False, no="No"):
            asked.append((q, default, no))
            return answer
        tui.ask_yn = fake_ask
        webbrowser.open = lambda url: (opened.append(url), open_ok)[1]
        h.offer_star()
        out = sys.stdout.getvalue()
    finally:
        sys.stdin, sys.stdout = orig_in, orig_out
        h.shutil.which, h.subprocess.run, tui.ask_yn, webbrowser.open = orig_which, orig_run, orig_ask, orig_open
    state = open(FLAG).read().strip() if os.path.exists(FLAG) else None
    return state, seen, asked, opened, out


# 1. guardrails: non-TTY, HARNESS_NO_STAR, CI all skip silently with zero subprocess calls
assert run_with([], True, tty=False)[:3] == (None, [], [])
assert run_with([], True, env={"HARNESS_NO_STAR": "1"})[:3] == (None, [], [])
assert run_with([], True, env={"CI": "true"})[:3] == (None, [], [])

# 2. silent gh pre-check: already starred -> writes 'already', never prompts
st, seen, asked, opened, _ = run_with([0, 0], True)
assert st == "already" and asked == [] and len(seen) == 2

# 3. one-time: second call does nothing once flag exists
orig_in, orig_out = sys.stdin, sys.stdout
sys.stdin, sys.stdout = FakeTTY(), FakeTTY()
try:
    h.offer_star()
finally:
    sys.stdin, sys.stdout = orig_in, orig_out
assert open(FLAG).read().strip() == "already"

# 4. gh authed, not yet starred, user picks Not now -> writes 'later' (setup won't re-ask; pi nudges once at session 3), default is False
st, seen, asked, opened, _ = run_with([0, 1], False)
assert st == "later" and asked[0][1] is False and asked[0][2] == "Not now" and "uses gh" in asked[0][0] and opened == []

# 5. gh authed, not yet starred, user says yes -> stars via gh api PUT
st, seen, asked, opened, out = run_with([0, 1, 0], True)
assert st == "starred" and seen[-1][-2:] == ["PUT", "user/starred/aic0d3r/local-ai-harness"] and opened == [] and "starred" in out

# 6. gh PUT fails -> falls back to browser open
st, seen, asked, opened, out = run_with([0, 1, 1], True)
assert st == "opened" and opened == ["https://github.com/aic0d3r/local-ai-harness"] and "opened" in out

# 7. no gh installed, user says yes -> browser open
st, seen, asked, opened, out = run_with([], True, has_gh=False)
assert st == "opened" and seen == [] and "browser" in asked[0][0] and opened == ["https://github.com/aic0d3r/local-ai-harness"]

print("ok")
