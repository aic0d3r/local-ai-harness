#!/usr/bin/env python3
"""harness - detect the local engine/model, apply optimized pi defaults, switch later.

  ./harness setup [--yes] [--no-tune]   wizard: detect -> ask only if ambiguous -> apply -> tune -> verify
  ./harness use <engine>[/<model>]      switch the active engine/model (no restart of servers you started)
  ./harness tune                        re-run the 1-2 min probe for the active profile
  ./harness status                      what is active, is it answering, last tuning
  ./harness up                          start.sh's first step: saved engine up, install refreshed, update notice
  ./harness verify [engine] [model]     ask the engine for a live reply over HTTP; exit 0 only if it answered
  ./harness refresh                     re-run the installer quietly for the saved engine (what /harness-update runs)
  ./harness update-check [engine]       one line if the active engine has a newer release (when the check is on)
  ./harness config                      change one saved answer (sidecar, voice, update check, engine, sudo hints)
  ./harness detect                      print what was found (json)
  ./harness monitor [engine] [--url U]  live dashboard: Strata's own `strata monitor`, halogen-top.sh, else per-reply speeds pi logs
  ./harness recommend [--json]          best engine, weights quant and context for this hardware, and why
  ./harness bench --share [--url U]     ~45 s speed run: a Markdown row + hardware fingerprint, offered as an issue
  ./harness serve [--export-env]        saved engine up; its OpenAI URL and token budget, plus a bridge for Claude Code and Codex

Profiles live in config/profiles.json. Stdlib only. Never kills or restarts servers it did not launch.
"""
import glob, json, os, re, shutil, subprocess, sys, textwrap, time, types, urllib.error, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adopt
import apiproxy
import benchmarks
import common
import entries
import jsonio
import hw as _hw
import strata_doctor
import tui
import upkeep

def sync_ctx(engine):
    """Keep pi's contextWindow and compaction reserve in step with the window the server really serves (GUFO_CTX, a Strata
    --max-context, a launcher fallback): a stale window makes pi budget against a context the server does not have.
    A reserve we own follows the window; a /tune value that still fits is kept."""
    e = common.PROFILES["engines"][engine]
    ctx, mid = _hw.server_ctx(e["port"]), (common.active() or {}).get("model")
    mj = os.path.join(common.AGENT, "models.json")
    m = common.jget(mj, {})
    ent = next((x for x in m.get("providers", {}).get(e["provider"], {}).get("models", []) if x.get("id") == mid), None)
    if not ctx or not ent:
        return
    if ent.get("contextWindow") != ctx:
        ent["contextWindow"] = ctx
        common.jput(mj, m)
    sj = os.path.join(common.AGENT, "settings.json")
    s = common.jget(sj, {})
    comp = s.setdefault("compaction", {})
    prof = common.active() or {}
    if _hw.reserve_is_ours(comp.get("reserveTokens"), ctx, prof.get("reserveTokens")) and comp.get("reserveTokens") != _hw.reserve_for(ctx):
        comp["reserveTokens"] = _hw.reserve_for(ctx)
        common.jput(sj, s)
        prof["reserveTokens"] = _hw.reserve_for(ctx)
        common.jput(os.path.join(common.AGENT, "harness-profile.json"), prof)


def apply(engine, model_id, tuned=None):
    tuned = tuned or {}
    e = common.PROFILES["engines"][engine]
    mj = os.path.join(common.AGENT, "models.json")
    m = common.jget(mj, {})
    if os.path.exists(mj) and not os.path.exists(mj + ".pre-harness"):
        shutil.copy(mj, mj + ".pre-harness")  # one-time backup before we first touch it
    prov = e["provider"]
    old = m.get("providers", {}).get(prov)
    ctx = _hw.engine_ctx(engine) or _hw.known_ctx(engine, model_id, old)
    new = _hw.build_entry(engine, model_id, ctx, tuned)
    if old and engine == "halogen":  # setup.sh provisions the halogen provider (its Flash-Next entry): keep it, put this model first
        new = {**old, "models": ([x for x in old.get("models", []) if x.get("id") == model_id] or new["models"])
               + [x for x in old.get("models", []) if x.get("id") != model_id]}
    elif old:  # the user's other models and own key stay; only this model's entry and the URL are ours
        key = new["apiKey"] if common.engine_key(engine) or old.get("apiKey") in (None, "", "dummy") else old["apiKey"]
        new = {**old, "baseUrl": new["baseUrl"], "api": new["api"], "apiKey": key,
               "models": new["models"] + [x for x in old.get("models", []) if x.get("id") != model_id]}
    m.setdefault("providers", {})[prov] = new
    # compaction/branch-summary look the sidecar up in the model registry; setup.sh only adds it on
    # the halogen path, so without this every other engine silently fell back to main-model summaries
    m["providers"].setdefault("llamacpp-tiny", entries.tiny_provider(common.PROFILES))
    common.jput(mj, m)
    if new.get("apiKey") not in (None, "", "dummy"):
        os.chmod(mj, 0o600)  # the key is a secret: owner only, the rule ./harness endpoint applies
    ctx = new["models"][0]["contextWindow"]
    sj = os.path.join(common.AGENT, "settings.json")
    if os.path.exists(sj) and not os.path.exists(sj + ".pre-harness"):
        shutil.copy(sj, sj + ".pre-harness")  # same one-time backup as models.json
    s = common.jget(sj, {})
    s["defaultProvider"], s["defaultModel"] = prov, new["models"][0]["id"]
    reserve = _hw.reserve_for(ctx)  # not tuned["reserveTokens"]: a cached probe may be from another window (gufo moved 65k -> 262k)
    comp = s.setdefault("compaction", {})
    comp.setdefault("enabled", True)  # a user who turned compaction off meant it
    # a /tune reserve that still fits is kept, as sync_ctx keeps it; the profile remembers only what we wrote (the marker of "ours")
    prof = {"engine": engine, "provider": prov, "model": new["models"][0]["id"], "npu": bool(e["npu"]) and common.engine_model(engine) == common.DEFAULT_MODEL if engine == "halogen" else bool(e["npu"]),
            "npuUrl": "http://127.0.0.1:8731", "sidecarUrl": "http://127.0.0.1:8090",
            **({"streams": tuned["streams"]} if tuned.get("streams") else {})}  # the subagent extension sizes its parallel runs by it
    if _hw.reserve_is_ours(comp.get("reserveTokens"), ctx, (common.active() or {}).get("reserveTokens")):
        comp["reserveTokens"] = reserve
        prof["reserveTokens"] = reserve
    common.jput(sj, s)
    common.jput(os.path.join(common.AGENT, "harness-profile.json"), prof)
    return prov, new["models"][0]["id"], ctx


def install_extensions(engine, extra=(), verbose=True, show_ok=True, launch=True):
    """Run setup.sh without a terminal on stdin (the wizard already asked everything).
    verbose=False: full output to setup.log, one line per section on screen, warnings/failures in full.
    show_ok=False (start.sh): sections without problems leave no line at all.
    launch=False (wizard): setup.sh must not start halogen; the wizard starts the engine last itself."""
    args = (["--halogen", "auto"] if launch else []) if engine == "halogen" else ["--no-halogen"]
    cmd = ["bash", os.path.join(common.REPO, "setup.sh"), *args, *extra]
    env = dict(os.environ, HARNESS_STARTS_ENGINE="" if launch else "1", HARNESS_ENGINE=engine)  # HARNESS_ENGINE: setup.sh must not re-pick from the saved profile
    if verbose:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, env=env).returncode == 0
    os.makedirs(common.AGENT, exist_ok=True)
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, env=env)  # stderr stays on screen (download progress)
    sec, issues = None, []

    def close():
        if sec and not issues and not show_ok:
            print("\r\033[K", end="", flush=True)
        elif sec:
            mark = tui.paint("31", "✗") if any("✗" in i for i in issues) else tui.paint("33", "!") if issues else tui.paint("32", "✓")
            print(f"\r\033[K  {mark} {sec}" + "".join(f"\n  {i.rstrip()}" for i in issues))

    with open(common.SETUP_LOG, "w") as log:
        for line in p.stdout:
            log.write(line)
            plain = re.sub(r"\033\[[0-9;]*m", "", line).rstrip()
            m = re.match(r"== (?:[0-9a-z-]+\. )?(.*) ==$", plain)
            if m:
                close()
                sec, issues = m.group(1), []
                print(f"  … {sec}", end="", flush=True)
            elif re.match(r"\s+[!✗] ", plain):
                issues.append("  " + plain.strip())
            elif issues and re.match(r"\s{6}\S", plain):  # a warning's second line (the command to run): keep it under its text
                issues.append("    " + plain.strip())
    close()
    return p.wait() == 0


def cmd_recommend(a):
    h, cap = _hw.hardware(), _hw.capacity()
    rec = _hw.recommend(h, cap)
    if a.json:
        print(json.dumps({"hardware": h, "capacity": cap, "recommendation": rec}, indent=1))
    else:
        print("\n".join(_hw.describe(rec, cap)))


def cmd_model_info(a):
    """One catalog field of a model (start-strata.sh and install-strata.sh read it); exit 1 when the model or field is not there."""
    v = common.catalog().get(a.id, {}).get(a.field)
    if v is None:
        sys.exit(1)
    print(" ".join(v) if isinstance(v, list) else v)


def cmd_ctx_info(a):
    print(_hw.gufo_ctx(a.name, _hw.capacity()))


def cmd_quant_info(a):
    gb = common.quant_gb(a.name)
    if gb is None:
        sys.exit(f"unknown quant {a.name}; known: {', '.join(q['name'] for q in common.PROFILES['recommend']['quants'])}")
    print(gb)


def cmd_detect(_):
    d = _hw.detect()
    d["gguf"] = _hw.ggufs()
    print(json.dumps(d, indent=1))


def heap_holder(running):
    """Every engine we ship a launcher for that is up: only one stays loaded, so starting another stops these first."""
    return [e for e in running if common.PROFILES["engines"].get(e, {}).get("script")]


STRIX_ONLY = ("halogen", "gufo", "ciru", "kyojin")  # built for gfx1151 only (docs/ENGINES.md)


def engine_menu(running, esc=None):
    """One screen: state, model, last speed, what you lose, memory conflicts. -> engine name, or BACK."""
    cur = (common.active() or {}).get("engine")
    hw = _hw.hardware()  # fresh box: the recommended engine, halogen where it can run, then the NVIDIA engines on an NVIDIA box, then engines we can start for you
    cap = _hw.capacity()
    rec = _hw.recommend(hw, cap)["engine"]
    # off a Strix Halo, hide the engines that cannot start there (strix-llama.cpp's images need an AMD GPU), unless up or saved
    fits = lambda e: ("Strix Halo" in cap.get("gpu_name", "") or e in running or e == cur  # noqa: E731
                      or not (e in STRIX_ONLY or (e == "llamacpp" and hw["gpu"] != "amd")))
    order = sorted(filter(fits, common.PROFILES["engines"]), key=lambda e: (e != cur, e not in running, e != rec, not (hw["npu"] and e == "halogen"),
                                                       not (hw["gpu"] == "nvidia" and e == "strata"),
                                                       "script" not in common.PROFILES["engines"][e], e))
    holder = heap_holder(running)
    # an engine without a launcher is yours to start: listed only while it answers, the rest share one row
    others = [e for e in order if not common.PROFILES["engines"][e].get("script") and e not in running]
    shown = [e for e in order if e not in others]
    vers = {e: upkeep.installed_version(e) for e in shown}
    # the model each would run: what it serves, else what the saved answer means for it
    would = lambda e: (running.get(e, {}).get("models") or [None])[0] or common.engine_model(e)  # noqa: E731
    speed = {e: _hw.tg(_hw.decode_text(e, would(e))) for e in shown}
    pp = {e: _hw.prefill_text(e, would(e)) for e in shown}
    # the family only (the quant is in the model menu), except the 27B, whose Q4/Q8 differ a lot
    mod = {e: common.short_model(common.catalog_id(would(e))) if "27B" in common.model_name(common.catalog_id(would(e))) else
           _hw.engine_title(e, would(e)).split(" · ", 1)[1].split(" (")[0].split(", ")[0] for e in shown}
    mod = {e: n if len(n) <= 24 else n[:23] + "…" for e, n in mod.items()}  # a served id can be ~40 columns: gum cuts a row at the window edge
    tag = {e: ", ".join(t for t, on in (("current", e == cur), ("running", e in running), ("recommended", e == rec),
                                        ("on disk", e not in running and e != cur and _hw.has_weights(e, common.catalog_id(would(e))))) if on) for e in shown}
    cols = [{e: common.ename(e) for e in shown}, vers, mod, speed, pp, tag]
    w = [max(map(len, c.values())) for c in cols]
    labels = {"  ".join(f"{c[e]:{'>' if i in (3, 4) else '<'}{w[i]}}" for i, c in enumerate(cols) if w[i]).rstrip(): e for e in shown}
    other = f"Another server on this box ({', '.join(map(common.ename, others))})"
    keep = [common.ename(e) for e in order if common.PROFILES["engines"][e].get("loses") == "nothing"]
    lost = sorted({common.PROFILES["engines"][e].get("loses") for e in order} - {"nothing", None})
    lost = [x.split(" (")[0] for x in lost]  # 'NPU tools (guard, triage, dedup)': the name is enough on one line
    notes = ["; ".join(([f"only {', '.join(keep)} keep{'s' if len(keep) == 1 else ''} the {', '.join(lost)}"] if keep and lost else [])
                       + ([f"starting another stops {', '.join(map(common.ename, holder))}"] if holder else []))]
    if any(speed.values()):
        notes.append("model = what each would run; tg/pp = decode/prefill t/s measured here, blank = not yet")
    while True:
        choice = tui.choose("Which engine?", [*labels] + ([other] if others else []), False, esc, [n for n in notes if n])
        if choice is tui.BACK or choice in labels:
            return tui.BACK if choice is tui.BACK else labels[choice]
        ports = {f"{common.ename(e)} on :{common.PROFILES['engines'][e]['port']}": e for e in others}
        pick = tui.choose("Which server will you run? the harness connects to it, you start it", list(ports), False, tui.BACK)
        if pick is not tui.BACK:
            return ports[pick]


def stop_process(port):
    """SIGTERM the process listening on port (ours only: ss shows pids of the current user), wait until it lets go."""
    pids = set(re.findall(r"pid=(\d+)", subprocess.run(["ss", "-ltnpH", f"sport = :{port}"], capture_output=True, text=True).stdout))
    if not pids:
        return False
    for p in pids:
        try:
            os.kill(int(p), 15)
        except OSError:
            return False
    for _ in range(30):
        if not subprocess.run(["ss", "-ltnH", f"sport = :{port}"], capture_output=True, text=True).stdout.strip():
            return True
        time.sleep(2)
    return False


