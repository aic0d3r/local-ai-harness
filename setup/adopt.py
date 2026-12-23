#!/usr/bin/env python3
"""Install the harness into pi against an engine that is already running. Cross-platform (Linux, Windows, macOS):
setup.sh calls the sections below, setup.ps1 calls `all`. Stdlib only. Never installs or starts an engine.

  adopt.py extensions [--no-halogen]   copy extensions/ into pi (the NPU ones only with halogen); write the harness-repo marker
  adopt.py provider URL ENGINE         add a provider for a running engine (strata, maya, gufo) to models.json, from its /v1/models
  adopt.py halogen-providers           the halogen + ling-tiny sidecar providers and pi's startup defaults (setup.sh's halogen path)
  adopt.py templates | skills | packages | agents
  adopt.py all [--engine strata|maya|gufo] [--url URL]   everything above + mcp.json + image cap + sidecar off + engine doctor
"""
import filecmp, glob, hashlib, json, os, platform, shutil, subprocess, sys, tarfile, tempfile, urllib.request, zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # jsonio lives beside this file, wherever it is imported from
import common
import entries
import jsonio

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# same rule as setup.sh, setup.ps1 and setup/harness.py: pi's own PI_CODING_AGENT_DIR, then the harness' PI_HOME sandbox variable, then ~/.pi/agent
AGENT = common.AGENT
PI_HOME = os.path.dirname(AGENT)  # the folder above it: the old templates/ dir
EXT_DIR = os.path.join(AGENT, "extensions")
NPU_EXTENSIONS = ("npu-retrieval.ts", "auto-guard.ts")  # need halogen on :8731

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)  # the Windows console codepage cannot print the check marks; lines stay in order with child output


def _say(color, mark, text):
    c, r = (f"\033[{color}m", "\033[0m") if sys.stdout.isatty() and not os.environ.get("NO_COLOR") else ("", "")
    print(f"  {c}{mark}{r} {text}")


def ok(t): _say(32, "✓", t)
def warn(t): _say(33, "!", t)
def fail(t): _say(31, "✗", t)


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default  # only a missing file starts empty: a parse error must stop, not overwrite the user's file


def write_json(path, data, indent):
    jsonio.put(path, data, indent)  # atomic: temp file + rename


def files_under(d):
    return sorted(os.path.relpath(os.path.join(dp, f), d) for dp, _, fs in os.walk(d) for f in fs)


def same_tree(a, b):
    """`diff -rq a b` is clean: same files, same bytes."""
    fa = files_under(a)
    return os.path.isdir(b) and fa == files_under(b) and all(filecmp.cmp(os.path.join(a, f), os.path.join(b, f), shallow=False) for f in fa)


def copy_tree(src, dst):
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst)


def subdirs(parent):
    return sorted(d for d in glob.glob(os.path.join(parent, "*", "")) if os.path.isdir(d))


def pi_cmd():
    return shutil.which("pi")  # which() applies PATHEXT: pi may be pi.cmd on Windows


# ---------- sections ----------
def extensions(no_halogen=False):
    os.makedirs(EXT_DIR, exist_ok=True)
    with open(os.path.join(AGENT, "harness-repo"), "w", encoding="utf-8") as f:
        f.write(REPO + "\n")  # lets harness-status find scripts/usage-stats.py
    n = 0
    for src in sorted(glob.glob(os.path.join(REPO, "extensions", "*.ts"))):
        b = os.path.basename(src)
        if no_halogen and b in NPU_EXTENSIONS:
            continue
        dst = os.path.join(EXT_DIR, b)
        if not (os.path.isfile(dst) and filecmp.cmp(src, dst, shallow=False)):
            shutil.copy(src, dst)
            print(f"  installed {b}")
            n += 1
    if no_halogen:
        for b in NPU_EXTENSIONS:
            p = os.path.join(EXT_DIR, b)
            if os.path.isfile(p):
                os.remove(p)
                print(f"  removed {b} (needs halogen on :8731)")
    for old in ("context-prune", "npu-triage", "ling-tiny-triage"):  # measured no-ops, deleted from the repo (extensions/README.md)
        p = os.path.join(EXT_DIR, old + ".ts")
        if os.path.isfile(p):
            os.remove(p)
            print(f"  removed {old}.ts (measured no-op)")
    for old, why in (("optional", "archive deleted from the repo"),):  # not plan-mode: the harness never installed it, pi ships an example with that name
        p = os.path.join(EXT_DIR, old)
        if os.path.isdir(p):
            shutil.rmtree(p)
            print(f"  removed {old}/ ({why})")
    for d in subdirs(os.path.join(REPO, "extensions")):
        b = os.path.basename(os.path.normpath(d))
        if not same_tree(d, os.path.join(EXT_DIR, b)):
            copy_tree(d, os.path.join(EXT_DIR, b))
            print(f"  installed {b}/")
            n += 1
    if n:
        ok(f"installed/updated {n} extensions")
    else:
        ok(f"all extensions already current ({len(glob.glob(os.path.join(EXT_DIR, '*.ts')))} files + {len(subdirs(EXT_DIR))} dirs)")


