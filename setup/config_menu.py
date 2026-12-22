"""Interactive ./harness config menu and saved-choice helpers split out of harness.py."""
import json, os, shutil, subprocess, sys, threading, time
import benchmarks, common, hw as _hw, tui, upkeep, versions

_h = None  # bound by harness.py to itself (works under both __main__ and `import harness`)
_DISK_LOCK = threading.Lock()  # every menu's background probes write the one cache file


def choices_items(eng=None):
    """Every saved answer as its own item. An engine that serves one model only (osmos: DeepSeek-V4.1-Flash) names it, so the
    saved preference for the Qwen engines is not shown as what osmos runs."""
    ink = eng in ("ciru", "kyojin") or eng == "osmos" and _hw.osmos_own() or eng == "halogen" and common.engine_model(eng) != common.DEFAULT_MODEL
    cm = common.engine_model(eng) if ink else ""
    model = common.engine_model_label(eng, cm) if ink else common.PROFILES["engines"].get(eng or "", {}).get("model_label") or common.model_pref()
    if eng == "ciru" and cm in common.CIRU_LOOM_MODELS:
        pv = upkeep._local_ciru_ver(cm)
        if pv and pv not in model:
            model = f"{model} {pv}"
    # the weights answer means nothing to a model without an abliterated build (Qwen3.6, Inkling off CIRU)
    weights = [] if ink and not common.has_abl(eng, cm) or eng in ("halogen", "gufo", "strata", "llamacpp", "maya") and not common.has_abl(eng, common.engine_model(eng)) else [f"weights {common.weights_pref()}"]
    preset = [f"preset {common.ciru_preset()}"] if eng and common.ciru_preset_switch(eng) else []
    q5k = [f"q5k-dense {'on' if osmos_q5k_dense_on(cm) else 'off'}"] if eng == "osmos" and (cm.startswith("deepseek-1214") or cm in ("mistral-5-flash", "mistral-5-nano-liberated-q1")) else []
    q8 = [f"q8-dense {'on' if osmos_q8_dense_on(cm) else 'off'}"] if eng == "osmos" and cm in ("mistral-5-nano", "mistral-5-nano-liberated") else []
    abl = [f"ablation {'on' if common.maya_ablation_on(_hw.menu_model(eng)) else 'off'}"] if eng == "maya" and common.maya_supports_ablation(_hw.menu_model(eng)) else []
    return [f"model {model}", *weights, *abl, *preset, *q5k, *q8, f"sidecar {'on' if common.sidecar_on(eng) else 'off'}",
            f"voice {'on' if common.jget(common.EXTRAS, {}).get('voice') else 'off'}", f"update check {'on' if common.update_pref() == '1' else 'off'}", f"bench sharing {'off' if benchmarks.share_pref() == '0' else 'ask'}"]


def choices_line(eng=None):
    """One line with every saved answer, for the config menu and the wizard's steps list."""
    return " · ".join(choices_items(eng))


def osmos_budget_mode():
    try:
        return open(common.OSMOS_BUDGET_MODE).read().strip() or "remember"
    except OSError:
        return "remember"


def osmos_fill_preset():
    v = common.jget(common.EXTRAS, {}).get("osmos_fill", "default")
    return v if v in ("default", "tight") else "default"


Q5K_DEFAULT_MODELS = ("deepseek-1214-s", "deepseek-1214-ud", "deepseek-1214-ud-q2", "mistral-5-flash", "mistral-5-nano-liberated-q1")  # evo-1214 regresses greedy/agent decode with --q5k-dense (libosmos v0.30.2)
Q8_DEFAULT_MODELS = ("mistral-5-nano", "mistral-5-nano-liberated")


def osmos_q5k_dense_on(model):
    """DeepSeek-1214 --q5k-dense state: saved toggle if set, else the installed pack's osmos.json, else default (on for 1214-s/ud/ud-q2, off for evo)."""
    v = common.jget(common.EXTRAS, {}).get("osmos_q5k_dense")
    if isinstance(v, bool):
        return v
    pack = common.catalog().get(model, {}).get("osmos")
    if pack:
        cfg = common.jget(os.path.join(upkeep.osmos_models_dir(), pack, "osmos.json"))
        if isinstance(cfg, dict):
            return bool(cfg.get("overlay"))
    return model in Q5K_DEFAULT_MODELS


def osmos_q8_dense_on(model):
    """Mistral 5 nemochonk-nano --q8-dense state: saved toggle if set, else the installed pack's osmos.json, else default (on)."""
    v = common.jget(common.EXTRAS, {}).get("osmos_q8_dense")
    if isinstance(v, bool):
        return v
    pack = common.catalog().get(model, {}).get("osmos")
    if pack:
        cfg = common.jget(os.path.join(upkeep.osmos_models_dir(), pack, "osmos.json"))
        if isinstance(cfg, dict):
            return bool(cfg.get("overlay"))
    return model in Q8_DEFAULT_MODELS