def stop_engine(engine, running):
    port = common.PROFILES["engines"][engine]["port"]
    cid = _hw.engine_containers(engine)
    if cid:
        common.tool("docker", "stop", "-t", "30", *cid)
    elif common.tool("docker", "ps", "-q", "--filter", f"publish={port}").stdout.split():  # a container that is not ours holds the port
        print(f"  a container that is not {common.ename(engine)}'s holds :{port}; stop it yourself")
        return False
    elif not stop_process(port):  # Strata runs as a plain process, not a container
        print(f"  could not find what serves {common.ename(engine)} on :{port}; stop it yourself")
        return False
    # the ling-tiny sidecar is a GPU llama-server holding ~8 GiB too (measured: GTT 9.7 -> 1.5 GiB when stopped);
    # it restarts on demand, so stopping it here frees the memory for the next engine
    common.tool("systemctl", "--user", "stop", "ling-tiny.service")
    for _ in range(10):
        if _hw.gtt_gb() < 3:
            break
        time.sleep(2)
    print(f"  {_hw.mem_after_stop()}")
    return True


def weights_download_gb(engine):
    """GB scripts/download-abliterated.sh still has to fetch: 0 when complete; gufo also needs the stock MTP head."""
    if engine == "osmos":  # libosmos's installer (run by start-osmos.sh) reuses its own cache or fetches the 0.6 GB patch itself
        return 0
    f, more = common.weights_file(engine), common.ABL_MORE.get(common.engine_model(engine), {})
    sm = re.search(r"-00001-of-0*(\d+)\.gguf$", f)
    shards = [f.replace("-00001-of-", f"-{i:05d}-of-") for i in range(1, int(sm.group(1)) + 1)] if sm else [f]
    if not all(os.path.isfile(s) for s in shards):
        return more.get(engine) or common.WEIGHTS_ENGINES[engine][1]
    if more:  # Qwen4: the MTP head is the stock one
        return 0
    mtp = os.path.join(os.path.dirname(os.path.dirname(f)), "mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf")
    return 5 if engine == "gufo" and not os.path.isfile(mtp) else 0


def ask_weights(engine, back=False):
    """Which weights the engine loads by default; current answer first. -> True if the answer changed, or BACK.
    Not asked for a model without an abliterated build (Qwen3.6, Strata's packs, Inkling off CIRU): the model menu switches to one."""
    m = common.engine_model(engine)
    if engine not in common.WEIGHTS_ASK or not sys.stdin.isatty() or engine == "osmos" and _hw.osmos_own() or \
            engine in ("halogen", "gufo", "strata", "llamacpp") and not common.has_abl(engine, m) or engine == "ciru" and not common.has_abl(engine, m):
        return False
    cur = common.weights_pref()
    q4h = m in common.ABL_MORE and engine == "halogen"  # Qwen4 on halogen: Peonist's ht4, abliterated = Quat3rnion's (text only)
    labels = {"stock": "stock ht4 (Peonist)" if q4h else f"stock {common.quant_of(m)} (Unsloth)",
              "abliterated": "abliterated ht4 (Quat3rnion; refusals removed, no vision)" if q4h else
              f"abliterated {common.quant_of(m)} ({'SC117' if m in common.ABL_MORE else 'huihui-ai'}; refusals removed)"} \
        if m != common.DEFAULT_MODEL and engine != "ciru" else common.weights_labels(engine)
    opts = sorted(labels, key=lambda k: k != cur)
    measured = _hw.speeds(engine, m)  # this model only: another model's speed is not what these weights give
    got = " · ".join(f"{w + ' ' if w else ''}{_hw.tps(v['decode_tps'])}" for w, v in measured.items() if w != "?")
    notes = ["one answer for every engine, used on its next start" + ("; Strata's abliterated = gufo's shards" if engine == "strata" else "")]
    w = max(map(len, labels.values()))
    rows = {(f"{labels[k]:<{w}}  current" if k == cur else labels[k]): k for k in opts}
    choice = tui.choose(f"Which weights for {common.ename(engine)}?", list(rows), False, tui.BACK if back else None,
                    notes + ([f"measured here: {got}"] if got else []))
    if choice is tui.BACK:
        return tui.BACK
    pick = rows[choice]
    os.makedirs(common.AGENT, exist_ok=True)
    open(common.WEIGHTS, "w").write(pick + "\n")
    return pick != cur


def stock_ready(quant=common.DEFAULT_QUANT):
    """Every shard of the stock quant is on disk (scripts/download-stock.sh puts them there; Strata and an unpicked
    gufo use UD-Q4_K_XL). Shard 1 is tiny and lands first, so it alone proves nothing."""
    first = common.launcher_out("server/start-gufo-flashnext.sh", "--print-model", GUFO_WEIGHTS="stock", GUFO_QUANT=quant)
    m = re.search(r"-00001-of-(\d{5})\.gguf$", first)
    return bool(m) and all(os.path.isfile(first.replace("-00001-of-", f"-{i:05d}-of-")) for i in range(1, int(m.group(1)) + 1))


def is_27b(m):
    return m in ("qwen38-27b", "qwen38-27b-q8")


def g27_ready(model="qwen38-27b"):
    """The 27B target (Q4 or Q8), its DFlash2 draft and the vision projector are all in the folder the gufo launcher reads."""
    first = common.launcher_out("server/start-gufo-flashnext.sh", "--print-model", GUFO_FAMILY=model)
    d = os.path.dirname(first)
    return bool(first) and all(os.path.isfile(os.path.join(d, f)) for f in (os.path.basename(first), common.G27_DRAFT, "mmproj-BF16.gguf"))


def strata_installed():
    """Strata's setup already installed the saved model (--print-run: its run-<model>.sh exists; Flash-Next also needs the saved weights answer)."""
    return bool(common.launcher_out("server/start-strata.sh", "--print-run"))


def strata_how():
    """How scripts/install-strata.sh installs Strata here: its Docker image by default, a source build otherwise."""
    img = common.launcher_out("server/start-strata.sh", "--print-image")
    return f"pulls {img} (~1.5 GB, no compile)" if img else "git clone into ~/coding/Strata if needed, then its setup builds the engine"


def halogen_preflight():
    """What halogen's launcher needs on the host, checked before the 124 GB download -> list of problems (empty = fine)."""
    if not shutil.which("docker"):
        return ["docker is not installed (setup will not sudo-install it)"]
    out = []
    try:
        if subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode:
            out.append("docker is installed but this user cannot use it (start the service, or add yourself to the docker group)")
    except (OSError, subprocess.TimeoutExpired):
        out.append("docker did not answer")
    out += [f"{d} is missing (the NPU/GPU driver is not loaded)" for d in ("/dev/accel/accel0", "/dev/kfd") if not os.path.exists(d)]
    out += [f"/usr/lib/{f} is missing (install the XRT runtime; the launcher mounts it)" for f in ("libxrt_coreutil.so.2", "libxrt_core.so.2", "libxrt_driver_xdna.so.2")
            if not os.path.exists(f"/usr/lib/{f}")]
    if not out:  # the plugin is built against one xrt: after an xrt-only update it cannot load, and the NPU engine dies with "No such device"
        try:
            r = subprocess.run(["ldd", "-r", "/usr/lib/libxrt_driver_xdna.so.2"], capture_output=True, text=True, timeout=20)
            bad = re.findall(r"undefined symbol: (\S+)", r.stdout + r.stderr)
        except (OSError, subprocess.TimeoutExpired):
            bad = []  # no ldd: the launcher's own check still runs
        if bad:
            out.append(f"xrt-plugin-amdxdna does not match the installed xrt (it needs {bad[0]}): update/rebuild both together, then re-run - halogen's NPU engine cannot start until then")
    return out


def plan_start(engine, running, ask_start=True, ask=True, upgrade=""):
    """Ask everything starting engine needs (stop the memory holder, download, start); nothing runs yet.
    ask_start=False (start.sh): starting the saved engine needs no question, only stopping another one does.
    ask=False (./setup.sh): no question at all, its "about to" list and Continue? confirm the whole plan.
    upgrade: the upgrade the user accepted ('gufo v0.38.1 → v0.40.0'), run before the start: a model that needs it is allowed.
    -> plan dict, or None when there is no launcher or the user declined."""
    yes = tui.ask_yn if ask else (lambda q, default=False, notes=(): True)
    c = common.PROFILES["engines"][engine]
    if not c.get("script"):
        print(f"{common.ename(engine)} is not running on :{c['port']}: {c.get('start', 'start it yourself, then pick it again')}")
        return None
    plan = {"stop": [], "download": False, "weights": None}
    if engine == "osmos":  # its expert cache is sized from what is free at start: ~6 GiB less measured 34 -> 24 t/s
        print("Tip: close browsers and other big apps before osmos starts. It caches\n"
              "  experts in whatever memory is free, and every GiB it misses is read from the SSD, slowing decode.")
    flint = engine == "halogen" and common.engine_model(engine) != common.DEFAULT_MODEL  # Flint's preview image: GPU only, its own weights
    if engine == "halogen" and not flint:
        problems = halogen_preflight()
        if problems:
            print(f"halogen cannot start on this box yet (nothing was downloaded):" + "".join(f"\n  \u2717 {p}" for p in problems))
            return None
    holder = [e for e in heap_holder(running) or [] if e != engine]
    if holder:
        sc_note = "; the ling-tiny sidecar stops too" if _hw.sidecar_up() else ""
        if not yes(f"Stop {', '.join(map(common.ename, holder))}? only one engine stays loaded, {common.ename(engine)} needs the GPU memory{sc_note}"):
            return None
        plan["stop"] = holder
    if flint and subprocess.run(["bash", os.path.join(common.REPO, c["script"]), "--check"], capture_output=True).returncode:
        hm = common.engine_model("halogen")
        free = common.free_gb(os.path.expanduser("~"))
        note = _hw.other_weights_note("halogen", hm)
        if not yes(f"Download {common.engine_model_label('halogen', hm)} weights for halogen? ~{common.engine_download_gb('halogen', hm)} GB, {free} GB free, resumable" + (f" ({note})" if note else "")):
            return None
        plan["halogen_flint"] = True
    if engine == "halogen" and not flint and not os.path.isfile(common.halogen_ckpt()):
        base = os.environ.get("HALOGEN_MODELS") or os.path.expanduser("~/models")  # scripts/download-halogen.sh's folder
        free, need = common.free_gb(base), common.PROFILES["recommend"]["halogen_download_gb"] + 11  # the script's margin: 135 for 124
        if free < need:  # before the question: nobody should agree to a download that cannot finish
            print(f"halogen needs ~{need} GB for its download and only {free} GB are free where {base} is.\n"
                  f"  Free some space, or put it on a bigger disk: HALOGEN_MODELS=/path/to/models ./setup.sh (the folder is remembered).")
            return None
        if not yes(f"Download the halogen checkpoint? not on this box yet: ~124 GB into {base}, {free} GB free, "
                      "resumable, checked against the repo afterwards"):
            return None
        plan["download"] = True
    m = common.engine_model(engine)
    own = m != common.DEFAULT_MODEL  # another model than Flash-Next: the stock/abliterated answer and its downloads do not apply
    if engine == "strata" and common.catalog().get(m, {}).get("strata_min"):  # Qwen4 / Inkling: models newer Strata releases added
        have, need = upkeep.engine_have("strata"), common.catalog()[m]["strata_min"]
        if have and (upkeep._ver(have) or ("v", ())) < upkeep._ver(need):  # empty = not installed yet (fresh install fetches latest)
            new = upgrade.rpartition("→")[2].strip()
            if (upkeep._ver(new) or ("v", ())) < upkeep._ver(need):
                print(f"Strata {have} cannot load {common.model_name(m)}: it needs Strata {need} or newer. Upgrade first: scripts/upgrade-strata.sh")
                return None
    if engine == "strata" and not strata_installed() and own:
        free = common.free_gb(os.path.expanduser("~"))
        e = common.catalog()[m]
        dl_msg = "reuses weights on disk" if _hw.has_weights("strata", m) else f"it downloads ~{e['download_gb']} GB, {free} GB free, resumable"
        if not yes(f"Install Strata for {common.model_name(m)}? not installed yet; {dl_msg}",
                   False, [f"the install {strata_how()}"]):
            return None
        plan["install"] = "strata"
        if upgrade:  # an existing source checkout needs ./update.sh before setup.sh --family knows a newer model
            plan["strata_update"] = True
    elif engine == "strata" and not strata_installed():
        free = common.free_gb(os.path.expanduser("~"))
        what = "uses gufo's orca-uncensored shards in place" if common.weights_pref() == "abliterated" else "uses the stock UD-Q4_K_XL that gufo shares in place"
        if not yes(f"Install Strata for the {common.weights_pref()} weights? not installed yet; it {what}",
                   False, [f"the install {strata_how()}; no weights download"]):
            return None
        plan["install"] = "strata"
        # abliterated Strata runs gufo's orca-uncensored shards in place: say so now, not when the install fails
        if common.weights_pref() == "abliterated" and not os.path.isfile(common.weights_file("gufo")):
            if not yes(f"Download gufo's abliterated GGUF? the abliterated Strata model; ~{common.WEIGHTS_ENGINES['gufo'][1]} GB, {free} GB free, resumable",
                       False, ["gated: accept its terms on Hugging Face and run `hf auth login` first"]):
                return None
            plan["weights"], plan["weights_gb"] = "gufo", common.WEIGHTS_ENGINES["gufo"][1]
    # gufo and Strata share one stock GGUF (Unsloth's UD-Q4_K_XL, latest Dynamic): fetch it once, whichever comes first.
    # gufo may follow the hardware pick to a smaller quant; Strata only runs UD-Q4_K_XL.
    q = common.saved_quant(engine)
    # llama.cpp needs the stock GGUF for both answers: abliterated is a LoRA on top of it
    if (engine in ("gufo", "strata") and common.weights_pref() == "stock" or engine == "llamacpp") and not own and not stock_ready(q):
        free = common.free_gb(os.path.expanduser("~"))
        if not yes(f"Download the stock weights? Unsloth {q}, "
                      f"{'shared by gufo and Strata' if q == common.DEFAULT_QUANT else 'picked for this hardware'}; "
                      f"~{common.quant_gb(q)} GB, {free} GB free, resumable"):
            return None
        plan["stock"] = q
    if engine == "gufo" and is_27b(m) and not g27_ready(m):
        free = common.free_gb(os.path.expanduser("~"))
        # Q4 and Q8 share the draft and projector: the script counts only the missing files
        r = subprocess.run(["bash", os.path.join(common.REPO, "scripts", "download-qwen38-27b.sh"), "--print-gb"], capture_output=True, text=True,
                           env=dict(os.environ, GUFO_FAMILY=m)).stdout.strip()
        gb = int(r) if r.isdigit() else common.catalog()[m]["download_gb"]
        if not yes(f"Download Qwen3.8 27B {'UD-Q8_K_XL' if m.endswith('-q8') else 'UD-Q4_K_XL'}{' abliterated (huihui-ai)' if m in common.ABLITERATED and common.weights_pref() == 'abliterated' else ''}? "
                      f"~{gb} GB of {common.catalog()[m]['download_gb']} still to fetch (target, DFlash2 draft, vision projector), {free} GB free, resumable"):
            return None
        plan["g27"], plan["g27_gb"] = m, gb
    if engine == "gufo" and common.catalog().get(m, {}).get("gufo_min"):  # Inkling 2 Mini / Qwen4: models newer gufo releases added
        have, need = upkeep.engine_have("gufo"), common.catalog()[m]["gufo_min"]
        if (upkeep._ver(have) or ("v", ())) < upkeep._ver(need):
            new = upgrade.rpartition("→")[2].strip()
            if (upkeep._ver(new) or ("v", ())) < upkeep._ver(need):
                print(f"gufo {have or '?'} cannot load {common.model_name(m)}: it needs gufo {need} or newer. Upgrade first: scripts/upgrade-gufo.sh")
                return None
            # the pinned image cannot list or install it (Inkling: `gufo model ...`): check and download with the one the upgrade pulls
            plan["gufo_image"] = f"{upkeep.ENGINE_REPOS['gufo']}:{upkeep.vtag(new).lstrip('v')}"
        genv = dict(os.environ, GUFO_IMAGE=plan["gufo_image"]) if plan.get("gufo_image") else None
        if subprocess.run(["bash", os.path.join(common.REPO, c["script"]), "--check"], capture_output=True, env=genv).returncode:
            free = common.free_gb(os.path.expanduser("~"))
            note = _hw.other_weights_note("gufo", m)
            desc = "Unsloth's UD-Q4_K_XL + MTP + vision projector, ~{gb} GB, {free} GB free, resumable" if m == "qwen4-q4" \
                else "Unsloth's UD-Q4_K_XL + its DSpark drafter, ~{gb} GB, {free} GB free, fetched and checked by `gufo model install`"
            if not yes(f"Download {common.engine_model_label('gufo', m)} for gufo? " + desc.format(gb=common.engine_download_gb("gufo", m), free=free) + (f" ({note})" if note else "")):
                return None
            plan["gufo_model"] = True
    if engine == "osmos" and common.catalog().get(m, {}).get("osmos_min"):  # Qwen4: packs newer libosmos releases added
        have, need = upkeep.engine_have("osmos"), common.catalog()[m]["osmos_min"]
        if (upkeep._ver(have) or ("v", ())) < upkeep._ver(need):
            new = upgrade.rpartition("→")[2].strip()
            if (upkeep._ver(new) or ("v", ())) < upkeep._ver(need):
                print(f"osmos {have or '?'} cannot load {common.engine_model_label('osmos', m)}: it needs osmos {need} or newer. Upgrade first: scripts/upgrade-osmos.sh --build-only")
                return None
    if engine == "osmos" and _hw.osmos_own() and subprocess.run(["bash", os.path.join(common.REPO, c["script"]), "--check"], capture_output=True).returncode:
        free = common.free_gb(os.path.expanduser("~"))
        note = _hw.other_weights_note("osmos", m)
        if not yes(f"Download osmos's {common.engine_model_label('osmos', m)} pack ({common.catalog()[m]['osmos']})? ~{common.engine_download_gb('osmos', m)} GB, {free} GB free"
                      + (f" ({note})" if note else "") + ", fetched and checked by libosmos's installer"):
            return None
        plan["osmos_pack"] = m
    if engine == "ciru" and subprocess.run(["bash", os.path.join(common.REPO, c["script"]), "--check"], capture_output=True,
                                           env=dict(os.environ, CIRU_WEIGHTS="stock")).returncode:  # the abliterated folder is asked below
        free = common.free_gb(os.path.expanduser("~"))
        if m in ("qwen4-q4", "qwen4-ultra"):
            what = f"its hrx-loom 0.3.0 venv and {common.engine_model_label('ciru', m)} (~{common.engine_download_gb('ciru', m)} GB, weights + MTP-3 draft + vision)"
            if not yes(f"Install CIRU for {common.engine_model_label('ciru', m)}? {what}, {free} GB free, no sudo, resumable"):
                return None
        else:
            what = f"its vLLM ROCm runtime (a Python venv, ~20 GB) and {common.model_name(m)} with the DFlash 2 drafter (~23 GB)"
            if not yes(f"Install CIRU for {common.model_name(m)}? {what}, {free} GB free, no sudo; CIRU's installer checks every checksum"):
                return None
        plan["ciru_install"] = True
    if engine == "kyojin" and subprocess.run(["bash", os.path.join(common.REPO, c["script"]), "--check"], capture_output=True).returncode:
        if subprocess.run(["bash", os.path.join(common.REPO, c["script"]), "--check-space"]).returncode:  # before the question, like halogen's
            return None
        free = common.free_gb(os.path.expanduser("~"))
        if not yes(f"Download Kyojin's {common.model_name(m)} EXL3 pack (~{common.catalog()[m]['download_gb']} GB) and pull its ROCm container (~11 GB on disk)? "
                      f"{free} GB free, resumable"):
            return None
        plan["kyojin_install"] = True
    gb = weights_download_gb(engine) if engine in common.WEIGHTS_ENGINES and (not own or (engine == "ciru" or m in common.ABL_MORE) and common.has_abl(engine, m)) and common.weights_pref() != "stock" else 0
    if gb:
        free = common.free_gb(os.path.expanduser("~"))
        if not yes(f"Download the {common.weights_pref()} {common.ename(engine)} weights? not on this box yet{' (or their MTP head)' * (engine == 'gufo')}; "
                      f"~{gb} GB{', written into a 19 GB copy of the stock weights' * (engine == 'ciru')}, {free} GB free, resumable"):
            return None
        plan["weights"], plan["weights_gb"] = engine, gb
    if engine == "osmos" and not _hw.osmos_own() and common.weights_pref() == "abliterated" and common.weights_file(engine) == "stock":
        print("  osmos switches to the abliterated patch on start: libosmos reuses it if on disk, else fetches it (0.6 GB)")
    # an MTP-only update of the pinned Unsloth files: patch what is on disk instead of a 25 GB re-download; a no keeps the old MTP
    if engine in ("llamacpp", "gufo", "strata") and m == "qwen4-q4" and not plan.get("gufo_model") \
            and subprocess.run(["bash", os.path.join(common.REPO, "scripts", "update-qwen4-mtp.sh"), "--check"], stderr=subprocess.DEVNULL).returncode \
            and yes("Update Qwen4-35B-A3B's MTP draft layer to Qwen's 2026-12-07 release? faster decoding, same answers; "
                    "~1-3 GB, a few minutes", True):
        plan["qwen4_mtp"] = True
    if ask_start and not yes(f"Start {common.ename(engine)}? it runs in the background", True):  # the log path is printed if it does not answer
        return None
    return plan