def provider(url, eng):
    """models.json + settings.json for a running engine; asks its /v1/models for id, context and input types. -> False when
    the engine did not answer (nothing written)."""
    path, sp, prof = (os.path.join(AGENT, f) for f in ("models.json", "settings.json", "harness-profile.json"))
    # every file read before the first write: a parse error stops here, with nothing half written
    m, st, have_prof = read_json(path, {}), read_json(sp, {}), read_json(prof, {})
    ctx, inp = 131072, ["text"]  # when the answer names neither
    key = common.strata_key() if eng == "strata" else None  # Strata's Docker image serves only with its key
    try:
        req = urllib.request.Request(url + "/v1/models", headers={"Authorization": f"Bearer {key}"} if key else {})
        d = json.load(urllib.request.urlopen(req, timeout=3))["data"][0]
        mid, ctx = d["id"], d.get("meta", {}).get("n_ctx") or d.get("context_length", ctx)  # gufo reports context_length
        inp = d.get("architecture", {}).get("input_modalities", inp)
    except Exception:
        # nothing is written: a guessed provider would stay, a re-run skips existing entries
        print(f"  {eng} not answering - provider not added; re-run once it is up")
        return False
    base = url.rstrip("/") + "/v1"
    P = m.setdefault("providers", {})
    if eng in P and any(x.get("id") == mid for x in P[eng].get("models", [])):
        changed = False
        if P[eng].get("baseUrl") != base:
            P[eng]["baseUrl"] = base
            changed = True
        moved = P[eng]["models"][0].get("id") != mid  # served again after another model: first, and the default, as a new one is
        if moved:
            P[eng]["models"].sort(key=lambda x: x.get("id") != mid)  # stable: the others keep their order
            if st.get("defaultProvider") == eng:
                st["defaultModel"] = mid
        if key and P[eng].get("apiKey") != key:
            P[eng]["apiKey"] = key
            print(f"  updated {eng} provider apiKey")
        elif changed:
            print(f"  updated {eng} provider baseUrl")
        elif moved:
            print(f"  updated {eng} provider with model {mid}")
        else:
            print(f"  {eng} provider exists - left untouched")
    elif eng in P:
        # Strata/gufo switched models: prepend the served model id while keeping the user's apiKey and other entries
        fresh = entries.build_provider(base, eng, mid, int(ctx), inp)["models"]
        P[eng]["baseUrl"] = base
        P[eng]["models"] = fresh + [x for x in P[eng].get("models", []) if x.get("id") != mid]
        if key:
            P[eng]["apiKey"] = key
        print(f"  updated {eng} provider with model {mid}")
        if st.get("defaultProvider") == eng:
            st["defaultModel"] = mid
    else:
        # the same builder as the wizard: reasoning, chat-template, sampling and thinking levels come from config/profiles.json
        P[eng] = entries.build_provider(base, eng, mid, int(ctx), inp)  # set the apiKey by hand if the engine runs with one
        if key:
            P[eng]["apiKey"] = key
        print(f"  added provider: {eng}")
    print(f"  model id: {mid}")
    # the sidecar in the registry too, as the wizard's apply() adds it: compaction and branch summaries look it up there,
    # and --doctor reads it. Without it every flag install fell back to main-model summaries and failed its own health check.
    P.setdefault("llamacpp-tiny", entries.tiny_provider())
    write_json(path, m, 1)
    if key:
        os.chmod(path, 0o600)  # the key is a secret: owner only, like pi's auth.json
    for k, v in (("defaultProvider", eng), ("defaultModel", mid)):
        st.setdefault(k, v)
    write_json(sp, st, 2)
    local_base = f"http://127.0.0.1:{entries.load_profiles()['engines'].get(eng, {}).get('port')}"
    if not have_prof:
        p = {"engine": eng, "provider": eng, "model": mid, "npu": False, "npuUrl": "http://127.0.0.1:8731", "sidecarUrl": "http://127.0.0.1:8090"}
        if url.rstrip("/") != local_base:
            p.update(engine="custom", url=url.rstrip("/"))  # another port or machine: status, start.sh and the doctor use the URL and never start a local engine
        write_json(prof, p, 2)
    elif isinstance(have_prof, dict):
        managed = have_prof.get("engine") == eng or (have_prof.get("engine") == common.CUSTOM and have_prof.get("provider") == eng)
        if managed:
            old = dict(have_prof)
            have_prof["model"] = mid
            have_prof.setdefault("provider", eng)
            if have_prof.get("engine") == common.CUSTOM:
                have_prof["url"] = url.rstrip("/")
            elif url.rstrip("/") != local_base:
                have_prof.update(engine=common.CUSTOM, url=url.rstrip("/"))
            if have_prof != old:
                write_json(prof, have_prof, 2)
    return True


