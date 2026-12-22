#!/usr/bin/env python3
"""harness - detect the local engine/model, apply optimized pi defaults, switch later.

  ./harness setup [--yes] [--no-tune]   wizard: detect -> ask only if ambiguous -> apply -> tune -> verify
  ./harness use <engine>[/<model>]      switch the active engine/model (no restart of servers you started)
  ./harness tune                        re-measure speed and limits for the active profile (about 25 s)
  ./harness status                      what is active, is it answering, last tuning
  ./harness up                          start.sh's first step: saved engine up, install refreshed, update notice
  ./harness verify [engine] [model]     ask the engine for a live reply over HTTP; exit 0 only if it answered
  ./harness refresh                     re-run the installer quietly for the saved engine (what /harness-update runs)
  ./harness update-check [engine]       one line if the active engine has a newer release (when the check is on)
  ./harness config                      change one saved answer (sidecar, voice, update check, engine, sudo hints)
  ./harness detect                      print what was found (json)
  ./harness monitor [engine] [--url U]  live dashboard: halogen-top.sh (halogen, Maya, any /metrics engine), Strata's own `strata monitor`, else per-reply speeds pi logs
  ./harness recommend [--json]          best engine, weights quant and context for this hardware, and why
  ./harness bench --share [--url U]     ~45 s speed run: a Markdown row + hardware fingerprint, offered as an issue
  ./harness bench --streams [1,2,4,8]   parallel decode throughput (auto-ramps 1/2/4/8 when no list is given)
  ./harness serve [--export-env]        saved engine up; its OpenAI URL and token budget, plus a bridge for Claude Code and Codex

Profiles live in config/profiles.json. Stdlib only. Never kills or restarts servers it did not launch.
"""
import glob, json, os, re, shutil, subprocess, sys, textwrap, time, types, urllib.error, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adopt
import apiproxy
import benchmarks
import commands
import common
import config_menu
import entries
import jsonio
import hw as _hw
import strata_doctor
import tui
import upkeep

commands._h = config_menu._h = sys.modules[__name__]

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