def osmos_budget_row():
    """The config row's (value, what it means): sizing mode, newest remembered budget, and RAM headroom preset."""
    headroom = "4 GiB free" if osmos_fill_preset() == "tight" else "8 GiB free"
    if osmos_budget_mode() != "remember":
        return f"size every start · {headroom}", "~3 min, adapts to what else runs"
    saved = sorted(common.jget(os.path.join(common.LOGDIR, "osmos-budget.json"), {}).values(), key=lambda v: v.get("when", ""))
    size = f", {saved[-1]['budget_gib']:.0f} GiB" if saved else ""
    return f"reuse{size} · {headroom}", "saves ~3 min; next start"


def start_again(eng, others):
    """A restart stopped eng and the start failed: bring it back with the setting already reverted."""
    plan = _h.plan_start(eng, others, ask_start=False)
    if plan is not None:
        _h.start_engine(eng, others, plan)


def switch_now(eng):
    """After a model change in ./harness config: download what is missing, (re)start eng on the new model, then rewire pi."""
    if not tui.ask_yn(f"Switch {common.ename(eng)} to {common.model_name(common.engine_model(eng))} now? downloads what is missing, then (re)starts it", True):
        return print("  saved; ./setup.sh downloads what is missing and (re)starts it")
    running = {x["engine"]: x for x in _hw.detect()["engines"]}
    others = {k: v for k, v in running.items() if k != eng}
    plan = _h.plan_start(eng, others, ask_start=False)  # download questions before anything stops; starting needs no question here
    if plan is None:
        return
    served = None
    if eng in running:        # strata: its served ids are not ours to map, so a changed model always restarts it
        if eng == "gufo" and not _hw.serves_other(eng, running):
            print(f"  {common.ename(eng)} already serves {common.engine_model(eng)}")
        elif not _h.stop_engine(eng, running) or not _h.start_engine(eng, others, plan):
            return
    elif not _h.start_engine(eng, others, plan):
        return
    served = (_hw.served_models(common.PROFILES["engines"][eng]["port"], eng) or [""])[0]
    _h.install_extensions(eng, verbose=False)
    _h.finish(eng, served, bool(common.jget(os.path.join(common.AGENT, "harness-tuned.json"), {}).get(_hw.hw_key(eng, served))))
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


def _paint_val(k, v, old, running_any):
    """Semantic value colouring matching setup/tui.py (orange stays cursor-only)."""
    if k in ("engine", "model"):
        return tui.paint("2" if v == "-" else "36", v)
    if k == "running":
        return tui.paint("36" if running_any else "2", v)
    if k in ("upgrade", "upgrade-tools"):
        return tui.paint("33", v)
    if k == "prune":
        return tui.paint("33" if old >= 20e9 else "2", v)
    if v in ("on", "pi"):
        return tui.paint("32", v)
    if v in ("off", "none", "-", "1 (off)", "shown"):
        return tui.paint("2", v)
    return v