def halogen_providers():
    """setup.sh's halogen path: the halogen and ling-tiny sidecar providers in models.json (an existing one is left as it is) and pi's
    startup defaults (only keys the user has not set). Entries come from entries.py, the same builder the wizard uses."""
    path = os.path.join(AGENT, "models.json")
    m = read_json(path, {})  # only a missing file starts empty: a parse error stops here, the user's providers are never overwritten
    sp = os.path.join(AGENT, "settings.json")
    s = read_json(sp, {})  # read both before the first write: a broken settings.json must not leave models.json half-changed
    P = m.setdefault("providers", {})
    for name, build in (("halogen", entries.halogen_provider), ("llamacpp-tiny", entries.tiny_provider)):
        if "baseUrl" not in P.get(name, {}):
            P[name] = build()
            print(f"  added provider: {name}")
        else:
            print(f"  {name} provider exists \u2014 left untouched")
    # ling3.0-tiny thinks by default: the think pass ate budget and 8.6x'd latency (measured 10-06). Off at the template level for all
    # registry-based callers, on installs that predate it too.
    for e in P.get("llamacpp-tiny", {}).get("models", []):
        if e.get("id") == entries.TINY_MODEL:
            e.setdefault("compat", {})["chatTemplateKwargs"] = {"enable_thinking": False}
    # cap maxTokens ONLY on our model ids (32768 requests get hard-rejected past ~32.7k ctx)
    fixed = 0

    def cap(o):
        nonlocal fixed
        if isinstance(o, dict):
            if o.get("id") in (entries.HALOGEN_MODEL, entries.TINY_MODEL) and o.get("maxTokens", 0) > 8192:
                o["maxTokens"] = 8192
                fixed += 1
            for v in o.values():
                cap(v)
        elif isinstance(o, list):
            for v in o:
                cap(v)
    cap(m)
    if fixed:
        print(f"  capped maxTokens->8192 on {fixed} model entries (prevents 400 'does not fit' past ~32.7k ctx)")
    write_json(path, m, 1)
    # startup defaults so plain `pi` opens the TUI on halogen (only if the user hasn't chosen)
    changed = False
    for k, v in (("defaultProvider", "halogen"), ("defaultModel", entries.HALOGEN_MODEL), ("defaultThinkingLevel", "medium")):
        if k not in s:
            s[k] = v
            changed = True
    # silence the builtin llama.cpp router autodiscovery: it probes :8080/:8090 and lists stray bench models / duplicates the sidecar entry
    ext = s.setdefault("extensions", [])
    if "-builtin:llama.cpp" not in ext:
        ext.append("-builtin:llama.cpp")
        changed = True
    # the pi-llama-cpp package (if pre-installed) does the same autodetecting; we use the models.json providers
    pkgs = s.get("packages", [])
    pkg_src = lambda p: p if isinstance(p, str) else p.get("source", "")  # pi allows {"source": ...} entries
    if any("pi-llama-cpp" in pkg_src(p) for p in pkgs):
        s["packages"] = [p for p in pkgs if "pi-llama-cpp" not in pkg_src(p)]
        changed = True
        print("  removed npm:pi-llama-cpp package (duplicates harness model list)")
    if changed:
        write_json(sp, s, 2)
        print("  pi startup defaults -> halogen (existing user overrides untouched)")