def prepare_start(plan, running, say=lambda key: None):
    """The parts of a start plan an upgrade also needs first: stop the memory holder, download. Runs once (clears them).
    say(plan key) runs before each part that is in the plan (setup's numbered step headers)."""
    stop, dl, wd = plan["stop"], plan["download"], plan.get("weights")
    plan["stop"], plan["download"], plan["weights"] = [], False, None
    exec_cmd = getattr(getattr(say, "__self__", None), "run", None) or (lambda cmd, **kw: subprocess.run(cmd, **kw).returncode)

    def failed(key, cmd, **kw):  # its step header, then the command: -> True when it failed
        say(key)
        return exec_cmd(cmd, **kw) != 0
    if stop:
        say("stop")
    if any(not stop_engine(e, running) for e in stop or []):
        return False
    if plan.pop("qwen4_mtp", False) and failed("qwen4_mtp", ["bash", os.path.join(common.REPO, "scripts", "update-qwen4-mtp.sh"), "--yes"]):
        return False
    if dl and failed("download", ["bash", os.path.join(common.REPO, "scripts", "download-halogen.sh"), "--yes"]):
        return False
    if plan.pop("ciru_install", False) and failed("ciru_install", ["bash", os.path.join(common.REPO, common.PROFILES["engines"]["ciru"]["script"]), "--install"]):
        return False  # before the weights: abliterated CIRU is patched from the stock folder
    if plan.pop("kyojin_install", False) and failed("kyojin_install", ["bash", os.path.join(common.REPO, common.PROFILES["engines"]["kyojin"]["script"]), "--install"]):
        return False
    if wd and failed("weights", ["bash", os.path.join(common.REPO, "scripts", "download-abliterated.sh"), wd, "--yes"]):
        return False  # before the install: abliterated Strata installs on top of gufo's shards
    g27 = plan.pop("g27", False)
    plan.pop("g27_gb", None)
    if g27 and failed("g27", ["bash", os.path.join(common.REPO, "scripts", "download-qwen38-27b.sh"), "--yes"], env=dict(os.environ, GUFO_FAMILY=g27)):
        return False
    if plan.pop("osmos_pack", False) and failed("osmos_pack", ["bash", os.path.join(common.REPO, common.PROFILES["engines"]["osmos"]["script"]), "--install"]):
        return False
    if plan.pop("halogen_flint", False) and failed("halogen_flint", ["bash", os.path.join(common.REPO, common.PROFILES["engines"]["halogen"]["script"]), "--install"]):
        return False
    gimg = plan.pop("gufo_image", None)  # a pending upgrade's image: the pinned one is too old to install this model
    if plan.pop("gufo_model", False) and failed("gufo_model", ["bash", os.path.join(common.REPO, common.PROFILES["engines"]["gufo"]["script"]), "--install"],
                                                **({"env": dict(os.environ, GUFO_IMAGE=gimg)} if gimg else {})):
        return False
    sq = plan.pop("stock", False)
    if sq and failed("stock", ["bash", os.path.join(common.REPO, "scripts", "download-stock.sh"), "--yes"], env=dict(os.environ, GUFO_QUANT=sq)):
        return False  # same for stock: Strata installs on top of the shared UD-Q4_K_XL
    inst, sup = plan.pop("install", None), plan.pop("strata_update", False)
    return not (inst and failed("install", ["bash", os.path.join(common.REPO, "scripts", f"install-{inst}.sh"), "--yes"],
                                **({"env": dict(os.environ, STRATA_UPDATE="1")} if sup else {})))


def start_engine(engine, running, plan=None, wait_s=900):
    """Start an engine we ship a launcher for (halogen, gufo, osmos); asks first unless given a plan. -> True once it answers."""
    plan = plan or plan_start(engine, running)
    if plan is None or not prepare_start(plan, running):
        return False
    c = common.PROFILES["engines"][engine]
    log = open(common.engine_log(engine), "w")
    env = dict(os.environ)
    pick = common.jget(common.PICK, {}) or {}
    if engine == "gufo" and pick.get("engine") == "gufo" and pick.get("ctx") and pick.get("model") in (None, common.engine_model("gufo")):  # not Flash-Next's on Inkling
        env.setdefault("GUFO_CTX", str(pick["ctx"]))  # the accepted hardware pick; an explicit GUFO_CTX still wins
    fit = _hw.ciru_fit(_hw.capacity()) if engine == "ciru" else None
    if fit:  # a 128 GB box gets CIRU's own defaults (1M, 48 GiB); a smaller one a KV pool that fits; explicit values still win
        env.setdefault("CIRU_CTX", str(fit[0]))
        env.setdefault("CIRU_KV_MIB", str(fit[1]))
    proc = subprocess.Popen(["bash", os.path.join(common.REPO, c["script"])], stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True, env=env)
    t0 = time.time()
    ready = (common.PROFILES["engines"][engine].get("ready") or "").strip()  # e.g. osmos lists its model while still loading
    try:
        while time.time() - t0 < wait_s:
            # identify() tells the :8080 engines apart: a llama-server of your own there must not pass for the Strata we launched
            if {x["engine"]: x["models"] for x in _hw.running_engines()}.get(engine) and not (ready and not _hw.answers_ready(c["port"], ready)):
                print(f"\r\033[K  {common.ename(engine)} is up after {int(time.time() - t0)}s")  # replaces the waiting line and its log excerpt
                return True
            if proc.poll() is not None:  # launchers exec the server: an exited launcher means the start failed
                whole = open(common.engine_log(engine)).read()
                tail = whole.strip().splitlines()[-3:]
                print(f"\n  {common.ename(engine)} failed to start:" + "".join(f"\n    {l}" for l in tail))
                if engine == "strata":
                    print("".join(f"\n  -> {x}" for x in strata_doctor.explain(whole)), end="")
                return False
            print("\r\033[K" + wait_line(engine, c["port"], int(time.time() - t0), proc.pid), end="", flush=True)
            time.sleep(3)
    except KeyboardInterrupt:
        print(f"\n  {common.ename(engine)} keeps loading in the background (pid {proc.pid}); log: {common.engine_log(engine)}"
              f"\n  up once this answers: curl -s localhost:{c['port']}/v1/models"
              f"\n  then re-run ./setup.sh for what needs it (model pick, speed probe); it reuses the running {common.ename(engine)}")
        sys.exit(130)  # what is left needs the engine; not_answering's "start it" would start a second one
    print(f"\n  {common.ename(engine)} did not answer in {wait_s}s; it may still be loading (pid {proc.pid}), see {common.engine_log(engine)}")
    return False


def wait_line(engine, port, secs, pid):
    """One status line cut to the terminal width (a wrapped line breaks the \\r rewrite): elapsed, disk read so far
    (a load or a checksum is mostly reads), the log's last line."""
    try:
        gb = int(next(l for l in open(f"/proc/{pid}/io") if l.startswith("read_bytes")).split()[1]) / 2**30
    except (OSError, StopIteration, ValueError):
        gb = 0  # not Linux, or the process is gone
    try:
        last = next((l.strip() for l in reversed(open(common.engine_log(engine), errors="replace").read().splitlines()) if l.strip()), "")
    except OSError:
        last = ""
    s = f"  waiting for {common.ename(engine)} on :{port} {secs}s" + (f", read {gb:.0f} GB" if gb >= 1 else "") + " (Ctrl-C keeps it loading)"
    return (s + (f" | {last}" if last else ""))[:shutil.get_terminal_size((100, 20)).columns - 1]


def gufo_memory(served):
    """'81 of 124 GiB GPU memory in use', from gufo's last load in its log ('' when the log has none). gufo reserves every
    session's context at load, so a big number at idle is expected, not a second model."""
    try:
        lines = open(common.engine_log("gufo"), errors="replace").read().splitlines()
    except OSError:
        return ""
    kv = lambda line: dict(p.split("=", 1) for p in line.split() if "=" in p)  # noqa: E731
    done = next((kv(l) for l in reversed(lines) if "event=load_completed" in l), None)
    if not done or "gpu_device_used_mib" not in done or done.get("model") != served:  # a log of another load says nothing
        return ""
    return f"{int(done['gpu_device_used_mib']) / 1024:.0f} of {int(done['gpu_device_total_mib']) / 1024:.0f} GiB GPU memory in use"


