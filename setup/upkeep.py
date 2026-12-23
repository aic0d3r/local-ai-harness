"""Release checks, image pins, upgraders, rollbacks, and disk pruning."""
import glob, json, os, re, shutil, subprocess, sys, time
import common, hw as _hw, tui

def git(*a, timeout=15):
    r = subprocess.run(["git", "-C", common.REPO, *a], capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout.strip()


def harness_release(fetch=True):
    """Newest release tag (vX.Y.Z) this checkout does not contain yet -> (tag, commits it adds), or None (also offline)."""
    if fetch and git("fetch", "--quiet", "--tags", timeout=10)[0]:
        return None
    rc, tags = git("tag", "--list", "v*", "--sort=-v:refname")
    tag = "" if rc else tags.split("\n")[0]
    rc, n = git("rev-list", "--count", f"HEAD..{tag}") if tag else (1, "")
    return (tag, int(n)) if not rc and n.isdigit() and int(n) else None


def _bg_fetch_tags():
    """Refresh remote tags in the background when .git/FETCH_HEAD is missing or older than 1 hour, so setup never blocks on network."""
    fh = os.path.join(common.REPO, ".git", "FETCH_HEAD")
    try:
        if time.time() - os.path.getmtime(fh) < 3600:
            return
    except OSError:
        pass
    try:
        subprocess.Popen(["git", "-C", common.REPO, "fetch", "--quiet", "--tags"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def harness_update_offer():
    """If a newer harness release is out, offer a fast-forward to it, then restart the wizard on the new code."""
    if not sys.stdin.isatty() or os.environ.get("HARNESS_NO_UPDATE_CHECK") == "1":
        return
    try:
        rel = harness_release(fetch=False)
        if not rel:
            _bg_fetch_tags()
            return
        tag, n = rel
        if git("status", "--porcelain")[1]:
            return print(f"harness {tag} is out, but local edits in {common.REPO} block the update: commit or stash them, then rerun setup")
        print(f"harness {tag} is out ({n} commit(s) newer):")
        print(git("log", "--oneline", "-8", f"HEAD..{tag}")[1])
        if not tui.ask_yn(f"Update to {tag} now? git merge --ff-only, then setup restarts"):
            return
        if git("merge", "--ff-only", "--quiet", tag, timeout=60)[0]:
            return print(f"! update failed (local commits?): run git merge --ff-only {tag} yourself")
        print("updated; restarting setup on the new code\n")
        os.execv(sys.executable, [sys.executable, "-u", *sys.argv])
    except (subprocess.TimeoutExpired, OSError):
        return


def harness_release_notice():
    """start.sh without pi (no harness-update extension): the same once-a-day release check, as one line."""
    stamp = os.path.join(common.AGENT, "harness-update-stamp")  # shared with extensions/harness-update.ts
    if os.environ.get("HARNESS_NO_UPDATE_CHECK") == "1":
        return
    try:
        if time.time() - os.path.getmtime(stamp) < 86400:
            return
    except OSError:
        pass
    try:
        rel = harness_release()
        os.makedirs(common.AGENT, exist_ok=True)
        open(stamp, "w").close()
    except (subprocess.TimeoutExpired, OSError):
        return
    if rel:
        tui.notice(f"harness {rel[0]} is out: run ./setup.sh to update")


def _ver(s):
    """'Strata 0.1.44.1' / 'v0.40.6' / 'b6312-abc' -> (kind, numbers) to compare, or None."""
    m = re.search(r"\bb(\d{3,})\b|(\d+(?:\.\d+)+)", str(s or ""))
    return None if not m else ("b", (int(m.group(1)),)) if m.group(1) else ("v", tuple(map(int, m.group(2).split("."))))


def pin_value(name, default):
    """scripts/lib-pins.sh in Python: the stored upgrade pin if it was made on top of this launcher default, else the default."""
    try:
        kv = dict(l.split("=", 1) for l in open(os.path.join(common.AGENT, "harness-pins")).read().splitlines() if "=" in l)
    except OSError:
        return default
    return kv[name] if kv.get(name) and kv.get(f"BASE_{name}") == default else default


def engine_have(engine):
    """The version of engine that is installed here (profiles.json engines.<e>.update.have), or '' when it has none / cannot be told."""
    u = common.PROFILES["engines"].get(engine, {}).get("update")  # .get: a custom endpoint has no profile entry
    if not u:
        return ""
    # Flint / Qwen4 on halogen run their own launcher-pinned image, not Flash-Next's HALOGEN_IMAGE_TAG pin
    if engine == "halogen" and common.engine_model(engine) != common.DEFAULT_MODEL and not os.environ.get("HALOGEN_CHECKPOINT"):
        img = common.launcher_out(common.PROFILES["engines"]["halogen"]["script"], "--print-image", HALOGEN_FAMILY=common.engine_model(engine))
        ref = img.split("@", 1)[0]
        return ref.rsplit(":", 1)[1] if ":" in ref else ""
    if loom(engine):
        return f"hrx-loom {loom_have()}"
    # "A | B": the first source that tells (Strata: its Docker image, else its source checkout)
    return next((v for v in (_have(engine, s.split()) for s in u["have"].split(" | ")) if v), "")


def _have(engine, spec):
    kind, *rest = spec
    if kind == "image":  # the image our launcher runs (--print-image): its own version label, '' until it is pulled
        img = common.launcher_out(rest[0], "--print-image")
        v = common.tool("docker", "image", "inspect", "-f", '{{index .Config.Labels "org.opencontainers.image.version"}}', img).stdout.strip() if img else ""
        return "" if v == "<no value>" else v
    if kind == "pin":  # version pinned in our launcher: known even while the engine is down
        # "pin FILE DEFAULT_VAR PIN_NAME": the launcher's tracked DEFAULT_VAR=0.19.1, unless an upgrade stored a newer pin on top of it
        return pin_value(rest[2], re.search(rf"^{rest[1]}=([0-9.]+)", open(os.path.join(common.REPO, rest[0])).read(), re.M).group(1))
    if kind == "dir":  # a git checkout our launcher starts (Strata, osmos): its tag, known while the engine is down
        src = common.launcher_out(rest[0], "--print-dir")
        return subprocess.run(["git", "-C", src, "describe", "--tags"], capture_output=True, text=True).stdout.strip()
    return json.load(common.http(f"http://127.0.0.1:{common.PROFILES['engines'][engine]['port']}{kind}"))[rest[0]]  # what the running server reports


def loom(engine):
    """CIRU runs Qwen4 and Mistral 5 Nano on hrx-loom, not on its Inkling vLLM runtime: version/update checks follow loom."""
    return engine == "ciru" and common.engine_model(engine).startswith(("qwen4", "mistral-5-nano"))


def loom_have():
    """hrx-loom in start-ciru.sh's venv, else the version the launcher installs."""
    venv = os.environ.get("CIRU_LOOM_VENV") or os.path.expanduser("~/.venvs/ciru-loom")
    got = glob.glob(os.path.join(venv, "lib", "python*", "site-packages", "hrx_loom-*.dist-info"))
    if got:
        return os.path.basename(got[0])[len("hrx_loom-"):-len(".dist-info")]
    default = re.search(r"^DEFAULT_LOOM_VERSION=([0-9.]+)", open(os.path.join(common.REPO, "server", "start-ciru.sh")).read(), re.M).group(1)
    return os.environ.get("CIRU_LOOM_VERSION") or pin_value("CIRU_LOOM_VERSION", default)


def installed_version(engine):
    """engine_have for a menu row: 'v0.11.3' ('hrx-loom v0.3.0' for CIRU's Qwen4), or '' when it has none, cannot be
    told, or the engine is down and only its server reports it (llama-server, vLLM, Ollama)."""
    try:
        have = engine_have(engine)
        return "hrx-loom " * have.startswith("hrx-loom ") + vtag(have)
    except Exception:
        return ""


def vtag(v):
    """'Strata 0.2.22' / '0.2.22' / 'v0.2.22' -> 'v0.2.22'; 'b13600' stays as it is."""
    v = (str(v or "").split() or [""])[-1]
    return f"v{v}" if v[:1].isdigit() else v


def image_version(ref):
    """The org.opencontainers.image.version label of a ghcr.io image tag, read from the registry without pulling it."""
    import urllib.request
    repo, tag = ref.removeprefix("ghcr.io/").rsplit(":", 1)
    tok = json.load(common.http(f"https://ghcr.io/token?scope=repository:{repo}:pull"))["token"]
    get = lambda path, accept: json.load(urllib.request.urlopen(urllib.request.Request(  # noqa: E731
        f"https://ghcr.io/v2/{repo}/{path}", headers={"Authorization": f"Bearer {tok}", "Accept": accept}), timeout=3))
    m = get(f"manifests/{tag}", "application/vnd.oci.image.index.v1+json,application/vnd.docker.distribution.manifest.list.v2+json,"
                                "application/vnd.oci.image.manifest.v1+json,application/vnd.docker.distribution.manifest.v2+json")
    if "manifests" in m:  # multi-arch index: the amd64 image (every engine image here is x86 only)
        m = get(f"manifests/{next(x['digest'] for x in m['manifests'] if x.get('platform', {}).get('architecture') == 'amd64')}",
                "application/vnd.oci.image.manifest.v1+json,application/vnd.docker.distribution.manifest.v2+json")
    return get(f"blobs/{m['config']['digest']}", "*/*")["config"]["Labels"]["org.opencontainers.image.version"]


def _hf_ver(repo, rev, local_dir=""):
    """Extract 'v6.1' from a CIRU HF package's README H1 (local if present, else remote), falling back to the 7-char sha."""
    try:
        p = local_dir and os.path.join(local_dir, "README.md")
        txt = open(p).read(2048) if p and os.path.isfile(p) else common.http(f"https://huggingface.co/{repo}/raw/{rev}/README.md").read(2048).decode("utf-8", "replace")
        m = re.search(r"^# .*\b(v\d+(?:\.\d+)+)\b", txt, re.M)
        if m:
            return m.group(1)
    except Exception:
        pass
    return rev[:7]


def engine_update(engine):
    """-> 'Strata v0.2.22 → v0.2.23 · notes: <release url>' if a newer release of engine exists (engines without an upgrader
    get how to update instead of the notes); '' when current, unknown or offline. Never installs."""
    u = common.PROFILES["engines"].get(engine, {}).get("update")
    if not u:
        return ""
    # upgrade-halogen.sh upgrades Flash-Next, Qwen4, and Qwen3.8-27B (Flint and Inkling run pinned preview images)
    if engine == "halogen" and common.engine_model(engine) not in (common.DEFAULT_MODEL, "qwen4-q4", "qwen4-ht5", "qwen38-27b") and not os.environ.get("HALOGEN_CHECKPOINT"):
        return ""
    notes = ""
    try:
        have = engine_have(engine)
        if loom(engine):  # PyPI's newest hrx-loom, then the Hugging Face package revision (kernels/weights)
            have, new = loom_have(), json.load(common.http("https://pypi.org/pypi/hrx-loom/json"))["info"]["version"]
            a, b = _ver(have), _ver(new)
            if a and b and b[1] > a[1]:
                tail = f"notes: https://pypi.org/project/hrx-loom/{new}/" if upgrader(engine) else f"CIRU_LOOM_VERSION={new} server/start-ciru.sh --install, then restart CIRU; keep CIRU_LOOM_VERSION set"
                return remember_update(engine, f"CIRU hrx-loom {vtag(have)} → {vtag(new)} · {tail}")
            hf = common.launcher_out("server/start-ciru.sh", "--print-hf", CIRU_FAMILY=common.engine_model(engine)).split()
            if len(hf) == 2:
                hf_repo, pin_rev = hf
                new_rev = json.load(common.http(f"https://huggingface.co/api/models/{hf_repo}")).get("sha", "")
                mdir = os.path.dirname(common.launcher_out("server/start-ciru.sh", "--print-model", CIRU_FAMILY=common.engine_model(engine)))
                rev_file = os.path.join(mdir, ".hf-rev")
                disk_rev = open(rev_file).read().strip() if os.path.isfile(rev_file) else ""
                have_rev = disk_rev if disk_rev and disk_rev != new_rev else pin_rev
                a_lbl = _local_ciru_ver(common.engine_model(engine))
                b_lbl = _hf_ver(hf_repo, new_rev) if new_rev else ""
                # Detect both SHA drift (tracked via .hf-rev / pin) and pre-.hf-rev installs whose README title lags behind remote
                if new_rev and (new_rev != have_rev or (not disk_rev and a_lbl and b_lbl and a_lbl != b_lbl and b_lbl.startswith("v"))):
                    a_lbl = a_lbl or _hf_ver(hf_repo, have_rev, mdir)
                    if a_lbl == b_lbl:
                        a_lbl, b_lbl = have_rev[:7], new_rev[:7]
                    pkg_lbl = common.engine_model_label("ciru", common.engine_model(engine)).partition(", ")[2] or hf_repo.split("/", 1)[1]
                    return remember_update(engine, f"CIRU · {pkg_lbl} {a_lbl} → {b_lbl} · notes: https://huggingface.co/{hf_repo}/commits/main")
            return remember_update(engine, "")
        src, repo = u["latest"].split(":", 1)
        # a Docker install updates by image, published after the GitHub release: ask the registry what the moving tag holds
        img = u.get("image") and common.launcher_out(u["image"], "--print-image", STRATA_FLOAT="1")
        if img:
            new = image_version(img)
            notes = src == "gh" and f"https://github.com/{repo}/releases/tag/{vtag(new)}"
        elif src in ("gh", "ghrev"):
            rel = json.load(common.http(f"https://api.github.com/repos/{repo}/releases/latest"))
            new, notes = rel["tag_name"], rel.get("html_url")
        elif src == "ghtag":  # repos that push version tags without creating GitHub Releases (e.g. CIRU v1.7.0)
            tags = [t["name"] for t in json.load(common.http(f"https://api.github.com/repos/{repo}/tags?per_page=100")) if _ver(t.get("name"))]
            new = max(tags, key=_ver)
            notes = f"https://github.com/{repo}/releases/tag/{new}"
        if src == "ghrev":  # strix-llama.cpp: releases (v1.1.0), but images are tagged by build: does the image's commit contain it?
            img = common.launcher_out(u["have"].split()[1], "--print-image")
            rev = common.tool("docker", "image", "inspect", "-f", '{{index .Config.Labels "org.opencontainers.image.revision"}}', img).stdout.strip()
            if json.load(common.http(f"https://api.github.com/repos/{repo}/compare/{new}...{rev}"))["status"] in ("ahead", "identical"):
                return remember_update(engine, "")
            return remember_update(engine, update_line(engine, have, new, notes))
        if src == "ghcr" and not img:  # highest x.y.z tag
            import urllib.request
            tok = json.load(common.http(f"https://ghcr.io/token?scope=repository:{repo}:pull"))["token"]
            req = urllib.request.Request(f"https://ghcr.io/v2/{repo}/tags/list?n=1000", headers={"Authorization": f"Bearer {tok}"})
            tags = [t for t in json.load(urllib.request.urlopen(req, timeout=3))["tags"] if re.fullmatch(r"\d+\.\d+\.\d+", t)]
            new = max(tags, key=_ver)
    except Exception:
        return ""
    a, b = _ver(have), _ver(new)
    if not a or not b or a[0] != b[0]:  # different schemes (llama.cpp b1234 vs v0.7.0): can't tell, stay quiet
        return ""
    return remember_update(engine, update_line(engine, have, new, notes) if b[1] > a[1] else "")


def update_line(engine, have, new, notes):
    u = common.PROFILES["engines"][engine]["update"]
    notes = notes or u.get("notes", "").format(new=vtag(new).lstrip("v"))  # halogen, gufo: their changelog, not a ghcr page
    line = f"{common.ename(engine)} {vtag(have)} → {vtag(new)}" + (f" · notes: {notes}" if notes else "")
    return line if upgrader(engine) else f"{line} · {u['how'].format(new=vtag(new).lstrip('v'))}"


def remember_update(engine, line):
    """Save a definite answer of engine_update (newer or current; never offline/unknown) and return it."""
    try:
        common.jput(common.ENGINE_UPDATE, {"engine": engine, "line": line})
    except OSError:
        pass  # the footer hint is a nicety: a read-only agent dir must not break the check
    return line


def offer_due(engine):
    """start.sh checks for an engine release and offers the upgrade once a day per engine (every start cost ~1 s of network, and a
    'no' was asked again on the next start); pi's footer keeps its own hourly check. Stamps on the way: offline waits a day too."""
    try:
        if time.time() - os.path.getmtime(common.UPDATE_OFFERED) < 86400 and open(common.UPDATE_OFFERED).read().strip() == engine:
            return False
    except OSError:
        pass
    try:
        open(common.UPDATE_OFFERED, "w").write(engine + "\n")
    except OSError:
        pass  # a read-only agent dir: check every start, as before
    return True


def run_upgrade(eng, indent="", args=()):
    """Run eng's upgrader. -> True on success, which also drops the saved update line (it names what is now installed)."""
    # On a TTY, run_indented shifts every child line itself; only pass HARNESS_INDENT for non-TTY fallback.
    env = {**os.environ, "HARNESS_INDENT": indent} if indent and not sys.stdout.isatty() else None
    rc = tui.run_indented(["bash", upgrader(eng), *args], env=env, indent=indent) if indent else subprocess.run(["bash", upgrader(eng), *args], env=env).returncode
    if rc:
        return False
    if os.path.exists(common.ENGINE_UPDATE):
        os.remove(common.ENGINE_UPDATE)
    return True


def upgrader(eng):
    """scripts/upgrade-<engine>.sh (one per engine with an upgrader): pull/checkout, restart, check, pin, roll back on failure. -> path or None."""
    p = os.path.join(common.REPO, "scripts", f"upgrade-{eng}.sh")
    return p if os.path.exists(p) else None


# engines whose upgrader stores pins (scripts/lib-pins.sh): launcher, {pin: the launcher's default variable}.
# Strata (Docker): the default is the moving tag its launcher runs; only a rollback pins a digest on top of it.
# osmos: no launcher pin; upgrade-osmos.sh records the tag it checked out (default "") and the tag before it.
ROLLBACK_PINS = {
    "halogen": ("server/start-halogen.sh", {"HALOGEN_IMAGE_TAG": "DEFAULT_TAG", "HALOGEN_IMAGE_DIGEST": "DEFAULT_DIGEST",
                                            "HALOGEN_QWEN4_TAG": "QWEN4_DEFAULT_TAG", "HALOGEN_QWEN4_DIGEST": "QWEN4_DEFAULT_DIGEST"}),
    "gufo": ("server/start-gufo-flashnext.sh", {"GUFO_VERSION": "DEFAULT_VERSION", "GUFO_DIGEST": "DEFAULT_DIGEST"}),
    "kyojin": ("server/start-kyojin.sh", {"KYOJIN_VERSION": "DEFAULT_VERSION", "KYOJIN_DIGEST": "DEFAULT_DIGEST"}),
    "llamacpp": ("server/start-qwen36.sh", {"LLAMACPP_VULKAN_IMAGE": "VULKAN_IMAGE", "LLAMACPP_ROCM_IMAGE": "ROCM_IMAGE"}),
    "strata": ("server/start-strata.sh", {"STRATA_IMAGE": None}),
    "osmos": ("server/start-osmos.sh", {"OSMOS_TAG": None}),
    "maya": ("server/start-maya.sh", {"MAYA_TAG": None}),
    "ciru": ("server/start-ciru.sh", {"CIRU_TAG": "DEFAULT_TAG", "CIRU_LOOM_VERSION": "DEFAULT_LOOM_VERSION",
                                      "CIRU_QWEN4_REV": "DEFAULT_QWEN4_REV", "CIRU_CROWN_REV": "DEFAULT_CROWN_REV", "CIRU_ULTRA_REV": "DEFAULT_ULTRA_REV",
                                      "CIRU_M5N_REV": "DEFAULT_M5N_REV", "CIRU_M5N_CROWN_REV": "DEFAULT_M5N_CROWN_REV"})}


def rollback_pins(eng):
    """-> {pin: (now, prev, default)} for eng's upgrade pins made on the launcher's current default that remember the
    version they replaced."""
    if eng not in ROLLBACK_PINS:
        return {}
    f, names = ROLLBACK_PINS[eng]
    try:
        kv = dict(l.split("=", 1) for l in open(os.path.join(common.AGENT, "harness-pins")).read().splitlines() if "=" in l)
        if not any(kv.get(f"PREV_{n}") for n in names):  # the common case: no launcher run for Strata / osmos
            return {}
        src = open(os.path.join(common.REPO, f)).read()
    except OSError:
        return {}
    if eng == "strata":
        default = common.launcher_out(f, "--print-image", STRATA_FLOAT="1")  # empty for a source install: not covered
    elif eng in ("osmos", "maya"):  # only while the checkout is still the tag the upgrade left
        default = ""
        tag = subprocess.run(["git", "-C", common.launcher_out(f, "--print-dir"), "describe", "--tags", "--exact-match"], capture_output=True, text=True).stdout.strip()
        if kv.get(f"{eng.upper()}_TAG") != tag:
            return {}
    out = {}
    for n, var in names.items():
        if var:
            m = re.search(rf"^{var}=(\S+)", src, re.M)
            default = m and m.group(1)
        if (default or eng in ("osmos", "maya")) and kv.get(f"PREV_{n}") and n in kv and kv.get(f"BASE_{n}") == default:
            out[n] = (kv[n], kv[f"PREV_{n}"], default)
    return out


CIRU_REV_PINS = {"qwen4-q4": "CIRU_QWEN4_REV", "qwen4-crown": "CIRU_CROWN_REV", "qwen4-ultra": "CIRU_ULTRA_REV",
                 "mistral-5-nano": "CIRU_M5N_REV", "mistral-5-nano-crown": "CIRU_M5N_CROWN_REV"}


def model_pins(eng):
    """The rollback_pins a rollback of eng moves: those of the model in use. halogen pins Flash-Next apart from Qwen4 and 27B, CIRU
    each package, strix-llama.cpp each backend; undoing one must not downgrade the others. prune keeps every pin's image, so it reads
    rollback_pins itself."""
    pins = rollback_pins(eng)
    m = common.engine_model(eng) if pins else ""
    if eng == "halogen":
        keep = ("HALOGEN_IMAGE_TAG", "HALOGEN_IMAGE_DIGEST") if m == common.DEFAULT_MODEL or os.environ.get("HALOGEN_CHECKPOINT") else \
            ("HALOGEN_QWEN4_TAG", "HALOGEN_QWEN4_DIGEST") if m in ("qwen4-q4", "qwen4-ht5", "qwen38-27b") else ()  # Flint, Inkling: fixed preview images
    elif eng == "ciru":
        keep = ("CIRU_LOOM_VERSION", CIRU_REV_PINS[m]) if m in CIRU_REV_PINS else ("CIRU_TAG",) if m == "inkling2-mini" else ()
    elif eng == "llamacpp" and len(pins) > 1:  # one alone is the only upgrade there is to undo
        keep = ("LLAMACPP_ROCM_IMAGE",) if len(current_images(eng)) > 1 else ("LLAMACPP_VULKAN_IMAGE",)
    else:
        return pins
    return {k: v for k, v in pins.items() if k in keep}


def short_pin(v):
    """'0.21.0' stays; an image ref 'ghcr.io/x@sha256:30370c2067...' -> '30370c206723'; a 40-char git SHA -> 7 chars."""
    if "@sha256:" in v:
        return v.rsplit("@sha256:", 1)[1][:12]
    return v[:7] if re.fullmatch(r"[0-9a-f]{40}", v) else v


def pin_label(v):
    """A menu label: an image ref by its version label when docker has it ('0.2.22'), else short_pin."""
    lbl = common.tool("docker", "image", "inspect", "-f", '{{index .Config.Labels "org.opencontainers.image.version"}}', v).stdout.strip() if "/" in v else ""
    return lbl if lbl and lbl != "<no value>" else short_pin(v)


def clear_update_cache():
    """Drop cached update status and start.sh's 24h cooldown so every surface sees a rollback right away."""
    for f in (common.ENGINE_UPDATE, common.UPDATE_OFFERED):
        if os.path.exists(f):
            os.remove(f)


def write_rollback(pins, forget=False):
    """Put each pin back on its PREV value (the launcher default = no stored pin). One step: PREV is dropped.
    forget: only drop PREV (keep the version in force; the rollback row goes away)."""
    path = os.path.join(common.AGENT, "harness-pins")
    drop = {x for n in pins for x in ((f"PREV_{n}",) if forget else (n, f"BASE_{n}", f"PREV_{n}"))}
    lines = [l for l in open(path).read().splitlines() if l.split("=", 1)[0] not in drop]
    for n, (_, prev, default) in ({} if forget else pins).items():
        if prev != default:
            lines += [f"BASE_{n}={default}", f"{n}={prev}"]
    open(path + ".tmp", "w").write("".join(l + "\n" for l in lines))
    os.replace(path + ".tmp", path)
    if not forget:
        clear_update_cache()


def _halogen_dirs():
    return list(dict.fromkeys(d for d in (common.halogen_models_dir(), osmos_models_dir()) if d))


def halogen_npu():
    """halogen's NPU model dir (beside the stock checkpoint, as scripts/upgrade-halogen.sh finds it), or ''."""
    stock = common.halogen_ckpt()
    return os.path.join(os.path.dirname(stock), "npu") if stock else ""


def _halogen_npus():
    cands = [halogen_npu(), *(os.path.join(d, "halogen-qwen3.8-flash-next", "npu") for d in _halogen_dirs())]
    seen, out = set(), []
    for p in cands:
        if p and (rp := os.path.realpath(p)) not in seen:
            seen.add(rp)
            out.append(os.path.normpath(p))
    return out


def pin_images(eng, pins):
    """-> (image now, image before the upgrade) as docker refs, from the digest pins; (None, None) if there is none."""
    if eng in ("llamacpp", "strata"):
        return next(iter(pins.values()))[:2]
    if eng not in ("halogen", "gufo", "kyojin"):  # osmos: a git checkout, no old build is kept
        return None, None
    n = {"halogen": "HALOGEN_QWEN4_DIGEST" if "HALOGEN_QWEN4_DIGEST" in pins and "HALOGEN_IMAGE_DIGEST" not in pins else "HALOGEN_IMAGE_DIGEST",
         "gufo": "GUFO_DIGEST", "kyojin": "KYOJIN_DIGEST"}[eng]
    return tuple(f"{ENGINE_REPOS[eng]}@{d}" for d in pins[n][:2]) if n in pins else (None, None)


ENGINE_REPOS = common.ENGINE_REPOS  # the image repos per engine (common: hw.engine_containers matches containers by them too)


PRUNE_ENGINES = [*ENGINE_REPOS, "ciru", "osmos", "maya", "sidecar"]  # ./harness prune with no engine: images where an engine has a repo, weights everywhere


def image_id(ref):
    return common.tool("docker", "image", "inspect", "-f", "{{.Id}}", ref).stdout.strip() if ref else ""


def current_images(eng):
    """The image refs eng's launcher runs now. strix-llama.cpp: Vulkan (also the sidecar's), and ROCm only while it is in
    use (LLAMACPP_BACKEND=rocm, or a container from it): an opt-in backend, slower here (docs/LLAMACPP.md), ~32 GB."""
    f = ROLLBACK_PINS[eng][0]
    if eng == "gufo":  # no --print-image: the launcher's own pin_value on its default digest
        d = re.search(r"^DEFAULT_DIGEST=(\S+)", open(os.path.join(common.REPO, f)).read(), re.M)
        return [f"{ENGINE_REPOS[eng]}@{pin_value('GUFO_DIGEST', d.group(1))}"] if d else []
    if eng == "llamacpp":
        vk, rc = (common.launcher_out(f, "--print-image", LLAMACPP_BACKEND=b) for b in ("vulkan", "rocm"))
        rid = image_id(rc)
        used = os.environ.get("LLAMACPP_BACKEND") == "rocm" or rid and common.tool("docker", "ps", "-aq", "--filter", f"ancestor={rid}").stdout.strip()
        return [vk, rc] if used else [vk]
    if eng == "halogen":
        cur = common.engine_model("halogen")
        fams = [cur] + [m for m, c in common.catalog().items()
                        if "halogen" in c.get("engines", []) and m != cur and _hw.has_weights("halogen", m)]
        return list(dict.fromkeys(r for m in fams if (r := common.launcher_out(f, "--print-image", HALOGEN_FAMILY=m))))
    return [common.launcher_out(f, "--print-image")]


def prune_plan(eng):
    """-> ([(image id, label, bytes)], [halogen NPU backup dirs]) that are neither the version in force nor the rollback.
    Nothing when the version in force cannot be found locally: never guess what is safe to delete."""
    if eng not in ENGINE_REPOS:
        return [], []
    pins = rollback_pins(eng)
    now = {image_id(r) for r in current_images(eng)} - {""}
    if not now:
        return [], []
    # the rollback: halogen keeps both Flash-Next and Qwen4 digest pins; gufo/kyojin by digest pin; strix-llama.cpp and Strata by stored image ref
    if eng == "halogen":
        back = [f"{ENGINE_REPOS[eng]}@{pins[k][1]}" for k in ("HALOGEN_IMAGE_DIGEST", "HALOGEN_QWEN4_DIGEST") if k in pins]
    elif eng in ("gufo", "kyojin"):
        back = [pin_images(eng, pins)[1]]
    else:
        back = [p[1] for p in pins.values()]
    keep = now | {image_id(r) for r in back}
    rocm = image_id(common.launcher_out(ROLLBACK_PINS[eng][0], "--print-image", LLAMACPP_BACKEND="rocm")) if eng == "llamacpp" else ""
    imgs = []
    for i in dict.fromkeys(common.tool("docker", "images", "--no-trunc", "-q", ENGINE_REPOS[eng]).stdout.split()):
        if i not in keep:
            info = common.tool("docker", "image", "inspect", "-f", '{{index .Config.Labels "org.opencontainers.image.version"}}|{{.Size}}', i).stdout.strip()
            ver, _, size = info.rpartition("|")
            lbl = ver if ver and ver != "<no value>" else i.split(":")[-1][:12]
            imgs.append((i, f"{lbl} (ROCm, unused)" if i == rocm else lbl, int(size or 0)))
    dirs = []
    if eng == "halogen":
        prev = pins.get("HALOGEN_IMAGE_TAG", (None, None))[1]
        # and the tag in force: upgrade-halogen.sh copies npu/ to npu-<it>-backup(.part) before the pin moves, as its rollback
        m = re.search(r"^DEFAULT_TAG=([0-9.a-z]+)", open(os.path.join(common.REPO, ROLLBACK_PINS[eng][0])).read(), re.M)
        cur = m and pin_value("HALOGEN_IMAGE_TAG", m.group(1))
        for npu in _halogen_npus():
            keep_dirs = (f"{npu}-{prev}-backup", f"{npu}-{cur}-backup", f"{npu}-{cur}-backup.part")
            dirs += [d for d in glob.glob(f"{glob.escape(npu)}-*") if os.path.isdir(d) and d not in keep_dirs
                     and re.search(r"-(backup|failed|backup\.part)$", d)]
        dirs = list(dict.fromkeys(dirs))
    return imgs, dirs


def prune_plans(engs):
    """-> {engine: (images, {dir: bytes})} for the engines with something old (prune_plan), and the total bytes."""
    engs = list(engs)
    results = common.pmap(prune_plan, engs)
    plans = {}
    for e, (imgs, dirs) in zip(engs, results):
        if imgs or dirs:
            plans[e] = (imgs, {d: int((common.tool("du", "-sb", d).stdout.split() or [0])[0]) for d in dirs})
    return plans, sum(s for imgs, dirs in plans.values() for s in [*(x[2] for x in imgs), *dirs.values()])


GUFO_QUANTS = ("UD-Q4_K_XL", "UD-Q3_K_XL", "UD-IQ3_XXS", "UD-Q5_K_XL")  # start-gufo-flashnext.sh's case


SHARED_Q4 = ("gufo", "strata", "llamacpp")  # who reads gufo's stock UD-Q4_K_XL shards: Strata builds its pack from them, strix-llama.cpp runs Flash-Next on them


def osmos_models_dir():
    """start-osmos.sh's OSMOS_MODELS: one folder per pack libosmos laid out, each with its osmos.json."""
    home = os.path.expanduser("~")
    return os.environ.get("OSMOS_MODELS") or os.path.join(home, "LLMBench/models" if os.path.isdir(os.path.join(home, "LLMBench/models")) else "models")


def sidecar_ggufs():
    """The Ling-3.0-tiny GGUF setup.sh downloads (start-ling-tiny.sh's default, or the repo's models/ folder)."""
    return glob.glob(os.path.join(os.path.expanduser("~"), ".models/ling3.0-tiny/*.gguf")) + glob.glob(os.path.join(common.REPO, "models/ling3.0-tiny/*.gguf"))


def _set_dir(path):
    """The set a launcher's --print-model names: the folder itself (gufo's Inkling install prints it), else the file's folder."""
    return path if os.path.isdir(path) else os.path.dirname(path)


def _du_bytes(*paths):
    paths = [p for p in paths if p and os.path.lexists(p)]
    if not paths:
        return 0
    out = common.tool("du", "-sb", *paths).stdout
    return sum(int(l.split()[0]) for l in out.splitlines() if l.split() and l.split()[0].isdigit())


OSMOS_STORES = (".hf", "derived", "engram")  # libosmos shared stores under OSMOS_MODELS (engram: v0.30.0+ multi-slot reflink copies)


def _osmos_targets(pack_dir, root):
    """Symlink targets an osmos pack references inside OSMOS_STORES (never crossing out of <root>, e.g. external disks)."""
    stores = tuple(os.path.join(root, s) for s in OSMOS_STORES)
    real_stores = tuple(os.path.realpath(s) for s in stores)
    in_store = lambda p: any(p == s or p.startswith(s + os.sep) for s in real_stores)
    out = set()
    for dp, _, fns in os.walk(pack_dir):
        for fn in fns:
            cur = os.path.join(dp, fn)
            seen = set()
            while os.path.islink(cur) and cur not in seen:
                seen.add(cur)
                nxt = os.path.abspath(os.path.join(os.path.dirname(cur), os.readlink(cur)))
                if not in_store(os.path.realpath(nxt)):
                    break
                out.add(nxt)
                cur = nxt
    return out


def _osmos_made(path):
    """libosmos leaves <file>.sha256 (the bare hash, no file name as sha256sum writes) beside each file it makes under derived/.
    A folder is its own when every file in it has one."""
    def stamped(f):
        try:
            return bool(re.fullmatch(r"[0-9a-f]{64}\n?", open(f + ".sha256").read(66)))
        except (OSError, ValueError):
            return False
    files = [path] if os.path.isfile(path) else [os.path.join(dp, f) for dp, _, fns in os.walk(path) for f in fns if not f.endswith((".sha256", ".lock"))]
    return bool(files) and all(map(stamped, files))


def _osmos_unfinished(root):
    """A libosmos install running or stopped half way: fetch.py downloads into <file>.part (the hf CLI: *.incomplete) under
    .hf/, and layout.lay makes the pack's folder first, links each file as it lands, and writes osmos.json last."""
    if any(f.endswith((".part", ".incomplete")) for s in (".hf", ".releases") for _, _, fs in os.walk(os.path.join(root, s)) for f in fs):
        return True
    return any(d.name not in OSMOS_STORES and d.is_dir() and not os.path.isfile(os.path.join(d.path, "osmos.json")) and _osmos_targets(d.path, root)
               for d in os.scandir(root))


def _osmos_orphans(root, packs):
    """Top-level entries libosmos made in OSMOS_STORES with no target referenced by any osmos pack on disk. None without a
    pack: then nothing says root is libosmos's (derived/ and engram/ in ~/models may be yours). None while an install is
    unfinished either: its files are referenced by no osmos.json yet."""
    if not packs:
        return []
    referenced = {os.path.realpath(t) for p in packs for t in _osmos_targets(p, root)}
    out = []
    for store_name in OSMOS_STORES:
        store = os.path.join(root, store_name)
        if not os.path.isdir(store) or os.path.islink(store):
            continue
        real_store = os.path.realpath(store)
        for entry in sorted(glob.glob(os.path.join(glob.escape(store), "*"))):
            if os.path.islink(entry) or entry.endswith(".sha256"):
                continue
            if store_name == "derived" and not _osmos_made(entry) or store_name == "engram" and not re.search(r"-\d+of\d+\.gguf$", entry):
                continue
            if not os.path.realpath(entry).startswith(real_store + os.sep):
                continue
            if os.path.isfile(entry):
                used = os.path.realpath(entry) in referenced
            else:
                used = any(os.path.realpath(os.path.join(dp, fn)) in referenced
                           for dp, _, fns in os.walk(entry) for fn in fns)
            if not used:
                out.append((store_name, entry))
    return [] if out and _osmos_unfinished(root) else out


def _maya_paths(v):
    """Absolute path-like strings anywhere in a Maya config (installer paths, pack/model args)."""
    if isinstance(v, str):
        if v.startswith(("/", "~", "./", "../")):
            yield os.path.abspath(os.path.expanduser(v))
    elif isinstance(v, dict):
        for x in v.values():
            yield from _maya_paths(x)
    elif isinstance(v, list):
        for x in v:
            yield from _maya_paths(x)


def shared_model_roots():
    """Folders other models live in too (yours, other engines'): never one weight set, and never a Maya models dir to list folder by folder."""
    home = os.path.expanduser("~")
    return {os.path.abspath(os.path.expanduser(p)) for p in (home, os.path.join(home, "models"), os.path.join(home, "LLMBench/models"), *_halogen_dirs(),
                                                              osmos_models_dir(), *common.MODEL_DIRS)}


def maya_model_dirs():
    """-> (all top-level model folders under Maya's own models roots, folders referenced by an installed config).
    Own = Maya's default layout, .../Maya-data/models: a folder you chose (MAYA_MODELS_DIR, --models-dir) can hold anything of yours, so
    nothing in it is listed; what a config loads there still counts as used. Never includes the checkout, dot dirs, the shared
    refusal-directions folder, or anything in a shared models folder."""
    d = common.launcher_out("server/start-maya.sh", "--print-dir")
    if not d or not os.path.isdir(d):
        return [], []
    roots, refs = set(), set()
    for p in glob.glob(os.path.join(glob.escape(d), "maya-*.json")):
        if p.endswith(".shared-settings.json"):
            continue
        try:
            cfg = json.load(open(p))
        except (OSError, ValueError):
            continue
        inst = cfg.get("installer") or {}
        root = inst.get("models_dir") or (os.path.join(inst["data_dir"], "models") if inst.get("data_dir") else
                                          os.path.join(os.path.dirname(d), "Maya-data", "models"))
        root = os.path.abspath(os.path.expanduser(str(root)))
        roots.add(root)
        for q in _maya_paths(cfg):
            try:
                rel = os.path.relpath(q, root)
            except ValueError:
                continue
            if rel not in (".", "..") and not rel.startswith(".." + os.sep):
                refs.add(os.path.join(root, rel.split(os.sep)[0]))
    top = []
    shared = {os.path.realpath(p) for p in shared_model_roots()}
    for root in sorted(roots):
        if not os.path.isdir(root) or not root.endswith(os.sep + os.path.join("Maya-data", "models")) or os.path.realpath(root) in shared:
            continue
        for name in sorted(os.listdir(root)):
            p = os.path.join(root, name)
            if not os.path.isdir(p) or os.path.islink(p) or name.startswith(".") or name in ("refusal-directions", "engram"):
                continue
            if os.path.isfile(os.path.join(p, "maya.py")):
                continue  # never the checkout
            top.append(p)
    by_real = {os.path.realpath(p): p for p in top}
    return top, [by_real.get(os.path.realpath(u), u) for u in sorted(refs) if os.path.isdir(u)]


def weight_sets(maya_top=None):
    """-> [(engine, label, path, readers)] of the weight sets the harness's scripts downloaded that are on disk, each found through its
    launcher with the answer spelled out (stock and abliterated, every quant); readers: the engines that load it, the one that downloaded
    it first. Never a checkpoint you placed yourself: halogen's folder counts only where download-halogen.sh puts it (the abliterated .hgn
    beside your own stock file does: our script wrote it)."""
    # no override from your shell (QWEN36_GGUF/QWEN36_DIR, GUFO_MODEL, GUFO_MODELS_DIR (gufo's own setting), GUFO_27B_DIR, KYOJIN_MODEL_DIR):
    # a file or folder you pointed at (~/Downloads/x.gguf, your gufo models) would become a "set" to delete
    g_env = dict(GUFO_MODEL="", GUFO_MODELS_DIR="", GUFO_27B_DIR="")
    q_env = dict(QWEN36_GGUF="", QWEN36_DIR="")
    probes = {
        **{f"gs:{q}": ("server/start-gufo-flashnext.sh", "--print-model", {**g_env, "GUFO_WEIGHTS": "stock", "GUFO_QUANT": q}) for q in GUFO_QUANTS},
        "ga": ("server/start-gufo-flashnext.sh", "--print-model", {**g_env, "GUFO_WEIGHTS": "abliterated"}),
        "g27": ("server/start-gufo-flashnext.sh", "--print-model", {**g_env, "GUFO_FAMILY": "qwen38-27b"}),
        "gi": ("server/start-gufo-flashnext.sh", "--print-model", {**g_env, "GUFO_FAMILY": "inkling2-mini"}),
        "cis": ("server/start-ciru.sh", "--print-model", {"CIRU_FAMILY": "inkling2-mini", "CIRU_WEIGHTS": "stock"}),
        "cia": ("server/start-ciru.sh", "--print-model", {"CIRU_FAMILY": "inkling2-mini", "CIRU_WEIGHTS": "abliterated"}),
        "ct": ("server/start-ciru.sh", "--print-model", {"CIRU_FAMILY": "tess-4.5"}),
        "cm": ("server/start-ciru.sh", "--print-model", {"CIRU_FAMILY": "qwen4-q4"}),
        "cc": ("server/start-ciru.sh", "--print-model", {"CIRU_FAMILY": "qwen4-crown"}),
        "cu": ("server/start-ciru.sh", "--print-model", {"CIRU_FAMILY": "qwen4-ultra"}),
        "cm5": ("server/start-ciru.sh", "--print-model", {"CIRU_FAMILY": "mistral-5-nano"}),
        "cm5c": ("server/start-ciru.sh", "--print-model", {"CIRU_FAMILY": "mistral-5-nano-crown"}),
        "ky": ("server/start-kyojin.sh", "--print-model", {"KYOJIN_MODEL_DIR": "", "KYOJIN_FAMILY": "glm-5.3-flash"}),
        "kyq": ("server/start-kyojin.sh", "--print-model", {"KYOJIN_MODEL_DIR": "", "KYOJIN_FAMILY": "flash-next"}),
        "kym": ("server/start-kyojin.sh", "--print-model", {"KYOJIN_MODEL_DIR": "", "KYOJIN_FAMILY": "mimo-v2.6-flash"}),
        "ql": ("server/start-qwen36.sh", "--print-lora", {**q_env, "LLAMACPP_FAMILY": "flash-next"}),
        **{f"q:{f}": ("server/start-qwen36.sh", "--print-model", {**q_env, "LLAMACPP_FAMILY": f}) for f in ("qwen36", "flint-q4", "ornith-q4", "qwen4-q4")},
    }
    # normpath, not realpath (HF caches are links): a folder from your env or a saved file may end in '/', and a launcher answers '//'
    out = {k: v and os.path.normpath(v) for k, v in zip(probes, common.pmap(lambda a: common.launcher_out(a[0], a[1], **a[2]), probes.values()))}
    masterclass = _set_dir(out["cm"])  # its parent is the models folder start-ciru.sh resolves (CIRU_MODELS, ~/LLMBench/models, ~/models)
    stock = common.halogen_ckpt()
    hdirs = _halogen_dirs()
    osmos_dir = osmos_models_dir()
    roots = shared_model_roots()  # never a set: other models live there
    sets = []
    for d in hdirs:
        fn = os.path.join(d, "halogen-qwen3.8-flash-next")
        sets += [("halogen", "Flash-Next weights", fn, ("halogen",)),
                 ("halogen", "Flash-Next NPU", os.path.join(fn, "npu"), ("halogen",)),
                 ("halogen", "Qwen4-35B-A3B ht4", os.path.join(d, "halogen-qwen4-35b-a3b-ht4"), ("halogen",)),
                 ("halogen", "Qwen4-35B-A3B ht5", os.path.join(d, "halogen-qwen4-35b-a3b-ht5"), ("halogen",)),
                 ("halogen", "Qwen3.8-27B ht4", os.path.join(d, "halogen-qwen3.8-27b-ht4"), ("halogen",)),
                 ("halogen", "Inkling 2 Mini preview", os.path.join(d, "halogen-inkling-2-mini"), ("halogen",)),
                 ("halogen", "Flint INT4", os.path.join(d, "flint-v1.1-int4"), ("halogen",)),
                 ("halogen", "Flint INT4 (legacy)", os.path.join(d, "flint-int4"), ("halogen",))]
    fn_abl = [os.path.join(os.path.dirname(stock), "qwen38-flash-next-v2-abliterated.hgn")] if stock else []
    fn_abl += [os.path.join(d, "halogen-qwen3.8-flash-next", "qwen38-flash-next-v2-abliterated.hgn") for d in hdirs]
    sets += [("halogen", "Flash-Next abliterated .hgn", p, ("halogen",)) for p in dict.fromkeys(fn_abl)]
    sets += [("gufo", f"Flash-Next stock {q}", _set_dir(out[f"gs:{q}"]), SHARED_Q4 if q == common.DEFAULT_QUANT else ("gufo",)) for q in GUFO_QUANTS]
    fn_base = os.path.dirname(_set_dir(out[f"gs:{common.DEFAULT_QUANT}"]))
    if fn_base and fn_base not in roots:
        sets += [("gufo", lbl, os.path.join(fn_base, f), SHARED_Q4) for lbl, f in (
            ("Flash-Next MTP", "mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf"),
            ("Flash-Next mmproj", "mmproj-BF16.gguf"),
        )]
    sets += [("gufo", "Flash-Next abliterated", _set_dir(out["ga"]), ("gufo", "strata")),  # Strata's abliterated pack = gufo's abliterated shards
             ("gufo", "27B (Q4, Q8, abliterated, draft, projector)", _set_dir(out["g27"]), ("gufo", "llamacpp")),
             ("gufo", "gufo-managed models", out["gi"], ("gufo",)),  # the launcher prints the folder here
             ("ciru", "Inkling 2 Mini stock", _set_dir(out["cis"]), ("ciru",)),
             ("ciru", "Inkling 2 Mini abliterated", _set_dir(out["cia"]), ("ciru",)),
             ("ciru", "Tess 4.5 26B-A3B", _set_dir(out["ct"]), ("ciru",)),
             ("ciru", "Qwen4-35B-A3B Ciru MASTERCLASS", masterclass, ("ciru",)),
             ("ciru", "Qwen4-35B-A3B Ciru CROWN", _set_dir(out["cc"]), ("ciru",)),
             ("ciru", "Qwen4-35B-A3B CiruHaloUltra", _set_dir(out["cu"]), ("ciru",)),
             ("ciru", "Mistral 5 Nano Ciru MASTERCLASS", _set_dir(out["cm5"]), ("ciru",)),
             ("ciru", "Mistral 5 Nano Ciru CROWN", _set_dir(out["cm5c"]), ("ciru",)),
             ("kyojin", "GLM-5.3-Flash EXL3", out["ky"], ("kyojin",)),
             ("kyojin", "Qwen3.8-Flash-Next EXL3", out["kyq"], ("kyojin",)),
             ("kyojin", "MiMo-V2.6-Flash EXL3", out["kym"], ("kyojin",)),
             ("llamacpp", "Flash-Next abliterated LoRA", out["ql"], ("llamacpp",))]
    sets += [("llamacpp", f"{os.path.basename(d)} GGUF", d, ("llamacpp", "strata") if f in ("qwen36", "ornith-q4") else ("llamacpp",))
             for f in ("qwen36", "flint-q4", "ornith-q4") for d in (_set_dir(out[f"q:{f}"]),)
             if d and not d.startswith(os.path.normpath(common.strata_data_dir())) and d not in roots]  # a GGUF under Strata's data dir is Strata's; a QWEN36_GGUF placed in a models root is yours, not a set
    q4d = _set_dir(out["q:qwen4-q4"])
    q4d = os.path.dirname(q4d) if os.path.basename(q4d) == "UD-Q4_K_XL" else q4d  # keep MTP/ and mmproj-BF16.gguf in the same weight set
    if q4d and q4d not in roots:
        sets.append(("llamacpp", f"{os.path.basename(q4d)} GGUF", q4d, ("llamacpp", "gufo", "strata")))
    if masterclass:  # the package qwen4-q4 served before 2026-12-08: --install put the new one beside it and removes nothing; no launcher resolves it
        sets.append(("ciru", "Qwen4-35B-A3B CiruHalo-Fast102, replaced by MASTERCLASS", os.path.join(os.path.dirname(masterclass), "Qwen4-35B-A3B-CiruHalo-Fast102"), ("ciru",)))
        sets.append(("ciru", "Inkling 2 Mini DFlash2 draft", os.path.join(os.path.dirname(masterclass), "Inkling-2-Mini-DFlash2"), ("ciru",)))
    sroot = glob.escape(common.strata_data_dir())
    sets += [("strata", f"pack {os.path.basename(d.rstrip('/'))}", d, ("strata",)) for d in glob.glob(os.path.join(sroot, "Strata-data/packs/*")) if os.path.isdir(d)]
    sets += [("strata", f"model {os.path.basename(d.rstrip('/'))}", d, ("strata",)) for d in glob.glob(os.path.join(sroot, "Strata-data/models/*")) if os.path.isdir(d)]
    osmos_packs = [d for d in glob.glob(os.path.join(glob.escape(osmos_dir), "*")) if os.path.isfile(os.path.join(d, "osmos.json"))]
    sets += [("osmos", f"pack {os.path.basename(d)}", d, ("osmos",)) for d in osmos_packs]
    sets += [("osmos", f"orphaned {sn}/{os.path.basename(p)}", p, ("osmos",)) for sn, p in _osmos_orphans(osmos_dir, osmos_packs)]
    sets += [("maya", f"model {os.path.basename(p)}", p, ("maya",)) for p in (maya_model_dirs()[0] if maya_top is None else maya_top)]
    sets += [("sidecar", "Ling-3.0-tiny GGUF", f, ("sidecar",)) for f in sidecar_ggufs()]
    seen, unique = set(), []
    for e, l, p, r in sets:
        p = p and os.path.normpath(p)
        if p and "/models--" in p and "/snapshots/" in p + "/":
            continue  # your Hugging Face cache: a snapshot is links into blobs/ that your other tools read
        if p and os.path.exists(p) and (rp := os.path.realpath(p)) not in seen:
            seen.add(rp)
            unique.append((e, l, p, r))
    return unique


def saved_weights_engine():
    """The engine whose weights the saved choice keeps. A custom endpoint is saved as 'custom': its provider names the engine it points at."""
    ep = common.custom_endpoint()
    return ep["provider"] if ep else common.saved_engine()


def in_use_engines():
    """The saved engine and the running ones: their weights stay, whoever's download they read."""
    return {e for e in (saved_weights_engine(), *(x["engine"] for x in _hw.running_engines())) if e}


def weight_plan(engs, live=None):
    """-> [(engine, label, path, bytes, readers)] of the engs' downloaded weight sets (weight_sets) that nothing in use loads. In use: what
    the saved and running engines' launchers resolve with the saved answers (Strata and the Flash-Next LoRA read gufo's UD-Q4_K_XL shards)
    and the sidecar's GGUF while the sidecar is on or up. live: the engines to treat as in use (a switch names its own)."""
    live = in_use_engines() if live is None else live
    try:
        quant = open(common.QUANT_FILE).read().strip() or common.DEFAULT_QUANT
    except OSError:
        quant = common.DEFAULT_QUANT
    # what gufo loads: --print-model alone answers about Flash-Next whatever the saved model, so the saved answers go in explicitly
    saved = lambda **env: common.launcher_out("server/start-gufo-flashnext.sh", "--print-model", **{**dict(GUFO_FAMILY=common.engine_model("gufo"), GUFO_WEIGHTS=common.weights_pref(), GUFO_QUANT=quant), **env})
    def _ciru_loads():
        p = common.launcher_out("server/start-ciru.sh", "--print-model")
        if not p or common.engine_model("ciru").startswith("qwen4"):
            return [p] if p else []
        # abliterated is patched from the stock folder, and start-ciru.sh refuses to start without the stock one
        stock = common.launcher_out("server/start-ciru.sh", "--print-model", CIRU_WEIGHTS="stock")
        return [p, *([stock] if stock else []), os.path.join(os.path.dirname(_set_dir(p)), "Inkling-2-Mini-DFlash2")]
    maya_top, maya_used = maya_model_dirs()
    sroot = glob.escape(common.strata_data_dir())
    loads = {"halogen": lambda: [p for ck in (common.halogen_ckpt(), common.launcher_out("server/start-halogen.sh", "--print-ckpt"))
                                 for p in ((ck, os.path.join(os.path.dirname(ck), "npu")) if ck else ())],
             "gufo": lambda: [saved()],
             "strata": lambda: [saved(GUFO_FAMILY=common.DEFAULT_MODEL, GUFO_QUANT=common.DEFAULT_QUANT),
                                *([common.launcher_out("server/start-qwen36.sh", "--print-model", LLAMACPP_FAMILY=common.engine_model("strata"))] if common.engine_model("strata") in _hw.SHARED_GGUFS else []),
                                *glob.glob(os.path.join(sroot, "Strata-data/packs/*")),
                                *glob.glob(os.path.join(sroot, "Strata-data/models/*"))],
             "ciru": _ciru_loads,
             "kyojin": lambda: [common.launcher_out("server/start-kyojin.sh", "--print-model")],
             "llamacpp": lambda: [common.launcher_out("server/start-qwen36.sh", "--print-model"), common.launcher_out("server/start-qwen36.sh", "--print-lora")],
             "maya": lambda: maya_used,
             "osmos": lambda: [os.path.join(osmos_models_dir(), common.launcher_out("server/start-osmos.sh", "--print-pack"))]}
    used = [p for e in live for p in loads.get(e, lambda: [])()] + (sidecar_ggufs() if common.sidecar_on() or _hw.sidecar_up() else [])
    used += maya_used  # configured Maya models stay, whichever engine is active
    used = [os.path.normpath(u) for u in used if u]  # as weight_sets spells its paths
    fn_base = os.path.dirname(os.path.normpath(_set_dir(common.launcher_out("server/start-gufo-flashnext.sh", "--print-model", GUFO_MODEL="", GUFO_MODELS_DIR="", GUFO_27B_DIR="", GUFO_WEIGHTS="stock", GUFO_QUANT=common.DEFAULT_QUANT))))
    if fn_base and any(u and (u.startswith(fn_base + "/") and not u.endswith("HUIHUI-V2-Qwen3.8-Flash-Next-LoRA-F32.gguf")) for u in used):
        used += [os.path.join(fn_base, f) for f in ("mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf", "mmproj-BF16.gguf")]
    sets = weight_sets(maya_top=maya_top)
    out = [(e, l, p, r) for e, l, p, r in sets if e in engs and not any(u == p or u.startswith(p + "/") for u in used if u)]
    out = [x for x in out if x[1] == "Flash-Next NPU" or not any(x[2] != q and x[2].startswith(q + "/") for _, _, q, _ in out)]  # keep NPU separate; other files inside a folder count with it
    osmos_root = os.path.abspath(osmos_models_dir())
    all_packs = [p for e, _, p, _ in sets if e == "osmos" and os.path.isfile(os.path.join(p, "osmos.json"))]
    unused_packs = {p for e, _, p, _ in out if e == "osmos" and p in all_packs}
    kept_targets = set().union(*(_osmos_targets(p, osmos_root) for p in all_packs if p not in unused_packs)) if len(all_packs) > len(unused_packs) else set()
    counted = set()
    sized = []
    for e, l, p, r in out:
        if e == "osmos" and p in unused_packs:
            extra = sorted(t for t in (_osmos_targets(p, osmos_root) - kept_targets - counted) if os.path.lexists(t))
            counted.update(extra)
            sized.append((e, l, p, _du_bytes(p, *extra), r))
        else:
            child_b = sum(_du_bytes(q) for _, _, q, _ in out if q != p and q.startswith(p + "/"))
            sized.append((e, l, p, max(0, _du_bytes(p) - child_b), r))
    return sized


def _docker_rm_strata(path):
    """Remove a root-owned path strictly inside strata_data_dir() via a local Docker image (no pull, no sudo)."""
    sroot = os.path.realpath(common.strata_data_dir())
    rp = os.path.realpath(path)
    rel = os.path.relpath(rp, sroot)
    if rel == "." or rel.startswith(".."):
        return False
    img = next((ids[0] for repo in (ENGINE_REPOS.get("strata", ""), "alpine", "busybox", "ubuntu", "debian", "archlinux")
                if repo and (ids := common.tool("docker", "images", "-q", repo).stdout.split())), "")
    if not img:
        return False
    common.tool("docker", "run", "--rm", "--user", "0:0", "--entrypoint", "rm",
                "-v", f"{os.path.dirname(rp)}:/target", img, "-rf", "--", f"/target/{os.path.basename(rp)}")
    return not os.path.lexists(path)


def _disk_free(path=None):
    """Bytes free where weights and docker images live (~), or None when the filesystem cannot be read."""
    try:
        return shutil.disk_usage(path or os.path.expanduser("~")).free
    except OSError:
        return None


def prune(engs, yes=False, weights=True):
    """Delete the engines' old images and NPU backups and, with weights, the downloaded weight sets nothing in use loads (weight_plan).
    A terminal ticks the rows to delete (pick_rows: Enter on nothing deletes nothing); no terminal only lists them. yes: every row, no
    question (after a passing upgrade, images only). -> bytes freed."""
    size = lambda b: f"{b / 1e9:.1f} GB" if b >= 10**9 else f"{b / 10**6:.0f} MB"
    def _size_tag(b):
        s = f"({size(b)})"
        if b >= 100 * 10**9:
            return tui.paint("1;31", s)
        if b >= 20 * 10**9:
            return tui.paint("33", s)
        return s if b >= 5 * 10**9 else tui.paint("2", s)
    saved, running = saved_weights_engine(), {x["engine"] for x in _hw.running_engines()}
    live = {saved} | (running - {None})
    plans, _ = prune_plans(engs)
    unused = weight_plan(engs, live=live) if weights else []  # [(engine, label, path, bytes, readers)]
    # keep NPU backups as their own rows; subtract their bytes from any parent weight folder so sizes never double-count
    backup_dirs = {d: b for _, dirs in plans.values() for d, b in dirs.items()}
    rows = [(e, f"{lbl} [{i.split(':')[-1][:12]}], old version", s, "image", i, (e,)) for e, (imgs, _) in plans.items() for i, lbl, s in imgs]
    rows += [(e, f"NPU backup {os.path.basename(d)}", s, "dir", d, (e,)) for e, (_, dirs) in plans.items() for d, s in dirs.items()]
    rows += [(e, l, max(0, s - sum(b for d, b in backup_dirs.items() if d.startswith(p + "/"))), "weights", p, r) for e, l, p, s, r in unused]
    rows.sort(key=lambda r: r[2], reverse=True)
    names = [r[:2] for r in rows]  # the picker matches rows back by text: two copies of one set must not read alike
    rows = [(e, f"{l} in {k.replace(os.path.expanduser('~'), '~', 1)}" if names.count((e, l)) > 1 else l, s, kind, k, r) for e, l, s, kind, k, r in rows]
    if not rows:
        return 0 if yes else print("  nothing old to delete") or 0
    item = lambda l, s, r: f"{l} {_size_tag(s)}" + (f" · also read by {', '.join(map(common.ename, r[1:]))}" if len(r) > 1 else "")  # a row: the set, then who else loads it
    ours = {e for e in live if common.PROFILES["engines"].get(e, {}).get("script")}  # vllm, ollama, your own llama-server run weights that are not ours
    who = lambda e: f"{common.ename(e)} ({', '.join(t for t, ok in (('saved', e == saved), ('running', e in running)) if ok)})"
    in_use = f"in use now: {', '.join(map(who, sorted(ours)))}; {'its' if len(ours) == 1 else 'their'} weights and every engine's version in force and rollback stay" if ours \
        else "nothing of ours is in use; every engine's version in force and rollback stay"
    free_b = _disk_free()
    if not yes:
        if not sys.stdin.isatty():
            print(f"  {in_use}")
            print(f"  nothing in use anymore, {size(sum(r[2] for r in rows))}" + (f" \u00b7 {size(free_b)} free" if free_b is not None else "") + ":")
            for e in dict.fromkeys(r[0] for r in rows):
                print(f"    {common.ename(e)}: " + "; ".join(item(l, s, r) for x, l, s, _, _, r in rows if x == e))
            return print("  ./harness prune --yes deletes them") or 0
        menu = [f"everything {_size_tag(sum(r[2] for r in rows))}"] + [f"{common.ename(e)}: {item(l, s, r)}" for e, l, s, _, _, r in rows]
        picked = tui.pick_rows("Delete which? only the ticked rows go; Enter on nothing deletes nothing", menu, esc=tui.BACK,
                           notes=[in_use] + (["a deleted weight set is a fresh download again; gufo's abliterated build is a gated repo"] if unused else []),
                           sizes=[sum(r[2] for r in rows), *(r[2] for r in rows)], free=free_b, fmt=size)
        if picked is tui.BACK:
            return 0
        rows = rows if menu[0] in picked else [r for r, m in zip(rows, menu[1:]) if m in picked]
        if not rows:
            return 0
        tot = sum(r[2] for r in rows)
        if not tui.ask_yn(f"Delete {len(rows)} {'item' if len(rows) == 1 else 'items'}, {size(tot)}?", False,
                          notes=[f"free {size(free_b)} \u2192 {size(free_b + tot)}"] if free_b is not None else []):
            return 0
    freed = 0
    osmos_root = os.path.abspath(osmos_models_dir())
    # delete deeper paths first so separate child rows (e.g. NPU backup, Flash-Next NPU) count before their parent folder
    for eng, lbl, s, kind, key, _ in sorted(rows, key=lambda r: (r[3] == "image", -len(r[4]))):
        if kind == "image":  # untag it everywhere, then the id; no -f: docker refuses an image a container uses
            tags = common.tool("docker", "image", "inspect", "-f", '{{join .RepoTags " "}}', key).stdout.split()
            r = common.tool("docker", "rmi", *tags, key)
            if common.tool("docker", "image", "inspect", key).returncode:
                freed += s
            else:
                print(f"  ! kept {lbl}: {((r.stderr or r.stdout).strip().splitlines() or ['docker refused'])[-1]}")
        elif kind == "dir":
            shutil.rmtree(key, ignore_errors=True)
            if os.path.exists(key):
                print(f"  ! kept {lbl}: could not remove {key}")
            else:
                freed += s
        else:
            was_osmos = eng == "osmos" and os.path.isfile(os.path.join(key, "osmos.json"))
            pack_bytes = _du_bytes(key) if was_osmos else (_du_bytes(key) if os.path.lexists(key) else s)
            targets = _osmos_targets(key, osmos_root) if was_osmos else set()
            err = None
            try:
                if os.path.isdir(key) and not os.path.islink(key):
                    shutil.rmtree(key, onerror=lambda _fn, _p, exc: None)
                else:
                    os.remove(key)
            except OSError as exc:
                err = exc
            if os.path.lexists(key) and eng == "strata":
                _docker_rm_strata(key)
            if os.path.lexists(key):
                why = f"permission denied (run: sudo rm -rf {key})" if isinstance(err, PermissionError) or os.stat(key).st_uid == 0 else (str(err) or "could not remove")
                print(f"  ! kept {lbl}: {why}")
                continue
            freed += pack_bytes
            if targets:
                rem_packs = [d for d in glob.glob(os.path.join(glob.escape(osmos_root), "*")) if os.path.isfile(os.path.join(d, "osmos.json"))]
                still_needed = set().union(*(_osmos_targets(d, osmos_root) for d in rem_packs)) if rem_packs else set()
                stores = tuple(os.path.join(osmos_root, s) for s in OSMOS_STORES)
                for t in sorted(targets - still_needed, key=len, reverse=True):
                    if not os.path.lexists(t):
                        continue
                    tb = _du_bytes(t)
                    try:
                        os.remove(t)
                    except OSError:
                        continue
                    if not os.path.lexists(t):
                        freed += tb
                        if os.path.lexists(t + ".sha256"):
                            try:
                                os.remove(t + ".sha256")
                            except OSError:
                                pass
                        dp = os.path.dirname(t)
                        while dp not in stores and any(dp.startswith(st + os.sep) for st in stores):
                            try:
                                os.rmdir(dp)
                            except OSError:
                                break
                            dp = os.path.dirname(dp)
    free_after = _disk_free()
    print(f"  freed {size(freed)}" + (f" \u00b7 {size(free_after)} free" if free_b is not None and free_after is not None else ""))
    return freed


def cmd_prune(a):
    """./harness prune [engine] [--yes] [--images-only]: delete old engine versions and, unless --images-only, unused weights."""
    prune([a.engine] if a.engine else PRUNE_ENGINES, a.yes, weights=not getattr(a, "images_only", False))


def forget_rollback(eng, pins):
    """Keep the version in force: drop PREV, then delete every older version (its image, halogen's NPU backups)."""
    write_rollback(pins, forget=True)
    prune([eng], yes=True, weights=False)
    print(f"  {common.ename(eng)} stays on {pin_label(next(iter(pins.values()))[0])}; no rollback until the next upgrade")


def update_offer(eng):
    """Ask once whether to check for engine updates, then check eng. -> 'Strata v0.2.22 → v0.2.23' if the user wants the safe
    upgrade (engines with an upgrader; run later, after all questions), else ''; others get a notice with the command."""
    pref = common.update_pref()
    if not pref and sys.stdin.isatty():
        pref = "1" if tui.ask_yn("Check for engine updates on setup/start? one short network call; never installs without asking") else "0"
        os.makedirs(common.AGENT, exist_ok=True)
        open(common.UPDATE_PREF, "w").write(pref + "\n")
    if pref != "1" or not sys.stdin.isatty():
        return ""
    msg = engine_update(eng)
    return msg.split(" · notes:", 1)[0] if msg and offer_upgrade(eng, msg, deferred=True) else ""


def offer_upgrade(eng, msg, deferred=False):
    """The update notice, then the upgrade prompt when eng has an upgrader. -> True if yes."""
    if sys.stdin.isatty():
        print()
    tui.notice(msg)
    if not upgrader(eng):
        return False
    m = common.engine_model(eng)
    need = common.catalog().get(m, {}).get(f"{eng}_min")
    have = engine_have(eng)
    if need and have and (_ver(have) or ("v", ())) < _ver(need):
        what = common.engine_model_label(eng, m)
        q = (f"Include {common.ename(eng)} upgrade? needed for {what} ({need}+); rolls back on failure" if deferred
             else f"Upgrade {common.ename(eng)} now? needed for {what} ({need}+); rolls back on failure")
        return tui.ask_yn(q, True)
    q = (f"Include {common.ename(eng)} upgrade? checks it after starting, rolls back on failure" if deferred
         else f"Upgrade {common.ename(eng)} now? restarts it, checks it, rolls back on failure")
    return tui.ask_yn(q)


def cmd_update_check(a):
    """start.sh: one line if the active (or named) engine has a newer release; silent when off/offline."""
    if common.update_pref() == "1":
        eng = a.engine or common.saved_engine() or "halogen"
        msg = engine_update(eng)
        if msg:
            tui.notice(msg + (f" · upgrade: {os.path.relpath(upgrader(eng), common.REPO)}" if upgrader(eng) else ""))


def _local_ciru_ver(model):
    """Local 'v6.1' from a CIRU Loom package's README.md (no network), or ''."""
    try:
        mdir = os.path.dirname(common.launcher_out("server/start-ciru.sh", "--print-model", CIRU_FAMILY=model))
        m = re.search(r"^# .*\b(v\d+(?:\.\d+)+)\b", open(os.path.join(mdir, "README.md")).read(2048), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


def versioned_title(eng, mod, local_ver=None):
    """engine_title with the installed version after the engine (osmos v0.11.3 · DeepSeek-...), for the screens that show it."""
    t, v = _hw.engine_title(eng, mod), installed_version(eng)
    if mod:
        cid = common.catalog_id(mod)
        entry = common.catalog().get(cid, {})
        if entry.get(f"{eng}_label"):
            lbl = common.engine_model_label(eng, cid)
            pv = (_local_ciru_ver(cid) if local_ver is None else local_ver) if eng == "ciru" and cid.startswith("qwen4") else ""
            t = f"{common.ename(eng)} · {lbl}" + (f" {pv}" if pv and pv not in lbl else "")
    return t.replace(" · ", f" {v} · ", 1) if v else t