def templates():
    prompts = os.path.join(AGENT, "prompts")
    os.makedirs(prompts, exist_ok=True)
    srcs = sorted(glob.glob(os.path.join(REPO, "templates", "*.md")))
    for f in srcs:  # pi reads agent/prompts/, never ~/.pi/templates: drop stale copies from older installs
        try:
            os.remove(os.path.join(PI_HOME, "templates", os.path.basename(f)))
        except OSError:
            pass
    try:
        os.rmdir(os.path.join(PI_HOME, "templates"))
    except OSError:
        pass
    n = 0
    for f in srcs:
        dst = os.path.join(prompts, os.path.basename(f))
        if not (os.path.isfile(dst) and filecmp.cmp(f, dst, shallow=False)):
            shutil.copy(f, dst)
            n += 1
    ok(f"prompt templates current ({n} updated, {len(os.listdir(prompts))} total)")
    # codebase search is the semble MCP server (mcp.json): verify its runtime is available
    if shutil.which("uvx"):
        ok("uvx found (semble + ddg MCP runnable)")
    else:
        warn("uvx not found - semantic search and web search (semble/ddg) unavailable; install uv (https://docs.astral.sh/uv)")


def skills():
    skill_dir = os.path.join(AGENT, "skills")
    os.makedirs(skill_dir, exist_ok=True)
    os.makedirs(os.path.join(AGENT, "themes"), exist_ok=True)
    theme, theme_dst = os.path.join(REPO, "config", "themes", "opencode.json"), os.path.join(AGENT, "themes", "opencode.json")
    if os.path.isfile(theme) and not os.path.exists(theme_dst):
        shutil.copy(theme, theme_dst)
        print('  installed theme: opencode (select via /settings, or set "theme": "opencode")')
    dup = os.path.join(skill_dir, "micro-interactions")  # ships in ~/.agents/skills (pi scans it natively): a pi-side copy collides
    if os.path.isdir(dup) and os.path.isdir(os.path.join(os.path.expanduser("~"), ".agents", "skills", "micro-interactions")):  # only when the native copy exists: else it is the user's only one
        shutil.rmtree(dup)
        print("  removed duplicate micro-interactions (native ~/.agents/skills copy is used)")
    ok("theme checked (the harness ships no skills of its own)")


# pinned: these run inside every session (the rtk one rewrites every bash command), so a new release must not arrive unreviewed.
# Bump on purpose; a pinned package is skipped by `pi update`.
PACKAGES = (("ponytail", "git:github.com/DietrichGebert/ponytail@v5.3.3", "ponytail"),
            ("ask-user-question", "npm:@juicesharp/rpiv-ask-user-question@2.15.0", "ask-user-question"),  # the structured question tool is a package, not an extension
            ("pi-rtk-optimizer", "npm:@estebanforge/pi-rtk-optimizer@1.0.6", "pi-rtk-optimizer"))  # rewrites bash commands through the rtk binary
RTK_VERSION = (1, 0, 1)
RTK_ASSETS = {  # pinned sha256: the binary lands on PATH, so a swapped release asset must not install
    ("linux", "x86_64"): ("x86_64-unknown-linux-musl.tar.gz", "5b919c3bccb799b67a61866d0e617410a4fcdf173e2614440e59de2fa2003436"),
    ("linux", "aarch64"): ("aarch64-unknown-linux-gnu.tar.gz", "cd627c4091ad90b5e5aca83ca5af66ee4b8aa8537a736533fa90544f461f1c2b"),
    ("windows", "x86_64"): ("x86_64-pc-windows-msvc.zip", "64b4807c50b61dddf2ac1e86751dbda9117ab94ed02bf266e6584da571c39896"),
}


PIN_DECLINED = os.path.join(AGENT, "harness-pin-declined")  # the specs the wizard offered to pin and you declined: no warning for them


def installed_packages():
    return " ".join(p if isinstance(p, str) else p.get("source", "") for p in read_json(os.path.join(AGENT, "settings.json"), {}).get("packages", []))  # pi allows {"source": ...} entries


def loose_packages():
    """[(label, spec)] installed but not on the reviewed version: older, unpinned, so `pi update` would move them."""
    have = installed_packages()
    return [(label, spec) for key, spec, label in PACKAGES if spec not in have and key in have]