def choose_engine(running, esc, engine_first=False):
    """The model menu (Strix Halo) or the engine menu -> (engine, the route's model or None), or BACK.
    Esc in the engine menu reached from the model menu goes back to the model menu. engine_first: the engine menu only
    (./harness config's engine row; the model question follows for an engine that loads several)."""
    while True:
        route = None if engine_first else _hw.ask_route(esc)
        if route is tui.BACK:
            return tui.BACK
        if route and route is not _hw.ENGINE_MENU:
            return route
        eng = engine_menu(running, tui.BACK if route else esc)
        if eng is not tui.BACK:
            return eng, None
        if not route:  # the engine menu was the first menu
            return tui.BACK


def not_started(eng, esc):
    """plan_start said no for a named engine (a question declined, or the box cannot run it; it printed why): back, else leave."""
    if esc is tui.BACK:
        print(f"  {common.ename(eng)} not started; back to the menu")
        return tui.BACK
    sys.exit(f"{common.ename(eng)} not started. Run ./setup.sh or ./harness config to pick again.")


def not_answering(eng):
    e = common.PROFILES["engines"][eng]
    return f"{common.ename(eng)} is not answering on :{e['port']} - {e.get('start', 'start it first')}"


def pick_engine(d, yes, want=None, on_pick=None, esc=None, engine_first=False, ask=True):
    """Questions only: -> (engine, start plan or None if it is already up). Nothing starts here.
    on_pick(engine) runs right after the choice, before any start/stop/download question (the update check).
    ask=False (./setup.sh): no restart/stop/download/start question, its "about to" list confirms them all.
    With esc=BACK every menu inside returns (BACK, None) instead of quitting, so ./harness config can go back."""
    running = {x["engine"]: x for x in d["engines"]}
    if want:
        eng = want.partition("/")[0]
        if eng not in common.PROFILES["engines"]:
            sys.exit(f"unknown engine {eng}; known: {', '.join(common.PROFILES['engines'])}")
        c = common.PROFILES["engines"][eng]
        if _hw.serves_other(eng, running):  # ./harness use gufo after a model change in ./harness config
            now, saved = common.model_name(common.catalog_id(running[eng]["models"][0])), common.model_name(common.engine_model(eng))
            if not (sys.stdin.isatty() and tui.ask_yn(f"Restart {common.ename(eng)}? it runs {now}, your saved model is {saved}", True)):
                print(f"  ! {common.ename(eng)} keeps running {now} until it restarts on {saved}")
                return eng, None
            plan = plan_start(eng, {k: v for k, v in running.items() if k != eng}, ask_start=False) or not_started(eng, esc)
            if plan is tui.BACK:
                return tui.BACK, None
            plan["stop"].append(eng)
            return eng, plan
        if c.get("script") and not any(x["port"] == c["port"] and x["engine"] in (eng, "llama-server") for x in d["engines"]):
            # named but down (another engine detect named holds the port: a Strata on :8080 is not a gufo that is up): ask what the
            # wizard asks (stop the memory holder, download) and start it, instead of telling the user to do it by hand
            plan = plan_start(eng, running) or not_started(eng, esc)
            return (tui.BACK, None) if plan is tui.BACK else (eng, plan)
        return eng, None
    if yes or not sys.stdin.isatty():  # unattended: only what is already up, halogen first
        if not running:
            sys.exit("no engine answering on the usual ports. Start one (see docs/ENGINES.md, or `./setup.sh --halogen auto`), then re-run.")
        return next(iter(sorted(running, key=lambda e: e != "halogen"))), None
    if not running:
        yours = [common.ename(e) for e, c in common.PROFILES["engines"].items() if not c.get("script")]
        print("\n".join(textwrap.wrap("No engine is running yet. The one you pick is downloaded, installed and started for you, "
                                      f"except {', '.join(yours)}: start those yourself.", tui.term_width())))
    before_pref = common.saved_model()
    while True:  # Esc in any menu below, or a start that did not happen, comes back to the first menu
        pick = choose_engine(running, esc, engine_first)
        if pick is tui.BACK:
            return tui.BACK, None
        eng, route_model = pick
        # the model answer before this run: ask_route has already saved the new one
        before = common.engine_model(eng, before_pref)  # the same fallback as now: Kyojin's only model is not "a change"
        if not (route_model and route_model != common.DEFAULT_MODEL) and not _hw.offer_recommendation(eng):  # a model picked by name is already answered
            if _hw.ask_model(eng, back=True) is tui.BACK:
                continue
        # weights stock/abliterated only mean something for a model with an abliterated build
        weights_changed = ask_weights(eng, back=True) if common.has_abl(eng, common.engine_model(eng)) else False
        if weights_changed is tui.BACK:
            continue
        upgrading = on_pick(eng) if on_pick else False
        # the server keeps what it loaded at start: a new default needs a restart (an upgrade restarts it anyway)
        what = "weights" if weights_changed else "model"
        restart = (weights_changed or common.engine_model(eng) != before or _hw.serves_other(eng, running)) and eng in running and not upgrading and (
            not ask or tui.ask_yn(f"Restart {common.ename(eng)}? it runs other {what} than your new default", True))
        if eng in running and not restart:
            return eng, None
        if upgrading:  # every upgrader starts the engine itself: "Start?" would be a question with only one answer
            print(f"  the {common.ename(eng)} upgrade starts it")
        plan = plan_start(eng, {k: v for k, v in running.items() if k != eng}, ask_start=not (upgrading or restart), ask=ask,
                          upgrade=upgrading or "")
        if plan:
            break
        print(f"  {common.ename(eng)} not started; pick again, or Esc at the first menu to {'go back' if esc is tui.BACK else 'quit'}")
    if restart:
        plan["stop"].append(eng)  # prepare_start stops it, start_engine brings it back on the new weights
    return eng, plan


def bring_up(d, eng, plan, yes, mod="", esc=None):
    """Run the start plan (if any), then pick the model. -> (engine, model), or (BACK, None)."""
    if plan:
        if not start_engine(eng, {x["engine"]: x for x in d["engines"]}, plan):
            sys.exit(not_answering(eng))
        d["engines"] = _hw.detect()["engines"]
    running = {x["engine"]: x for x in d["engines"]}
    port = common.PROFILES["engines"][eng]["port"]
    if eng not in running:  # strata / llama.cpp / gufo share :8080: whatever answers there is what you started
        same = [x for x in d["engines"] if x["port"] == port]
        if not same:
            sys.exit(not_answering(eng))
        running[eng] = same[0]  # we started (or you named) eng: keep it, whatever detect calls that port
    models = running[eng]["models"]
    if not models:
        sys.exit(f"{common.ename(eng)} lists no models")
    if mod and mod not in models:  # a typo'd `use gufo/<model>` used to be written as the model id: pi got 404s until the next use
        sys.exit(f"{common.ename(eng)} serves {', '.join(models)}, not {mod}")
    # Esc here (the wizard's last question, after install and start) takes the first model: cancel() left the profile on the old engine
    m = mod or tui.choose("Which model?", models, yes, esc if esc is not None else models[0])
    return (tui.BACK, None) if m is tui.BACK else (eng, m)


def pick_target(d, yes, want=None, esc=None, engine_first=False):
    eng, plan = pick_engine(d, yes, want, esc=esc, engine_first=engine_first)
    if eng is tui.BACK:
        return tui.BACK, None
    return bring_up(d, eng, plan, yes, (want or "").partition("/")[2], esc)


SIDECAR_MIN_GB = 24  # the sidecar holds ~8 GiB of GPU memory: below this it competes with the main model for the card


def sidecar_default(eng=None):
    """Default answer for the sidecar: off on halogen (already fast enough) and small cards, on elsewhere."""
    if eng == "halogen":
        return False
    fast = _hw.capacity()["fast_gb"]
    return not 0 < fast < SIDECAR_MIN_GB


def set_sidecar(on):
    os.makedirs(common.AGENT, exist_ok=True)
    open(os.path.join(common.AGENT, "harness-sidecar"), "w").write("1\n" if on else "0\n")


def ask_sidecar(reconfigure=False, eng=None):
    """Ask once whether to run the ling-tiny sidecar (default: off on halogen and small cards); setup.sh reads the saved answer. Later runs show
    it in the summary and ./harness config changes it; --reconfigure asks again, pre-filled with the saved answer."""
    if not sys.stdin.isatty() or common.sidecar_pref() and not reconfigure:
        return
    dl = "" if glob.glob(os.path.expanduser("~/.models/ling3.0-tiny/*.gguf")) + glob.glob(os.path.join(common.REPO, "models/ling3.0-tiny/*.gguf")) else ", first run downloads 4.5 GB"
    saved = common.sidecar_pref()
    default, fast = (saved == "1") if saved else sidecar_default(eng), _hw.capacity()["fast_gb"]
    why = ("; halogen is already fast enough, so the default is No" if eng == "halogen"
           else f"; your GPU has {fast:g} GB, so the default is No") if not default and not saved else ""
    set_sidecar(tui.ask_yn(f"Run the ling-tiny sidecar? ~2x faster commits and compaction, holds ~8 GiB GPU memory{dl}", default,
                       [f"No = the main model writes them{why}"]))


def ask_agent(reconfigure):
    """Ask once whether to wire pi; No = engine + sidecar only, for opencode or any OpenAI-compatible agent."""
    f = os.path.join(common.AGENT, "harness-agent")
    if (os.path.exists(f) and not reconfigure) or not sys.stdin.isatty():
        return
    on = tui.ask_yn("Wire pi as your coding agent? No = engine + sidecar only; point opencode or another "
                "OpenAI-compatible agent at the endpoint", True)
    os.makedirs(common.AGENT, exist_ok=True)
    open(f, "w").write("pi\n" if on else "none\n")


def ask_once(key, question, reconfigure):
    """y/N asked on a terminal, then remembered; --reconfigure asks again."""
    st = common.jget(common.EXTRAS, {})
    if (key in st and not reconfigure) or not sys.stdin.isatty():
        return bool(st.get(key))
    st[key] = tui.ask_yn(question)
    common.jput(common.EXTRAS, st)
    return st[key]