def _config_menu():
    agent_dir = common.AGENT
    hints = os.path.join(agent_dir, "harness-hints-shown")
    cache_path = os.path.join(agent_dir, "harness-config-cache.json")
    last = None  # (key, row) picked last round: its row changed = say so above the redrawn menu
    status = None  # (kind, msg) shown once above the redrawn menu ('ok' | 'warn' | 'info')
    pause_next = False  # pause after multi-line commands/tools before clearing the screen for redraw
    lock = threading.Lock()
    disk = common.jget(cache_path, {})
    if not isinstance(disk, dict):
        disk = {}
    cache = {}  # probes reused across redraws: versions, rollback pins, reclaim size, running set
    if isinstance(disk.get("reclaim"), (int, float)):
        cache[("reclaim",)] = int(disk["reclaim"])
    if isinstance(disk.get("stale_tools"), list):
        cache[("stale_tools",)] = [tuple(x) for x in disk["stale_tools"]]
    gen, started = {}, {}  # kind -> invalidation generation; key -> generation already refreshed in background

    def _save_disk(*fields):
        """Write only these fields into the file as it is now: a slow probe from an earlier menu must not put back its stale copy
        of the others."""
        if not os.path.isdir(agent_dir):
            return
        with _DISK_LOCK:
            try:
                cur = json.load(open(cache_path))
            except (OSError, ValueError):
                cur = {}
            cur = cur if isinstance(cur, dict) else {}
            for f in fields:
                if f in disk:
                    cur[f] = disk[f]
                else:
                    cur.pop(f, None)
            try:
                common.jput(cache_path, cur)
            except OSError:
                pass

    def forget(*kinds):
        with lock:
            for key in list(cache):
                if key[0] in kinds:
                    cache.pop(key, None)
            for key in list(started):
                if key[0] in kinds:
                    started.pop(key, None)
            for kind in kinds:
                gen[kind] = gen.get(kind, 0) + 1
            dropped = [f for f in ("reclaim", "stale_tools") if f in kinds and disk.pop(f, None) is not None]
            if dropped:
                _save_disk(*dropped)

    def bg(key, fn, disk_field=None):
        kind = key[0]
        with lock:
            g = gen.get(kind, 0)
            if started.get(key) == g:
                return None
            started[key] = g
        def run():
            try:
                val = fn()
            except Exception:
                return
            with lock:
                if gen.get(kind, 0) != g:
                    return
                cache[key] = val
                if disk_field:
                    disk[disk_field] = [list(x) for x in val] if disk_field == "stale_tools" else val
                    _save_disk(disk_field)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t

    def version(e):
        key = ("ver", e, common.engine_model(e))
        if key not in cache:
            cache[key] = upkeep.installed_version(e)
        return cache[key]

    def ciru_ver(m):
        key = ("ver", "ciru_local", m)
        if key not in cache:
            cache[key] = upkeep._local_ciru_ver(m)
        return cache[key]

    def versioned_title(e, m):
        key = ("title", e, m)
        if key not in cache:
            cv = ciru_ver(common.catalog_id(m)) if e == "ciru" and m and common.catalog_id(m) in common.CIRU_LOOM_MODELS else None
            cache[key] = upkeep.versioned_title(e, m, local_ver=cv)
        return cache[key]

    def osmos_weights_file():
        if ("wf", "osmos") not in cache:
            cache[("wf", "osmos")] = common.weights_file("osmos")
        return cache[("wf", "osmos")]

    while True:
        p = common.active() or {}
        upd = common.update_pref()
        eng = p.get("engine")
        sc = common.sidecar_on(eng)
        voice = bool(common.jget(common.EXTRAS, {}).get("voice"))
        streams, par = p.get("streams"), common.jget(common.EXTRAS, {}).get("parallel", "auto")  # streams: ./harness tune's count
        cpre = common.ciru_preset() if common.ciru_preset_switch(eng) else None
        auto_n = benchmarks.auto_parallel(eng, streams)
        multi = bool(eng) and sum(eng in v["engines"] for v in common.catalog().values()) > 1  # loads the model answer: a model row
        own = eng and not multi and eng != common.CUSTOM  # serves its own model: the model answer is not its
        notes = []
        if eng and eng != common.CUSTOM:  # a row stays short (80 columns); the numbers go under the question
            w, tuned = _hw.measured(eng, p.get("model")) or (None, {})
            notes.append(f"{common.ename(eng)}: {benchmarks.speed_line(eng, p.get('model'), tuned, w)}")
        if eng == "osmos" and not _hw.osmos_own() and (osmos_weights_file() != "stock") != (common.weights_pref() == "abliterated"):  # osmos.json = its last start
            notes.append("! osmos runs the other weights until its next start")
        elif own:
            notes.append(f"{common.ename(eng)} runs {_hw.engine_title(eng, p.get('model')).split(' · ', 1)[1]} only; other engines offer other models")
        no_abl = eng in ("halogen", "gufo", "strata", "llamacpp", "maya") and not common.has_abl(eng, common.engine_model(eng)) or eng == "osmos" and _hw.osmos_own() \
            or eng == "ciru" and not common.has_abl(eng, common.engine_model(eng))
        if ("live",) not in cache:
            cache[("live",)] = ({e["engine"]: e["port"] for e in _hw.running_engines()}, _hw.sidecar_up())
        live, tiny = cache[("live",)]
        ours = [e for e in live if common.PROFILES["engines"][e].get("script")]  # vllm, ollama, lmstudio, your own llama-server: not ours to stop
        if ("pins", eng) not in cache:
            cache[("pins", eng)] = upkeep.model_pins(eng)
        rb = next(iter(cache[("pins", eng)].values()), None)
        # Seed engine_update from harness-engine-update.json on first draw; refresh slow probes in background so open stays instant.
        check_upd = bool(eng and upd == "1" and upkeep.upgrader(eng))
        if check_upd and ("newer", eng) not in cache and gen.get("newer", 0) == 0:
            eu = common.jget(common.ENGINE_UPDATE, {})
            if isinstance(eu, dict) and eu.get("engine") == eng and isinstance(eu.get("line"), str):
                cache[("newer", eng)] = eu["line"]
        probes = [
            (("reclaim",), lambda: upkeep.prune_plans(upkeep.ENGINE_REPOS)[1] + sum(x[3] for x in upkeep.weight_plan(upkeep.PRUNE_ENGINES)), "reclaim"),
            (("stale_tools",), lambda: versions.stale(os.path.join(agent_dir, "mcp.json"), cli_only=True), "stale_tools"),
            *((("newer", eng), lambda e=eng: upkeep.engine_update(e), None) for _ in (0,) if check_upd),
        ]
        pending = [t for key, fn, field in probes if (t := bg(key, fn, field)) and key not in cache]
        if pending:
            deadline = time.monotonic() + 0.025  # fast/stubbed probes finish immediately; real slow probes continue in background
            for t in pending:
                rem = deadline - time.monotonic()
                if rem > 0:
                    t.join(rem)
        with lock:
            newer_known = ("newer", eng) in cache
            newer = cache.get(("newer", eng), "") if check_upd else ""
            old = cache.get(("reclaim",), 0)
            stale_tools = cache.get(("stale_tools",), [])
        # model label with installed CIRU package version (e.g. 'Qwen4-35B-A3B, Ciru MASTERCLASS v6.1')
        m_lbl = common.engine_model_label(eng, _hw.menu_model(eng)) if multi else ""
        c_ver = ciru_ver(_hw.menu_model(eng)) if eng == "ciru" and _hw.menu_model(eng).startswith("qwen4") else ""
        if c_ver and c_ver not in m_lbl:
            m_lbl = f"{m_lbl} {c_ver}"
        # running row: compact memory ('66/125 GiB free') + running engine/package version
        run_val = _hw.mem_line(live, tiny, ports=False).replace(" of ", "/")
        for re_eng in live:
            rv = (ciru_ver(common.engine_model(re_eng)) if re_eng == "ciru" and common.engine_model(re_eng).startswith("qwen4") else "") or version(re_eng)
            ename = common.ename(re_eng)
            if rv and f"{ename} " in run_val and f"{ename} {rv}" not in run_val:
                run_val = run_val.replace(f"{ename} ", f"{ename} {rv} ", 1)
        upd_desc = (("update available · never installs" if newer else ("up to date · never installs" if newer_known or not check_upd else "checking… · never installs"))
                    if upd == "1" else "never installs")
        q5k_model = _hw.menu_model("osmos") if eng == "osmos" else ""
        q5k_1214 = q5k_model.startswith("deepseek-1214") or q5k_model in ("mistral-5-flash", "mistral-5-nano-liberated-q1")
        q5k_on = osmos_q5k_dense_on(q5k_model) if q5k_1214 else False
        q5k_desc = ("Q5_K dense overlay (-18.3 GiB, +45-72% decode, 10.3 GB)" if q5k_model == "mistral-5-flash"
                    else "Q5_K dense overlay (fits 32 GB GPU / 30.6 GiB @ 1M, 2.01 GB)" if q5k_model == "mistral-5-nano-liberated-q1"
                    else "Q5_K dense overlay (-0.8 GiB, +7-10% decode, 4.25 GB)")
        q8_m5 = eng == "osmos" and _hw.menu_model("osmos") in ("mistral-5-nano", "mistral-5-nano-liberated")
        q8_on = osmos_q8_dense_on(_hw.menu_model("osmos")) if q8_m5 else False
        may_abl = eng == "maya" and common.maya_supports_ablation(_hw.menu_model("maya"))
        may_abl_on = common.maya_ablation_on(_hw.menu_model("maya")) if may_abl else False
        may_sz = [o["id"].rsplit("-", 1)[-1] for o in common.catalog().get(_hw.menu_model("maya"), {}).get("maya_opts", ())] if eng == "maya" else []
        may_sz = may_sz if len(may_sz) > 1 else []
        # (key, name, value, what it means), grouped under a title row each; Esc or q closes, so there is no done row
        groups = {"what runs": [
            # gufo, Strata, strix-llama.cpp: the model row below names the model
            ("engine", "engine", (f"{common.ename(eng)} {version(eng)}".rstrip() if multi else versioned_title(eng, p["model"])) if eng else "-", "switch engine"),
            *([("model", "model", m_lbl, "switch model")] if multi else []),
            *([("ciru-preset", "preset", cpre, common.CIRU_PRESETS[cpre][4])] if cpre else []),
            # vllm, ollama, lmstudio, a custom endpoint: their weights are not ours; a model without an abliterated build has one
            *([("weights", "weights", common.weights_pref(), "every engine, next start")] if (not eng or eng in common.WEIGHTS_ASK) and not no_abl else []),
            *([("maya-size", "size", common.maya_size_pref() or "auto", f"Maya size ({', '.join(may_sz)}); installs it next start")] if may_sz else []),
            *([("maya-ablate", "ablation", "on" if may_abl_on else "off", "Maya refusal direction; reruns its setup, next start")] if may_abl else []),
            ("running", "running", run_val, "stop" if ours or tiny else "")],
            "extras": [
            ("agent", "agent", "none" if common.no_pi() else "pi", "engine only" if common.no_pi() else "extensions, providers, MCP"),
            ("sidecar", "sidecar", "on" if sc else "off", "ling-tiny, ~8 GiB"),
            ("voice", "voice", "on" if voice else "off", "Lemonade STT/TTS"),
            ("parallel", "parallel", f"auto ({auto_n})" if par == "auto" else "1 (off)" if par == 1 else str(par),
                "subagents at once"),
            ("sandbox", "sandbox", common.jget(common.EXTRAS, {}).get("sandbox", "relaxed"),
                "bash bwrap when tainted"),
            ("taint-gate", "taint-gate", common.jget(common.EXTRAS, {}).get("taint_gate", "contain"),
                "risky calls after web reads"),
            *([("vision", "vision", "on" if common.vision_on() else "off", "image input; off frees ~1 GB, next start")] if eng and common.vision_switch(eng) else []),
            ("update", "update check", "on" if upd == "1" else "off", upd_desc),
            ("share", "bench sharing", "off" if benchmarks.share_pref() == "0" else "ask", "offer to post probe speeds"),
            *([("osmos-budget", "osmos memory", *osmos_budget_row())] if eng == "osmos" else []),
            *([("osmos-q5k-dense", "q5k-dense", "on" if q5k_on else "off", q5k_desc)] if q5k_1214 else []),
            *([("osmos-q8-dense", "q8-dense", "on" if q8_on else "off", "Q8_0 dense overlay (-3.7 GiB, +19% decode, 3.10 GB)")] if q8_m5 else [])],
            "upkeep": [
            *([("upgrade", "upgrade", newer.split(" · ")[0], "restarts, rolls back on failure")] if newer else []),
            *([("upgrade-tools", "upgrade tools", ", ".join(f"{t} {have} → {need}" for t, have, need, _ in stale_tools), "CLI older than tested")] if stale_tools else []),
            *([("rollback", "rollback", f"{common.ename(eng)} {upkeep.pin_label(rb[0])} → {upkeep.pin_label(rb[1])}", "undoes the last upgrade")] if rb else []),
            *([("hints", "sudo hints", "shown", "one-time system tips")] if os.path.exists(hints) else [])],
            "tools": [(k, k, (f"{old / 1e9:.1f} GB" if old else "-") if k == "prune" else cmd,  # reclaim moved onto the prune row
                       f"old versions, unused weights · {common.free_gb(os.path.expanduser('~'))} GB free" if k == "prune" else desc)
                      for k, cmd, desc in common.TOOLS]}
        cells = [c for g in groups.values() for c in g]
        # align column 2 over short values (<=22 chars) so long model/running lines don't push every other row's help off-screen
        w = [max(len(c[1]) for c in cells), max((len(c[2]) for c in cells if c[3] and len(c[2]) <= 22), default=0)]
        running_any = bool(live or tiny)
        cols = shutil.get_terminal_size((80, 24)).columns if sys.stdout.isatty() else 200
        show_desc = cols >= w[0] + w[1] + 20  # individual wide rows clip with '…' in tui.choose instead of hiding all descriptions
        def fmt_row(k, n, v, d, desc):
            pad = " " * max(0, w[1] - len(v)) if desc and d else ""
            val = _paint_val(k, v, old, running_any)
            return f"{n:<{w[0]}}  {val}{pad}" + (f"  {tui.paint('2', d)}" if desc and d else "")
        row = {k: fmt_row(k, n, v, d, show_desc) for k, n, v, d in cells}
        titles = [f"── {t}" for t, g in groups.items() if g]
        options = [o for t, g in groups.items() if g for o in (f"── {t}", *(row[c[0]] for c in g))]
        if status is None and last and last[0] != "running" and row.get(last[0], last[1]) != last[1]:
            status = ("ok", " ".join(next(c for c in cells if c[0] == last[0])[1:3]))  # 'sidecar on': the row's value, not its help
        if sys.stdout.isatty():
            if pause_next and sys.stdin.isatty():
                print("\n" + tui.paint("2", "  press any key to return to config"), end="", flush=True)
                tui.key()
            pause_next = False
            sys.stdout.write("\033[H\033[J")
            sys.stdout.flush()
        else:
            pause_next = False
        if status:
            kind, msg = status
            if kind == "ok":
                print(tui.paint("32", f"✓ {msg}"))
            elif kind == "warn":
                print(tui.paint("33", f"! {msg}"))
            else:
                print(tui.paint("2", f"· {msg}"))
            status = None
        pick = tui.choose("Change which setting?", options, False, esc="done", notes=[*notes[:2], common.next_hint(live)], headers=titles,  # Esc at the top closes quietly
                      start=last and row.get(last[0]))
        if pick == "done":
            return
        k = next(key for key, r in row.items() if r == pick)
        last = (k, row[k])
        if k in {t[0] for t in common.TOOLS} and k != "prune":  # prune stays in-process so Esc means back, like its other rows
            common.run_tool(k)
            if k != "monitor":  # monitor uses alt-screen and restores cleanly on exit
                pause_next = True
        elif k == "running":
            names = [common.ename(e) for e in ours] + (["the ling-tiny sidecar"] if tiny else [])
            if not names:
                status = ("info", "nothing the harness started is running")
            elif tui.ask_yn(f"Stop {', '.join(names)}? frees the GPU memory; a pi session using it loses its engine until ./start.sh", True):
                failed = [common.ename(e) for e in ours if not _h.stop_engine(e, live)]
                _hw.stop_sidecar()
                status = ("warn", f"could not stop {', '.join(failed)}") if failed else ("ok", f"stopped · {_hw.mem_after_stop()}")
                pause_next = bool(failed)  # the redraw would clear the reason stop_engine printed
        elif k == "engine":
            eng, mod = _h.pick_target(_hw.detect(), False, esc=tui.BACK, engine_first=True)  # the row says engine: the engine menu, not the model one
            if eng is tui.BACK:
                continue  # Esc in a submenu: back to "Change which setting?", nothing changed
            _h.install_extensions(eng, verbose=False)
            _h.finish(eng, mod, bool(common.jget(os.path.join(common.AGENT, "harness-tuned.json"), {}).get(_hw.hw_key(eng, mod))))
            forget("newer")  # the update line named the engine before: check the new one
            pause_next = True
        elif k == "model":
            changed = _hw.ask_model(eng, back=True)
            if changed is tui.BACK:
                continue
            if changed:
                switch_now(eng)
                forget("newer")  # halogen's update check depends on the model
                pause_next = True
        elif k == "weights":
            eng = p.get("engine", "halogen")
            changed = _h.ask_weights(eng if eng in common.WEIGHTS_ASK else "halogen", back=True)
            if changed is tui.BACK or not changed or eng not in common.WEIGHTS_ASK:
                continue
            running = {x["engine"]: x for x in _hw.detect()["engines"]}
            if tui.ask_yn(f"{'Restart' if eng in running else 'Start'} {common.ename(eng)} on the {common.weights_pref()} weights now? downloads them first if missing", True):
                others = {k: v for k, v in running.items() if k != eng}
                plan = _h.plan_start(eng, others, ask_start=False)  # download questions before anything stops
                if plan is None or (eng in running and not _h.stop_engine(eng, running)):
                    continue
                _h.start_engine(eng, others, plan)
                pause_next = True
        elif k == "agent":
            was_off = common.no_pi()  # read before open("w") truncates the file
            os.makedirs(common.AGENT, exist_ok=True)
            open(os.path.join(common.AGENT, "harness-agent"), "w").write("pi\n" if was_off else "none\n")
            if was_off:
                _h.install_extensions(p.get("engine", "halogen"), verbose=False, launch=False)  # never start an engine from a toggle
                status = ("ok", "agent pi · ./harness setup finishes the provider setup")
            else:
                status = ("ok", "agent none · pi wiring off (nothing uninstalled; ./start.sh brings the engine up only)")
        elif k == "sidecar":
            os.makedirs(common.AGENT, exist_ok=True)
            open(os.path.join(common.AGENT, "harness-sidecar"), "w").write("0\n" if sc else "1\n")
            if sc:
                _hw.stop_sidecar()
                status = (("ok", "sidecar off, stopped") if not _hw.sidecar_up() else
                          ("warn", "sidecar off saved · stop failed, run ./setup.sh to stop it"))
            else:
                r = common.tool("systemctl", "--user", "start", "ling-tiny.service")
                status = (("ok", "sidecar on, started") if not r.returncode else
                          ("warn", "sidecar on saved · start failed, run ./setup.sh to install it"))
        elif k == "voice":
            st = common.jget(common.EXTRAS, {})
            st["voice"] = not voice
            common.jput(common.EXTRAS, st)
            if voice:
                status = ("ok", "voice off · /speak and /talk stay available")
            else:
                _h.install_extensions((common.active() or {}).get("engine", "halogen"), ["--voice"], verbose=False, launch=False)  # never start an engine from a toggle
                pause_next = True
        elif k == "maya-size":
            cur, cyc = common.maya_size_pref(), ["", *may_sz]  # shortcut: MAYA_SIZE in the environment wins over this saved choice
            new = cyc[(cyc.index(cur) + 1) % len(cyc)] if cur in cyc else ""
            os.makedirs(common.AGENT, exist_ok=True)
            open(common.MAYA_SIZE, "w").write(new + "\n")
            status = ("ok", f"size {new or 'auto'} · next start installs it if missing (./start.sh)")
        elif k == "maya-ablate":
            new_on = not may_abl_on
            old_pref = common.maya_ablation_pref()
            os.makedirs(common.AGENT, exist_ok=True)
            open(common.MAYA_ABLATION, "w").write(("on" if new_on else "off") + "\n")
            if not tui.ask_yn(f"Apply Maya ablation {'on' if new_on else 'off'} now? reruns Maya's setup and restarts it", True):
                status = ("ok", f"ablation {'on' if new_on else 'off'} · applies on next setup/reinstall")
                continue
            running = {x["engine"]: x for x in _hw.detect()["engines"]}
            was = "maya" in running
            others = {k: v for k, v in running.items() if k != "maya"}
            if was and not _h.stop_engine("maya", running):
                if old_pref: open(common.MAYA_ABLATION, "w").write(old_pref + "\n")
                else: os.remove(common.MAYA_ABLATION)
                continue
            env = dict(os.environ, MAYA_REINSTALL="1", MAYA_ABLATION="on" if new_on else "off", MAYA_MODEL=common.engine_model("maya"))
            if subprocess.run(["bash", os.path.join(common.REPO, "scripts", "install-maya.sh"), "--yes"], env=env).returncode:
                if old_pref: open(common.MAYA_ABLATION, "w").write(old_pref + "\n")
                else: os.remove(common.MAYA_ABLATION)
                print("  ! Maya setup failed; ablation unchanged")
                if was:
                    plan = _h.plan_start("maya", others, ask_start=False)
                    if plan is not None: _h.start_engine("maya", others, plan)
                pause_next = True
                continue
            if was:
                plan = _h.plan_start("maya", others, ask_start=False)
                if plan is None or not _h.start_engine("maya", others, plan):
                    print("  ! Maya did not restart; run ./start.sh")
            pause_next = True
        elif k == "vision":
            on = not common.vision_on()
            running = {x["engine"]: x for x in _hw.detect()["engines"]}
            restart = eng in running and tui.ask_yn(f"Restart {common.ename(eng)} now so vision is {'on' if on else 'off'}?", True)
            if on and eng in running and not restart:  # the running server has no vision part: pi must not send it images
                status = ("warn", f"vision stays off · loads with a restart of {common.ename(eng)}")
                continue
            os.makedirs(common.AGENT, exist_ok=True)
            open(common.VISION, "w").write("1\n" if on else "0\n")
            if restart:
                others = {k: v for k, v in running.items() if k != eng}
                plan = _h.plan_start(eng, others, ask_start=False)
                stopped = plan is not None and _h.stop_engine(eng, running)
                if not (stopped and _h.start_engine(eng, others, plan)) and on:
                    open(common.VISION, "w").write("0\n")
                    status = ("warn", "restart failed · vision stays off")
                    if stopped:
                        start_again(eng, others)
                    pause_next = True  # the redraw would clear why
                    continue
                pause_next = True
            mj = os.path.join(common.AGENT, "models.json")  # pi's entry follows, so it never sends screenshots a server cannot read
            m = common.jget(mj, {})
            for x in m.get("providers", {}).get(common.PROFILES["engines"][eng]["provider"], {}).get("models", []):
                if x.get("id") == p.get("model"):
                    x["input"] = ["text", "image"] if on else ["text"]
                    common.jput(mj, m)
        elif k == "ciru-preset":
            ram_gb = _hw.mem_gb(_hw.hardware())
            avail = {n: cfg for n, cfg in common.CIRU_PRESETS.items()
                     if (n != "long-1m" or ram_gb >= 96) and (n != "64gb" or common.engine_model(eng) == "qwen4-q4")}
            opts = [f"{name:<12} {tui.paint('2', cfg[4])}" + (f"  {tui.badge('current')}" if name == cpre else "") for name, cfg in avail.items()]
            got = tui.choose("CIRU preset?", opts, False, esc=tui.BACK,
                             start=next((o for o in opts if o.startswith(f"{cpre} ")), None))
            if got is tui.BACK:
                continue
            chosen = got.split()[0]
            if chosen == cpre:
                continue
            st = common.jget(common.EXTRAS, {})
            prev = st.get("ciru_preset")
            st["ciru_preset"] = chosen
            common.jput(common.EXTRAS, st)
            running = {x["engine"]: x for x in _hw.detect()["engines"]}
            if eng in running and tui.ask_yn(f"Restart {common.ename(eng)} now for preset {chosen}?", True):
                others = {x: v for x, v in running.items() if x != eng}
                plan = _h.plan_start(eng, others, ask_start=False)
                stopped = plan is not None and _h.stop_engine(eng, running)
                if stopped and _h.start_engine(eng, others, plan):
                    _, tuned = _hw.measured(eng, p.get("model")) or (None, {})
                    _h.apply(eng, p.get("model"), tuned)
                    pause_next = True
                else:
                    st = common.jget(common.EXTRAS, {})  # the restart took a while: put back only the preset
                    if prev is None: st.pop("ciru_preset", None)
                    else: st["ciru_preset"] = prev
                    common.jput(common.EXTRAS, st)
                    status = ("warn", "restart failed · preset unchanged")
                    if stopped:
                        start_again(eng, others)
                    pause_next = True
        elif k == "parallel":
            hint = (f"CIRU preset {cpre} defaults auto to {auto_n}" if cpre else
                    f"{common.ename(eng)} measured {streams} stream{'s' if streams != 1 else ''}; auto leaves one to this session"
                    if type(streams) is int and streams >= 1 and eng else "unprobed (./harness tune measures your engine); auto uses 4")
            cur_par = f"auto ({auto_n})" if par == "auto" else "1 (off)" if par == 1 else str(par)
            raw_opts = [f"auto ({auto_n})", "1 (off)", *map(str, range(2, 9))]
            opts = [f"{o:<10} {tui.badge('current')}" if o == cur_par else o for o in raw_opts]
            got = tui.choose(f"Subagents at once? {hint}", opts, False, esc=tui.BACK,
                             start=next((o for o in opts if o.startswith(cur_par)), None))
            if got is tui.BACK:
                continue
            st = common.jget(common.EXTRAS, {})
            st["parallel"] = "auto" if got.startswith("auto") else int(got.split()[0])
            common.jput(common.EXTRAS, st)
        elif k == "sandbox":
            cur_sb = common.jget(common.EXTRAS, {}).get("sandbox", "relaxed")
            sb_rows = [
                ("relaxed", "(default) RO root + hidden secrets, keeps net & GPU"),
                ("tainted", "strict: also drops network (--unshare-net) when tainted"),
                ("always", "RO root on every command, strict when tainted"),
                ("off", "disable bwrap sandbox"),
            ]
            opts = [f"{n:<9}{tui.paint('2', d)}" + (f"  {tui.badge('current')}" if n == cur_sb else "") for n, d in sb_rows]
            got = tui.choose("Bash sandbox (taint-gate bwrap, takes effect immediately)?", opts, False, esc=tui.BACK,
                             start=next((o for o in opts if o.startswith(cur_sb + " ")), None))
            if got is tui.BACK:
                continue
            st = common.jget(common.EXTRAS, {})
            st["sandbox"] = got.split()[0]
            common.jput(common.EXTRAS, st)
        elif k == "taint-gate":
            cur_tg = common.jget(common.EXTRAS, {}).get("taint_gate", "contain")
            tg_rows = [
                ("contain", "(default) no prompts: run in a strict jail (RO, no net, clean env); asks if bwrap is missing"),
                ("ask", "prompt for every risky call"),
                ("off", "disable taint-gate (no prompts, no tainting)"),
            ]
            opts = [f"{n:<9}{tui.paint('2', d)}" + (f"  {tui.badge('current')}" if n == cur_tg else "") for n, d in tg_rows]
            got = tui.choose("Risky calls after outside content (takes effect immediately)?", opts, False, esc=tui.BACK,
                             start=next((o for o in opts if o.startswith(cur_tg + " ")), None))
            if got is tui.BACK:
                continue
            st = common.jget(common.EXTRAS, {})
            st["taint_gate"] = got.split()[0]
            common.jput(common.EXTRAS, st)
        elif k == "osmos-budget":
            remember = osmos_budget_mode() == "remember"
            tight = osmos_fill_preset() == "tight"
            got = tui.choose("osmos memory? takes effect on next start", [
                f"sizing    {tui.paint('36', 'reuse last sizing' if remember else 'size every start')}  "
                + tui.paint("2", f"→ {'size every start (~3 min)' if remember else 'reuse last sizing'}"),
                f"headroom  {tui.paint('36', 'tight (4 GiB free)' if tight else 'default (8 GiB free)')}  "
                + tui.paint("2", f"→ {'default (8 GiB, desktop headroom)' if tight else 'tight (4 GiB, ~+6% decode; +6 GiB w/ sidecar)'}"),
            ], False, esc=tui.BACK)
            if got is tui.BACK:
                continue
            if got.startswith("sizing"):
                os.makedirs(common.AGENT, exist_ok=True)
                open(common.OSMOS_BUDGET_MODE, "w").write("auto\n" if remember else "remember\n")
                status = ("ok", "osmos sizes its memory on every start (~3 min, adapts to what else runs)" if remember else
                          "osmos reuses the last sized memory when as much is free (one build; sizes again when less is)")
            else:
                st = common.jget(common.EXTRAS, {})
                st["osmos_fill"] = "default" if tight else "tight"
                common.jput(common.EXTRAS, st)
                status = ("ok", "osmos keeps 8 GiB RAM free (+6 GiB with sidecar) on next start" if tight else
                          "osmos keeps 4 GiB RAM free (+6 GiB with sidecar) on next start · close heavy apps before starting")
        elif k == "osmos-q5k-dense":
            st = common.jget(common.EXTRAS, {})
            new_on = not q5k_on
            st["osmos_q5k_dense"] = new_on
            common.jput(common.EXTRAS, st)
            if new_on:
                have = upkeep.engine_have("osmos")
                min_v, sz = (("0.32.1", "10.3 GB") if q5k_model == "mistral-5-flash"
                             else ("0.35.0", "2.01 GB") if q5k_model == "mistral-5-nano-liberated-q1"
                             else ("0.30.2", "4.25 GB"))
                need_note = f" (needs osmos {min_v}+, you have {have or '?'})" if (upkeep._ver(have) or ("v", ())) < upkeep._ver(min_v) else ""
                status = ("ok", f"q5k-dense on · next start (fetches {sz} patch once){need_note}")
            else:
                stock_lbl = "lossless BF16 dense weights" if q5k_model.startswith("mistral-5-") else "stock Q8/Q6 dense weights"
                status = ("ok", f"q5k-dense off · {stock_lbl} on next start")
        elif k == "osmos-q8-dense":
            st = common.jget(common.EXTRAS, {})
            new_on = not q8_on
            st["osmos_q8_dense"] = new_on
            common.jput(common.EXTRAS, st)
            if new_on:
                have = upkeep.engine_have("osmos")
                min_v = "0.35.0" if _hw.menu_model("osmos") == "mistral-5-nano-liberated" else "0.32.0"
                need_note = f" (needs osmos {min_v}+, you have {have or '?'})" if (upkeep._ver(have) or ("v", ())) < upkeep._ver(min_v) else ""
                status = ("ok", f"q8-dense on · next start (fetches 3.10 GB patch once){need_note}")
            else:
                status = ("ok", "q8-dense off · lossless BF16 dense weights on next start")
        elif k == "update":
            os.makedirs(common.AGENT, exist_ok=True)
            open(common.UPDATE_PREF, "w").write("0\n" if upd == "1" else "1\n")
            if upd != "1":
                forget("newer")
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
            forget("newer")
            pause_next = True
        elif k == "upgrade-tools":
            subprocess.run(["bash", os.path.join(common.REPO, "scripts", "install-tools.sh")])
            mcp_json = os.path.join(common.AGENT, "mcp.json")
            if os.path.isfile(mcp_json):
                subprocess.run([sys.executable, os.path.join(common.REPO, "setup", "mcp.py"), "migrate", mcp_json])
            forget("stale_tools")
            pause_next = True
        elif k == "rollback":
            _h.rollback_engine(eng)
            forget("newer")
            pause_next = True
        elif k == "prune":
            upkeep.prune(upkeep.PRUNE_ENGINES)
            pause_next = True
        elif k == "hints" and os.path.exists(hints):
            os.remove(hints)
            status = ("ok", "sudo hints reset · will show on the next ./setup.sh run")
        if k in ("engine", "model", "upgrade", "rollback"):
            forget("ver", "title", "pins", "live", "reclaim", "wf")
        elif k in ("weights", "maya-ablate"):
            forget("ver", "title", "pins", "live", "reclaim", "wf")
        elif k in ("running", "sidecar", "vision", "ciru-preset"):
            forget("live", "reclaim")
        elif k in ("osmos-q5k-dense", "osmos-q8-dense"):
            forget("reclaim", "wf")
        elif k == "prune":
            forget("reclaim")
        # tools change none of the cached probes (versions, pins, running engines, reclaim): keep the cache so the
        # menu redraws at once when monitor/tune/bench/status/doctor returns