def pin_declined():
    try:
        return set(open(PIN_DECLINED).read().split())
    except OSError:
        return set()


def packages():
    pi = pi_cmd()
    if not pi:
        return
    have = installed_packages()
    loose = loose_packages()
    if loose and not {s for _, s in loose} <= pin_declined():  # one warning, one paste: "; " chains commands in bash and every PowerShell
        warn(f"{', '.join(l for l, _ in loose)} {'is' if len(loose) == 1 else 'are'} not on the reviewed version; to pin, run:\n      "
             + "; ".join(f"pi install {s}" for _, s in loose))
    for key, spec, label in PACKAGES:
        if spec in have:
            ok(f"{label} package present")
        elif key in have:
            continue
        elif subprocess.run([pi, "install", spec], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            ok(f"{label} installed (pi package)")
            rec = os.path.join(AGENT, "harness-packages")  # uninstall removes what we installed, also after a pin bump
            if spec not in (open(rec).read().split() if os.path.exists(rec) else []):
                with open(rec, "a") as f:
                    f.write(spec + "\n")
        else:
            warn(f"{label} install failed - run: pi install {spec}")
    os.makedirs(os.path.join(EXT_DIR, "pi-rtk-optimizer"), exist_ok=True)
    cfg = os.path.join(EXT_DIR, "pi-rtk-optimizer", "config.json")
    if not os.path.isfile(cfg):
        shutil.copy(os.path.join(REPO, "config", "rtk", "pi-rtk-optimizer.json"), cfg)
    rtk_binary()
    rtk_config()


def rtk_config():
    """rtk's config.toml (git diff/cat/head/tail left alone) at the path rtk itself reports (it differs per OS); never overwrites."""
    try:
        exe = shutil.which("rtk") or os.path.join(RTK_BIN, rtk_exe())
        line = next(l for l in subprocess.run([exe, "config"], capture_output=True, text=True).stdout.splitlines() if l.startswith("Config:"))
        toml = line.split(":", 1)[1].strip()  # first colon only: a Windows path has its own
    except Exception:
        return  # no runnable rtk, nothing to configure
    if not os.path.isfile(toml):
        os.makedirs(os.path.dirname(toml), exist_ok=True)
        shutil.copy(os.path.join(REPO, "config", "rtk", "config.toml"), toml)


RTK_BIN = os.path.join(os.path.expanduser("~"), ".local", "bin")


def rtk_exe():
    return "rtk.exe" if platform.system() == "Windows" else "rtk"


def rtk_version():
    """(version tuple, text) of the rtk on PATH, else of the one we installed (its folder may not be on PATH yet)."""
    try:
        exe = shutil.which("rtk") or os.path.join(RTK_BIN, rtk_exe())
        out = subprocess.run([exe, "--version"], capture_output=True, text=True).stdout.split()
        return tuple(int(x) for x in out[1].split(".")), out[1]
    except Exception:
        return None, ""


def rtk_binary():
    """rtk < 1.0.1 mangles single-file grep output (reads the line number as a filename): install the pinned release."""
    have, shown = rtk_version()
    if have and have >= RTK_VERSION:
        ok(f"rtk {shown}")
    else:
        sysname, arch = platform.system().lower(), platform.machine().lower().replace("amd64", "x86_64").replace("arm64", "aarch64")
        asset = RTK_ASSETS.get((sysname, arch))
        bindir, exe = RTK_BIN, rtk_exe()
        try:
            if not asset:
                raise ValueError("no pinned build for this platform")
            with tempfile.TemporaryDirectory() as tmp:
                arc = os.path.join(tmp, asset[0])
                url = "https://github.com/rtk-ai/rtk/releases/download/v%d.%d.%d/rtk-%s" % (*RTK_VERSION, asset[0])
                with urllib.request.urlopen(url, timeout=60) as r, open(arc, "wb") as f:
                    shutil.copyfileobj(r, f)
                if hashlib.sha256(open(arc, "rb").read()).hexdigest() != asset[1]:
                    raise ValueError("checksum mismatch")
                data = zipfile.ZipFile(arc).read(exe) if arc.endswith(".zip") else tarfile.open(arc).extractfile(exe).read()
                os.makedirs(bindir, exist_ok=True)
                with open(os.path.join(bindir, exe), "wb") as f:
                    f.write(data)
                os.chmod(os.path.join(bindir, exe), 0o755)
            ok("rtk %d.%d.%d installed to %s (was: %s); make sure it is on PATH" % (*RTK_VERSION, bindir, shown or "none"))
        except Exception:
            warn("rtk %d.%d.%d download failed - install it from https://github.com/rtk-ai/rtk/releases" % RTK_VERSION)
    if not shutil.which("rtk"):
        warn("rtk not on PATH - add ~/.local/bin to PATH in your shell profile, or pi-rtk-optimizer warns 'rtk binary unavailable'")


def ask_config_path():
    """Where rpiv-ask-user-question reads its config: $XDG_CONFIG_HOME when absolute (its rpiv-config rule), else ~/.config."""
    x = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = x if os.path.isabs(x) else os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "rpiv-ask-user-question", "config.json")