def serena_languages(root="."):
    """Enable serena language servers for the languages found in the project; -> languages added."""
    yml = os.path.join(root, ".serena", "project.yml")
    if not os.path.exists(yml):
        return []
    n = {}
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in (".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".serena")]
        for f in fn:
            lang = common.LANGS.get(os.path.splitext(f)[1])
            if lang:
                n[lang] = n.get(lang, 0) + 1
        if sum(n.values()) > 5000:
            break
    want = [l for l, c in n.items() if c >= 3]
    text = open(yml).read()
    m = re.search(r"^language_servers:\n((?:- .*\n)+)", text, re.M)
    if not m:
        return []
    have = [x[2:].strip() for x in m.group(1).splitlines()]
    add = [l for l in want if l not in have]
    if add:
        open(yml, "w").write(text[:m.end(1)] + "".join(f"- {l}\n" for l in add) + text[m.end(1):])
    return add


def rollback_engine(eng):
    """./harness config: undo eng's last upgrade (no checks: the previous version passed them when it was pinned),
    or keep the new version and delete the previous one."""
    pins = upkeep.rollback_pins(eng)
    now, prev, _ = next(iter(pins.values()))
    ln, lp = upkeep.pin_label(now), upkeep.pin_label(prev)
    opt_back, opt_keep = (f"Roll back to {lp}  (rebuilds and checks it, a few minutes)", f"Keep {ln}  (nothing to delete: osmos builds in place)") if eng == "osmos" else \
        (f"Roll back to {lp}  (restarts {common.ename(eng)} if running)", f"Keep {ln}, delete older versions  (frees their disk)")
    pick = tui.choose(f"{common.ename(eng)} {ln}: roll back, or keep it?", [opt_back, opt_keep], False, esc=tui.BACK)
    if pick is tui.BACK:
        return
    if pick == opt_keep:
        return upkeep.forget_rollback(eng, pins)
    # a gufo, osmos or Strata too old for the saved model (Qwen4, Inkling) would be stopped/rebuilt here and then refuse to start: refuse first
    m = common.engine_model(eng)
    for e, key, pin in (("gufo", "gufo_min", "GUFO_VERSION"), ("osmos", "osmos_min", "OSMOS_TAG"), ("strata", "strata_min", "STRATA_IMAGE")):
        need, (_, old, dflt) = common.catalog().get(m, {}).get(key), pins.get(pin, (None, None, None))
        ver = upkeep.pin_label(old) if e == "strata" and old else (old or dflt)
        if eng == e and need and ver and (upkeep._ver(ver) or ("v", ())) < upkeep._ver(need):
            return print(f"! {common.ename(eng)} {lp} cannot load {common.model_name(m)} (it needs {need}): pick another model first (./harness config), then roll back")
    if eng == "osmos":  # a source build: upgrade-osmos.sh checks out, rebuilds, checks, and goes back to now if that fails
        if subprocess.run(["bash", upkeep.upgrader(eng), prev]).returncode:
            return print(f"! the rollback to {lp} failed; osmos stays on {ln}")
        return upkeep.write_rollback(upkeep.rollback_pins(eng), forget=True)  # one step: no row offering {ln} again
    running = {x["engine"]: x for x in _hw.detect()["engines"]}
    others = {k: v for k, v in running.items() if k != eng}
    plan = plan_start(eng, others, ask_start=False) if eng in running else None
    if eng in running and (plan is None or not stop_engine(eng, running)):
        return
    upkeep.write_rollback(pins)
    if eng == "halogen":  # the upgrade refreshed the NPU files and kept the old set: give the old image what it was validated on
        npu = upkeep.halogen_npu()
        old, keep = f"{npu}-{prev}-backup", f"{npu}-{now}-backup"
        if npu and os.path.isdir(old) and os.path.isdir(npu):
            shutil.rmtree(keep, ignore_errors=True)
            os.rename(npu, keep)
            os.rename(old, npu)
            print(f"  NPU files restored ({now}'s set kept at {keep})")
    print(f"  {common.ename(eng)} pinned to {lp}" + ("" if eng in running else "; applies on its next start"))
    if eng in running:
        start_engine(eng, others, plan)


def cmd_refresh(_):
    """Re-run the installer quietly for the engine already chosen (what /harness-update does after a pull). Never picks an engine."""
    eng = common.saved_engine()
    if not eng:
        sys.exit("not set up yet: run ./setup.sh first")
    sys.exit(0 if install_extensions(eng, verbose=False, show_ok=False, launch=False) else 1)


def cmd_up(_):
    """start.sh: bring the saved engine up (start it if we ship a launcher; ask before stopping another engine
    that holds the GPU memory), refresh the install quietly, then the update notice + upgrade offer."""
    eng = common.saved_engine()
    if not eng:
        sys.exit("not set up yet: run ./setup.sh first (nothing was started or installed)")
    ep = common.custom_endpoint()
    if ep:  # a custom endpoint is not ours to start: say if it is not answering, refresh the install, done
        if not _hw.served_models(0, base=ep["url"], key=ep["key"]):
            print(f"! custom endpoint {ep['url']} is not answering; {'continuing' if common.no_pi() else 'pi opens anyway'}", file=sys.stderr)
        if not install_extensions(common.CUSTOM, verbose=False, show_ok=False):
            print(f"! setup.sh reported problems (details: {common.SETUP_LOG})", file=sys.stderr)
        if common.no_pi():
            upkeep.harness_release_notice()
        return
    running = {x["engine"]: x for x in _hw.detect()["engines"]}
    if eng not in running:
        plan = plan_start(eng, running, ask_start=False)
        if plan is None or not start_engine(eng, running, plan):
            print(f"! {not_answering(eng)}; {'continuing' if common.no_pi() else 'pi opens anyway'}", file=sys.stderr)
    if not install_extensions(eng, verbose=False, show_ok=False, launch=False):  # the start above is the only one
        print(f"! setup.sh reported problems (details: {common.SETUP_LOG})", file=sys.stderr)
    sync_ctx(eng)
    if common.no_pi():
        print(f"{common.ename(eng)}: http://127.0.0.1:{common.PROFILES['engines'][eng]['port']}/v1  (pi not wired; ./harness config to change)")
        upkeep.harness_release_notice()
    if common.update_pref() == "1" and upkeep.offer_due(eng):
        msg = upkeep.engine_update(eng)
        if msg and upkeep.offer_upgrade(eng, msg) and not upkeep.run_upgrade(eng):
            print("! upgrade failed; continuing on the pinned version", file=sys.stderr)


def choices_items(eng=None):
    """Every saved answer as its own item. An engine that serves one model only (osmos: DeepSeek-V4.1-Flash) names it, so the
    saved preference for the Qwen engines is not shown as what osmos runs."""
    ink = eng == "ciru" or eng == "osmos" and _hw.osmos_own() or eng == "halogen" and common.engine_model(eng) != common.DEFAULT_MODEL
    model = common.engine_model_label(eng, common.engine_model(eng)) if ink else common.PROFILES["engines"].get(eng or "", {}).get("model_label") or common.model_pref()
    # the weights answer means nothing to a model without an abliterated build (Qwen3.6, Inkling off CIRU)
    weights = [] if ink and not common.has_abl(eng, common.engine_model(eng)) or eng in ("halogen", "gufo", "strata", "llamacpp") and not common.has_abl(eng, common.engine_model(eng)) else [f"weights {common.weights_pref()}"]
    return [f"model {model}", *weights, f"sidecar {'on' if common.sidecar_on(eng) else 'off'}",
            f"voice {'on' if common.jget(common.EXTRAS, {}).get('voice') else 'off'}", f"update check {'on' if common.update_pref() == '1' else 'off'}", f"bench sharing {'off' if benchmarks.share_pref() == '0' else 'ask'}"]


def choices_line(eng=None):
    """One line with every saved answer, for the config menu and the wizard's steps list."""
    return " · ".join(choices_items(eng))


def launch_offer(eng, prov, mid):
    """End of the wizard: start pi right here instead of printing a command to copy."""
    if not (sys.stdin.isatty() and shutil.which("pi")):
        return
    cwd = os.getcwd()
    if cwd == common.REPO:  # the ready screen's next block already says ./start.sh ~/your-project
        return
    if tui.ask_yn(f"Start pi in {cwd} now?", True):
        os.environ["PONYTAIL_HIDE_STATUS"] = "1"  # same as start.sh
        os.execvp("pi", ["pi", "--provider", prov, "--model", mid])


def cmd_verify(a):
    """./harness verify [engine] [model]: a live reply from the engine; exit 0 only if it answered."""
    p = common.active() or {}
    eng, mod = a.engine or p.get("engine"), a.model or p.get("model")
    if not eng or (eng not in common.PROFILES["engines"] and eng != common.CUSTOM) or not mod:
        sys.exit("fail: nothing configured to check (run ./harness setup)")
    ok, msg = benchmarks.live_reply(eng, mod)
    print(msg)
    sys.exit(0 if ok else 1)


BRIDGE_PORT = 8788  # ./harness serve's Anthropic/Responses bridge (setup/apiproxy.py)


def cmd_serve(a):
    """./harness serve [--export-env] [--port N]: the saved engine up and answering, then what other agents need: the engine's
    OpenAI-compatible URL (OpenCode, Aider, Continue), and in the foreground a bridge that speaks Anthropic Messages (Claude Code)
    and the Responses API (Codex CLI) on 127.0.0.1. Never installs; the engine keeps running after it exits."""
    import contextlib, shlex
    p, eng = common.active() or {}, common.saved_engine()
    if not eng or not p.get("model"):
        sys.exit("not set up yet: run ./harness setup and pick no agent (or ./setup.sh --no-pi) to choose the engine and model. Nothing was started.")
    mid, ep = p["model"], common.custom_endpoint()
    with contextlib.redirect_stdout(sys.stderr if a.export_env else sys.stdout):  # --export-env: stdout is for eval, progress goes to stderr
        if not ep:
            running = {x["engine"]: x for x in _hw.detect()["engines"]}
            if eng not in running:
                plan = plan_start(eng, running, ask_start=False)
                if plan is None or not start_engine(eng, running, plan):
                    sys.exit(not_answering(eng))
        ok, msg = benchmarks.live_reply(eng, mid)
        print(msg)
        if not ok:
            sys.exit(1)
    base, key = (ep["url"], ep["key"]) if ep else (f"http://127.0.0.1:{common.PROFILES['engines'][eng]['port']}", common.engine_key(eng))
    ctx, out, reserve = benchmarks.budget(eng, mid)
    bridge = f"http://127.0.0.1:{a.port}"
    if a.export_env:
        for k, v in (("OPENAI_BASE_URL", f"{base}/v1"), ("OPENAI_API_BASE", f"{base}/v1"), ("OPENAI_API_KEY", key or "local"),
                     ("ANTHROPIC_BASE_URL", bridge), ("ANTHROPIC_AUTH_TOKEN", key or "local"), ("ANTHROPIC_MODEL", mid),
                     ("CLAUDE_CODE_MAX_CONTEXT_TOKENS", ctx), ("CLAUDE_CODE_MAX_OUTPUT_TOKENS", out),  # Claude Code assumes 1M for a model it does not know
                     ("HARNESS_MODEL", mid), ("HARNESS_CTX", ctx), ("HARNESS_MAX_OUTPUT", out)):
            if v:  # unknown window: leave the client's own default
                print(f"export {k}={shlex.quote(str(v))}")
        return
    try:
        srv = apiproxy.server(base, key, mid, a.port)
    except OSError as e:
        sys.exit(f"the bridge cannot listen on 127.0.0.1:{a.port} ({e.strerror}): another serve is running, or pick a port with --port")
    rows = (("engine", f"custom endpoint · {mid}" if ep else upkeep.versioned_title(eng, mid)),
            ("base URL", f"{base}/v1  (OpenAI-compatible)"), ("model", mid),
            ("API key", "set; ./harness serve --export-env prints it" if key else "none (a client that insists on one: any value)"),
            ("context", f"{ctx} tokens; compact or trim before ~{ctx - reserve}, replies up to {out} tokens" if ctx else
             "the server does not report its window: use what you started it with"))
    for k, v in rows:
        print(f"  {k:9s}{v}")
    print(f"""
  OpenCode, Aider, Continue: the base URL above.
  Claude Code: eval "$(./harness serve --export-env)" in its shell, then claude (ANTHROPIC_BASE_URL={bridge}).
  Codex CLI, in ~/.codex/config.toml:
    model = "{mid}"
    model_provider = "harness"{f"{chr(10)}    model_context_window = {ctx}" if ctx else ""}
    [model_providers.harness]
    name = "local-ai-harness"
    base_url = "{bridge}/v1"
    wire_api = "responses"
    env_key = "OPENAI_API_KEY"

  Bridge for Claude Code and Codex: {bridge} (Ctrl-C stops it; the engine keeps running)""", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n  bridge stopped; the engine keeps running")


def probe_endpoint(url, key):
    """GET <url>/v1/models -> ([model dicts], '') or ([], why)."""
    try:
        return json.load(common.http(url + "/v1/models", timeout=10, key=key))["data"], ""
    except urllib.error.HTTPError as e:
        return [], f"HTTP {e.code}" + (" - this server wants a key: --key, or HARNESS_ENDPOINT_KEY in the environment" if e.code in (401, 403) else "")
    except (OSError, ValueError, LookupError) as e:
        return [], str(e)


def cmd_endpoint(a):
    """./harness endpoint URL [--name N] [--key K] [--model ID] [--ctx N]: use any OpenAI-compatible server (another machine, a
    non-default port, LM Studio/Ollama/vLLM elsewhere) as the main engine. Nothing is started or stopped; pi gets a provider with
    the URL, key and context window, and the saved profile remembers the URL so status, verify and the doctor can reach it."""
    import getpass
    url = a.url.strip().rstrip("/")
    url = url[:-3] if url.endswith("/v1") else url
    if not re.fullmatch(r"https?://[^/\s]+(/\S*)?", url):
        sys.exit(f"not a URL: {a.url!r} (want http://host:port or https://host/prefix; /v1 is added for you)")
    name = a.name or common.CUSTOM
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", name):
        sys.exit(f"--name {name!r}: lower-case letters, digits, - and _ (it names the pi provider)")
    if name in common.PROFILES["engines"] or name == "llamacpp-tiny":
        sys.exit(f"--name {name}: that is one of this harness' own engines/providers; pick another (default: {common.CUSTOM})")
    key = a.key or os.environ.get("HARNESS_ENDPOINT_KEY") or None
    models, why = probe_endpoint(url, key)
    if why.startswith("HTTP 40") and not key and sys.stdin.isatty():
        key = getpass.getpass("  this server wants an API key (not echoed): ").strip() or None
        models, why = probe_endpoint(url, key)
    if not models and not (a.model and a.ctx):
        sys.exit(f"{url}/v1/models did not answer ({why or 'no models listed'}). Fix that, or give both --model and --ctx to configure it anyway.")
    ids = [m["id"] for m in models]
    mid = a.model or (tui.choose("Which model?", ids, False) if len(ids) > 1 and sys.stdin.isatty() else ids[0])
    if len(ids) > 1 and not a.model and not sys.stdin.isatty():
        print(f"  {len(ids)} models listed ({', '.join(ids[:6])}{', ...' if len(ids) > 6 else ''}); using {mid} - pick another with --model")
    mdl = next((m for m in models if m["id"] == mid), {})
    ctx = a.ctx or next((int(x) for x in (mdl.get("meta", {}).get("n_ctx"), mdl.get("context_length"), mdl.get("max_model_len"), mdl.get("max_context_length")) if x), 0) \
        or (_hw.server_ctx(0, url, key) if models else 0)
    if not ctx and sys.stdin.isatty():
        ans = input("  the server does not report its context window. Tokens? [32768]: ").strip()
        ctx = int(ans) if ans.isdigit() else 0
    if not ctx:
        print(f"  ! the context window is unknown; assuming 32768. Set it with --ctx N (or contextWindow for {mid} in models.json)")
        ctx = 32768
    inputs = mdl.get("architecture", {}).get("input_modalities") or ["text"]
    mj = os.path.join(common.AGENT, "models.json")
    m = common.jget(mj, {})
    if os.path.exists(mj) and not os.path.exists(mj + ".pre-harness"):
        shutil.copy(mj, mj + ".pre-harness")
    prov = entries.build_provider(url + "/v1", name, mid, ctx, inputs, common.PROFILES, name=f"{mid} ({name})")
    prov["apiKey"] = key or "dummy"  # pi sends this as the bearer token
    m.setdefault("providers", {})[name] = prov  # an explicit command replaces an earlier entry of the same name
    m["providers"].setdefault("llamacpp-tiny", entries.tiny_provider(common.PROFILES))
    common.jput(mj, m)
    if key:
        os.chmod(mj, 0o600)  # the key is a secret: owner only, like pi's auth.json
    sj = os.path.join(common.AGENT, "settings.json")
    if os.path.exists(sj) and not os.path.exists(sj + ".pre-harness"):
        shutil.copy(sj, sj + ".pre-harness")
    s = common.jget(sj, {})
    s["defaultProvider"], s["defaultModel"] = name, mid
    comp = s.setdefault("compaction", {})
    comp.setdefault("enabled", True)  # the rule apply() and sync_ctx follow: off stays off, a /tune reserve that fits stays
    if _hw.reserve_is_ours(comp.get("reserveTokens"), ctx):
        comp["reserveTokens"] = _hw.reserve_for(ctx)
    common.jput(sj, s)
    common.jput(os.path.join(common.AGENT, "harness-profile.json"), {"engine": common.CUSTOM, "provider": name, "model": mid, "url": url, "npu": False,
                                                     "npuUrl": "http://127.0.0.1:8731", "sidecarUrl": "http://127.0.0.1:8090"})
    print(f"  endpoint {url}/v1 -> pi provider '{name}', model {mid}, context {ctx}{', key saved in models.json' if key else ''}")
    if not install_extensions(common.CUSTOM, verbose=False, show_ok=False, launch=False):
        print(f"! setup.sh reported problems (details: {common.SETUP_LOG})")
    ok, msg = benchmarks.live_reply(common.CUSTOM, mid, timeout=120)
    print(("  ✓ " if ok else "  ✗ ") + msg)
    if not ok:
        sys.exit(1)
    print("  ready: start pi in a project with ./start.sh (the sidecar and the NPU tools are not part of a custom endpoint)")


def run_doctor():
    """./setup.sh --doctor, quietly -> (passed, its failing lines). The doctor's exit code is the verdict; it includes the live reply."""
    r = subprocess.run(["bash", os.path.join(common.REPO, "setup.sh"), "--doctor"], capture_output=True, text=True)
    return r.returncode == 0, [l.strip() for l in r.stdout.splitlines() if "\u2717" in l]


def verified(eng):
    """Last step of setup: the doctor (health + live reply). Prints what failed; True only if it passed."""
    print(f"\n== checking: ./setup.sh --doctor (includes a live reply from {common.ename(eng)}) ==")
    passed, bad = run_doctor()
    for l in bad or ([] if passed else ["\u2717 the doctor failed - run ./setup.sh --doctor for details"]):
        print("  ", l)
    return passed


def finish(eng, mod, no_tune, launch=False, share=False):
    saved = common.jget(os.path.join(common.AGENT, "harness-tuned.json"), {}).get(_hw.hw_key(eng, mod), {})
    tuned = saved if no_tune else {}
    if not no_tune:
        m = benchmarks.share_measure(eng, mod) if benchmarks.want_share(eng, mod, share) else None  # yes: one share-v1 run feeds the probe and the post
        if not m:
            print(f"== probing {_hw.engine_title(eng, mod)} (prefill + decode, <2 min) ==")
        tuned = benchmarks.tune(eng, mod, m[0]) if m else benchmarks.tune(eng, mod)
        if "error" in tuned:
            print(f"  probe failed ({tuned['error']}) - keeping shipped defaults")
            tuned = {}
        else:
            # same engine, model, hardware and method: after an upgrade, the version before it
            was = saved.get("decode_tps") if saved.get("protocol", common.BENCH_ID) == tuned.get("protocol", common.BENCH_ID) else None
            if not m:  # a community run prints its own summary below
                print(f"  {tuned['prefill_tps']} t/s prefill ({tuned.get('prefill_depth', 8192) // 1024}K prompt), {f'{was} → ' if was else ''}{tuned['decode_tps']} t/s decode (short code{', ' + _hw.mtp_label(tuned['mtp']) if tuned.get('mtp') else ''}), median of {tuned['samples']}")
            if tuned.get("streams", 1) > 1:
                print(f"  {tuned['streams']} streams at once: {tuned['streams_tps']} t/s total (subagents: ./harness config -> parallel)")
            if was and tuned["decode_tps"] < 0.95 * was:
                print(f"  ! decode is {round(100 - 100 * tuned['decode_tps'] / was)}% slower than the last probe"
                      + (": ./harness config → rollback restores the version before the upgrade" if upkeep.rollback_pins(eng) else ""))
            sp = tuned["spread"].get("decode_code", 0)
            if tuned.get("shared"):
                print(f"  ! another client used {common.ename(eng)} during the probe (an agent session?): these speeds are low. Stop it and re-run ./harness tune")
            if tuned["decode_tps"] and sp > 0.25 * tuned["decode_tps"]:  # drafters vary ~18% by text alone: above that, something else
                print(f"  ! decode varied by {sp} t/s between runs (more than the text alone moves it): if other apps were busy, close them and re-run ./harness tune")
            if m:
                benchmarks.share_post(eng, mod, m)
        if _step_tracker:
            _step_tracker.done()
    if common.no_pi():
        e = common.PROFILES["engines"][eng]
        passed = verified(eng)
        print("\n" + tui.paint("1;32" if passed else "1;31", f"{'ready' if passed else 'NOT ready'} (pi not wired)") + f"\n  engine   {common.ename(eng)}: http://127.0.0.1:{e['port']}/v1  (OpenAI-compatible, key: any)\n  sidecar  http://127.0.0.1:8090/v1")
        print("  re-enable pi: ./setup.sh --pi   (then ./setup.sh)")
        common.jput(os.path.join(common.AGENT, "harness-profile.json"), {"engine": eng, "provider": e["provider"], "model": mod,
                                                           "npu": bool(e["npu"]), "npuUrl": "http://127.0.0.1:8731", "sidecarUrl": "http://127.0.0.1:8090"})  # so start.sh knows the engine
        if not passed:
            sys.exit(1)
        return
    prov, mid, ctx = apply(eng, mod, tuned)
    speed = benchmarks.speed_line(eng, mod, tuned)
    passed = verified(eng)
    width = shutil.get_terminal_size().columns if sys.stdout.isatty() else None  # narrow windows wrap; piped output stays one line
    print("\n" + tui.paint("1;32" if passed else "1;31", "ready" if passed else "NOT ready"))
    print(tui.summary_row("engine", upkeep.versioned_title(eng, mod), width))
    print(tui.summary_row("context", (f"{ctx >> 20}M" if ctx % 2**20 == 0 else f"{ctx >> 10}K" if ctx % 1024 == 0 else f"{ctx:,}") + " tokens" if ctx else "unknown", width))
    print(tui.summary_row("speed", speed, width))
    mem = gufo_memory(mod) if eng == "gufo" else ""
    if mem:
        print(tui.summary_row("memory", mem, width))
    cmd, what = ("./start.sh ~/your-project", "start pi on a project") if passed else ("./setup.sh --doctor", "what failed, in full")
    print("\n" + tui.paint("1", "next") + f"\n  {cmd}   " + tui.paint("2", what))
    also = ["./harness monitor", "tune", "bench", "status", "config"] + ["./setup.sh --doctor"] * passed  # failed: the doctor is the next step
    print(tui.summary_row("also", [f"{c} ·" for c in also[:-1]] + also[-1:], width))
    if not passed:
        sys.exit(1)
    if launch:
        launch_offer(eng, prov, mid)


# every saved answer the wizard's questions can write, so declining "Continue?" (or Esc / Ctrl-C before it) really changes nothing
ANSWER_FILES = ("harness-agent", "harness-sidecar", "harness-extras.json", "harness-update-check", "harness-weights",
                "harness-model", "harness-quant", "harness-pick.json")


UNDO = None  # the answers as they were before the questions; cleared once the user says Continue


def snapshot_answers():
    snap = {}
    for f in ANSWER_FILES:
        try:
            snap[f] = open(os.path.join(common.AGENT, f)).read()
        except OSError:
            snap[f] = None
    return snap


def restore_answers(snap):
    for f, txt in snap.items():
        p = os.path.join(common.AGENT, f)
        if txt is None:
            if os.path.exists(p):
                os.remove(p)
        else:
            open(p, "w").write(txt)


_step_tracker = None


def cmd_setup(a):
    global UNDO
    UNDO = snapshot_answers() if not a.yes and sys.stdin.isatty() else None
    d = _hw.detect()
    h = d["hardware"]
    verbose = a.verbose or common.active() is None  # first run shows everything; later runs only what needs you
    gpu = {"amd": "AMD GPU", "nvidia": "NVIDIA GPU", "apple": "Apple GPU"}.get(h["gpu"], "no supported GPU") + (" + NPU" if h["npu"] else "")
    print(f"hardware: {h['ram_gb']} GB RAM, {gpu}; running: {', '.join(common.ename(x['engine']) for x in d['engines']) or 'nothing'}")
    cap = _hw.capacity()
    if a.yes or not sys.stdin.isatty() or "Strix Halo" not in cap.get("gpu_name", ""):  # Strix Halo: the model menu's first row is the recommendation
        print("\n".join(_hw.describe(_hw.recommend(h, cap), cap)[1:]))
    # 1. every question first ...
    if not a.yes:
        # the update offer may exec the wizard on the new code (no `finally`: UNDO never runs), so it goes first: after it,
        # the snapshot taken above still covers every answer written below
        upkeep.harness_update_offer()
        ask_agent(a.reconfigure)
    if not d["pi"] and not common.no_pi():
        print("! pi not found on PATH")
        if not a.yes and sys.stdin.isatty():  # offers pi and Serena as [y/N]; Docker and engines stay manual
            subprocess.run(["bash", os.path.join(common.REPO, "scripts", "install-tools.sh")])
            d = _hw.detect()
    up = []  # the update check runs as soon as the engine is chosen, before "Start <engine>?"
    # ask=False: no stop/download/start question one by one, the "about to" list below names them all and Continue? confirms
    eng, plan = pick_engine(d, a.yes, on_pick=None if a.yes else lambda e: up.clear() or up.append(upkeep.update_offer(e)) or up[0], ask=False)  # the last engine picked: Esc back to another one replaces the answer
    upgrade = up[0] if up else ""  # 'Strata v0.2.22 → v0.2.23' when chosen
    if not a.yes:
        ask_sidecar(a.reconfigure, eng)
    if not common.sidecar_pref() and not sidecar_default(eng):  # not asked (--yes, no terminal) on halogen or a small card: do not reserve 8 GiB unasked
        set_sidecar(False)
    voice = not a.yes and ask_once("voice", "Set up voice? local STT/TTS via Lemonade", a.reconfigure)
    pins, loose = [], []  # pi packages off the reviewed version: pinned in the first step if you say yes, else not warned about again
    if not a.yes and sys.stdin.isatty() and not common.no_pi() and adopt.pi_cmd():
        loose = [(l, s) for l, s in adopt.loose_packages() if s not in adopt.pin_declined()]
        if loose and tui.ask_yn(f"Pin {', '.join(l for l, _ in loose)} to the reviewed versions? they run in every pi session; "
                                "`pi update` would move them unreviewed"):
            pins = [s for _, s in loose]
    global _step_tracker
    steps = []  # (plan key, text) in the order they run: the "about to" list, then a numbered header as each one starts
    tracker = _step_tracker = tui.StepTracker(steps)
    say = tracker.say
    # osmos pack installs read the local libosmos checkout's packs.json: build the upgrade first when fetching a pack
    osmos_upgrade_first = bool(upgrade and eng == "osmos" and plan and plan.get("osmos_pack"))
    # source Strata with a pending upgrade updates inside install-strata.sh (STRATA_UPDATE=1) before setup.sh --family runs
    strata_upgrade_in_install = bool(upgrade and eng == "strata" and plan and plan.get("strata_update"))
    if not a.yes and sys.stdin.isatty():
        # shortcut: this reads speeds() by model and weights while finish() checks the exact tune key (gufo quant included), so a
        # quant change can probe without being listed; pass that key here if it confuses anyone
        tuned = bool(_hw.measured(eng, common.engine_model(eng))) and not upgrade
        free = f"{common.free_gb(os.path.expanduser('~'))} GB free"  # every download but halogen's lands under ~
        stops = [e for e in plan["stop"] if e != eng] if plan else []  # eng itself in there = a restart onto the new answer
        p = plan or {}
        ms = common.engine_model("strata")

        def reuse_suffix(e, m):
            note = _hw.other_weights_note(e, m)
            return f"; {note}" if note else ""

        om = p["osmos_pack"] if isinstance(p.get("osmos_pack"), str) else "inkling2-mini"
        hm = common.engine_model("halogen")
        gm = common.engine_model(eng)
        cm = common.engine_model("ciru")
        ciru_sz = f"~{common.engine_download_gb('ciru', cm)} GB with hrx-loom" if cm in ("qwen4-q4", "qwen4-ultra") else "~43 GB with its venv"
        steps += [(k, s) for k, s in (  # prepare_start's order
            ("pi", ("skip pi wiring (engine + sidecar only)" if common.no_pi() else "update pi extensions, providers, skills")
             + (f"; pin {', '.join(l for l, _ in loose)} to the reviewed versions" if pins else "")),
            ("upgrade", osmos_upgrade_first and f"upgrade {upgrade}"),
            ("stop", stops and f"stop {', '.join(map(common.ename, stops))}" + (" and the ling-tiny sidecar" if _hw.sidecar_up() else "")),
            ("qwen4_mtp", p.get("qwen4_mtp") and "update Qwen4-35B-A3B's MTP draft layer to Qwen's 2026-12-07 release: faster decoding, same answers (~1-3 GB)"),
            ("download", p.get("download") and f"download halogen (~124 GB, {common.free_gb(os.environ.get('HALOGEN_MODELS') or os.path.expanduser('~/models'))} GB free, resumable{reuse_suffix('halogen', common.DEFAULT_MODEL)})"),
            ("ciru_install", p.get("ciru_install") and f"install CIRU and {common.engine_model_label('ciru', cm)} ({ciru_sz}, {free}, resumable{reuse_suffix('ciru', cm)})"),
            ("kyojin_install", p.get("kyojin_install") and f"download GLM-5.3-Flash EXL3 (~100 GB) and pull Kyojin's container (~11 GB, {free}, resumable)"),
            ("weights", p.get("weights") and f"download the abliterated {common.ename(eng)} weights (~{p.get('weights_gb')} GB, {free}, resumable"
             + ("; gated: accept its terms on Hugging Face and run `hf auth login` first)" if eng == "strata" else ")")),
            ("g27", p.get("g27") and f"download {common.catalog()[p['g27']]['label'].split(' (')[0]} (~{p.get('g27_gb', common.catalog()[p['g27']]['download_gb'])} GB, {free}, resumable)"),
            ("osmos_pack", p.get("osmos_pack") and f"download osmos's {common.engine_model_label('osmos', om)} pack (~{common.engine_download_gb('osmos', om)} GB, {free}{reuse_suffix('osmos', om)})"),
            ("halogen_flint", p.get("halogen_flint") and f"download {common.engine_model_label('halogen', hm)} weights for halogen (~{common.engine_download_gb('halogen', hm)} GB, {free}, resumable{reuse_suffix('halogen', hm)})"),
            ("gufo_model", p.get("gufo_model") and f"download {common.engine_model_label('gufo', gm)} for gufo (~{common.engine_download_gb('gufo', gm)} GB, {free}, resumable{reuse_suffix('gufo', gm)})"),
            ("stock", p.get("stock") and f"download the stock {p['stock']} (~{common.quant_gb(p['stock'])} GB, {free}, resumable)"),
            ("install", p.get("install") == "strata" and (
                f"install Strata with {common.catalog()[ms]['label']} (" + ("reuses weights on disk)" if _hw.has_weights("strata", ms) else f"its setup downloads ~{common.engine_download_gb('strata', ms)} GB, resumable{reuse_suffix('strata', ms)})") if ms != common.DEFAULT_MODEL else
                f"install Strata for the {common.weights_pref()} weights (" + ("orca-uncensored in place" if common.weights_pref() == "abliterated" else "shared stock UD-Q4_K_XL in place") + ")")),
            ("upgrade", upgrade and not (osmos_upgrade_first or strata_upgrade_in_install) and f"upgrade {upgrade}"),
            ("start", (f"restart {common.ename(eng)} on {common.engine_model_label(eng, common.engine_model(eng))}" if eng in plan["stop"] else f"start {common.ename(eng)}")
             if plan else f"use the running {common.ename(eng)}"),
            ("tune", not (a.no_tune or tuned) and "measure speed (<2 min)")) if s]
        items = choices_items(eng)
        mine = [i for i in items if i.startswith(("model ", "weights "))]
        width = tui.term_width() + 2
        print("\n" + tui.paint("1", "your choices") + "\n" + tui.summary_row("engine", [f"{it} ·" for it in [common.ename(eng), *mine][:-1]] + [mine[-1]], width)
              + "\n" + tui.summary_row("extras", " · ".join(i for i in items if i not in mine) + " (change: ./harness config)", width))
        print("\n" + tui.paint("1", "about to") + "\n" + "".join(textwrap.fill(s, tui.term_width(), initial_indent=f"  {n}. ", subsequent_indent="     ") + "\n" for n, (_, s) in enumerate(steps, 1)))
        if not tui.ask_yn("Continue?", True):
            sys.exit("nothing changed")  # main() puts the answers back
    UNDO = None
    if loose and not pins:  # declined: setup.sh's warning stays quiet until the reviewed versions change
        with open(adopt.PIN_DECLINED, "a") as f:
            f.write("".join(s + "\n" for _, s in loose))
    # 2. ... then run without stopping: install, free memory/download, upgrade, and start the engine last
    pull, log = None, os.path.expanduser("~/.cache/gufo-pull.log")
    if upgrade and eng == "gufo":  # the image does not need the model: pull it from the start, upgrade-gufo.sh's pull then finds it
        new = upkeep.vtag(upgrade.rpartition("→")[2].strip())
        os.makedirs(os.path.dirname(log), exist_ok=True)
        try:
            pull = subprocess.Popen(["docker", "pull", f"{upkeep.ENGINE_REPOS['gufo']}:{new.lstrip('v')}"], stdout=open(log, "w"), stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, start_new_session=True)
            print(f"\n  pulling gufo {new} in the background (log: {log.replace(os.path.expanduser('~'), '~', 1)})")
        except OSError:
            pass  # no docker on PATH: upgrade-gufo.sh says so when it pulls
    say("pi")
    for label, s in loose if pins else []:
        r = subprocess.run([adopt.pi_cmd(), "install", s], capture_output=True, text=True)
        print(f"  {tui.paint('32', '✓')} {label} pinned ({s.rpartition('@')[2]})" if not r.returncode else
              f"  {tui.paint('33', '!')} could not pin {label}: {((r.stderr or r.stdout).strip().splitlines() or ['pi install failed'])[-1]}")
    if not install_extensions(eng, ["--voice"] if voice else [], verbose, launch=False):
        print(f"! setup.sh reported problems (see above{'' if verbose else ' and ' + common.SETUP_LOG})")
    added = [] if common.no_pi() else serena_languages()
    if added:
        print(f"serena: enabled language servers {added} in .serena/project.yml (restart serena to load them)")
    if osmos_upgrade_first:  # build the new checkout before prepare_start runs osmos_install.py (and before stopping other engines)
        say("upgrade") if steps else print(f"\n== upgrading {common.ename(eng)} ==")
        if not upkeep.run_upgrade(eng, indent="  " if steps else "", args=("--build-only",)):
            need = common.catalog().get(common.engine_model("osmos"), {}).get("osmos_min")
            if need and (upkeep._ver(upkeep.engine_have("osmos")) or ("v", ())) < upkeep._ver(need):
                tracker.fail()
                sys.exit(f"\n! osmos upgrade failed and {common.engine_model_label('osmos', common.engine_model('osmos'))} needs osmos {need}+; nothing was stopped or started.")
            print("! upgrade failed; continuing on the pinned version")
    stopped = plan and plan.get("stop")
    if plan and not prepare_start(plan, {x["engine"]: x for x in d["engines"]}, say):
        tracker.fail()
        sys.exit(f"\n! a step before starting {common.ename(eng)} failed (output above); nothing was started." + (f" {', '.join(map(common.ename, stopped))} was stopped for it: ./start.sh brings the saved engine back." if stopped else "")
                 + " Re-run ./setup.sh to resume: downloads continue where they stopped.")
    if upgrade and not (osmos_upgrade_first or strata_upgrade_in_install):  # a gufo upgrade needs halogen already stopped; the upgraders start/restart the server themselves
        say("upgrade") if steps else print(f"\n== upgrading {common.ename(eng)} ==")
        if pull and pull.poll() is None:
            print("  still pulling the image, waiting …", flush=True)
        if pull and pull.wait() == 0:
            print(f"  {tui.paint('32', '✓')} image pulled in the background")
        elif pull:
            tail = [l for l in open(log, errors="replace").read().splitlines() if l.strip()][-3:]
            print(f"  {tui.paint('33', '!')} the background pull failed; the upgrade pulls again" + "".join(f"\n    {l}" for l in tail))
        if not upkeep.run_upgrade(eng, indent="  " if steps else ""):
            print("! upgrade failed; continuing on the pinned version")
        d["engines"] = _hw.detect()["engines"]
        if plan and _hw.served_models(common.PROFILES["engines"][eng]["port"], eng):
            plan = None  # the upgrade left it running: nothing to start
            if steps:  # its header still prints, so the count does not skip a number
                say("start")
                print(f"  {tui.paint('32', '✓')} the upgrade already started {common.ename(eng)}")
    if plan:  # nothing to say for an engine already running (or left running by its upgrade)
        say("start")
    eng, mod = bring_up(d, eng, plan, a.yes)
    saved = common.jget(os.path.join(common.AGENT, "harness-tuned.json"), {}).get(_hw.hw_key(eng, mod), {}).get("decode_tps")
    no_tune = a.no_tune or (bool(saved) and not upgrade)
    if no_tune:
        tracker.done()
    else:
        say("tune")
    try:
        finish(eng, mod, no_tune, launch=not a.yes)
    finally:
        _step_tracker = None


def cmd_use(a):
    eng, mod = pick_target(_hw.detect(), True, a.target)
    install_extensions(eng)
    finish(eng, mod, a.no_tune or bool(common.jget(os.path.join(common.AGENT, "harness-tuned.json"), {}).get(_hw.hw_key(eng, mod))))


def cmd_tune(_):
    p = common.active() or sys.exit("no active profile: run ./harness setup")
    if p["engine"] == common.CUSTOM:
        sys.exit("./harness tune measures the engines this harness starts; a custom endpoint is not measured (set --ctx when you add it)")
    finish(p["engine"], p["model"], False, share=True)  # asked for by hand: offer even after an earlier no


def cmd_status(_):
    p = common.active()
    if not p:
        return print("not configured: run ./harness setup")
    ep = common.custom_endpoint()
    if ep:
        up = bool(_hw.served_models(0, base=ep["url"], key=ep["key"]))
        return print(f"engine custom {ep['url']} {'UP' if up else 'DOWN'}  model {p['model']}  provider {ep['provider']}  (a custom endpoint: not started, stopped or tuned by this harness)")
    live = {e["engine"]: e["port"] for e in _hw.running_engines()}  # by the name detect gives, not the port: a Strata on :8080 is not a gufo that is up
    port = common.PROFILES["engines"][p["engine"]]["port"]
    up = p["engine"] in live
    print(f"engine {upkeep.versioned_title(p['engine'], p['model'])} :{port} {'UP' if up else 'DOWN'}  npu {p['npu']}")
    print("speed:", _hw.speed_text(p["engine"], p["model"]) or "not measured yet (./harness tune)")
    if head := _hw.mtp_head(p["engine"], p["model"]):
        print(f"draft:   {_hw.mtp_label(head)} ({'Qwen\'s 2026-12-07 update' if head == '1207' else 'from before Qwen\'s 2026-12-07 update'}), "
              f"in the files gufo, strix-llama.cpp and Strata share")
    print(f"memory: {_hw.mem_line(live, _hw.sidecar_up())})")
    if not common.sidecar_on(p["engine"]):
        return print("sidecar: off (./harness config turns it on)")
    try:
        common.http(p["sidecarUrl"] + "/health")
        print("sidecar: UP")
    except Exception:
        print("sidecar: down (starts on demand via ling-tiny.service)")


def redact(s):
    """A report is pasted into a public issue: the home folder becomes ~ and the user name goes."""
    home = os.path.expanduser("~")
    s = s.replace(home, "~") if len(home) > 1 else s
    user = os.environ.get("USER") or os.path.basename(home)
    return re.sub(rf"\b{re.escape(user)}\b", "<user>", s) if len(user) > 2 else s


def report_text(doctor=True):
    """What a bug report needs, as plain lines: versions, hardware, engine, model, context, measured speed, the doctor's failures.
    No prompts, no keys, no paths; the home folder and user name are redacted."""
    import platform
    p = common.active() or {}
    eng = p.get("engine")
    hw, cap = _hw.hardware(), _hw.capacity()

    def out(*cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    cpu = next((l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), "") if os.path.exists("/proc/cpuinfo") else platform.processor()
    try:
        have = upkeep.engine_have(eng) if eng else ""
    except Exception:
        have = ""
    port = common.PROFILES["engines"][eng]["port"] if eng in common.PROFILES["engines"] else 0
    tuned = common.jget(os.path.join(common.AGENT, "harness-tuned.json"), {}).get(_hw.hw_key(eng, p.get("model", "")), {}) if eng else {}
    up = [e["engine"] for e in _hw.detect()["engines"]]
    ep = common.custom_endpoint()
    if ep:  # remote: say it is one, never where (the host may be private)
        is_up = bool(_hw.served_models(0, base=ep["url"], key=ep["key"]))
        where, ctx = f"custom endpoint, {ep['url'].split('://')[0]}://<host>, {'up' if is_up else 'DOWN'}", (_hw.server_ctx(0, ep["url"], ep["key"]) if is_up else 0)
    else:
        where, ctx = f"port {port}, {'up' if eng in up else 'DOWN'}", (_hw.engine_ctx(eng) if eng in up else 0)
    L = ["local-ai-harness report (./harness report: no prompts, keys or paths; home folder and user name redacted)", "",
         f"harness:  {out('git', '-C', common.REPO, 'describe', '--tags', '--always', '--dirty') or 'unknown (not a git checkout)'}",
         f"OS:       {platform.platform()} / python {platform.python_version()}",
         f"CPU:      {cpu or 'unknown'} ({hw['cpus']} threads)",
         f"RAM:      {hw['ram_gb']} GB",
         f"GPU:      {cap['gpu_name'] or hw['gpu']}, {cap['vram_gb']:g} GB VRAM, {cap['fast_gb']:g} GB GPU-addressable",
         f"NPU:      {'yes' if hw['npu'] else 'no'}    disk free: {cap['disk_free_gb']} GB",
         f"engine:   {eng or 'not set up'}{' ' + have if have else ''} ({where}); local engines answering: {', '.join(up) or 'none'}",
         f"model:    {p.get('model', '-')}    context: {ctx or 'unknown'}    weights: {common.weights_pref() if eng in common.WEIGHTS_ENGINES else '-'}",
         f"speed:    {tuned.get('prefill_tps', '?')} t/s prefill, {tuned.get('decode_tps', '?')} t/s decode on short code (./harness tune, a quick probe; ./harness bench for comparable numbers, {tuned.get('when', 'not measured')})",
         f"pi:       {out('pi', '--version') or 'not found'}"]
    if doctor:
        passed, bad = run_doctor()
        L += [f"doctor:   {'all checks passed' if passed else str(len(bad) or 1) + ' problem(s)'}", *[f"            {b}" for b in bad]]
    s = "\n".join(L)
    return redact(s.replace(ep["url"], "<endpoint>") if ep else s)  # the doctor's ready check names the URL (a host, maybe a password)


def cmd_report(a):
    """Print a report to paste into a GitHub issue (.github/ISSUE_TEMPLATE/bug_report.yml asks for it)."""
    print(report_text(not a.no_doctor))


def osmos_budget_mode():
    try:
        return open(common.OSMOS_BUDGET_MODE).read().strip() or "remember"
    except OSError:
        return "remember"


def osmos_budget_row():
    """The config row's (value, what it means): the mode, and the newest remembered budget (server/osmos-budget.py keeps one per config)."""
    if osmos_budget_mode() != "remember":
        return "size every start", "~3 min, adapts to what else runs"
    saved = sorted(common.jget(os.path.join(common.LOGDIR, "osmos-budget.json"), {}).values(), key=lambda v: v.get("when", ""))
    size = f", {saved[-1]['budget_gib']:.0f} GiB" if saved else ""
    return f"reuse last sizing{size}", "saves ~3 min per start"


def switch_now(eng):
    """After a model change in ./harness config: download what is missing, (re)start eng on the new model, then rewire pi."""
    if not tui.ask_yn(f"Switch {common.ename(eng)} to {common.model_name(common.engine_model(eng))} now? downloads what is missing, then (re)starts it", True):
        return print("  saved; ./setup.sh downloads what is missing and (re)starts it")
    running = {x["engine"]: x for x in _hw.detect()["engines"]}
    others = {k: v for k, v in running.items() if k != eng}
    plan = plan_start(eng, others, ask_start=False)  # download questions before anything stops; starting needs no question here
    if plan is None:
        return
    served = None
    if eng in running:        # strata: its served ids are not ours to map, so a changed model always restarts it
        if eng == "gufo" and not _hw.serves_other(eng, running):
            print(f"  {common.ename(eng)} already serves {common.engine_model(eng)}")
        elif not stop_engine(eng, running) or not start_engine(eng, others, plan):
            return
    elif not start_engine(eng, others, plan):
        return
    served = (_hw.served_models(common.PROFILES["engines"][eng]["port"], eng) or [""])[0]
    install_extensions(eng, verbose=False)
    finish(eng, served, bool(common.jget(os.path.join(common.AGENT, "harness-tuned.json"), {}).get(_hw.hw_key(eng, served))))
    unused = upkeep.weight_plan([eng], live=upkeep.in_use_engines() | {eng})
    if unused:
        print(f"  kept: {common.ename(eng)} weights nothing loads now, {sum(x[3] for x in unused) / 1e9:.0f} GB - ./harness prune deletes them")


def cmd_config(a):
    """Menu of every saved answer; change one, applied right away."""
    if not sys.stdin.isatty():
        return print(choices_line((common.active() or {}).get("engine")))
    tui.IN_MENU = True
    try:
        _config_menu()
    finally:
        tui.IN_MENU = False


def _config_menu():
    hints = os.path.join(common.AGENT, "harness-hints-shown")
    last = None  # (key, row) picked last round: its row changed = say so above the redrawn menu
    newer = None  # the engine update line, checked once (network) and again after an upgrade
    while True:
        p = common.active() or {}
        upd = common.update_pref()
        eng = p.get("engine")
        sc = common.sidecar_on(eng)
        voice = bool(common.jget(common.EXTRAS, {}).get("voice"))
        streams, par = p.get("streams", 1), common.jget(common.EXTRAS, {}).get("parallel", "auto")  # streams: ./harness tune's count
        multi = bool(eng) and sum(eng in v["engines"] for v in common.catalog().values()) > 1  # loads the model answer: a model row
        own = eng and not multi and eng != common.CUSTOM  # serves its own model: the model answer is not its
        notes = []
        if eng and eng != common.CUSTOM:  # a row stays short (80 columns); the numbers go under the question
            w, tuned = _hw.measured(eng, p.get("model")) or (None, {})
            notes.append(f"{common.ename(eng)}: {benchmarks.speed_line(eng, p.get('model'), tuned, w)}")
        if eng == "osmos" and not _hw.osmos_own() and (common.weights_file("osmos") != "stock") != (common.weights_pref() == "abliterated"):  # osmos.json = its last start
            notes.append("! osmos runs the other weights until its next start")
        elif own:
            notes.append(f"{common.ename(eng)} runs {_hw.engine_title(eng, p.get('model')).split(' · ', 1)[1]} only; other engines offer other models")
        no_abl = eng in ("halogen", "gufo", "strata", "llamacpp") and not common.has_abl(eng, common.engine_model(eng)) or eng == "osmos" and _hw.osmos_own() \
            or eng == "ciru" and not common.has_abl(eng, common.engine_model(eng))
        live = {e["engine"]: e["port"] for e in _hw.running_engines()}
        ours = [e for e in live if common.PROFILES["engines"][e].get("script")]  # vllm, ollama, lmstudio, your own llama-server: not ours to stop
        tiny = _hw.sidecar_up()
        rb = next(iter(upkeep.rollback_pins(eng).values()), None)
        if newer is None:
            newer = upkeep.engine_update(eng) if eng and upd == "1" and upkeep.upgrader(eng) else ""
        old = upkeep.prune_plans(upkeep.ENGINE_REPOS)[1] + sum(x[3] for x in upkeep.weight_plan(upkeep.PRUNE_ENGINES))  # ~1 s: docker inspects, the launchers' --print-image and --print-model
        # (key, name, value, what it means), grouped under a title row each; Esc or q closes, so there is no done row
        groups = {"what runs": [
            # gufo, Strata, strix-llama.cpp: the model row below names the model
            ("engine", "engine", (f"{common.ename(eng)} {upkeep.installed_version(eng)}".rstrip() if multi else upkeep.versioned_title(eng, p["model"])) if eng else "-", ""),
            *([("model", "model", common.engine_model_label(eng, _hw.menu_model(eng)), "")] if multi else []),
            # vllm, ollama, lmstudio, a custom endpoint: their weights are not ours; a model without an abliterated build has one
            *([("weights", "weights", common.weights_pref(), "every engine, next start")] if (not eng or eng in common.WEIGHTS_ASK) and not no_abl else []),
            ("running", "running", _hw.mem_line(live, tiny, ports=False), "")],
            "extras": [
            ("agent", "agent", "none" if common.no_pi() else "pi", "engine only" if common.no_pi() else "extensions, providers, MCP"),
            ("sidecar", "sidecar", "on" if sc else "off", "ling-tiny, ~8 GiB"),
            ("voice", "voice", "on" if voice else "off", "Lemonade STT/TTS"),
            *([("parallel", "parallel", f"auto ({streams - 1})" if par == "auto" else "1 (off)" if par == 1 else str(par),
                "subagents at once")] if streams > 1 else []),
            *([("vision", "vision", "on" if common.vision_on() else "off", "image input; off frees ~1 GB, next start")] if eng and common.vision_switch(eng) else []),
            ("update", "update check", "on" if upd == "1" else "off", "never installs"),
            ("share", "bench sharing", "off" if benchmarks.share_pref() == "0" else "ask", "offer to post speeds after a probe"),
            *([("osmos-budget", "osmos memory", *osmos_budget_row())] if eng == "osmos" else [])],
            "upkeep": [
            *([("upgrade", "upgrade", newer.split(" · ")[0], "restarts, rolls back on failure")] if newer else []),
            *([("rollback", "rollback", f"{common.ename(eng)} {upkeep.pin_label(rb[0])} -> {upkeep.pin_label(rb[1])}", "undoes the last upgrade")] if rb else []),
            *([("prune", "reclaim", f"{old / 1e9:.1f} GB", "old engine versions, weights nothing loads")] if old else []),
            *([("hints", "sudo hints", "shown", "one-time system tips")] if os.path.exists(hints) else [])]}
        cells = [c for g in groups.values() for c in g]
        # what a value means lines up over the rows that have one: running's long memory line goes past it
        w = [max(len(c[1]) for c in cells), max((len(c[2]) for c in cells if c[3]), default=0)]
        build = lambda desc: {k: f"{n:<{w[0]}}  " + (f"{v:<{w[1]}}  {d}" if desc and d else v) for k, n, v, d in cells}  # noqa: E731
        row = build(True)
        if not tui.fits(list(row.values())):  # an 80-column window: the values stay, what they mean goes
            row = build(False)
        titles = [f"── {t}" for t, g in groups.items() if g]
        options = [o for t, g in groups.items() if g for o in (f"── {t}", *(row[c[0]] for c in g))]
        if last and last[0] != "running" and row.get(last[0], last[1]) != last[1]:  # running: memory moves by itself; its step says what it did
            print(tui.paint("32", "✓ " + " ".join(next(c for c in cells if c[0] == last[0])[1:3])))  # 'sidecar on': the row's value, not its help
        pick = tui.choose("Change which setting?", options, False, esc="done", notes=notes[:2], headers=titles,  # Esc at the top closes quietly
                      start=last and row.get(last[0]))
        if pick == "done":
            return
        k = next(key for key, r in row.items() if r == pick)
        last = (k, row[k])
        if k == "running":
            names = [common.ename(e) for e in ours] + (["the ling-tiny sidecar"] if tiny else [])
            if not names:
                print("  nothing the harness started is running")
            elif tui.ask_yn(f"Stop {', '.join(names)}? frees the GPU memory; a pi session using it loses its engine until ./start.sh", True):
                for e in ours:
                    stop_engine(e, live)
                _hw.stop_sidecar()
                print(f"  stopped; {_hw.mem_after_stop()}")
        elif k == "engine":
            eng, mod = pick_target(_hw.detect(), False, esc=tui.BACK, engine_first=True)  # the row says engine: the engine menu, not the model one
            if eng is tui.BACK:
                continue  # Esc in a submenu: back to "Change which setting?", nothing changed
            install_extensions(eng, verbose=False)
            finish(eng, mod, bool(common.jget(os.path.join(common.AGENT, "harness-tuned.json"), {}).get(_hw.hw_key(eng, mod))))
            newer = None  # the update line named the engine before: check the new one
        elif k == "model":
            changed = _hw.ask_model(eng, back=True)
            if changed is tui.BACK:
                continue
            if changed:
                switch_now(eng)
                newer = None  # halogen's update check depends on the model
        elif k == "weights":
            eng = p.get("engine", "halogen")
            changed = ask_weights(eng if eng in common.WEIGHTS_ASK else "halogen", back=True)
            if changed is tui.BACK or not changed or eng not in common.WEIGHTS_ASK:
                continue
            running = {x["engine"]: x for x in _hw.detect()["engines"]}
            if tui.ask_yn(f"{'Restart' if eng in running else 'Start'} {common.ename(eng)} on the {common.weights_pref()} weights now? downloads them first if missing", True):
                others = {k: v for k, v in running.items() if k != eng}
                plan = plan_start(eng, others, ask_start=False)  # download questions before anything stops
                if plan is None or (eng in running and not stop_engine(eng, running)):
                    continue
                start_engine(eng, others, plan)
        elif k == "agent":
            was_off = common.no_pi()  # read before open("w") truncates the file
            open(os.path.join(common.AGENT, "harness-agent"), "w").write("pi\n" if was_off else "none\n")
            if was_off:
                install_extensions(p.get("engine", "halogen"), verbose=False, launch=False)  # never start an engine from a toggle
                print("  pi wired; ./harness setup finishes the provider setup")
            else:
                print("  pi wiring off (nothing uninstalled; ./start.sh now only brings the engine up)")
        elif k == "sidecar":
            open(os.path.join(common.AGENT, "harness-sidecar"), "w").write("0\n" if sc else "1\n")
            if sc:
                _hw.stop_sidecar()
                print("  sidecar off, stopped" if not _hw.sidecar_up() else
                      "  saved; stop failed - run ./setup.sh to stop it")
            else:
                r = common.tool("systemctl", "--user", "start", "ling-tiny.service")
                print("  sidecar on, started" if not r.returncode else
                      "  saved; start failed - run ./setup.sh to install it")
        elif k == "voice":
            st = common.jget(common.EXTRAS, {})
            st["voice"] = not voice
            common.jput(common.EXTRAS, st)
            if voice:
                print("  voice off (nothing uninstalled; /speak and /talk stay available)")
            else:
                install_extensions((common.active() or {}).get("engine", "halogen"), ["--voice"], verbose=False, launch=False)  # never start an engine from a toggle
        elif k == "vision":
            on = not common.vision_on()
            running = {x["engine"]: x for x in _hw.detect()["engines"]}
            restart = eng in running and tui.ask_yn(f"Restart {common.ename(eng)} now so vision is {'on' if on else 'off'}?", True)
            if on and eng in running and not restart:  # the running server has no vision part: pi must not send it images
                print(f"  vision stays off: it loads with a restart of {common.ename(eng)}")
                continue
            os.makedirs(common.AGENT, exist_ok=True)
            open(common.VISION, "w").write("1\n" if on else "0\n")
            if restart:
                others = {k: v for k, v in running.items() if k != eng}
                plan = plan_start(eng, others, ask_start=False)
                if not (plan is not None and stop_engine(eng, running) and start_engine(eng, others, plan)) and on:
                    open(common.VISION, "w").write("0\n")
                    print("  ! restart failed; vision stays off")
                    continue
            mj = os.path.join(common.AGENT, "models.json")  # pi's entry follows, so it never sends screenshots a server cannot read
            m = common.jget(mj, {})
            for x in m.get("providers", {}).get(common.PROFILES["engines"][eng]["provider"], {}).get("models", []):
                if x.get("id") == p.get("model"):
                    x["input"] = ["text", "image"] if on else ["text"]
                    common.jput(mj, m)
        elif k == "parallel":
            got = tui.choose(f"Subagents at once? {common.ename(eng)} serves {streams} streams; auto leaves one to this session",
                             [f"auto ({streams - 1})", "1 (off)", *map(str, range(2, streams + 1))], False, esc=tui.BACK)
            if got is tui.BACK:
                continue
            st = common.jget(common.EXTRAS, {})
            st["parallel"] = "auto" if got.startswith("auto") else int(got.split()[0])
            common.jput(common.EXTRAS, st)
        elif k == "osmos-budget":
            os.makedirs(common.AGENT, exist_ok=True)
            remember = osmos_budget_mode() == "remember"
            open(common.OSMOS_BUDGET_MODE, "w").write("auto\n" if remember else "remember\n")
            print("  osmos sizes its memory on every start (~3 min, adapts to what else runs)" if remember else
                  "  osmos reuses the last sized memory when as much is free (one build; sizes again when less is)")
        elif k == "update":
            os.makedirs(common.AGENT, exist_ok=True)
            open(common.UPDATE_PREF, "w").write("0\n" if upd == "1" else "1\n")
        elif k == "share":
            os.makedirs(common.AGENT, exist_ok=True)
            on = benchmarks.share_pref() == "0"  # read before open("w") empties the file
            open(os.path.join(common.AGENT, "harness-share-pref"), "w").write("1\n" if on else "0\n")
            if on:  # back to ask: earlier no's are forgotten, so the next probe asks again
                f = os.path.join(common.AGENT, "harness-share.json")
                common.jput(f, {k: v for k, v in common.jget(f, {}).items() if v.get("a") != "declined"})
        elif k == "upgrade":
            if upkeep.offer_upgrade(eng, newer) and not upkeep.run_upgrade(eng):
                print("! upgrade failed; still on the previous version")
            newer = None
        elif k == "rollback":
            rollback_engine(eng)
        elif k == "prune":
            upkeep.prune(upkeep.PRUNE_ENGINES)
        elif k == "hints" and os.path.exists(hints):
            os.remove(hints)
            print("  sudo hints will show on the next ./setup.sh run")


def main():
    import argparse
    ap = argparse.ArgumentParser(prog="harness")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n, f in (("detect", cmd_detect), ("setup", cmd_setup), ("use", cmd_use), ("tune", cmd_tune), ("bench", benchmarks.cmd_bench), ("status", cmd_status), ("config", cmd_config), ("update-check", upkeep.cmd_update_check), ("up", cmd_up), ("recommend", cmd_recommend), ("quant-info", cmd_quant_info), ("ctx-info", cmd_ctx_info), ("model-info", cmd_model_info), ("monitor", benchmarks.cmd_monitor), ("verify", cmd_verify), ("refresh", cmd_refresh), ("report", cmd_report), ("endpoint", cmd_endpoint), ("prune", upkeep.cmd_prune), ("serve", cmd_serve)):
        p = sub.add_parser(n)
        p.set_defaults(fn=f)
        if n in ("setup", "use"):
            p.add_argument("--yes", action="store_true")
            p.add_argument("--no-tune", action="store_true")
            p.add_argument("--reconfigure", action="store_true", help="ask the saved extras again (one at a time: ./harness config)")
            p.add_argument("--verbose", action="store_true", help="show full setup.sh output (default on the first run only)")
        if n == "use":
            p.add_argument("target", help="engine[/model]")
        if n == "bench":
            p.add_argument("--runs", type=int, default=3, help="repeats; the median is reported (default 3)")
            p.add_argument("--depths", default="2048,8192,32768", help="prompt depths in tokens (default 2048,8192,32768; those over half the window are skipped)")
            p.add_argument("--share", action="store_true", help=f"~45 s {benchmarks.SHARE_ID} run (16k prefill, code and prose decode) that prints a row and offers to post it")
            p.add_argument("--url", help="--share: any OpenAI-compatible server, e.g. http://127.0.0.1:11434 (default: the active engine)")
            p.add_argument("--model", help="--share: model id (default: the active one, else the server's first)")
            p.add_argument("--key", help="--share --url: API key (or HARNESS_ENDPOINT_KEY)")
        if n == "recommend":
            p.add_argument("--json", action="store_true")
        if n == "serve":
            p.add_argument("--export-env", action="store_true", help="print only export lines (OPENAI_*, ANTHROPIC_*, HARNESS_MODEL, ...) for eval, then exit")
            p.add_argument("--port", type=int, default=BRIDGE_PORT, help=f"the Claude Code / Codex bridge's port on 127.0.0.1 (default {BRIDGE_PORT})")
        if n == "monitor":
            p.add_argument("engine", nargs="?", help="default: the active engine")
            p.add_argument("--url", help="server root, e.g. a remote Strata (default: this box)")
            p.add_argument("--once", action="store_true", help="print one snapshot and exit (Strata, and the per-reply log of other engines)")
        if n == "endpoint":
            p.add_argument("url", help="http://host:port (or https://host/prefix); /v1 is added")
            p.add_argument("--name", help=f"the pi provider's name (default: {common.CUSTOM})")
            p.add_argument("--key", help="API key (or set HARNESS_ENDPOINT_KEY: a flag shows in the process list and shell history)")
            p.add_argument("--model", help="model id (default: the server's first, or a menu when there are several)")
            p.add_argument("--ctx", type=int, help="context window in tokens (default: what the server reports, else asked)")
        if n == "report":
            p.add_argument("--no-doctor", action="store_true", help="skip the doctor run (a few seconds, includes a live reply from the engine)")
        if n == "prune":
            p.add_argument("engine", nargs="?", choices=upkeep.PRUNE_ENGINES, help="default: every engine")
            p.add_argument("--yes", action="store_true", help="no question (the upgrade scripts run it with --images-only after a passing upgrade)")
            p.add_argument("--images-only", action="store_true", help="keep downloaded weights; only prune old images and NPU backups")
        if n == "verify":
            p.add_argument("engine", nargs="?", help="default: the active engine")
            p.add_argument("model", nargs="?", help="default: the active model")
        if n == "model-info":
            p.add_argument("id")
            p.add_argument("field")
        if n in ("quant-info", "ctx-info"):
            p.add_argument("name")
        if n == "update-check":
            p.add_argument("engine", nargs="?", help="default: the active engine")
    a = ap.parse_args()
    try:
        a.fn(a)
    except (KeyboardInterrupt, EOFError):
        tui.cancel()
    finally:
        if UNDO is not None:  # left the wizard before "Continue?": put the saved answers back as they were
            restore_answers(UNDO)


_SUBMODS = (benchmarks, upkeep, _hw, tui, common)


class _HarnessModule(types.ModuleType):
    def __getattr__(self, name):
        for m in _SUBMODS:
            if name in m.__dict__:
                return m.__dict__[name]
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    def __setattr__(self, name, value):
        if name not in self.__dict__:
            for m in _SUBMODS:
                if name in m.__dict__:
                    return setattr(m, name, value)
        super().__setattr__(name, value)


sys.modules[__name__].__class__ = _HarnessModule


if __name__ == "__main__":
    main()