def keep_user_values(entry, prev, wrote):
    """Carry what the user set on this model's old entry (/tune, or by hand) onto the rebuilt one. wrote: the defaults apply()
    wrote last time (harness-profile.json); a value still equal to those is ours and follows the profile."""
    mt, ctx = prev.get("maxTokens"), prev.get("contextWindow") or entry["contextWindow"]
    mp = entries.model_profile(entry["id"], common.PROFILES)
    ours = {wrote["maxTokens"]} if wrote else {entries.default_max_tokens(None, entry["id"], ctx, common.PROFILES),
                                               min(mp["maxTokens"], max(1024, ctx // 8))}  # no record: today's rule or the older one
    if mt and mt not in ours:
        entry["maxTokens"] = mt
    sampling = prev.get("samplingParams") or {}
    if sampling.get("temperature") not in (None, wrote.get("temperature", entry["samplingParams"].get("temperature"))):
        entry["samplingParams"] = {**entry["samplingParams"], **sampling}  # /tune temperature 0 also sets top_p and min_p
    if "inputLimits" in prev:  # never written here; set-image-limits.py only fills a missing one
        entry["inputLimits"] = prev["inputLimits"]


def apply(engine, model_id, tuned=None):
    tuned = tuned or {}
    e = common.PROFILES["engines"][engine]
    mj = os.path.join(common.AGENT, "models.json")
    sj = os.path.join(common.AGENT, "settings.json")
    # validate/read every file before the first write: a broken settings.json or profile must not leave models.json half-changed
    m = common.jget(mj, {})
    s = common.jget(sj, {})
    old_prof = common.active() or {}
    if os.path.exists(mj) and not os.path.exists(mj + ".pre-harness"):
        shutil.copy(mj, mj + ".pre-harness")  # one-time backup before we first touch it
    if os.path.exists(sj) and not os.path.exists(sj + ".pre-harness"):
        shutil.copy(sj, sj + ".pre-harness")  # same one-time backup as models.json
    prov = e["provider"]
    old = m.get("providers", {}).get(prov)
    ctx = _hw.engine_ctx(engine) or _hw.known_ctx(engine, model_id, old)
    new = _hw.build_entry(engine, model_id, ctx, tuned)
    entry, name = new["models"][0], f"{prov}/{model_id}"
    wrote = {**old_prof.get("wrote", {})}
    was, wrote[name] = wrote.get(name, {}), {"maxTokens": entry["maxTokens"], "temperature": entry["samplingParams"].get("temperature")}
    if old and engine == "halogen":  # setup.sh provisions the halogen provider (its Flash-Next entry): keep it, put this model first
        new = {**old, "models": ([x for x in old.get("models", []) if x.get("id") == model_id] or new["models"])
               + [x for x in old.get("models", []) if x.get("id") != model_id]}
    elif old:  # the user's other models and own key stay; only this model's entry and the URL are ours
        key = new["apiKey"] if common.engine_key(engine) or old.get("apiKey") in (None, "", "dummy") else old["apiKey"]
        prev = next((x for x in old.get("models", []) if x.get("id") == model_id), None)
        if prev:
            keep_user_values(entry, prev, was)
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
    s["defaultProvider"], s["defaultModel"] = prov, new["models"][0]["id"]
    reserve = _hw.reserve_for(ctx)  # not tuned["reserveTokens"]: a cached probe may be from another window (gufo moved 65k -> 262k)
    comp = s.setdefault("compaction", {})
    comp.setdefault("enabled", True)  # a user who turned compaction off meant it
    # a /tune reserve that still fits is kept, as sync_ctx keeps it; the profile remembers only what we wrote (the marker of "ours")
    prof = {"engine": engine, "provider": prov, "model": new["models"][0]["id"], "npu": bool(e["npu"]) and common.engine_model(engine) == common.DEFAULT_MODEL if engine == "halogen" else bool(e["npu"]),
            "npuUrl": "http://127.0.0.1:8731", "sidecarUrl": "http://127.0.0.1:8090", "wrote": wrote,
            **({"streams": tuned["streams"]} if tuned.get("streams") else {})}  # the subagent extension sizes its parallel runs by it
    if _hw.reserve_is_ours(comp.get("reserveTokens"), ctx, old_prof.get("reserveTokens")):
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
    e = common.catalog().get(a.id, {})
    if a.field in ("maya", "maya_cfg", "maya_label", "maya_gb", "maya_default", "maya_cfg_default"):
        if a.field in ("maya_default", "maya_cfg_default"):
            v = e.get("maya" if a.field == "maya_default" else "maya_cfg")
        elif e.get("maya_opts"):
            t = _hw.maya_target(a.id)
            v = {"maya": t.get("id"), "maya_cfg": t.get("cfg"), "maya_label": t.get("label"), "maya_gb": t.get("gb")}[a.field]
        else:
            v = {"maya": e.get("maya"), "maya_cfg": e.get("maya_cfg"), "maya_label": e.get("maya_label"), "maya_gb": e.get("maya_gb")}[a.field]
        if v is None or v == "":
            sys.exit(1)
        print(v)
        return
    if a.field == "maya_ablate":
        print("1" if common.maya_supports_ablation(a.id) else "0")
        return
    v = e.get(a.field)
    if v is None:
        sys.exit(1)
    if isinstance(v, list):
        print(" ".join(v) if all(isinstance(x, str) for x in v) else json.dumps(v))
    else:
        print(v)


def cmd_find_gguf(a):
    """Locate a shared GGUF on disk (server/start-{qwen36,gufo-flashnext,strata}.sh call this)."""
    p = _hw.find_shared_gguf(a.model, extra_dir=a.dir or "", alt_name=a.name or "",
                             allow_incomplete=a.allow_incomplete, exclude_strata=a.exclude_strata)
    if p:
        print(p)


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
    """Every engine we ship a launcher for that is up: only one stays loaded, so starting another stops these first.
    A running container counts too: still loading, it answers no HTTP yet but already takes the memory."""
    up = [e for e in running if common.PROFILES["engines"].get(e, {}).get("script")]
    return up + [e for e in common.ENGINE_REPOS if e not in running and _hw.engine_containers(e)]


STRIX_ONLY = _hw.STRIX_ONLY  # built for gfx1151 only (docs/ENGINES.md)


_MENU_VERS = {}  # pick_engine clears it: a redrawn engine menu reuses installed versions instead of rerunning every launcher


def engine_menu(running, esc=None, start=None):
    """One screen: state, model, last speed, what you lose, memory conflicts. -> engine name, or BACK.
    start: the engine to put the cursor on (back from its model/weights submenu)."""
    show_all = False
    while True:
        cur = (common.active() or {}).get("engine")
        hw = _hw.hardware()  # fresh box: the recommended engine, halogen where it can run, then the NVIDIA engines on an NVIDIA box, then engines we can start for you
        cap = _hw.capacity()
        strix = _hw.is_strix_halo(cap)
        hw_cls = _hw.hw_class(hw, cap)
        rec = _hw.recommend(hw, cap)["engine"]
        # off a Strix Halo, hide the engines that cannot start there (strix-llama.cpp's images need an AMD GPU), unless up, saved, or expanded
        fits = lambda e: (strix or e in running or e == cur  # noqa: E731
                          or not (e in STRIX_ONLY or (e == "llamacpp" and hw["gpu"] != "amd")))
        hidden = [e for e in common.PROFILES["engines"] if not fits(e)]
        pool = common.PROFILES["engines"] if show_all else list(filter(fits, common.PROFILES["engines"]))
        order = sorted(pool, key=lambda e: (not fits(e), e != cur, e not in running, e != rec, not (hw["npu"] and e == "halogen"),
                                            not (hw["gpu"] == "nvidia" and e == "strata"),
                                            not (hw["gpu"] in ("nvidia", "amd") and e == "maya"),
                                            "script" not in common.PROFILES["engines"][e], e))
        holder = heap_holder(running)
        # an engine without a launcher is yours to start: listed only while it answers, the rest share one row
        others = [e for e in order if not common.PROFILES["engines"][e].get("script") and e not in running]
        shown = [e for e in order if e not in others]
        keys = {e: (e, common.engine_model(e)) for e in shown}
        vers = {e: _MENU_VERS.get(keys[e]) for e in shown}
        todo = [e for e, v in vers.items() if v is None]
        if todo:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(8, len(todo))) as ex:
                for e, v in zip(todo, ex.map(upkeep.installed_version, todo)):
                    vers[e] = _MENU_VERS[keys[e]] = v
        # the model each would run: what it serves, else what the saved answer means for it
        would = lambda e: (running.get(e, {}).get("models") or [None])[0] or common.engine_model(e)  # noqa: E731
        speed = {e: _hw.tg(_hw.decode_text(e, would(e))) for e in shown}
        pp = {e: _hw.prefill_text(e, would(e)) for e in shown}
        # the family only (the quant is in the model menu), except the 27B, whose Q4/Q8 differ a lot
        mod = {e: common.short_model(common.catalog_id(would(e))) if "27B" in common.model_name(common.catalog_id(would(e))) else
               _hw.engine_title(e, would(e)).split(" · ", 1)[1].split(" (")[0].split(", ")[0] for e in shown}
        mod = {e: n if len(n) <= 24 else n[:23] + "…" for e, n in mod.items()}  # a served id can be ~40 columns: gum cuts a row at the window edge
        def _eng_tags(e):
            unfit = ("Strix Halo only" if e in STRIX_ONLY else "AMD GPU only") if not fits(e) else ""
            return tui.tags_str([t for t, on in (("current", e == cur), ("running", e in running), ("recommended", e == rec),
                                                 ("on disk", e not in running and e != cur and fits(e) and _hw.has_weights(e, common.catalog_id(would(e)))),
                                                 (unfit, bool(unfit))) if on])
        tag = {e: _eng_tags(e) for e in shown}
        cols = [{e: common.ename(e) for e in shown}, vers, mod, speed, pp, tag]
        w = [max(len(tui._ANSI.sub("", v)) for v in c.values()) if c else 0 for c in cols]
        labels = {}
        for e in shown:
            parts = []
            for i, c in enumerate(cols):
                if not w[i]:
                    continue
                v = c[e]
                pad = " " * max(0, w[i] - len(tui._ANSI.sub("", v)))
                parts.append((pad + v) if i in (3, 4) else (v + pad))
            labels["  ".join(parts).rstrip()] = e
        start_lbl = next((l for l, e in labels.items() if e == start), None)
        other = f"Another server on this box ({', '.join(map(common.ename, others))})"
        show_all_row = (f"Show all engines ({len(hidden)} hidden)" if not show_all else f"Hide unfit engines ({len(hidden)})") if hidden else None
        keep = [common.ename(e) for e in order if common.PROFILES["engines"][e].get("loses") == "nothing"]
        lost = sorted({common.PROFILES["engines"][e].get("loses") for e in order} - {"nothing", None})
        lost = [x.split(" (")[0] for x in lost]  # 'NPU tools (guard, triage, dedup)': the name is enough on one line
        notes = [_hw.hw_summary(hw, cap) + (f" · recommended for {hw_cls}: {common.ename(rec)}" if rec else "")]
        notes.append("; ".join(([f"only {', '.join(keep)} keep{'s' if len(keep) == 1 else ''} the {', '.join(lost)}"] if keep and lost else [])
                               + ([f"starting another stops {', '.join(map(common.ename, holder))}"] if holder else [])))
        if any(speed.values()):
            notes.append("model = what it runs · tg/pp = measured tok/s · blank = not yet")
        engines_title, tools_title = "── engines", common.TOOLS_TITLE
        tools = dict((r, k) for k, r in common.tool_rows(include_config=not tui.IN_MENU))
        headers = [engines_title, tools_title]
        opts = [engines_title, *labels] + ([other] if others else []) + ([show_all_row] if show_all_row else []) + [tools_title, *tools]
        while True:
            choice = tui.choose("Which engine?", opts, False, esc, [n for n in notes if n], headers=headers,
                                **({'start': start_lbl} if start_lbl else {}))
            if choice is tui.BACK:
                return tui.BACK
            if choice in tools:
                common.run_tool(tools[choice])
                if tools[choice] == "config":
                    if isinstance(running, dict):
                        running.clear()
                        running.update({e["engine"]: e for e in _hw.running_engines()})
                    _MENU_VERS.clear()
                break
            if choice in headers:
                continue
            if choice == show_all_row:
                show_all = not show_all
                break
            if choice in labels:
                if common._ensure_undo:
                    common._ensure_undo()
                return labels[choice]
            ports = {f"{common.ename(e)} on :{common.PROFILES['engines'][e]['port']}": e for e in others}
            pick = tui.choose("Which server will you run? the harness connects to it, you start it", list(ports), False, tui.BACK)
            if pick is not tui.BACK:
                if common._ensure_undo:
                    common._ensure_undo()
                return ports[pick]


def stop_process(engine, port):
    """SIGTERM the process listening on port (ours only: ss shows pids of the current user), wait until it lets go.
    -> True once nothing listens, also when nothing did to begin with."""
    r = common.tool("ss", "-ltnpH", f"sport = :{port}")
    if not r.returncode and not r.stdout.strip():  # without ss (exit 127) we cannot tell
        return True
    pids = set(re.findall(r"pid=(\d+)", r.stdout))
    # what the caller saw running is a snapshot: a shared port may be another server's by now
    if not pids or engine in _hw.SHARED and _hw.engine_at(port) != engine:
        return False
    for p in pids:
        try:
            os.kill(int(p), 15)
        except ProcessLookupError:
            pass  # exited meanwhile
        except OSError:
            return False
    for _ in range(90):  # 180 s: Maya finishes its request and saves the conversation first (its own limit is 150 s)
        if not common.tool("ss", "-ltnH", f"sport = :{port}").stdout.strip():
            return True
        time.sleep(2)
    return False


def stop_engine(engine, running):
    port = common.PROFILES["engines"][engine]["port"]
    cid = _hw.engine_containers(engine)
    if cid:
        if common.tool("docker", "stop", "-t", "30", *cid).returncode and _hw.engine_containers(engine):  # gone by itself = stopped
            print(f"  docker could not stop {common.ename(engine)}; stop it yourself")
            return False
    elif common.tool("docker", "ps", "-q", "--filter", f"publish={port}").stdout.split():  # a container that is not ours holds the port
        print(f"  a container that is not {common.ename(engine)}'s holds :{port}; stop it yourself")
        return False
    elif not stop_process(engine, port):  # Strata runs as a plain process, not a container
        print(f"  could not stop {common.ename(engine)} on :{port} (it did not let go, or something else holds the port); stop it yourself")
        return False
    # the ling-tiny sidecar is a GPU llama-server holding ~8 GiB too (measured: GTT 9.7 -> 1.5 GiB when stopped);
    # it restarts on demand, so stopping it here frees the memory for the next engine
    common.tool("systemctl", "--user", "stop", "ling-tiny.service")
    for _ in range(10):
        if _hw.gtt_gb() < 3:
            break
        time.sleep(2)
    try:
        os.truncate(common.engine_log(engine) + ".lock", 0)  # start_engine's record: what was stopped is not loading
    except OSError:
        pass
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
        if m != common.DEFAULT_MODEL and engine not in ("ciru", "osmos") else common.weights_labels(engine)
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


def maya_installed():
    """Maya's checkout and the saved model's config exist (start-maya.sh --print-config)."""
    return bool(common.launcher_out("server/start-maya.sh", "--print-config", MAYA_MODEL=common.engine_model("maya")))


def maya_how():
    """How scripts/install-maya.sh installs Maya here: the pinned release, then Maya's own setup builds the engine."""
    tag = common.launcher_out("server/start-maya.sh", "--print-tag")
    d = os.environ.get("MAYA_DIR") or "~/coding/project-maya"
    return f"git clones project-maya{' v' + tag if tag else ''} into {d}, then its setup builds the engine (20-40 min first time) and fetches the model"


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


def _model_env(engine, model):
    """Env override pinning a launcher to the chosen catalog id (so a concurrent setup cannot switch it mid-download)."""
    if not engine or not model:
        return {}
    if engine == "osmos":
        pack = common.catalog().get(model, {}).get("osmos") or ("osmos-evo" if model == "deepseek" else "")
        return {"OSMOS_PACK": pack} if pack else {}
    var = {"ciru": "CIRU_FAMILY", "gufo": "GUFO_FAMILY", "strata": "STRATA_MODEL",
           "maya": "MAYA_MODEL", "halogen": "HALOGEN_FAMILY", "llamacpp": "LLAMACPP_FAMILY",
           "kyojin": "KYOJIN_FAMILY"}.get(engine)
    return {var: model} if var else {}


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
    plan = {"stop": [], "download": False, "weights": None, "engine": engine,
            "model": common.engine_model(engine), "saved_model": common.saved_model()}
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
        base = common.halogen_models_dir()  # scripts/download-halogen.sh's folder (env or remembered)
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
    # abliterated Strata (stock default model) runs gufo's orca-uncensored shards in place, installed or not:
    # check the download here so switching weights on an existing Strata asks first instead of stopping it on a missing file
    if engine == "strata" and not own and common.weights_pref() == "abliterated":
        gb_w = weights_download_gb("gufo")
        if gb_w:
            free = common.free_gb(os.path.expanduser("~"))
            if not yes(f"Download gufo's abliterated GGUF? the abliterated Strata model; ~{gb_w} GB, {free} GB free, resumable"
                       + (" (or their MTP head)" if gb_w <= 5 else ""),
                       False, ["gated: accept its terms on Hugging Face and run `hf auth login` first"]):
                return None
            plan["weights"], plan["weights_gb"] = "gufo", gb_w
    if engine == "maya" and not maya_installed():
        m = common.engine_model("maya")
        tgt = _hw.maya_target(m)
        free = common.free_gb(os.path.expanduser("~"))
        gb = tgt.get("gb") or common.engine_download_gb("maya", m) or 0
        variant = f" ({tgt.get('label')})" if tgt.get("label") and tgt.get("label") != "Maya" else ""
        what = f"~{gb} GB model download" if gb else "the model files its setup fetches"
        if not yes(f"Install Maya for {common.model_name(m)}{variant}? not installed yet; {maya_how()}; {what}, {free} GB free",
                   False, [f"the install {maya_how()}; the model download is resumable"]):
            return None
        plan["install"] = "maya"
        plan["maya_model"] = m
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
                else "weights + drafter/vision sidecars, ~{gb} GB, {free} GB free, fetched and checked by `gufo model install`"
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
        if m in ("qwen4-q4", "qwen4-crown", "qwen4-ultra", "mistral-5-nano", "mistral-5-nano-crown"):
            what = f"its hrx-loom 0.3.0 venv and {common.engine_model_label('ciru', m)} (~{common.engine_download_gb('ciru', m)} GB, weights + draft + vision)"
            if not yes(f"Install CIRU for {common.engine_model_label('ciru', m)}? {what}, {free} GB free, no sudo, resumable"):
                return None
        else:
            what = f"its vLLM ROCm runtime (a Python venv, ~20 GB) and {common.model_name(m)} with the DFlash 2 drafter (~23 GB)"
            if not yes(f"Install CIRU for {common.model_name(m)}? {what}, {free} GB free, no sudo; CIRU's installer checks every checksum"):
                return None
        plan["ciru_install"] = True
    if engine == "kyojin" and subprocess.run(["bash", os.path.join(common.REPO, c["script"]), "--check"], capture_output=True,
                                             env=dict(os.environ, KYOJIN_FAMILY=m)).returncode:
        if subprocess.run(["bash", os.path.join(common.REPO, c["script"]), "--check-space"], env=dict(os.environ, KYOJIN_FAMILY=m)).returncode:  # before the question, like halogen's
            return None
        free = common.free_gb(os.path.expanduser("~"))
        if not yes(f"Download Kyojin's {common.engine_model_label('kyojin', m)} EXL3 pack (~{common.engine_download_gb('kyojin', m)} GB) and pull its ROCm container (~11 GB on disk)? "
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
    if engine == "osmos" and (m == "deepseek" or (common.engine_download_gb("osmos", m) or 0) >= 100):
        # SSD-streaming packs size their expert cache from what is free at start: ~6 GiB less measured 34 -> 24 t/s
        lines = textwrap.wrap(
            "Tip: close browsers and other big apps before osmos starts. It caches experts in whatever memory is free, and every GiB it misses is read from the SSD, slowing decode.",
            tui.term_width(), subsequent_indent="     ",
        )
        lines[0] = tui.paint("33", "Tip:") + tui.paint("2", lines[0][4:])
        plan["tip"] = "\n".join([lines[0], *(tui.paint("2", l) for l in lines[1:])])
        if ask:
            print("\n" + plan["tip"])
    if ask_start and not yes(f"Start {common.ename(engine)}? it runs in the background", True):  # the log path is printed if it does not answer
        return None
    return plan


def prepare_start(plan, running, say=lambda key: None):
    """The parts of a start plan an upgrade also needs first: stop the memory holder, download. Runs once (clears them).
    say(plan key) runs before each part that is in the plan (setup's numbered step headers)."""
    stop, dl, wd = plan["stop"], plan["download"], plan.get("weights")
    plan["stop"], plan["download"], plan["weights"] = [], False, None
    def failed(key, cmd, **kw):  # its step header, then the command: -> True when it failed
        say(key)
        if _step_tracker and _step_tracker.steps:
            return tui.run_indented(cmd, env=kw.get("env"), indent="  ") != 0
        return subprocess.run(cmd, **kw).returncode != 0
    menv = _model_env(plan.get("engine"), plan.get("model"))
    def with_env(**extra):
        merged = {**menv, **extra}
        return {"env": {**os.environ, **merged}} if merged else {}
    if stop:
        say("stop")
    for i, e in enumerate(stop or []):
        if not stop_engine(e, running):
            del stop[i:]  # the callers hold this list for stopped_note: leave only what did stop
            return False
    if plan.pop("qwen4_mtp", False) and failed("qwen4_mtp", ["bash", os.path.join(common.REPO, "scripts", "update-qwen4-mtp.sh"), "--yes"]):
        return False
    if dl and failed("download", ["bash", os.path.join(common.REPO, "scripts", "download-halogen.sh"), "--yes"]):
        return False
    if plan.pop("ciru_install", False) and failed("ciru_install", ["bash", os.path.join(common.REPO, common.PROFILES["engines"]["ciru"]["script"]), "--install"], **with_env()):
        return False  # before the weights: abliterated CIRU is patched from the stock folder
    if plan.pop("kyojin_install", False) and failed("kyojin_install", ["bash", os.path.join(common.REPO, common.PROFILES["engines"]["kyojin"]["script"]), "--install"], **with_env()):
        return False
    g27 = plan.pop("g27", False)
    plan.pop("g27_gb", None)
    if g27 and failed("g27", ["bash", os.path.join(common.REPO, "scripts", "download-qwen38-27b.sh"), "--yes"], env=dict(os.environ, GUFO_FAMILY=g27)):
        return False
    if plan.pop("osmos_pack", False) and failed("osmos_pack", ["bash", os.path.join(common.REPO, common.PROFILES["engines"]["osmos"]["script"]), "--install"], **with_env()):
        return False
    if plan.pop("osmos_q5k", False) and failed("osmos_q5k", ["bash", os.path.join(common.REPO, common.PROFILES["engines"]["osmos"]["script"]), "--install"], **with_env()):
        return False
    if plan.pop("halogen_flint", False) and failed("halogen_flint", ["bash", os.path.join(common.REPO, common.PROFILES["engines"]["halogen"]["script"]), "--install"], **with_env()):
        return False
    gimg = plan.pop("gufo_image", None)  # a pending upgrade's image: the pinned one is too old to install this model
    if plan.pop("gufo_model", False) and failed("gufo_model", ["bash", os.path.join(common.REPO, common.PROFILES["engines"]["gufo"]["script"]), "--install"],
                                                **with_env(**({"GUFO_IMAGE": gimg} if gimg else {}))):
        return False
    sq = plan.pop("stock", False)
    if sq and failed("stock", ["bash", os.path.join(common.REPO, "scripts", "download-stock.sh"), "--yes"], env=dict(os.environ, GUFO_QUANT=sq)):
        return False  # same for stock: Strata installs on top of the shared UD-Q4_K_XL
    if wd and failed("weights", ["bash", os.path.join(common.REPO, "scripts", "download-abliterated.sh"), wd, "--yes"]):
        return False  # after the stock Qwen4 files it patches; before the install: abliterated Strata uses gufo's shards
    inst, sup = plan.pop("install", None), plan.pop("strata_update", False)
    extra_env = {}
    if inst == "maya" and plan.get("maya_model"):
        extra_env["MAYA_MODEL"] = plan.pop("maya_model")
    if sup:
        extra_env["STRATA_UPDATE"] = "1"
    return not (inst and failed("install", ["bash", os.path.join(common.REPO, "scripts", f"install-{inst}.sh"), "--yes"],
                                **with_env(**extra_env)))


def stopped_note(stop):
    """' X was stopped for it: ...' for the engines of a failed plan that really are down; the stop itself may be what failed."""
    up = {x["engine"] for x in _hw.running_engines()}
    down = [common.ename(e) for e in stop or [] if e not in up]
    return f" {', '.join(down)} was stopped for it: ./start.sh brings the saved engine back." if down else ""


def _proc_start(pid):
    """Start time of a live process ('' when gone, a zombie, or no /proc): with the pid it names one process."""
    try:
        f = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return ""
    return "" if f[0] == "Z" else f[19]


def start_engine(engine, running, plan=None, wait_s=900):
    """Start an engine we ship a launcher for (halogen, gufo, osmos); asks first unless given a plan. -> True once it answers."""
    plan = plan or plan_start(engine, running)
    if plan is None or not prepare_start(plan, running):
        return False
    c = common.PROFILES["engines"][engine]
    # One loading copy per engine. The flock is this process's alone (no launcher child inherits it); after a Ctrl-C the
    # recorded launcher pid stands in for it, until that process exits, stop_engine stops it, or its log is silent for wait_s.
    import fcntl
    lock = open(common.engine_log(engine) + ".lock", "a+")

    def take():
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def recorded():
        lock.seek(0)
        pid, _, born = lock.read().partition(" ")
        return int(pid) if born and _proc_start(pid) == born else 0

    mine, proc, pid = take(), None, recorded()
    if mine and pid and os.path.exists(common.engine_log(engine)) and time.time() - os.path.getmtime(common.engine_log(engine)) >= wait_s:
        pid = 0  # hung: it must not block every later start
    env = dict(os.environ)
    for k, v in _model_env(engine, plan.get("model")).items():
        env.setdefault(k, v)
    if plan.get("saved_model") and common.saved_model() != plan["saved_model"]:
        os.makedirs(common.AGENT, exist_ok=True)
        open(common.MODEL_FILE, "w").write(plan["saved_model"] + "\n")
    pick = common.jget(common.PICK, {}) or {}
    if engine == "gufo" and pick.get("engine") == "gufo" and pick.get("ctx") and pick.get("model") in (None, common.engine_model("gufo")):  # not Flash-Next's on Inkling
        env.setdefault("GUFO_CTX", str(pick["ctx"]))  # the accepted hardware pick; an explicit GUFO_CTX still wins
    fit = _hw.ciru_fit(_hw.capacity()) if engine == "ciru" else None
    if fit:  # a 128 GB box gets CIRU's own defaults (1M, 48 GiB); a smaller one a KV pool that fits; explicit values still win
        env.setdefault("CIRU_CTX", str(fit[0]))
        env.setdefault("CIRU_KV_MIB", str(fit[1]))
    if mine and not pid:
        lock.truncate(0)
        log = open(common.engine_log(engine), "w")
        proc = subprocess.Popen(["bash", os.path.join(common.REPO, c["script"])], stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True, env=env)
        pid = proc.pid
        lock.write(f"{pid} {_proc_start(pid)}")
        lock.flush()
    else:
        print(f"  {common.ename(engine)} is already starting{f' (pid {pid}; kill it to start over)' if pid else ''}: waiting for it, not launching a second copy")
    t0 = time.time()
    ready = (common.PROFILES["engines"][engine].get("ready") or "").strip()  # e.g. osmos lists its model while still loading
    try:
        while time.time() - t0 < wait_s:
            # identify() tells the :8080 engines apart: a llama-server of your own there must not pass for the Strata we launched
            if {x["engine"]: x["models"] for x in _hw.running_engines()}.get(engine) and not (ready and not _hw.answers_ready(c["port"], ready)):
                print(f"\r\033[K  {common.ename(engine)} is up after {int(time.time() - t0)}s")  # replaces the waiting line and its log excerpt
                return True
            if not proc:
                mine = mine or take()  # the other start ended: its launcher may still be loading
                pid = recorded()
            if proc.poll() is not None if proc else mine and not pid:  # launchers exec the server: an exited launcher means the start failed
                whole = open(common.engine_log(engine)).read()
                tail = whole.strip().splitlines()[-3:]
                print(f"\r\033[K  {tui.paint('31', '✗')} {common.ename(engine)} failed to start:" + "".join(f"\n    {l}" for l in tail))
                print(tui.paint("2", f"    log: {common.engine_log(engine)}"))
                if engine == "strata":
                    print("".join(f"\n  -> {x}" for x in strata_doctor.explain(whole)), end="")
                return False
            print("\r\033[K" + wait_line(engine, c["port"], int(time.time() - t0), pid), end="", flush=True)
            time.sleep(3)
    except KeyboardInterrupt:
        print(f"\n  {common.ename(engine)} keeps loading in the background (pid {pid}); log: {common.engine_log(engine)}"
              f"\n  up once this answers: curl -s localhost:{c['port']}/v1/models"
              f"\n  then re-run ./setup.sh for what needs it (model pick, speed probe); it reuses the running {common.ename(engine)}")
        sys.exit(130)  # what is left needs the engine; not_answering's "start it" would start a second one
    print(f"\r\033[K  {common.ename(engine)} did not answer in {wait_s}s; it may still be loading (pid {pid}), see {common.engine_log(engine)}")
    return False


def _clean_log_line(line):
    """Turn a JSON log event like '{"event":"ready",...}' into a short readable status, or pass plain text through."""
    if line.startswith("{"):
        try:
            d = json.loads(line)
            if isinstance(d, dict):
                return " ".join(str(d[k]) for k in ("event", "stage", "status", "msg", "message") if d.get(k))
        except ValueError:
            pass
    return line


def wait_line(engine, port, secs, pid):
    """One status line cut to the terminal width (a wrapped line breaks the \\r rewrite): elapsed, disk read so far
    (a load or a checksum is mostly reads), the log's last line."""
    try:
        gb = int(next(l for l in open(f"/proc/{pid}/io") if l.startswith("read_bytes")).split()[1]) / 2**30
    except (OSError, StopIteration, ValueError):
        gb = 0  # not Linux, or the process is gone
    try:
        last = _clean_log_line(next((l.strip() for l in reversed(open(common.engine_log(engine), errors="replace").read().splitlines()) if l.strip()), ""))
    except OSError:
        last = ""
    meta = f":{port}, {secs}s" + (f", {gb:.0f} GB read" if gb >= 1 else "")
    s = f"  waiting for {common.ename(engine)} ({meta})" + (f" · {last}" if last else "") + "  [Ctrl-C: keep loading]"
    w = shutil.get_terminal_size((100, 20)).columns - 1
    return s if len(s) <= w else s[:w - 1] + "…"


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


def choose_engine(running, esc, engine_first=False, start_eng=None):
    """The model menu (Strix Halo) or the engine menu -> (engine, the route's model or None, came from the engine
    menu), or BACK. Esc in the engine menu reached from the model menu goes back to the model menu. engine_first: the
    engine menu only (./harness config's engine row; the model question follows for an engine that loads several)."""
    while True:
        route = None if engine_first else _hw.ask_route(esc, running)
        if route is tui.BACK:
            return tui.BACK
        if route and route is not _hw.ENGINE_MENU:
            return (*route, False)
        eng = engine_menu(running, tui.BACK if route else esc, start_eng)
        if eng is not tui.BACK:
            return eng, None, True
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


def ask_osmos_q5k(upgrading=""):
    """Existing DeepSeek-1214-s / UD-IQ1_M pack on disk without --q5k-dense (and never asked): offer the 4.25 GB overlay once.
    Saves the answer in harness-extras.json so 'no' is not asked again. -> True when enabled now."""
    m = common.engine_model("osmos")
    if not sys.stdin.isatty() or m not in config_menu.Q5K_DEFAULT_MODELS or os.environ.get("OSMOS_Q5K_DENSE"):
        return False
    st = common.jget(common.EXTRAS, {})
    if isinstance(st.get("osmos_q5k_dense"), bool):
        return False
    pack = common.catalog().get(m, {}).get("osmos")
    cfg = common.jget(os.path.join(upkeep.osmos_models_dir(), pack, "osmos.json")) if pack else None
    if not isinstance(cfg, dict) or cfg.get("overlay"):
        return False
    have = upkeep.engine_have("osmos")
    new = (upgrading or "").rpartition("→")[2].strip()
    ver = max(upkeep._ver(have) or ("v", ()), upkeep._ver(new) or ("v", ()))
    if ver < upkeep._ver("0.30.2"):
        return False
    on = tui.ask_yn("Enable Q5_K dense overlay for faster decode? 4.25 GB download, -0.8 GiB VRAM, +7-10% decode", True)
    st = common.jget(common.EXTRAS, {})
    st["osmos_q5k_dense"] = bool(on)
    common.jput(common.EXTRAS, st)
    return bool(on)


def pick_engine(d, yes, want=None, on_pick=None, esc=None, engine_first=False, ask=True, trace=None, start_engine=None):
    """Questions only: -> (engine, start plan or None if it is already up). Nothing starts here.
    on_pick(engine) runs right after the choice, before any start/stop/download question (the update check).
    ask=False (./setup.sh): no restart/stop/download/start question, its "about to" list confirms them all.
    With esc=BACK every menu inside returns (BACK, None) instead of quitting, so ./harness config can go back.
    trace: a list that gets 'engine_menu' or 'route' at the end (where the pick came from). start_engine: open on the
    engine menu with the cursor on it (Continue? = no in setup)."""
    running = {x["engine"]: x for x in d["engines"]}
    _MENU_VERS.clear()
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
            plan = plan_start(eng, {k: v for k, v in running.items() if k != eng}, ask_start=False, ask=ask) or not_started(eng, esc)
            if plan is tui.BACK:
                return tui.BACK, None
            plan["stop"].append(eng)
            return eng, plan
        if c.get("script") and not any(x["port"] == c["port"] and x["engine"] in (eng, "llama-server") for x in d["engines"]):
            # named but down (another engine detect named holds the port: a Strata on :8080 is not a gufo that is up): ask what the
            # wizard asks (stop the memory holder, download) and start it, instead of telling the user to do it by hand
            plan = plan_start(eng, running, ask=ask) or not_started(eng, esc)
            return (tui.BACK, None) if plan is tui.BACK else (eng, plan)
        return eng, None
    if yes or not sys.stdin.isatty():  # unattended: only what is already up, the saved engine first, then halogen
        if not running:
            sys.exit("no engine answering on the usual ports. Start one (see docs/ENGINES.md, or `./setup.sh --halogen auto`), then re-run.")
        saved = common.saved_engine()
        return min(running, key=lambda e: (e != saved, e != "halogen")), None
    if not running and not common.saved_engine():
        yours = [common.ename(e) for e, c in common.PROFILES["engines"].items() if not c.get("script")]
        print("\n".join(textwrap.wrap("No engine is running yet. The one you pick is downloaded, installed and started for you, "
                                      f"except {', '.join(yours)}: start those yourself.", tui.term_width())))
    before_pref = common.saved_model()
    cfg_runs = _config_runs
    start_eng = start_engine
    reopen_engine = bool(start_eng)  # Continue? = no: back to the engine menu the user came from
    origin = "route"
    while True:  # Esc one menu up, or a start that did not happen, comes back to the first menu
        if reopen_engine:
            pick = choose_engine(running, tui.BACK, True, start_eng)  # engine menu only: Esc goes back to the first menu
            if pick is tui.BACK:
                reopen_engine, start_eng = False, None
                if engine_first:
                    return tui.BACK, None
                continue
        else:
            pick = choose_engine(running, esc, engine_first, start_eng)
            if pick is tui.BACK:
                return tui.BACK, None
        if _config_runs != cfg_runs:
            before_pref, cfg_runs = common.saved_model(), _config_runs
            d["engines"] = list(running.values())
        eng, route_model, from_engine = pick
        start_eng = None
        origin = "engine_menu" if from_engine else "route"
        # the model answer before this run: ask_route has already saved the new one
        before = common.engine_model(eng, before_pref)  # the same fallback as now: Kyojin's only model is not "a change"
        need_model = not (route_model and route_model != common.DEFAULT_MODEL)  # a model picked by name is already answered
        offer_done, model_menu, mode = False, False, "model" if need_model else "weights"
        plan, restart, escaped = None, False, False
        while True:  # each submenu's Esc goes one level up: weights -> model -> engine menu (or the model menu)
            if mode == "model":
                if not offer_done and _hw.offer_recommendation(eng):
                    offer_done, mode = True, "weights"
                    continue
                offer_done = True
                if _hw.ask_model(eng, back=True) is tui.BACK:
                    escaped = True
                    break
                model_menu, mode = True, "weights"
                continue
            # weights stock/abliterated only mean something for a model with an abliterated build
            weights_changed = ask_weights(eng, back=True) if common.has_abl(eng, common.engine_model(eng)) else False
            if weights_changed is tui.BACK:
                if model_menu:
                    mode = "model"
                    continue
                escaped = True
                break
            if eng == "ciru" and common.engine_model("ciru") == "qwen4-q4" and 56 <= _hw.mem_gb(d.get("hardware") or _hw.hardware()) < 96:
                st = common.jget(common.EXTRAS, {})
                if st.get("ciru_preset") != "64gb":
                    st["ciru_preset"] = "64gb"
                    common.jput(common.EXTRAS, st)
                    print("  64 GB box detected: using CIRU preset 64gb (vision-dflash-64gb)")
            upgrading = on_pick(eng) if on_pick else False
            q5k_added = ask_osmos_q5k(upgrading or "") if eng == "osmos" else False
            # the server keeps what it loaded at start: a new default needs a restart (an upgrade restarts it anyway, unless q5k-dense also needs a build-first install)
            what = "weights" if weights_changed else "q5k-dense" if q5k_added else "model"
            restart = (weights_changed or q5k_added or common.engine_model(eng) != before or _hw.serves_other(eng, running)) and eng in running and not (upgrading and not q5k_added) and (
                not ask or tui.ask_yn(f"Restart {common.ename(eng)}? it runs other {what} than your new default", True))
            if eng in running and not restart:
                if trace is not None:
                    trace.append(origin)
                return eng, None
            plan = plan_start(eng, {k: v for k, v in running.items() if k != eng}, ask_start=not (upgrading or restart), ask=ask,
                              upgrade=upgrading or "")
            if plan:
                if q5k_added:
                    plan["osmos_q5k"] = True
                break
            print(f"  {common.ename(eng)} not started; pick again, or Esc at the first menu to {'go back' if esc is tui.BACK else 'quit'}")
            break  # a start that did not happen goes back to the first menu
        if plan:
            if restart:
                plan["stop"].append(eng)  # prepare_start stops it, start_engine brings it back on the new weights
            if trace is not None:
                trace.append(origin)
            return eng, plan
        # back one level: from an engine's model/weights submenu -> engine menu when it came from there, else first menu
        reopen_engine = escaped and from_engine
        start_eng = eng if reopen_engine else None


def bring_up(d, eng, plan, yes, mod="", esc=None):
    """Run the start plan (if any), then pick the model. -> (engine, model), or (BACK, None)."""
    if plan:
        if not start_engine(eng, {x["engine"]: x for x in d["engines"]}, plan):
            if _step_tracker:
                _step_tracker.fail()
            sys.exit(1)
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
    on = tui.ask_yn(question)
    st = common.jget(common.EXTRAS, {})  # again: ./harness config may have written it while the question waited
    st[key] = on
    common.jput(common.EXTRAS, st)
    return on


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
    pins = upkeep.model_pins(eng)
    now, prev, _ = next(iter(pins.values()))
    ln, lp = upkeep.pin_label(now), upkeep.pin_label(prev)
    opt_back, opt_keep = (f"Roll back to {lp}  (rebuilds and checks it, a few minutes)", f"Keep {ln}  (nothing to delete: osmos builds in place)") if eng == "osmos" else \
        (f"Roll back to {lp}  (checks it out, restarts it and checks it)", f"Keep {ln}  (nothing to delete: checked out in place)") if eng == "maya" else \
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
    if eng in ("osmos", "maya"):  # a source checkout: the upgrader checks out the previous tag, restarts, checks, and goes back if that fails
        if subprocess.run(["bash", upkeep.upgrader(eng), prev]).returncode:
            return print(f"! the rollback to {lp} failed; {common.ename(eng)} stays on {ln}")
        upkeep.write_rollback(upkeep.rollback_pins(eng), forget=True)  # one step: no row offering {ln} again
        return upkeep.clear_update_cache()
    running = {x["engine"]: x for x in _hw.detect()["engines"]}
    others = {k: v for k, v in running.items() if k != eng}
    plan = plan_start(eng, others, ask_start=False) if eng in running else None
    if eng in running and (plan is None or not stop_engine(eng, running)):
        return
    if eng == "ciru":  # loom venv, HF package/.hf-rev, and Inkling's git tag live on disk: start-ciru.sh --install restores them
        loom_ver = pins["CIRU_LOOM_VERSION"][1] if "CIRU_LOOM_VERSION" in pins else None
        jobs = []
        for fam, k in upkeep.CIRU_REV_PINS.items():
            if k in pins:
                jobs.append({"CIRU_FAMILY": fam, "CIRU_HF_REV": pins[k][1], **({"CIRU_LOOM_VERSION": loom_ver} if loom_ver else {})})
                loom_ver = None
        if loom_ver:
            jobs.append({"CIRU_FAMILY": m if m.startswith(("qwen4", "mistral-5-nano")) else "qwen4-q4", "CIRU_LOOM_VERSION": loom_ver})
        if "CIRU_TAG" in pins:
            jobs.append({"CIRU_FAMILY": "inkling2-mini", "CIRU_TAG": pins["CIRU_TAG"][1]})
        script = os.path.join(common.REPO, common.PROFILES["engines"]["ciru"]["script"])
        if any(subprocess.run(["bash", script, "--install"], env={**os.environ, **e}).returncode for e in jobs):
            print(f"! the rollback to {lp} failed; CIRU stays on {ln}")
            if eng in running:
                start_engine(eng, others, plan)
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


offer_star = benchmarks.offer_star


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
    eng = a.engine or p.get("engine")
    mod = a.model or (p.get("model") if not a.engine or eng == p.get("engine") else None)
    if mod is None and eng in common.PROFILES["engines"]:
        ids = _hw.served_models(common.PROFILES["engines"][eng]["port"], eng)
        mod = ids[0] if ids else ""
    if not eng or (eng not in common.PROFILES["engines"] and eng != common.CUSTOM) or not mod:
        sys.exit("fail: nothing configured to check (run ./harness setup)")
    ok, msg = benchmarks.live_reply(eng, mod)
    print(msg)
    sys.exit(0 if ok else 1)


def run_doctor():
    """./setup.sh --doctor, quietly -> (passed, its failing lines). The doctor's exit code is the verdict; it includes the live reply."""
    r = subprocess.run(["bash", os.path.join(common.REPO, "setup.sh"), "--doctor"], capture_output=True, text=True)
    return r.returncode == 0, [l.strip() for l in r.stdout.splitlines() if "\u2717" in l]


def verified(eng):
    """Last step of setup: the doctor (health + live reply). Prints a compact ok line on pass, details on fail."""
    passed, bad = run_doctor()
    if passed:
        print(f"\n  {tui.paint('32', '✓')} doctor ok (live reply from {common.ename(eng)})")
        return True
    print(f"\n== checking: ./setup.sh --doctor (includes a live reply from {common.ename(eng)}) ==")
    for l in bad or ["\u2717 the doctor failed - run ./setup.sh --doctor for details"]:
        print("  ", l)
    return False


def finish(eng, mod, no_tune, launch=False, share=False):
    saved = common.jget(os.path.join(common.AGENT, "harness-tuned.json"), {}).get(_hw.hw_key(eng, mod), {})
    tuned = saved if no_tune else {}
    if not no_tune:
        solo = _step_tracker is None  # ./harness tune or a config restart: no step header announces the probe
        use_share = benchmarks.want_share(eng, mod, share)  # yes: one share-v1 run feeds the probe and the post
        if solo:
            print(f"== tuning {upkeep.versioned_title(eng, mod)} ({'about 45 s' if use_share else 'about 25 s'}) ==")
        m = benchmarks.share_measure(eng, mod) if use_share else None
        tuned = benchmarks.tune(eng, mod, m[0]) if m else benchmarks.tune(eng, mod)
        if "error" in tuned:
            print(f"  probe failed ({tuned['error']}) - keeping shipped defaults")
            tuned = {}
        else:
            # same engine, model, hardware and method: after an upgrade, the version before it
            was = saved.get("decode_tps") if saved.get("protocol", common.BENCH_ID) == tuned.get("protocol", common.BENCH_ID) else None
            notes = []
            rb_fix = "\nundo: ./harness config -> rollback" if upkeep.model_pins(eng) else ""
            best = tuned.get("best_decode_tps") or 0
            if was and tuned["decode_tps"] < 0.95 * was:
                notes.append(f"decode is {round(100 - 100 * tuned['decode_tps'] / was)}% slower than the last probe ({was} t/s){rb_fix}")
            elif best and tuned["decode_tps"] < 0.95 * best:
                notes.append(f"decode is {round(100 - 100 * tuned['decode_tps'] / best)}% slower than best recorded ({best} t/s){rb_fix}")
            sp = tuned["spread"].get("decode_code", 0)
            if tuned.get("shared"):
                notes.append(f"another client used {common.ename(eng)} during the probe (an agent session?): these speeds are low. Stop it and re-run ./harness tune")
            if tuned["decode_tps"] and sp > 0.25 * tuned["decode_tps"]:  # drafters vary ~18% by text alone: above that, something else
                notes.append(f"decode varied by {sp} t/s between runs (more than the text alone moves it): if other apps were busy, close them and re-run ./harness tune")
            rows = benchmarks.parallel_rows(eng, tuned)
            if m:
                benchmarks.share_post(eng, mod, m, notes, rows)
            else:
                print(benchmarks.probe_summary(tuned, was))
                for row in rows:
                    print(row)
                if notes:
                    print()
                    benchmarks.print_notes(notes)
        if _step_tracker:
            _step_tracker.done()
    if common.no_pi():
        e = common.PROFILES["engines"][eng]
        # write the profile before verified(eng): setup.sh --doctor reads harness-profile.json to know which engine to check
        common.jput(os.path.join(common.AGENT, "harness-profile.json"), {"engine": eng, "provider": e["provider"], "model": mod,
                                                           "npu": bool(e["npu"]) and common.engine_model(eng) == common.DEFAULT_MODEL if eng == "halogen" else bool(e["npu"]),
                                                           "npuUrl": "http://127.0.0.1:8731", "sidecarUrl": "http://127.0.0.1:8090"})  # so start.sh knows the engine
        passed = verified(eng)
        print("\n" + tui.paint("1;32" if passed else "1;31", f"{'ready' if passed else 'NOT ready'} (pi not wired)") + f"\n  engine   {common.ename(eng)}: http://127.0.0.1:{e['port']}/v1  (OpenAI-compatible, key: any)\n  sidecar  http://127.0.0.1:8090/v1")
        print("  re-enable pi: ./setup.sh --pi   (then ./setup.sh)")
        if not passed:
            sys.exit(1)
        if launch:
            offer_star()
        return
    prov, mid, ctx = apply(eng, mod, tuned)
    speed = benchmarks.speed_line(eng, mod, tuned)
    passed = verified(eng)
    width = shutil.get_terminal_size().columns if sys.stdout.isatty() else None  # narrow windows wrap; piped output stays one line
    print("\n" + tui.paint("1;32" if passed else "1;31", "ready" if passed else "NOT ready"))
    print(tui.summary_row("engine", upkeep.versioned_title(eng, mod), width))
    if common.ciru_preset_switch(eng):
        cp = common.ciru_preset()
        print(tui.summary_row("preset", f"{cp} ({common.CIRU_PRESETS[cp][0]})", width))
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
        offer_star()
        launch_offer(eng, prov, mid)


# every saved answer the wizard's questions can write, so declining "Continue?" (or Esc / Ctrl-C before it) really changes nothing
ANSWER_FILES = ("harness-agent", "harness-sidecar", "harness-extras.json", "harness-update-check", "harness-weights",
                "harness-model", "harness-quant", "harness-pick.json")

WIZARD_EXTRAS = ("voice", "ciru_preset", "osmos_q5k_dense")  # the keys of harness-extras.json those questions write


UNDO = None  # the answers as they were before the questions; cleared once the user says Continue
_UNDO_ARMED = False  # True while cmd_setup is collecting answers; UNDO snapshots lazily on first write
_config_runs = 0


def _after_config():
    global UNDO, _config_runs
    _config_runs += 1
    if UNDO is not None:
        UNDO = snapshot_answers()


def _ensure_undo():
    global UNDO
    if _UNDO_ARMED and UNDO is None:
        UNDO = snapshot_answers()


common._after_config = _after_config
common._ensure_undo = _ensure_undo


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
        try:
            cur = open(p).read()
        except OSError:
            cur = None
        if cur == txt:
            continue  # leave untouched files alone (no spurious writes/mtime bumps)
        if f == "harness-extras.json":  # ./harness config keeps sandbox, taint_gate... here too: put back only our keys
            old, now = json.loads(txt or "{}"), common.jget(p, {})
            back = {k: v for k, v in now.items() if k not in WIZARD_EXTRAS}
            back.update((k, old[k]) for k in WIZARD_EXTRAS if k in old)
            if txt is None and not back:
                if os.path.exists(p):
                    os.remove(p)
            elif back != now:
                common.jput(p, back)
        elif txt is None:
            if os.path.exists(p):
                os.remove(p)
        else:
            open(p, "w").write(txt)


_step_tracker = None


def plan_steps(eng, plan, no_tune=False, upgrade="", loose=(), pins=(), osmos_upgrade_first=False, strata_upgrade_in_install=False, show_running=True):
    """Ordered (plan key, description) pairs for the 'about to' summary and StepTracker."""
    # shortcut: this reads speeds() by model and weights while finish() checks the exact tune key (gufo quant included), so a
    # quant change can probe without being listed; pass that key here if it confuses anyone
    tuned = bool(_hw.measured(eng, common.engine_model(eng))) and not upgrade
    free = f"{common.free_gb(os.path.expanduser('~'))} GB free"  # every download but halogen/osmos lands under ~
    osmos_free = f"{common.free_gb(upkeep.osmos_models_dir())} GB free"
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
    def maya_line(mm, free):
        t, sz = _hw.maya_target(mm), _hw.maya_sizes(mm)
        pick = "your pick" if common.maya_size_pref() else "auto-picked for this RAM+VRAM"
        return (f"install Maya with {common.model_name(mm)} ({t.get('label')}, ~{t.get('gb')} GB model download, {free}, first build 20-40 min"
                + (f"; sizes {sz}, {pick}: change with MAYA_SIZE=<size> or ./harness config" if sz else "") + ")")

    ciru_sz = f"~{common.engine_download_gb('ciru', cm)} GB with hrx-loom" if cm in ("qwen4-q4", "qwen4-crown", "qwen4-ultra") else "~43 GB with its venv"
    return [(k, s) for k, s in (  # prepare_start's order
        ("pi", ("skip pi wiring (engine + sidecar only)" if common.no_pi() else "update pi extensions, providers, skills")
         + (f"; pin {', '.join(l for l, _ in loose)} to the reviewed versions" if pins else "")),
        ("upgrade", osmos_upgrade_first and f"upgrade {upgrade}"),
        ("stop", stops and f"stop {', '.join(map(common.ename, stops))}" + (" and the ling-tiny sidecar" if _hw.sidecar_up() else "")),
        ("qwen4_mtp", p.get("qwen4_mtp") and "update Qwen4-35B-A3B's MTP draft layer to Qwen's 2026-12-07 release: faster decoding, same answers (~1-3 GB)"),
        ("download", p.get("download") and f"download halogen (~124 GB, {common.free_gb(common.halogen_models_dir())} GB free, resumable{reuse_suffix('halogen', common.DEFAULT_MODEL)})"),
        ("ciru_install", p.get("ciru_install") and f"install CIRU and {common.engine_model_label('ciru', cm)} ({ciru_sz}, {free}, resumable{reuse_suffix('ciru', cm)})"),
        ("kyojin_install", p.get("kyojin_install") and f"download GLM-5.3-Flash EXL3 (~100 GB) and pull Kyojin's container (~11 GB, {free}, resumable)"),
        ("g27", p.get("g27") and f"download {common.catalog()[p['g27']]['label'].split(' (')[0]} (~{p.get('g27_gb', common.catalog()[p['g27']]['download_gb'])} GB, {free}, resumable)"),
        ("osmos_pack", p.get("osmos_pack") and f"download osmos's {common.engine_model_label('osmos', om)} pack (~{common.engine_download_gb('osmos', om)} GB, {osmos_free}, resumable{reuse_suffix('osmos', om)})"),
        ("osmos_q5k", p.get("osmos_q5k") and f"enable Q5_K dense overlay (~4.25 GB, {osmos_free}, resumable)"),
        ("halogen_flint", p.get("halogen_flint") and f"download {common.engine_model_label('halogen', hm)} weights for halogen (~{common.engine_download_gb('halogen', hm)} GB, {free}, resumable{reuse_suffix('halogen', hm)})"),
        ("gufo_model", p.get("gufo_model") and f"download {common.engine_model_label('gufo', gm)} for gufo (~{common.engine_download_gb('gufo', gm)} GB, {free}, resumable{reuse_suffix('gufo', gm)})"),
        ("stock", p.get("stock") and f"download the stock {p['stock']} (~{common.quant_gb(p['stock'])} GB, {free}, resumable)"),
        ("weights", p.get("weights") and f"download the abliterated {common.ename(eng)} weights (~{p.get('weights_gb')} GB, {free}, resumable"
         + ("; gated: accept its terms on Hugging Face and run `hf auth login` first)" if eng == "strata" else ")")),
        ("install", p.get("install") == "strata" and (
            f"install Strata with {common.catalog()[ms]['label']} (" + ("reuses weights on disk)" if _hw.has_weights("strata", ms) else f"its setup downloads ~{common.engine_download_gb('strata', ms)} GB, resumable{reuse_suffix('strata', ms)})") if ms != common.DEFAULT_MODEL else
            f"install Strata for the {common.weights_pref()} weights (" + ("orca-uncensored in place" if common.weights_pref() == "abliterated" else "shared stock UD-Q4_K_XL in place") + ")")),
        ("install", p.get("install") == "maya" and maya_line(p.get("maya_model") or common.engine_model("maya"), free)),
        ("upgrade", upgrade and not (osmos_upgrade_first or strata_upgrade_in_install) and f"upgrade {upgrade}"),
        ("start", None if (plan and upgrade and not (osmos_upgrade_first or strata_upgrade_in_install)) else
         (f"restart {common.ename(eng)} on {common.engine_model_label(eng, p.get('model') or common.engine_model(eng))}" if eng in plan["stop"] else
          f"start {common.ename(eng)} ({common.engine_model_label(eng, p.get('model') or common.engine_model(eng))})")
         if plan else (f"use the running {common.ename(eng)}" if show_running else None)),
        ("tune", not (no_tune or tuned) and "measure speed (about 25 s; 45 s with a community row)")) if s]


def cmd_setup(a):
    global UNDO, _UNDO_ARMED
    UNDO = None
    _UNDO_ARMED = not a.yes and sys.stdin.isatty()
    d = _hw.detect()
    h = d["hardware"]
    verbose = a.verbose or common.active() is None  # first run shows everything; later runs only what needs you
    cap = _hw.capacity()
    up_str = f"running: {', '.join(common.ename(x['engine']) for x in d['engines'])}" if d["engines"] else "nothing running"
    print(f"{_hw.hw_summary(h, cap)} · {up_str}")
    if a.yes or not sys.stdin.isatty():  # interactive terminal shows the recommendation inside the model menu
        print("\n".join(_hw.describe(_hw.recommend(h, cap), cap)[1:]))
    # 1. every question first ...
    if not a.yes:
        # the update offer may exec the wizard on the new code (no `finally`: UNDO never runs), so it goes first: after it,
        # the snapshot taken above still covers every answer written below
        upkeep.harness_update_offer()
        if not os.path.exists(os.path.join(common.AGENT, "harness-agent")) or a.reconfigure:
            _ensure_undo()
        ask_agent(a.reconfigure)
    if not d["pi"] and not common.no_pi():
        print("! pi not found on PATH")
        if not a.yes and sys.stdin.isatty():  # offers pi and Serena as [y/N]; Docker and engines stay manual
            subprocess.run(["bash", os.path.join(common.REPO, "scripts", "install-tools.sh")])
            d = _hw.detect()
    global _step_tracker
    pins, loose, loose_checked = [], [], False
    first, start_engine = True, None
    while True:  # Continue? = no goes back to the first menu with every answer kept; Esc there still cancels
        up = []  # the update check runs as soon as the engine is chosen, before "Start <engine>?"
        origin = []
        # ask=False: no stop/download/start question one by one, the "about to" list below names them all and Continue? confirms
        eng, plan = pick_engine(d, a.yes, on_pick=None if a.yes else lambda e: up.clear() or up.append(upkeep.update_offer(e)) or up[0], ask=False,
                                trace=origin, start_engine=start_engine)  # the last engine picked: Esc back to another one replaces the answer
        upgrade = up[0] if up else ""  # 'Strata v0.2.22 → v0.2.23' when chosen
        if not a.yes:
            ask_sidecar(a.reconfigure and first, eng)
        if not common.sidecar_pref() and not sidecar_default(eng):  # not asked (--yes, no terminal) on halogen or a small card: do not reserve 8 GiB unasked
            set_sidecar(False)
        voice = not a.yes and ask_once("voice", "Set up voice? local STT/TTS via Lemonade", a.reconfigure and first)
        if not loose_checked:  # pi packages off the reviewed version: pinned in the first step if you say yes, else not warned about again
            loose_checked = True
            if not a.yes and sys.stdin.isatty() and not common.no_pi() and adopt.pi_cmd():
                loose = [(l, s) for l, s in adopt.loose_packages() if s not in adopt.pin_declined()]
                if loose and tui.ask_yn(f"Pin {', '.join(l for l, _ in loose)} to the reviewed versions? they run in every pi session; "
                                        "`pi update` would move them unreviewed"):
                    pins = [s for _, s in loose]
        steps = []  # (plan key, text) in the order they run: the "about to" list, then a numbered header as each one starts
        tracker = _step_tracker = tui.StepTracker(steps)
        say = tracker.say
        # osmos pack/overlay installs read the local libosmos checkout's packs.json: build the upgrade first when fetching a pack or --q5k-dense
        osmos_upgrade_first = bool(upgrade and eng == "osmos" and plan and (plan.get("osmos_pack") or plan.get("osmos_q5k")))
        # source Strata with a pending upgrade updates inside install-strata.sh (STRATA_UPDATE=1) before setup.sh --family runs
        strata_upgrade_in_install = bool(upgrade and eng == "strata" and plan and plan.get("strata_update"))
        if not a.yes and sys.stdin.isatty():
            steps += plan_steps(eng, plan, a.no_tune, upgrade, loose, pins, osmos_upgrade_first, strata_upgrade_in_install)
            items = config_menu.choices_items(eng)
            mine = [i for i in items if i.startswith(("model ", "weights ", "ablation ", "preset ", "q5k-dense "))]
            extras = [i for i in items if i not in mine]
            width = tui.term_width() + 2
            extras_units = ([f"{it} ·" for it in extras[:-1]] + [extras[-1]] if extras else []) + ["(change: ./harness config)"]
            print("\n" + tui.paint("1", "your choices") + "\n" + tui.summary_row("engine", [f"{it} ·" for it in [common.ename(eng), *mine][:-1]] + [mine[-1]], width)
                  + "\n" + tui.summary_row("extras", extras_units, width))
            print("\n" + tui.paint("1", "about to") + "\n" + "\n".join(textwrap.fill(s, tui.term_width(), initial_indent=f"  {n}. ", subsequent_indent="     ") for n, (_, s) in enumerate(steps, 1)))
            if plan and plan.get("tip"):
                print("\n" + plan["tip"])
            if not tui.ask_yn("Continue?", True):
                print(tui.paint("2", "  back to the menu; Esc at the first menu exits without changes"))
                start_engine = eng if origin and origin[-1] == "engine_menu" else None
                first = False
                continue
        break
    UNDO = None
    _UNDO_ARMED = False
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
        sys.exit(f"\n! a step before starting {common.ename(eng)} failed (output above); nothing was started." + stopped_note(stopped)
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
    global _step_tracker
    d = _hw.detect()
    verbose = a.verbose or common.active() is None  # first run shows everything; later runs only what needs you
    eng, plan = pick_engine(d, a.yes, a.target, ask=False)
    want_mod = (a.target or "").partition("/")[2]
    mod = bring_up(d, eng, None, True, want_mod)[1] if not plan else None
    steps = plan_steps(eng, plan, a.no_tune, show_running=False)
    if plan and not a.yes:
        print("\n" + tui.paint("1", "about to") + "\n" + "\n".join(
            textwrap.fill(s, tui.term_width(), initial_indent=f"  {n}. ", subsequent_indent="     ")
            for n, (_, s) in enumerate(steps, 1)))
        if plan.get("tip"):
            print("\n" + plan["tip"])
        if not sys.stdin.isatty():  # no one to ask is not a yes: nothing is stopped or downloaded
            sys.exit(f"nothing changed: no terminal to confirm this. ./harness use {a.target} --yes does it without asking")
        if not tui.ask_yn("Continue?", True):
            sys.exit("nothing changed")
    tracker = _step_tracker = tui.StepTracker(steps)
    say = tracker.say
    try:
        say("pi")
        if not install_extensions(eng, verbose=verbose, launch=False):
            print(f"! setup.sh reported problems (see above{'' if verbose else ' and ' + common.SETUP_LOG})")
        if plan:
            stopped = plan.get("stop")
            if not prepare_start(plan, {x["engine"]: x for x in d["engines"]}, say):
                tracker.fail()
                sys.exit(f"\n! a step before starting {common.ename(eng)} failed (output above); nothing was started."
                         + stopped_note(stopped)
                         + f" Re-run ./harness use {a.target} to resume: downloads continue where they stopped.")
            say("start")
            eng, mod = bring_up(d, eng, plan, True, want_mod)
        saved = common.jget(os.path.join(common.AGENT, "harness-tuned.json"), {}).get(_hw.hw_key(eng, mod), {}).get("decode_tps")
        no_tune = a.no_tune or bool(saved)
        if no_tune:
            tracker.done()
        else:
            say("tune")
        finish(eng, mod, no_tune)
    finally:
        _step_tracker = None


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
    pwr = f"  power {w}" if (w := benchmarks.power_profile()) else ""
    print(f"engine {upkeep.versioned_title(p['engine'], p['model'])} :{port} {'UP' if up else 'DOWN'}  npu {p['npu']}{pwr}")
    print("speed:", _hw.speed_text(p["engine"], p["model"]) or "not measured yet (./harness tune)")
    if head := _hw.mtp_head(p["engine"], p["model"]):
        print(f"draft:   {_hw.mtp_label(head)} ({'' if head == '1207' else 'from before '}Qwen's 2026-12-07 update), "
              f"in the files gufo, strix-llama.cpp and Strata share")
    print(f"memory: {_hw.mem_line(live, _hw.sidecar_up())}")
    if not common.sidecar_on(p["engine"]):
        return print("sidecar: off (./harness config turns it on)")
    try:
        common.http(p["sidecarUrl"] + "/health")
        print("sidecar: UP")
    except Exception:
        print("sidecar: down (starts on demand via ling-tiny.service)")


def main():
    import argparse
    ap = argparse.ArgumentParser(prog="harness")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n, f in (("detect", cmd_detect), ("setup", cmd_setup), ("use", cmd_use), ("tune", cmd_tune), ("bench", benchmarks.cmd_bench), ("status", cmd_status), ("config", config_menu.cmd_config), ("update-check", upkeep.cmd_update_check), ("up", cmd_up), ("recommend", cmd_recommend), ("quant-info", cmd_quant_info), ("ctx-info", cmd_ctx_info), ("model-info", cmd_model_info), ("find-gguf", cmd_find_gguf), ("monitor", benchmarks.cmd_monitor), ("verify", cmd_verify), ("refresh", cmd_refresh), ("report", commands.cmd_report), ("endpoint", commands.cmd_endpoint), ("prune", upkeep.cmd_prune), ("serve", commands.cmd_serve)):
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
            p.add_argument("--streams", nargs="?", const="auto", default=None, help="parallel decode sweep instead of depths: omit value to auto-ramp 1/2/4/8, or pass e.g. 1,2,4,8")
            p.add_argument("--share", action="store_true", help=f"~45 s {benchmarks.SHARE_ID} run (16k prefill, code and prose decode) that prints a row and offers to post it")
            p.add_argument("--url", help="--share: any OpenAI-compatible server, e.g. http://127.0.0.1:11434 (default: the active engine)")
            p.add_argument("--model", help="--share: model id (default: the active one, else the server's first)")
            p.add_argument("--key", help="--share --url: API key (or HARNESS_ENDPOINT_KEY)")
        if n == "recommend":
            p.add_argument("--json", action="store_true")
        if n == "serve":
            p.add_argument("--export-env", action="store_true", help="print only export lines (OPENAI_*, ANTHROPIC_*, HARNESS_MODEL, ...) for eval, then exit")
            p.add_argument("--port", type=int, default=commands.BRIDGE_PORT, help=f"the Claude Code / Codex bridge's port on 127.0.0.1 (default {commands.BRIDGE_PORT})")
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
        if n == "find-gguf":
            p.add_argument("model")
            p.add_argument("--dir")
            p.add_argument("--name")
            p.add_argument("--allow-incomplete", action="store_true")
            p.add_argument("--exclude-strata", action="store_true")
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


_SUBMODS = (commands, config_menu, benchmarks, upkeep, _hw, tui, common)


# shortcut: forwards legacy `h.<sym>` reads/monkey-patches in tests/test_harness.py (146 symbols) to submodules;
# remove when test_harness.py is split to import each submodule directly.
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