# sha256 of every config/AGENTS.md shipped before the current one (git log -- config/AGENTS.md): a file still
# byte-identical to one of them was never edited, so it is replaced; its serena/semble text named direct tools
OLD_AGENTS = {
    "413d9804055f68a97f210864f955ab4d8d7078cb459e59ea8d59db50baafca39",
    "6e62aaff482f8b90b393272d220f7d109d84bf9b5b0efd5038219a45875618b6",
    "747725312f0153ce82b8abd780ecb1ed7aa96e296abbc403662888d72118904e",
    "79bfa4ab00e70889f6df0b861768a60f671c2e6a522d483197fc7df210a6c6b0",
    "a8e652148e4be1a8c7e8fc5ea6fdc141916bf0c67d5e6d1d27b3a09aa79bd4c4",
    "ab4daa6e92313d41a6fe3d7a5ef2871a01f9691efd7faf2f0e122cb038401194",
}
# same for config/APPEND_SYSTEM.md (git log -- config/APPEND_SYSTEM.md)
OLD_APPEND_SYSTEM = {
    "08203aa46cd1c9f16209b0906cb32f5ec1dd7b4828ea78585b89cb7f1bd70f73",
    "a9fdcd8cc32c463dc371db770f79b1d757f5b18dce55e41c973f99f0ea3d2115",
    "f80dcd5c4cf07fd22cb16e20b127c20437a5d905bf61b6d2909f8a274157126f",
}


OLD_SUBAGENTS = {
    "36070d67a870ee051b32fe35db4d4ed173b86c2c0204a54d74e283979626215e",  # scout.md v1.0.0
    "d3d1e8527c7418fd1aacd0936f3dedc78339a69276fabb28e9dc1206cac1f2e0",  # scout.md pre-v2.11.0
    "bcf9d560205f33eebc69f5d4d32dd9bbf0bdcf7e3ed39b601db43558e1af7515",  # reviewer.md v1.0.0
    "d9f97d6812dbfa9a8c2d11ee5d988cb9af33fe2c06d548dc3d2ad92bbbb4fb66",  # planner.md v1.0.0
    "9656df72fee22dab38998a276906a544b077676db580da63855548785648ca4f",  # planner.md upstream pre-v1.0.0
}


def agents():
    """User-owned: write only when absent, never append to or overwrite an existing one.
    APPEND_SYSTEM.md: semble first for code search (A/B on osmos: -22% wall time, -38% output tokens);
    ask-user-question config: its guidance trimmed (~1.4k -> ~0.7k prompt tokens);
    subagent definitions in agents/*.md: install when absent, refresh only unedited older shipped copies."""
    if not os.path.isdir(AGENT):
        return
    for src, dst, what in (("AGENTS.md", os.path.join(AGENT, "AGENTS.md"), "semble/serena guidance"),
                           ("APPEND_SYSTEM.md", os.path.join(AGENT, "APPEND_SYSTEM.md"), "semble-first search rule"),
                           ("ask-user-question.json", ask_config_path(), "ask_user_question's short guidance")):
        name = os.path.basename(dst) if src != "ask-user-question.json" else dst
        old = {"AGENTS.md": OLD_AGENTS, "APPEND_SYSTEM.md": OLD_APPEND_SYSTEM}.get(src, set())
        if os.path.isfile(dst) and hashlib.sha256(open(dst, "rb").read()).hexdigest() in old:
            shutil.copy(os.path.join(REPO, "config", src), dst)
            ok(f"updated {name} (an unedited copy of an older shipped one)")
        elif os.path.isfile(dst):
            ok(f"{name} exists (left untouched; see {os.path.join(REPO, 'config', src)} for the {what} to merge)")
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy(os.path.join(REPO, "config", src), dst)
            ok(f"installed {name} ({what})")
    sub_dir = os.path.join(AGENT, "agents")
    for src in sorted(glob.glob(os.path.join(REPO, "extensions", "subagent", "agents", "*.md"))):
        name = os.path.basename(src)
        dst = os.path.join(sub_dir, name)
        if not os.path.isfile(dst):
            os.makedirs(sub_dir, exist_ok=True)
            shutil.copy(src, dst)
            ok(f"installed agents/{name}")
        elif filecmp.cmp(src, dst, shallow=False):
            continue
        elif hashlib.sha256(open(dst, "rb").read()).hexdigest() in OLD_SUBAGENTS:
            shutil.copy(src, dst)
            ok(f"updated agents/{name} (an unedited copy of an older shipped one)")


# ---------- all: what setup.sh --strata does, for a box without bash ----------
def mcp():
    path = os.path.join(AGENT, "mcp.json")
    verb = "migrate" if os.path.isfile(path) else "write"
    if verb == "write" and not pi_cmd():
        return warn("pi not found - skipped mcp.json")
    if subprocess.run([sys.executable, os.path.join(REPO, "setup", "mcp.py"), verb, path]).returncode:
        warn(f"could not update {path} (left untouched)")
    else:
        ok("MCP servers configured (pi mcp list to inspect)" if verb == "write" else "mcp.json exists (serena/semble migrated, ddg added when missing)")


def git_bash():
    """pi's bash tool on native Windows needs a Git Bash (docs: windows.md); every guard in extensions/ reads bash commands."""
    if platform.system() != "Windows":
        return True
    pf = [os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)")]
    return any(os.path.isfile(os.path.join(p, "Git", "bin", "bash.exe")) for p in pf if p) or bool(shutil.which("bash"))


def run_all(eng, url):
    print("== 1. pi + extensions ==")
    if pi_cmd():
        ok("pi found")
    else:
        fail("pi coding agent not found on PATH - install it first (https://pi.dev), then re-run")
        return 1
    if not git_bash():
        warn("Git for Windows (bash) not found: pi's bash tool and every guard here need it - winget install Git.Git")
    extensions(no_halogen=True)
    pref = os.path.join(AGENT, "harness-sidecar")  # the ling-tiny sidecar is Linux/systemd: off unless the user chose otherwise
    if not os.path.exists(pref):
        with open(pref, "w") as f:
            f.write("0\n")
    print("== 2. pi providers (models.json) ==")
    if provider(url, eng):  # its probe carries Strata's key; a bare one here warned about a Strata that answered
        ok(f"{eng} up ({url})")
    else:
        warn(f"{eng} not answering at {url} - start it before using pi")
    if subprocess.run([sys.executable, os.path.join(REPO, "scripts", "set-image-limits.py")]).returncode:
        warn("image cap not applied (PI_IMAGE_MAX=off skips it)")
    print("== 2a-2. prompt templates ==")
    templates()
    print("== 2a. skills + pi packages ==")
    skills()
    packages()
    print("== 2b. MCP servers (mcp.json) ==")
    mcp()
    print("== 2c. global AGENTS.md, APPEND_SYSTEM.md, ask_user_question guidance ==")
    agents()
    if eng == "strata":
        print("== 3. strata checks ==")
        sys.path.insert(0, os.path.join(REPO, "setup"))
        import strata_doctor
        for lvl, txt in strata_doctor.check(url):
            (ok if lvl == "ok" else warn)(txt)
    print(f"\ndone.\nuse it:  pi --provider {eng} --model <model id above>   (no NPU tools on {eng}, see docs/ENGINES.md)")
    return 0


def main():
    a = sys.argv[1:]
    cmd = a[0] if a else ""
    if cmd == "extensions":
        extensions("--no-halogen" in a)
    elif cmd == "provider" and len(a) == 3:
        return 0 if provider(a[1], a[2]) else 1
    elif cmd == "halogen-providers":
        halogen_providers()
    elif cmd in ("templates", "skills", "packages", "agents"):
        globals()[cmd]()
    elif cmd == "all":
        opt = lambda k, d: a[a.index(k) + 1] if k in a else d
        return run_all(opt("--engine", "strata"), opt("--url", "http://127.0.0.1:8080").rstrip("/"))
    else:
        sys.exit(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
