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
import json, os, re, shutil, subprocess, sys, textwrap, time, urllib.parse, urllib.request, uuid, hashlib, glob
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import apiproxy
import entries
import jsonio
import strata_doctor

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENT = os.environ.get("PI_CODING_AGENT_DIR") or os.path.join(os.environ.get("PI_HOME", os.path.expanduser("~/.pi")), "agent")
PROFILES = json.load(open(os.path.join(REPO, "config", "profiles.json")))
LOGDIR = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "local-ai-harness")  # not /tmp: a planted symlink there would be followed
STRATA_DATA = os.path.join(LOGDIR, "strata-data")  # Strata's Docker /data: packs, settings, the API key


def strata_key():
    """The bearer token Strata's Docker image serves with (docs/DOCKER.md: always a key); server/start-strata.sh drops it in the volume."""
    try:
        return open(os.path.join(os.environ.get("STRATA_DATA") or STRATA_DATA, "harness-key")).read().strip() or None
    except OSError:
        return None


def engine_key(engine):
    """The token an engine wants, or None when it serves without one."""
    return strata_key() if engine == "strata" else None
MODEL_DIRS = ["~/models", "~/.cache/huggingface/hub", "/models", "~/llm"]
TUNE_BUDGET_S = 120


def jget(path, default=None):
    """The parsed file, or default when it is missing. A file that exists but is not JSON stops the run: the
    callers read-modify-write, and falling back to the default would overwrite the user's file with only our keys."""
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except ValueError as e:
        sys.exit(f"! {path} is not valid JSON ({e}); fix or remove it, then re-run. Nothing was changed.")
    except OSError as e:  # unreadable is not missing: the default would be written over the user's file
        sys.exit(f"! cannot read {path} ({e}); fix its owner/permissions, then re-run. Nothing was changed.")


def jput(path, obj):
    jsonio.put(path, obj)  # temp + rename: a crash mid-write must not leave a truncated config


def tool(name, *a, timeout=None):
    """Run docker / systemctl / pkill, system tools a supported box may not have (Ollama, vLLM, LM Studio and osmos run
    without docker): exit 127 and no output there, where a bare run raised FileNotFoundError out of ./harness status/up."""
    return subprocess.run([name, *a], capture_output=True, text=True, timeout=timeout) if shutil.which(name) else subprocess.CompletedProcess((), 127, "", "")


def http(url, body=None, timeout=3, key=None):
    if not key:  # Strata in Docker serves only with its key: every probe of a local engine port has to carry it
        u = urllib.parse.urlsplit(url)
        if u.hostname in ("127.0.0.1", "localhost"):
            key = next(filter(None, (engine_key(e) for e, p in PROFILES["engines"].items() if u.port == p["port"])), None)
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})}  # key: a custom endpoint's
    return urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode() if body else None, headers=headers), timeout=timeout)


# ---------- detect ----------
def hardware():
    mem = 0
    try:
        mem = int(re.search(r"MemTotal:\s+(\d+)", open("/proc/meminfo").read()).group(1)) // 1048576
    except Exception:
        pass
    gpu = "none"
    if shutil.which("nvidia-smi"):
        gpu = "nvidia"
    elif os.path.exists("/dev/kfd"):
        gpu = "amd"
    elif sys.platform == "darwin":
        gpu = "apple"
    return {"cpus": os.cpu_count(), "ram_gb": mem, "gpu": gpu, "npu": bool(glob.glob("/dev/accel/accel*"))}


# ---------- recommend: hardware -> engine, weights quant, context ----------
PICK = os.path.join(AGENT, "harness-pick.json")    # accepted recommendation: {engine, quant, ctx}; start_engine passes ctx as GUFO_CTX
MODEL_FILE = os.path.join(AGENT, "harness-model")  # catalog id; the gufo and Strata launchers read it
DEFAULT_MODEL = "flash-next"
ABLITERATED = (DEFAULT_MODEL, "qwen38-27b", "qwen38-27b-q8")  # models with an abliterated build the launchers load (27B: huihui-ai's)
QUANT_FILE = os.path.join(AGENT, "harness-quant")  # stock quant gufo loads; server/start-gufo-flashnext.sh reads it
DEFAULT_QUANT = "UD-Q4_K_XL"


def capacity():
    """What hardware() leaves out. fast_gb: memory the GPU reads at full speed (NVIDIA VRAM; AMD VRAM+GTT, the whole
    shared pool on an APU; Apple unified RAM). Best effort: a failed probe gives 0/"" and the recommendation says so."""
    h = hardware()
    name, vram, fast = "", 0, float(h["ram_gb"])
    try:
        if h["gpu"] == "nvidia":
            rows = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.splitlines()
            name = rows[0].rpartition(",")[0].strip()
            vram = sum((int(r.rpartition(",")[2]) + 512) // 1024 for r in rows)  # every card; a "24 GB" card reports 24564 MiB
            fast = float(vram)
        elif h["gpu"] == "amd":
            pools = [sum(int(open(f"{c}/mem_info_{k}_total").read()) for k in ("vram", "gtt")) / 2**30 for c in glob.glob("/sys/class/drm/card[0-9]/device") if os.path.exists(f"{c}/mem_info_gtt_total")]
            fast = max(pools) if pools else 0.0
            vram = max([int(open(f).read()) / 2**30 for f in glob.glob("/sys/class/drm/card[0-9]/device/mem_info_vram_total")] or [0])
            try:  # pciutils is not installed everywhere; the name is a label, the sizes above do not need it
                lines = [l for l in subprocess.run(["lspci"], capture_output=True, text=True).stdout.splitlines() if re.search(r"VGA|Display|3D", l) and "AMD" in l]
                name = re.sub(r"\s*(\[[^\]]*\]|\(rev [^)]*\))", "", lines[0].split("[AMD/ATI]", 1)[-1].split(": ", 1)[-1]).strip() if lines else ""
            except OSError:
                name = ""
            # Strix Halo is gfx1151 (KFD gfx_target_version 110501): recognised from the kernel even without lspci or a new enough pci.ids
            if "Strix Halo" not in name and any("gfx_target_version 110501" in open(p).read() for p in glob.glob("/sys/class/kfd/kfd/topology/nodes/*/properties")):
                name = "Strix Halo"
            name = name or "AMD GPU"
    except Exception:
        pass
    d = os.environ.get("ENGINE_DIR") or next((p for p in map(os.path.expanduser, ("~/LLMBench/models", "~/models")) if os.path.isdir(p)), os.path.expanduser("~/models"))
    while d != os.path.dirname(d) and not os.path.isdir(d):
        d = os.path.dirname(d)
    return {"gpu_name": name, "vram_gb": round(vram, 1), "fast_gb": round(fast, 1), "disk_free_gb": shutil.disk_usage(d).free // 2**30}


def ename(e):
    """What menus and messages call an engine (profiles.json name: llamacpp is strix-llama.cpp); the id stays what files and pi use."""
    return PROFILES["engines"].get(e or "", {}).get("name", e)


def catalog():
    """{id: entry} of the models the wizard can set up (profiles.json "catalog", minus its _doc)."""
    return {k: v for k, v in PROFILES["catalog"].items() if not k.startswith("_")}


def model_pref():
    try:
        return open(MODEL_FILE).read().strip() or DEFAULT_MODEL
    except OSError:
        return DEFAULT_MODEL


def osmos_own():
    """osmos serves another catalog pack than DeepSeek's (Inkling 2 Mini, Flash-Next; server/start-osmos.sh reads the same
    saved answer): stock weights only."""
    return menu_model("osmos") != "deepseek"


def engine_model(engine):
    """The model the saved answer means for this engine: the answer when this engine can load it, else the engine's own
    default (profiles.json engines.<e>.model: CIRU's Inkling 2 Mini) or the one model it loads, else Flash-Next."""
    m = model_pref()
    only = [k for k, v in catalog().items() if engine in v.get("engines", ())]
    return m if engine in catalog().get(m, {}).get("engines", ()) else \
        PROFILES["engines"].get(engine, {}).get("model") or (only[0] if len(only) == 1 else DEFAULT_MODEL)


def ctx_for_spare(spare):
    """Context the spare memory (GB left after weights and extras) buys, or None when it is under the smallest tier."""
    return next((t["ctx"] for t in PROFILES["recommend"]["ctx_tiers"] if spare >= t["spare_gb"]), None)


def gufo_ctx(quant, cap):
    """Context a gufo launch on this hardware gets for a stock quant: the same table as recommend(). The smallest tier when
    even that does not fit (the launch then fails loudly rather than being refused here); the model maximum when the quant is unknown."""
    q = next((q for q in PROFILES["recommend"]["quants"] if q["name"] == quant), None)
    tiers = PROFILES["recommend"]["ctx_tiers"]
    if not q or not cap["fast_gb"]:
        return tiers[0]["ctx"]
    return ctx_for_spare(cap["fast_gb"] - q["gib"] - PROFILES["recommend"]["extras_gb"]) or tiers[-1]["ctx"]


def recommend(hw, cap):
    """-> {engine|None, model, quant, ctx, kv, tested, download_gb, why}. Table in config/profiles.json ("recommend" and
    "catalog"). Flash-Next on a 128 GB Strix Halo or 128 GB+ of VRAM, Inkling 2 Mini below that (CIRU on a Strix Halo,
    Strata elsewhere). Only halogen on a Strix Halo with ~124 GB follows a measurement; the rest is arithmetic on published
    shard sizes or Strata's own docs and says tested=False. Context is a heuristic on spare memory (KV size per token is
    unmeasured). gufo and CIRU target Strix Halo (gfx1151) only; every other AMD/NVIDIA box goes to Strata."""
    R = PROFILES["recommend"]
    fast, ram, vram = cap["fast_gb"], hw["ram_gb"], cap["vram_gb"]
    out = lambda **kw: {"engine": None, "model": None, "quant": None, "ctx": None, "kv": None, "tested": False, "download_gb": 0, **kw}
    none = lambda why: out(why=why)
    strix = "Strix Halo" in cap.get("gpu_name", "")
    if hw["gpu"] == "amd" and strix:
        if ram >= R["halogen_min_ram_gb"]:  # a 128 GB box (it reports ~121 GB): Flash-Next
            if hw["npu"]:
                return out(engine="halogen", model=DEFAULT_MODEL, tested=True, download_gb=R["halogen_download_gb"],
                           why=f"AMD NPU + GPU with {ram} GB shared memory: halogen runs the whole model and the NPU guard/triage/dedup tools (its launcher sets context and KV slots)")
            for q in R["quants"]:
                spare = fast - q["gib"] - R["extras_gb"]
                ctx = ctx_for_spare(spare)
                if ctx:
                    return out(engine="gufo", model=DEFAULT_MODEL, quant=q["name"], ctx=ctx, download_gb=int(q["gib"]) + R["extras_gb"] + 1,
                               why=f"Strix Halo, {fast:.0f} GB addressable: {q['name']} ({q['gib']} GiB) leaves {spare:.0f} GB for context -> {ctx} tokens (gufo has no KV-cache flag)")
        fit = ciru_fit(cap)
        if fit:
            return out(engine="ciru", model="inkling2-mini", ctx=fit[0], kv=f"{fit[1] // 1024} GiB", download_gb=R["ciru"]["download_gb"],
                       why=f"Strix Halo, {fast:.0f} GB addressable: Inkling 2 Mini on CIRU, the fastest engine for it here; the KV pool is sized to what is left")
        cat = catalog()
        if ram >= cat["inkling2-mini"]["ram_gb"]:
            return out(engine="strata", model="inkling2-mini", download_gb=cat["inkling2-mini"]["download_gb"],
                       why=f"Strix Halo, {fast:.0f} GB addressable: too little for CIRU, so Inkling 2 Mini on Strata (19.4 GB pack, 128K context)")
        return none(f"Strix Halo with {ram} GB RAM: under the {cat['inkling2-mini']['ram_gb']} GB Inkling 2 Mini needs")
    if hw["gpu"] in ("amd", "nvidia"):
        cat = catalog()
        # Strata does not state a VRAM minimum; the smallest card its published speeds list is 12 GB. Say so, do not refuse (0 = probe failed)
        small = f" Only {vram:g} GB VRAM: Strata's published speeds start at {R['strata_listed_vram_gb']} GB cards, so expect it to be slow." if 0 < vram < R["strata_listed_vram_gb"] else ""
        if weights_pref() == "abliterated":  # only the Unsloth-layout Flash-Next has an abliterated build
            if ram + vram < R["strata_min_gb"]:
                return none(f"{vram} GB VRAM + {ram} GB RAM: Strata's UD-Q4_K_XL (the abliterated weights) needs ~{R['strata_min_gb']} GB of RAM and VRAM together to keep every expert in memory (Strata's figure)")
            return out(engine="strata", model=DEFAULT_MODEL, download_gb=quant_gb(DEFAULT_QUANT),
                       why=f"{vram} GB VRAM + {ram} GB RAM: Strata runs the abliterated Flash-Next you chose (UD-Q4_K_XL layout).{small}")
        order = R["strata_order"] if vram >= R["flash_next_min_vram_gb"] else R["inkling_order"]
        for mid in order:  # the biggest pack whose RAM need (experts + ~10 GB, Strata's rule) fits
            if ram >= cat[mid]["ram_gb"]:
                return out(engine="strata", model=mid, download_gb=cat[mid]["download_gb"],
                           why=f"{vram} GB VRAM + {ram} GB RAM: {cat[mid]['label'].split(' (')[0]} needs ~{cat[mid]['ram_gb']} GB RAM; Strata keeps what does not fit the card in RAM (and runs on Windows and Mac too).{small}")
        return none(f"{ram} GB RAM is under the {cat[order[-1]]['ram_gb']} GB the smallest pack needs")
    return none(f"no supported GPU path on this box (gpu={hw['gpu']}); run Strata natively there and point pi at it: ./setup.sh --strata <url>")


def ciru_fit(cap):
    """(context, KV MiB) CIRU gets on this box's GPU-addressable memory, or None when its KV pool would be under kv_min_gib.
    shortcut: below the measured 1M / 48 GiB launch this is arithmetic (profiles.json recommend.ciru); measure a 64 GB box."""
    c = PROFILES["recommend"]["ciru"]
    kv = min(c["kv_max_gib"], int(cap["fast_gb"] - c["base_gib"] - c["headroom_gib"]))
    if kv < c["kv_min_gib"]:
        return None
    return min(1048576, kv * c["tokens_per_kv_gib"] // 65536 * 65536), kv * 1024


def serves_other(engine, running):
    """gufo is up on another model than the saved answer (its served names are ours: qwen3.8-27b-q8 -> qwen38-27b-q8).
    Only gufo: Strata's served ids are not ours to map."""
    served = running.get(engine, {}).get("models") or []
    return engine == "gufo" and bool(served) and catalog_id(served[0]) != engine_model(engine)


def best_engine(route, hw):
    """First engine of a profiles.json route this box can run: -> {engine, why, ...} or None."""
    ok = lambda e: (e.get("needs") != "npu" or (hw["npu"] and hw["ram_gb"] >= PROFILES["recommend"]["halogen_min_ram_gb"])) and hw["ram_gb"] >= e.get("min_ram_gb", 0)
    return next((e for e in route["engines"] if ok(e)), None)


ENGINE_MENU = object()  # ask_route's last row: the user wants the engine menu instead


def ask_route(esc=None):
    """Strix Halo: ask which MODEL to run and pick its best engine (profiles.json \"routes\"). Saves the model answer.
    -> (engine, model), None when the box is not a Strix Halo / there is no terminal, ENGINE_MENU when the user wants
    the engine instead, or esc (BACK) for Esc. Esc in the quant menu comes back here."""
    if not sys.stdin.isatty() or "Strix Halo" not in capacity().get("gpu_name", ""):
        return None
    hw, routes = hardware(), {k: v for k, v in PROFILES["routes"].items() if not k.startswith("_")}
    if hw["ram_gb"] < PROFILES["recommend"]["halogen_min_ram_gb"]:  # under 128 GB: Inkling 2 Mini is the recommendation (recommend())
        routes = {k: routes[k] for k in sorted(routes, key=lambda k: k != "inkling2")}
        # shortcut: the Inkling row still offers CIRU when ciru_fit() says no (a small GTT pool); add the fit to best_engine if that happens
    other = "Pick an engine instead"
    cur = (active() or {}).get("engine")
    runs = lambda k: cur and menu_model(cur).startswith(routes[k]["model"] or "")  # noqa: E731
    stay = {}  # route -> (your engine's entry, the fastest one): the model you run stays on your engine
    for k, r in routes.items():
        mine, best = next((e for e in r["engines"] if e["engine"] == cur), None), best_engine(r, hw)
        if runs(k) and mine and best and mine is not best:
            stay[k] = (mine, best)
    rows = [(k, b, route_speed(b, r["model"])) for k, r in routes.items() for b in [stay[k][0] if k in stay else best_engine(r, hw)] if b]
    w = [max(len(c) for c in col) for col in zip(*[(routes[k]["label"].split(" (")[0], routes[k].get("short", ""), ename(b["engine"]), s) for k, b, s in rows])]
    is_cur = lambda k, b: b["engine"] == cur and runs(k)  # noqa: E731
    # routes are in preference order: the first row is the recommendation
    build = lambda rec: {(f"{routes[k]['label'].split(' (')[0]:<{w[0]}}  {routes[k].get('short', ''):<{w[1]}}  {ename(b['engine']):<{w[2]}}  {s:<{w[3]}}  "  # noqa: E731
                          + ", ".join(t for t, on in (("current", is_cur(k, b)), ("recommended", rec and i == 0)) if on)).rstrip(): (k, b)
                         for i, (k, b, s) in enumerate(rows)}
    labels, first = build(True), ""
    if not fits([*labels]):  # an 80-column window: the tag moves to the detail line
        labels, first = build(False), "first = recommended; "
    notes = [f"{first}each on its fastest engine; t/s: {weights_pref()} weights" + (", ~ = published" if any(s.startswith("~") for *_, s in rows) else "")]
    notes += [f"{routes[k]['label'].split(' (')[0]} stays on {ename(cur)}, your engine; {ename(b['engine'])} runs it faster ({route_speed(b, routes[k]['model'])})"
              for k, (_, b) in stay.items()]
    while True:
        pick = choose("Which model do you want to run?", [*labels, other], False, esc, notes)
        if pick is BACK:
            return BACK
        if pick == other:
            return ENGINE_MENU
        k, b = labels[pick]
        model = b.get("model", routes[k]["model"])  # an engine can run its own build of the route's model (osmos's Flash-Next pack)
        if model:
            model = ask_variant(model, b["engine"], BACK)
            if model is BACK:
                continue
        return b["engine"], model


def ask_variant(model, engine, esc=None):
    """A route's model has quants the engine loads as their own catalog ids (qwen38-27b, qwen38-27b-q8): ask which, the saved
    one first, and save it. One variant: keep a saved quant of the same family (flash-next-iq3_s) or save the route's model."""
    cat, cur = catalog(), model_pref()
    ids = [m for m in cat if (m == model or m.startswith(model + "-")) and engine in cat[m]["engines"]]
    if len(ids) > 1:
        ids.sort(key=lambda m: m != cur)
        pick, note = model_rows(ids, engine, cur, lambda m: model_name(m).partition(", ")[2] or model_name(m))  # the quant: the family is in the question
        choice = choose(f"Which {routes_label(model)} for {ename(engine)}?", list(pick), False, esc, note)
        if choice is BACK:
            return BACK
        model = pick[choice]
    elif cur.startswith(model):
        return model
    if model != cur:
        os.makedirs(AGENT, exist_ok=True)
        open(MODEL_FILE, "w").write(model + "\n")
    return model


def model_rows(ids, engine, cur, name=None, groups=None):
    """-> ({row: catalog id}, notes) for a model menu on engine: name, download, RAM (Strata's figure, so Strata only), the
    catalog's tag for this engine, t/s and 'current', in aligned columns. Empty columns are left out.
    groups: {id: its quants}, a row per model: download and RAM span the quants, 'current' if any of them is."""
    cat, name, groups = catalog(), name or model_name, groups or {}
    dl = lambda m: (PROFILES["recommend"]["halogen_download_gb"] if m == DEFAULT_MODEL else cat[m].get("halogen_gb")) if engine == "halogen" else \
        cat[m].get("download_gb") or (quant_gb(DEFAULT_QUANT) if m == DEFAULT_MODEL else None)  # noqa: E731
    ram = lambda m: (cat[m].get("ram_gb") or (PROFILES["recommend"]["strata_min_gb"] if m == DEFAULT_MODEL else None)) if engine == "strata" else None  # noqa: E731

    def span(f, m, unit):
        v = sorted({f(x) for x in groups.get(m, [m])} - {None})
        return f"~{v[0]}" + f"-{v[-1]}" * (len(v) > 1) + unit if v else ""
    rows = [[name(m), span(dl, m, " GB"), span(ram, m, " GB RAM"), cat[m].get("tags", {}).get(engine, ""), model_speed(engine, m),
             "current" * (cur in groups.get(m, [m]))] for m in ids]
    w = [max(len(r[i]) for r in rows) for i in range(6)]
    pub = any(r[4].startswith("~") for r in rows)
    build = lambda n: {"  ".join(f"{c:<{w[i]}}" for i, c in enumerate(r[:n]) if w[i]).rstrip(): m for r, m in zip(rows, ids)}  # noqa: E731
    first = ""
    if not fits(list(build(6))):  # an 80-column window: the tag moves to a note, as in the model menu
        w[5], first = 0, "first = current; " * (cur in ids)
    rows = build(6)
    note = first + "GB = download" + ("; RAM = Strata's figure (Flash-Next: RAM+VRAM)" if engine == "strata" else "") if any(w[1:3]) else ""
    speed = f"t/s = decode measured here with your {weights_pref()} weights" + (", ~ = published" if pub else "") if w[4] else ""
    return rows, [n for n in (note, speed) if n]


def routes_label(model):
    return next((r["label"].split(" (")[0] for k, r in PROFILES["routes"].items() if not k.startswith("_") and r.get("model") == model), model)


def route_speed(b, model):
    """Decode speed for a model menu row: this box's ./harness tune result for the saved variant and weights, else the published one with ~."""
    model = b.get("model", model)
    if model and model_pref().startswith(model):  # the saved variant (27B Q8), not the route's first one
        model = model_pref()
    return decode_text(b["engine"], model) or published(b["why"])


def published(why):
    """'~65 t/s' from a profiles.json route's why ('65 t/s decode, ...'), '' when it names no speed."""
    m = re.search(r"~?[\d.]+(?:-[\d.]+)? t/s", why or "")
    return "~" + m.group().lstrip("~") if m else ""


def model_speed(engine, m):
    """A model menu row's t/s: measured here, else the route's published figure for exactly this model on engine, else ''."""
    why = next((e.get("why") for k, r in PROFILES["routes"].items() if not k.startswith("_")
                for e in r["engines"] if e["engine"] == engine and e.get("model", r.get("model")) == m), None)
    return decode_text(engine, m) or published(why)


def tps(v):
    """Every measured speed the menus show: one decimal, so 35.0 and 70.4 line up."""
    return f"{float(v):.1f} t/s"


def measured(engine, model):
    """-> (weights, newest ./harness tune result) for engine running model (a catalog or served id), the weights you run
    first; None when nothing was measured."""
    got = speeds(engine, model)
    w = next((x for x in (weights_pref(), "stock") if x in got), next(iter(got), None))
    return None if w is None else (w, got[w])


def decode_text(engine, model):
    """'35 t/s' measured here, the weights named only when they are not the ones you run ('60 t/s stock'); '' when unmeasured."""
    m = measured(engine, model)
    return tps(m[1]["decode_tps"]) + (f" {m[0]}" if m[0] in WEIGHTS_LABELS and m[0] != weights_pref() else "") if m else ""


def describe(rec, cap):
    gpu = f"{cap['gpu_name'] or 'no GPU'}, {cap['fast_gb']:g} GB GPU-addressable, {cap['disk_free_gb']} GB disk free"
    if not rec["engine"]:
        return [f"hardware: {gpu}", f"recommended: nothing - {rec['why']}"]
    label = catalog().get(rec["model"], {}).get("label") if rec["model"] and rec["model"] != DEFAULT_MODEL else None
    out = [f"hardware: {gpu}",
           f"recommended: {ename(rec['engine'])}" + (f", model {label}" if label else "") + (f", weights {rec['quant']}" if rec["quant"] else "") + (f", context {rec['ctx']}" if rec["ctx"] else "") + (f", {rec['kv']} KV cache" if rec["kv"] else "")
           + ("" if rec["tested"] else "  (untested on this class of hardware)"), f"  why: {rec['why']}"]
    if rec["download_gb"] and cap["disk_free_gb"] < rec["download_gb"] + 5:
        out.append(f"  ! a fresh download is ~{rec['download_gb']} GB, only {cap['disk_free_gb']} GB free (fine if the weights are already on disk)")
    return out


def quant_gb(name):
    """Download size in GB for a stock quant: shards + MTP head + projector. None for an unknown quant."""
    q = next((q for q in PROFILES["recommend"]["quants"] if q["name"] == name), None)
    return q and int(q["gib"]) + PROFILES["recommend"]["extras_gb"] + 1


def saved_quant(engine="gufo"):
    """The stock quant the engine loads: Strata only knows the default; gufo follows the saved hardware pick."""
    try:
        q = open(QUANT_FILE).read().strip()
    except OSError:
        q = ""
    return q if engine == "gufo" and quant_gb(q) else DEFAULT_QUANT


def offer_recommendation(eng):
    """Right after the engine pick: when it is the recommended one, offer its model, quant and context and save the
    answer. Never changes the engine and never asks twice for the same settings. -> True when the user accepted
    (the model question is then already answered)."""
    if not sys.stdin.isatty():
        return False
    rec = recommend(hardware(), capacity())
    if rec["engine"] != eng or eng not in ("gufo", "strata"):  # halogen sizes itself
        return False
    want = {"engine": eng, "model": rec["model"], "quant": rec["quant"], "ctx": rec["ctx"]}
    if jget(PICK, None) == want and engine_model(eng) == rec["model"] and (eng != "gufo" or saved_quant() == rec["quant"]):
        return True
    what = catalog()[rec["model"]]["label"] + (f", {rec['quant']}" if rec["quant"] else "") + (f", context {rec['ctx']}" if rec["ctx"] else "")
    if not ask_yn(f"Use the recommended settings? {what}", True, [rec["why"]]):
        return False
    os.makedirs(AGENT, exist_ok=True)
    open(MODEL_FILE, "w").write(rec["model"] + "\n")
    if eng == "gufo" and rec["quant"]:
        open(QUANT_FILE, "w").write(rec["quant"] + "\n")
    jput(PICK, want)
    return True


def ask_model(engine, back=False):
    """Which model the engine loads, when it can load more than one; current answer first. -> True if it changed, or BACK."""
    cat = catalog()
    ids = [m for m in cat if engine in cat[m]["engines"]]
    if len(ids) < 2 or not sys.stdin.isatty():
        return False
    cur = menu_model(engine)
    # a row per model, then its quants: 'Qwen3.6-35B-A3B, Q8_0' is family 'Qwen3.6-35B-A3B', quant 'Q8_0'
    fam = lambda m: model_name(m).partition(", ")[0]  # noqa: E731
    fams = {}
    for m in sorted(ids, key=lambda m: m != cur):
        fams.setdefault(fam(m), []).append(m)
    groups = {g[0]: g for g in fams.values()}  # keyed by the current quant, else the catalog's first: its tag and t/s show
    choice = None
    while True:
        pick, notes = model_rows(list(groups), engine, cur, fam, groups)  # the label's (aside) is about every engine: the row carries this engine's tag
        choice = choose(f"Which model for {ename(engine)}?", list(pick), False, BACK if back else None, notes, start=choice)  # Esc in quants: cursor stays
        if choice is BACK:
            return BACK
        g = groups[pick[choice]]
        if len(g) == 1:
            m = g[0]
            break
        qpick, qnotes = model_rows(g, engine, cur, lambda m: model_name(m).partition(", ")[2] or model_name(m))
        q = choose(f"Which {fam(g[0])} for {ename(engine)}?", list(qpick), False, BACK, qnotes)
        if q is not BACK:  # Esc: back to the model rows
            m = qpick[q]
            break
    os.makedirs(AGENT, exist_ok=True)
    open(MODEL_FILE, "w").write(m + "\n")
    return m != cur


def menu_model(engine):
    """The catalog id engine runs, for the menus: engine_model, except osmos, whose fallback is its DeepSeek pack (engine_model
    keeps Flash-Next there, which its tune keys are filed under)."""
    m = engine_model(engine)
    return "deepseek" if engine == "osmos" and m == DEFAULT_MODEL else m


def served_models(port, engine=None, base=None, key=None):
    """Model ids the server lists, minus helper models the engine hides (halogen's NPU sidecars). base/key: a custom endpoint's."""
    hide = PROFILES["engines"].get(engine or "", {}).get("hide")
    key = key or engine_key(engine or "")
    try:
        ids = [m["id"] for m in json.load(http(f"{base or f'http://127.0.0.1:{port}'}/v1/models", key=key))["data"]]
    except (OSError, ValueError, LookupError):
        return []
    return [i for i in ids if not (hide and re.search(hide, i))]


def answers_ready(port, path):
    """A server that lists models before it can answer (osmos loads 91 GiB first) is not up yet: its ready path says."""
    try:
        return b"ok" in http(f"http://127.0.0.1:{port}{path}", timeout=2).read().lower()
    except Exception:
        return False


def strix_container(port):
    """True when server/start-qwen36.sh's container (llamacpp-<port>) is up: strix-llama.cpp, not a llama-server of your own."""
    try:
        return bool(tool("docker", "ps", "-q", "--filter", f"name=^llamacpp-{port}$", timeout=10).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return False


def identify(name, port):
    """Several engines share :8080 (strata / strix-llama.cpp / llama.cpp / gufo): tell them apart by what answers."""
    if name in ("llamacpp", "llama-server", "gufo"):  # llama.cpp tags its models owned_by=llamacpp, gufo owned_by=gufo; Strata also serves /props, so that is no tell
        try:
            owner = any(m.get("owned_by") == ("gufo" if name == "gufo" else "llamacpp") for m in json.load(http(f"http://127.0.0.1:{port}/v1/models"))["data"])
        except (OSError, ValueError, LookupError):
            return False
        return owner if name == "gufo" or not owner else strix_container(port) == (name == "llamacpp")
    if name == "strata":
        return not identify("llamacpp", port) and not identify("llama-server", port) and not identify("gufo", port)
    return True


def running_engines():
    found = []
    for name, e in PROFILES["engines"].items():
        try:
            http(f"http://127.0.0.1:{e['port']}{e['probe']}")
        except Exception:
            continue
        if identify(name, e["port"]):
            found.append({"engine": name, "port": e["port"], "models": served_models(e["port"], name)})
    return found


def gtt_gb():
    """GPU memory in use (GiB): what decides whether the next engine fits."""
    return sum(int(open(f).read()) for f in glob.glob("/sys/class/drm/card*/device/mem_info_gtt_used")) / 2**30


def mem_pools():
    """Bytes. unified: the GPU has no memory of its own (APU, Strix Halo; KFD local_mem_size 0), so GTT and the BIOS
    carve-out (vram) both come out of system RAM; on a separate card vram is its own pool.
    shortcut: AMD only, NVIDIA cards show RAM alone; add nvidia-smi when someone runs one."""
    try:
        mi = {l.split(":")[0]: int(l.split()[1]) * 1024 for l in open("/proc/meminfo")}
    except OSError:  # no /proc (macOS): zeros, and fmt_free says n/a
        return {"gpu": False, "unified": False, "ram_total": 0, "ram_free": 0, "vram_total": 0, "vram_used": 0, "gtt_used": 0}
    cards = [c for c in glob.glob("/sys/class/drm/card[0-9]/device") if os.path.exists(f"{c}/mem_info_gtt_used")]
    rd = lambda k: sum(int(open(f"{c}/mem_info_{k}").read()) for c in cards)
    gpus = [open(p).read() for p in glob.glob("/sys/class/kfd/kfd/topology/nodes/*/properties")]
    gpus = [p for p in gpus if not re.search(r"^simd_count 0$", p, re.M)]
    return {"gpu": bool(cards), "unified": bool(gpus) and all(re.search(r"^local_mem_size 0$", p, re.M) for p in gpus),
            "ram_total": mi["MemTotal"], "ram_free": mi["MemAvailable"],
            "vram_total": rd("vram_total") if cards else 0, "vram_used": rd("vram_used") if cards else 0, "gtt_used": rd("gtt_used") if cards else 0}


def proc_mem(pid):
    """[ram, gtt, vram] bytes one process holds; gtt/vram None when its fds are not ours to read (a root container).
    ram is anonymous + shared memory: an mmapped model file is page cache the kernel gives back anyway."""
    try:
        st = {l.split(":")[0]: int(l.split()[1]) * 1024 for l in open(f"/proc/{pid}/status") if l.startswith(("RssAnon", "RssShmem"))}
    except OSError:
        return [0, 0, 0]
    out, seen = [sum(st.values()), 0, 0], set()
    try:
        fds = os.listdir(f"/proc/{pid}/fd")
    except OSError:
        return [out[0], None, None]
    for fd in fds:
        try:
            if not os.readlink(f"/proc/{pid}/fd/{fd}").startswith("/dev/dri/"):
                continue
            kv = dict(l.split(":", 1) for l in open(f"/proc/{pid}/fdinfo/{fd}") if ":" in l)
        except OSError:
            continue  # closed meanwhile
        cid = (kv.get("drm-pdev", "").strip(), kv.get("drm-client-id", fd).strip())
        if cid in seen:  # one GPU client open on several fds counts once
            continue
        seen.add(cid)
        for i, k in ((1, "gtt"), (2, "vram")):
            v = kv.get(f"drm-total-{k}", kv.get(f"drm-memory-{k}", "0 KiB")).split()
            out[i] += int(v[0]) * {"KiB": 1024, "MiB": 2**20, "GiB": 2**30}.get(v[1] if len(v) > 1 else "", 1)
    return out


def port_pids(port, engine=None):
    """Host pids serving port: a container's whole process list, else the listener (ours only) and its children."""
    cids = engine_containers(engine) if engine else tool("docker", "ps", "-q", "--filter", f"publish={port}").stdout.split()
    if cids:
        return {int(p) for c in cids for p in tool("docker", "top", c, "-eo", "pid").stdout.split()[1:]}
    pids = {int(p) for p in re.findall(r"pid=(\d+)", subprocess.run(["ss", "-ltnpH", f"sport = :{port}"], capture_output=True, text=True).stdout)}
    parent = {}
    for s in glob.glob("/proc/[0-9]*/stat"):
        try:
            parent[int(s.split("/")[2])] = int(open(s).read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            pass
    while True:  # osmos-api starts osmos-serve, which holds the memory
        more = {p for p, pp in parent.items() if pp in pids} - pids
        if not more:
            return pids
        pids |= more


def mem_usage(live, sidecar):
    """[(label, [ram, gtt, vram], estimated)] for each running engine (live: engine -> port) and the sidecar.
    A root container's GPU memory cannot be read without sudo: what readable processes do not account for is given to
    those engines, one combined entry when there are several."""
    m = mem_pools()
    rows = [(ename(e), port_pids(port, e)) for e, port in live.items()] + ([("sidecar", port_pids(8090))] if sidecar else [])
    rows = [(n, [proc_mem(p) for p in pids]) for n, pids in rows]
    known = [n for n, ps in rows if all(p[1] is not None for p in ps)]
    out = [(n, [sum(p[i] for p in ps) for i in range(3)], False) for n, ps in rows if n in known]
    blind = [(n, ps) for n, ps in rows if n not in known]
    if blind:
        mine = [proc_mem(p) for p in own_pids()] if m["gpu"] else []
        left = [max(0, m[k] - sum(p[i] or 0 for p in mine)) for i, k in ((1, "gtt_used"), (2, "vram_used"))]
        out.append((" + ".join(n for n, _ in blind), [sum(p[0] for _, ps in blind for p in ps), *left], True))
    return out, m


def own_pids():
    for p in glob.glob("/proc/[0-9]*"):
        try:
            if os.stat(p).st_uid == os.getuid():
                yield int(p.split("/")[2])
        except OSError:
            pass  # exited meanwhile


def mem_line(live, sidecar, ports=True):
    """'osmos :8091 106 GiB, sidecar 9 GiB  (8 of 121 GiB free' - the caller closes the bracket. ports=False (./harness
    config): 'osmos 106 GiB, sidecar 9 GiB · 8 of 121 GiB free'."""
    use, m = mem_usage(live, sidecar)
    names = {ename(e): f"{ename(e)}{f' :{p}' if ports else ''}{'' if PROFILES['engines'][e].get('script') else ' (not ours)'}" for e, p in live.items()}
    parts = [f"{' + '.join(names.get(n, n) for n in label.split(' + '))} {'~' if est else ''}{fmt_share(b, m)}" for label, b, est in use]
    return f"{', '.join(parts) or 'nothing'}" + (f"  ({fmt_free(m)}" if ports else f" · {fmt_free(m)}")


def fmt_share(b, m):
    G = 2**30
    if m["unified"] or not m["gpu"]:
        return f"{sum(b) / G:.0f} GiB"
    return f"{b[2] / G:.0f} GiB VRAM + {(b[0] + b[1]) / G:.0f} GiB RAM"


def mem_after_stop():
    m = mem_pools()
    held = m["gtt_used"] / 2**30
    # >3 GiB GPU memory still held with no engine left = the one stopped leaked it (halogen issue #79)
    leak = held > 3 and not running_engines() and not sidecar_up()
    return fmt_free(m) + (f"; {held:.0f} GiB GPU memory still held with nothing running: reboot before the next engine start" if leak else "")


def fmt_free(m):
    """Room for the next engine. A small carve-out folds into RAM; a large one (BIOS set to 64-96 GiB) is GPU-only room
    a RAM-heavy engine such as osmos cannot use, so it is named apart."""
    G = 2**30
    if not m["ram_total"]:
        return "n/a"  # mem_pools() found no /proc/meminfo (macOS)
    vfree, vt = (m["vram_total"] - m["vram_used"]) / G, m["vram_total"] / G
    ram = f"{m['ram_free'] / G:.0f} of {m['ram_total'] / G:.0f} GiB"
    if not m["gpu"] or (m["unified"] and vt <= 8):
        return f"{ram} free"
    if m["unified"]:
        return f"{m['ram_free'] / G:.0f} GiB RAM, {vfree:.0f} of {vt:.0f} GiB GPU-reserved free"
    return f"{vfree:.0f}/{vt:.0f} GiB VRAM, {m['ram_free'] / G:.0f}/{m['ram_total'] / G:.0f} GiB RAM free"


def sidecar_up():
    try:
        http("http://127.0.0.1:8090/health")
        return True
    except Exception:
        return False


def stop_sidecar():
    """ling-tiny runs as a user service, or as a bare container / llama-server from an older start (as stop-all.sh stops it)."""
    tool("systemctl", "--user", "stop", "ling-tiny.service")
    tool("docker", "rm", "-f", "ling-tiny")
    tool("pkill", "-f", "--", "-a ling3.0-tiny")


def ggufs():
    """Up to 20 *.gguf under the model folders: what ./harness detect prints. Not part of detect(): a recursive walk of the
    Hugging Face cache on every ./start.sh, for a key nothing else reads."""
    found = []
    for d in MODEL_DIRS:
        found += glob.glob(os.path.join(os.path.expanduser(d), "**", "*.gguf"), recursive=True)[:20]
    return found[:20]


def detect():
    return {"hardware": hardware(), "engines": running_engines(), "docker": bool(shutil.which("docker")), "pi": bool(shutil.which("pi"))}


# ---------- ask ----------
def cancel():
    """Ctrl-C at any prompt, or a plain message when nothing else can be done: leave cleanly, no traceback."""
    print("\ncancelled")
    sys.exit(130)


BACK = object()  # Esc in a submenu: return to the menu above instead of quitting everything


def esc_label(esc):
    """What Esc does here, as the prompt says it."""
    if esc is None:
        return "Esc cancels"
    return "Esc = back" if esc is BACK else f"Esc = {esc}"


def key():
    """One keypress without Enter (the no-gum prompts), so Esc works there too."""
    import termios, tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)  # keeps ISIG: Ctrl-C raises KeyboardInterrupt
        data = os.read(fd, 8)  # arrow keys arrive as one read ("\x1b[A"), bare Esc as "\x1b"
        # Ctrl-D (or the terminal went away) and Ctrl-C cancel. Ctrl-C normally arrives as a signal, but not every setup
        # delivers it as one (a pty without a controlling terminal hands it over as a byte): treat both the same.
        if not data or b"\x04" in data or b"\x03" in data:
            cancel()
        return data.decode(errors="ignore")
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def head_detail(question):
    """'Ask this? the rest' -> ('Ask this?', 'the rest'). The headline is the question and stays short; the detail explains it.
    gum truncates a header at the terminal width instead of wrapping, so it only ever gets the headline."""
    i = question.find("?")
    if i < 0:
        return question, ""
    return question[:i + 1], question[i + 1:].strip()


def question_text(question, notes=()):
    """The question as printed: the headline bold, the detail dimmed under it, both wrapped. Each note is its own
    dimmed paragraph under the detail."""
    head, detail = head_detail(question)
    w = term_width()
    out = [paint("1", line) for line in textwrap.wrap(head, w)]
    for para in (detail, *notes):
        out += [paint("2", line) for line in textwrap.wrap(para, w, initial_indent="  ", subsequent_indent="    " if para is not detail else "  ")]
    return "\n".join(out)


def term_width():
    """Columns to wrap to: the terminal's, capped at 78 so a maximized window does not give very long lines. Piped output
    is never wrapped."""
    return min(78, max(20, shutil.get_terminal_size().columns - 2)) if sys.stdout.isatty() else 10**6


def no_terminal(question, answer):
    """A question nobody can answer: the default is taken, and the output says so (a log shows what was chosen)."""
    print(paint("2", f"{question} -> {answer} (no terminal: default)"))


def escape(esc):
    """Esc or Ctrl-C in a menu: cancel the wizard, or return esc when the menu says what Esc means (settings: done)."""
    if esc is None:
        cancel()
    print()  # end the prompt line the way Enter does
    return esc


def gum_hint(esc, search=False):
    """gum's own help line says nothing about Esc, so ours replaces it (--no-show-help), above the menu. search: gum filter,
    where the first Esc only clears the typed text."""
    if search:
        return paint("2", f"  type to search \u00b7 \u2191\u2193 move \u00b7 Enter picks \u00b7 {esc_label(esc).replace('Esc', 'Esc twice', 1)}")
    return paint("2", f"  \u2191\u2193 move \u00b7 Enter picks \u00b7 {esc_label(esc)}")


def fits(options):
    """True when every label fits the terminal: gum cuts a longer one off mid-word instead of wrapping it."""
    w = shutil.get_terminal_size().columns if sys.stdout.isatty() else 200
    return all(len(o) + 2 <= w for o in options)  # +2: gum's cursor prefix


def choose(question, options, yes, esc=None, notes=(), headers=(), start=None):
    """notes: detail lines printed wrapped under the question. A row's detail goes here, not into its label: gum cuts a
    label at the window edge, and a label too wide drops the menu to the numbered list.
    headers: options that only title the rows under them (dim; picking one redraws the menu), never returned.
    start: the row the cursor starts on (a redrawn menu keeps it on the row just changed)."""
    real = [o for o in options if o not in headers]
    if len(real) == 1 or yes:
        return real[0]
    if not sys.stdin.isatty():
        no_terminal(question, real[0])
        return real[0]
    if shutil.which("gum") and fits(options):
        # a long menu gets a search line (gum filter); it has no title rows, so a menu with headers stays gum choose
        search = not headers and len(real) > SEARCH_ROWS
        print(question_text(question, notes))  # also the fallback: labels too wide for gum wrap here instead of being cut off
        print(gum_hint(esc, search))
        # stdout only: gum draws its menu on stderr, so capturing stderr leaves the user a blank screen
        # gum shows 10 rows by default and pages the rest behind a bare "••"; every row fits unless the window is short
        h = min(len(options), max(5, shutil.get_terminal_size().lines - 4))
        at = start if start in real else real[0]  # the cursor starts on a row you can pick, not on a title
        while True:
            shown = [paint("2", o) if o in headers else o for o in options]
            sel = at.replace(",", "\\,")  # gum splits --selected on commas: 'restarts, rolls back' matched nothing, the cursor fell to the top
            cmd = ([*GUM_FILTER, f"--height={h + 1}", *real] if search else  # +1: the search line; no --selected, the cursor starts on top
                   [*GUM_CHOOSE, f"--height={h}", *([f"--selected={sel}"] if headers or start else []), *shown])
            r = subprocess.run(cmd, stdout=subprocess.PIPE, text=True)
            out = r.stdout.strip()  # gum prints the plain text of a painted row
            if search and not out and r.returncode == 0:  # Enter on a search that matched nothing: say so, ask again
                print(paint("2", f"  nothing matched; all {len(real)} rows again"))
                continue
            if out and out in [t.strip() for t in headers]:  # a title: nothing to pick, the menu stays with the cursor there
                at = shown[[o.strip() for o in options].index(out)]  # --selected matches the row as drawn, paint included
                continue
            break
        if out:  # gum trims the line it prints: map it back to the exact option (labels can start with a space)
            print(paint(orange(), ">") + f" {out}")  # gum clears its menu: keep the answer on screen, as a yes/no does
            return next((o for o in real if o.strip() == out), out)
        if r.returncode == 130:  # Ctrl-C: quit everything, even in a submenu (gum exits 1 for a bare Esc, and for q)
            cancel()
        if r.returncode == 1:  # Esc or q: back one level
            return escape(esc)
    print(question_text(question, notes))
    i = 0
    for o in options:
        if o in headers:
            print(paint("2", f"  {o}"))
            continue
        i += 1
        print("\n".join(textwrap.wrap(f"{i}) {o}", term_width(), initial_indent="  ", subsequent_indent="     ")))
    options = real
    back = esc_label(esc)
    if len(options) <= 9:  # one keypress picks
        prompt = f"pick 1-{len(options)} " + paint("2", f"(Enter = 1, {back})") + ": "
        print(prompt, end="", flush=True)
        while True:
            k = key()
            if k in ("\x1b", "q"):  # q too, as gum takes it
                return escape(esc)
            if k in ("\r", "\n") or (k.isdigit() and 0 < int(k) <= len(options)):
                i = int(k) if k.isdigit() else 1
                print(i)
                return options[i - 1]
            # other keys used to vanish silently: say what works, then ask again
            print("\n" + paint("2", f"  type 1-{len(options)}, Enter for 1, or {back.lower()}") + "\n" + prompt, end="", flush=True)
    # more than 9: a whole line, so 10 or 12 can be typed. A typo asks again; it used to pick option 1 silently.
    back2 = back.replace("Esc", "Esc + Enter", 1)  # a line prompt: Esc needs Enter too
    prompt = f"pick 1-{len(options)} " + paint("2", f"(Enter = 1, {back2})") + ": "
    while True:
        a = input(prompt).strip()
        if "\x1b" in a:
            return escape(esc)
        if not a:
            return options[0]
        if a.isdigit() and 0 < int(a) <= len(options):
            return options[int(a) - 1]
        print(paint("2", f"  type 1-{len(options)}, Enter for 1, or {back2}"))


def pick_rows(question, rows, esc=None, notes=()):
    """Tick any number of rows (./harness prune): gum choose --no-limit, else the numbered list with the numbers typed. -> the ticked
    rows, in the order listed ([] when nothing was ticked: Enter deletes nothing), or esc. rows[0] is the 'everything' row when
    the caller adds one; this helper does not know."""
    if not sys.stdin.isatty():
        no_terminal(question, "none")
        return []
    if shutil.which("gum") and fits(rows):
        print(question_text(question, notes))
        print(paint("2", f"  \u2191\u2193 move \u00b7 space ticks \u00b7 Enter takes the ticked ones \u00b7 {esc_label(esc)}"))
        h = min(len(rows), max(5, shutil.get_terminal_size().lines - 4))
        r = subprocess.run([*GUM_CHOOSE, "--no-limit", f"--height={h}", *rows], stdout=subprocess.PIPE, text=True)
        out = [l.strip() for l in r.stdout.splitlines() if l.strip()]  # Enter on nothing ticked prints a bare newline
        if out:  # gum trims the lines it prints: map them back to the exact rows (labels can start with a space)
            print("\n".join(paint(orange(), ">") + f" {l}" for l in out))
            return [next((o for o in rows if o.strip() == l), l) for l in out]
        if r.returncode == 1:  # Esc or q: back one level
            return escape(esc)
        if r.returncode == 130:  # Ctrl-C: quit everything
            cancel()
        print(paint("2", "  nothing ticked"))
        return []
    print(question_text(question, notes))
    for i, o in enumerate(rows):
        print("\n".join(textwrap.wrap(f"{i}) {o}", term_width(), initial_indent="  ", subsequent_indent="     ")))
    back = esc_label(esc).replace("Esc", "Esc + Enter", 1)  # a line prompt: Esc needs Enter too
    prompt = "pick numbers, space-separated " + paint("2", f"(Enter = none, 0 or all = everything, {back})") + ": "
    print(prompt, end="", flush=True)
    while True:
        a = input().strip()
        if "\x1b" in a:
            return escape(esc)
        nums = [t for t in a.replace(",", " ").split()]
        if not nums:
            print(paint("2", "nothing ticked"))
            return []
        if all(t.isdigit() and int(t) < len(rows) or t in ("all", "a") for t in nums):
            return [rows[0] if t in ("all", "a") else rows[int(t)] for t in dict.fromkeys(nums)]
        print("\n" + paint("2", f"  numbers 0-{len(rows) - 1}, all, Enter for none, or {back}") + "\n" + prompt, end="", flush=True)


# ---------- profile ----------
def model_profile(model_id):
    return entries.model_profile(model_id, PROFILES)


def server_ctx(port, base=None, key=None):
    """Real context window from the server, or 0 if it will not say. base/key: a custom endpoint's."""
    key = key or next(filter(None, (engine_key(e) for e, p in PROFILES["engines"].items() if p["port"] == port)), None)
    for path, pick in (("/props", lambda d: d["default_generation_settings"]["n_ctx"]), ("/v1/models", lambda d: d["data"][0]["meta"]["n_ctx"]),
                       ("/v1/models", lambda d: d["data"][0]["context_length"]),  # gufo
                       ("/v1/models", lambda d: d["data"][0]["max_model_len"])):  # vLLM
        try:
            return int(pick(json.load(http(f"{base or f'http://127.0.0.1:{port}'}{path}", key=key))))
        except Exception:
            pass
    return 0


def engine_ctx(engine):
    """The window the engine serves: what the server says, else the profile's `ctx` (osmos reads its pack's osmos.json
    and serves 1M without reporting it), else 0 = unknown."""
    return server_ctx(PROFILES["engines"][engine]["port"]) or int(catalog().get(engine_model(engine), {}).get("ctx") or PROFILES["engines"][engine].get("ctx") or 0)


def server_input(port):
    """Input modalities from the running server (gufo >=0.32 serves images via the adjacent mmproj); text-only if it will not say."""
    try:
        mods = json.load(http(f"http://127.0.0.1:{port}/v1/models"))["data"][0].get("architecture", {}).get("input_modalities")
        if mods:
            return mods
    except Exception:
        pass
    return ["text"]


def build_entry(engine, model_id, ctx, tuned):
    e = PROFILES["engines"][engine]
    if not ctx:
        print(f"  ! {ename(engine)} did not report its context window; assuming 32768. If it runs a different size, set contextWindow for {model_id} in models.json")
        ctx = 32768
    p = entries.build_provider(f"http://127.0.0.1:{e['port']}/v1", engine, model_id, ctx, e.get("input") or server_input(e["port"]), PROFILES,  # input: vLLM does not report it
                               max_tokens=tuned.get("maxTokens"))
    if engine_key(engine):
        p["apiKey"] = engine_key(engine)  # Strata's Docker image rejects anything else; pi sends it as the bearer token
    return p


def reserve_for(ctx):
    """Compaction reserve for a window: a quarter of it, at most 60k (what the halogen launcher sets at 262k)."""
    return int(min(60000, ctx // 4))


def reserve_is_ours(r, ctx, ours=None):
    """Is the compaction reserve ours to move with the window? Unset, the value we last wrote (harness-profile.json), this
    window's default, or one that no longer fits half the window. A /tune value (/tune writes settings.json only) differs
    from all of those and stays. One rule for sync_ctx and apply(), which used to disagree."""
    return r is None or r == ours or r == reserve_for(ctx) or r >= ctx // 2


def sync_ctx(engine):
    """Keep pi's contextWindow and compaction reserve in step with the window the server really serves (GUFO_CTX, a Strata
    --max-context, a launcher fallback): a stale window makes pi budget against a context the server does not have.
    A reserve we own follows the window; a /tune value that still fits is kept."""
    e = PROFILES["engines"][engine]
    ctx, mid = server_ctx(e["port"]), (active() or {}).get("model")
    mj = os.path.join(AGENT, "models.json")
    m = jget(mj, {})
    ent = next((x for x in m.get("providers", {}).get(e["provider"], {}).get("models", []) if x.get("id") == mid), None)
    if not ctx or not ent:
        return
    if ent.get("contextWindow") != ctx:
        ent["contextWindow"] = ctx
        jput(mj, m)
    sj = os.path.join(AGENT, "settings.json")
    s = jget(sj, {})
    comp = s.setdefault("compaction", {})
    prof = active() or {}
    if reserve_is_ours(comp.get("reserveTokens"), ctx, prof.get("reserveTokens")) and comp.get("reserveTokens") != reserve_for(ctx):
        comp["reserveTokens"] = reserve_for(ctx)
        jput(sj, s)
        prof["reserveTokens"] = reserve_for(ctx)
        jput(os.path.join(AGENT, "harness-profile.json"), prof)


def known_ctx(engine, model_id, old):
    """The server will not say what window it runs (Ollama and LM Studio do not report the loaded one, and load far less than
    the model maximum by default). Keep what models.json already holds for this model, else ask. 0 = unknown: build_entry assumes
    32768 and says so."""
    prev = next((x.get("contextWindow") for x in (old or {}).get("models", []) if x.get("id") == model_id), 0)
    if prev or not sys.stdin.isatty():
        return prev or 0
    hint = {"ollama": "num_ctx, or OLLAMA_CONTEXT_LENGTH", "lmstudio": "the context length the model is loaded with"}.get(engine, "the server's context setting")
    ans = input(f"  {ename(engine)} does not report its context window. What is it set to? ({hint}) [32768] ").strip()
    return int(ans) if ans.isdigit() and int(ans) >= 2048 else 0


def apply(engine, model_id, tuned=None):
    tuned = tuned or {}
    e = PROFILES["engines"][engine]
    mj = os.path.join(AGENT, "models.json")
    m = jget(mj, {})
    if os.path.exists(mj) and not os.path.exists(mj + ".pre-harness"):
        shutil.copy(mj, mj + ".pre-harness")  # one-time backup before we first touch it
    prov = e["provider"]
    old = m.get("providers", {}).get(prov)
    ctx = engine_ctx(engine) or known_ctx(engine, model_id, old)
    new = build_entry(engine, model_id, ctx, tuned)
    if old and engine == "halogen":  # setup.sh provisions the halogen provider (its Flash-Next entry): keep it, put this model first
        new = {**old, "models": ([x for x in old.get("models", []) if x.get("id") == model_id] or new["models"])
               + [x for x in old.get("models", []) if x.get("id") != model_id]}
    elif old:  # the user's other models and own key stay; only this model's entry and the URL are ours
        key = new["apiKey"] if engine_key(engine) or old.get("apiKey") in (None, "", "dummy") else old["apiKey"]
        new = {**old, "baseUrl": new["baseUrl"], "api": new["api"], "apiKey": key,
               "models": new["models"] + [x for x in old.get("models", []) if x.get("id") != model_id]}
    m.setdefault("providers", {})[prov] = new
    # compaction/branch-summary look the sidecar up in the model registry; setup.sh only adds it on
    # the halogen path, so without this every other engine silently fell back to main-model summaries
    m["providers"].setdefault("llamacpp-tiny", entries.tiny_provider(PROFILES))
    jput(mj, m)
    ctx = new["models"][0]["contextWindow"]
    sj = os.path.join(AGENT, "settings.json")
    if os.path.exists(sj) and not os.path.exists(sj + ".pre-harness"):
        shutil.copy(sj, sj + ".pre-harness")  # same one-time backup as models.json
    s = jget(sj, {})
    s["defaultProvider"], s["defaultModel"] = prov, new["models"][0]["id"]
    reserve = reserve_for(ctx)  # not tuned["reserveTokens"]: a cached probe may be from another window (gufo moved 65k -> 262k)
    comp = s.setdefault("compaction", {})
    comp.setdefault("enabled", True)  # a user who turned compaction off meant it
    # a /tune reserve that still fits is kept, as sync_ctx keeps it; the profile remembers only what we wrote (the marker of "ours")
    prof = {"engine": engine, "provider": prov, "model": new["models"][0]["id"], "npu": bool(e["npu"]) and engine_model(engine) == DEFAULT_MODEL if engine == "halogen" else bool(e["npu"]),
            "npuUrl": "http://127.0.0.1:8731", "sidecarUrl": "http://127.0.0.1:8090"}
    if reserve_is_ours(comp.get("reserveTokens"), ctx, (active() or {}).get("reserveTokens")):
        comp["reserveTokens"] = reserve
        prof["reserveTokens"] = reserve
    jput(sj, s)
    jput(os.path.join(AGENT, "harness-profile.json"), prof)
    return prov, new["models"][0]["id"], ctx


def install_extensions(engine, extra=(), verbose=True, show_ok=True, launch=True):
    """Run setup.sh without a terminal on stdin (the wizard already asked everything).
    verbose=False: full output to setup.log, one line per section on screen, warnings/failures in full.
    show_ok=False (start.sh): sections without problems leave no line at all.
    launch=False (wizard): setup.sh must not start halogen; the wizard starts the engine last itself."""
    args = (["--halogen", "auto"] if launch else []) if engine == "halogen" else ["--no-halogen"]
    cmd = ["bash", os.path.join(REPO, "setup.sh"), *args, *extra]
    env = dict(os.environ, HARNESS_STARTS_ENGINE="" if launch else "1", HARNESS_ENGINE=engine)  # HARNESS_ENGINE: setup.sh must not re-pick from the saved profile
    if verbose:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, env=env).returncode == 0
    os.makedirs(AGENT, exist_ok=True)
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, env=env)  # stderr stays on screen (download progress)
    sec, issues = None, []

    def close():
        if sec and not issues and not show_ok:
            print("\r\033[K", end="", flush=True)
        elif sec:
            mark = paint("31", "✗") if any("✗" in i for i in issues) else paint("33", "!") if issues else paint("32", "✓")
            print(f"\r\033[K  {mark} {sec}" + "".join(f"\n  {i.rstrip()}" for i in issues))

    with open(SETUP_LOG, "w") as log:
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


# ---------- tune ----------
def hw_key(engine, model_id, weights=None, model=None):
    """weights/model: the key a result had under other answers (speeds() reads old results back); default the saved ones."""
    h = hardware()
    m = model or engine_model(engine)
    abl = engine in WEIGHTS_ENGINES and has_abl(engine, m) and (weights or weights_pref()) == "abliterated"
    w = "|abliterated" if abl else ""  # stock keeps its old key
    if m != DEFAULT_MODEL:
        w = "|" + m + w  # another model is another speed
    elif engine == "gufo" and not w and saved_quant() != DEFAULT_QUANT:
        w = "|" + saved_quant()  # another quant is another speed; the default quant keeps its old key
    return hashlib.sha1(f"{engine}|{model_id}|{h['gpu']}|{h['ram_gb']}{w}".encode()).hexdigest()[:12]


def stream_once(port, model_id, prompt, max_tokens, timeout=None, base=None, key=None, timings=None):
    """-> (prompt_tokens, ttft_s, decode_tps) for one streamed chat completion. Decode counts tokens, not chunks: an
    engine that drafts (osmos, halogen/gufo with a drafter) verifies several tokens per chunk, and counting chunks
    reported a third of the real rate. base/key: a server that is not one of ours on 127.0.0.1."""
    t0, first, n, ptok, ctok = time.time(), None, 0, 0, 0
    body = {"model": model_id, "stream": True, "max_tokens": max_tokens, "temperature": 0,
            "stream_options": {"include_usage": True}, "messages": [{"role": "user", "content": prompt}]}
    for line in http(f"{base or f'http://127.0.0.1:{port}'}/v1/chat/completions", body, timeout=timeout or TUNE_BUDGET_S, key=key):
        line = line.decode().strip()
        if not line.startswith("data:") or line.endswith("[DONE]"):
            continue
        d = json.loads(line[5:])
        if timings is not None and isinstance(d.get("timings"), dict):  # llama.cpp's own clock: prompt_/predicted_per_second
            timings.update(d["timings"])
        if d.get("usage"):
            ptok = d["usage"].get("prompt_tokens", 0) or ptok
            ctok = d["usage"].get("completion_tokens", 0) or ctok
        for c in d.get("choices", []):
            delta = c.get("delta", {})
            if delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning"):  # vLLM 0.34+ streams `reasoning`
                first = first or time.time()
                n += 1
    end = time.time()
    return ptok, (first or end) - t0, ((ctok or n) / (end - first)) if first and end > first else 0.0


def tune(engine, model_id, measured=None):
    """The quick subset of bench() (same prompts, same code path): 5 short code decodes and one 8K cold prefill, medians. Its
    decode_tps is short-code decode at near-zero context; its prefill_tps is at the 8K depth. Compare it only with bench's cells.
    measured: a share_bench() result to use instead (one run feeds the probe and the community post; its prefill is at 16K)."""
    ctx = engine_ctx(engine)
    res = {"engine": engine, "model": model_id, "ctx": ctx, "when": time.strftime("%Y-%m-%d"), "protocol": BENCH_ID,
           **({"weights": weights_pref()} if has_abl(engine, catalog_id(model_id)) else {})}  # only these have an abliterated build
    if measured:
        d = measured["runs"]["decode"]
        res.update(protocol=SHARE_ID, prefill_tps=round(measured["prefill"]), prefill_depth=measured["depth"], decode_tps=measured["decode"],
                   samples=len(d), spread={}, shared=measured["shared"])  # no spread: its runs are 3 different texts, apart by design
    else:
        try:
            b = bench(engine, model_id, runs=5, quick=True)  # 5: a drafter's speed moves ~18% with the text (CIRU, measured), 3 was noisy
        except Exception as ex:
            res["error"] = str(ex)[:120]
            return res  # keep the shipped profile; a failed probe must never degrade defaults
        cells = b["median"]
        res["prefill_tps"] = round(next((v for k, v in cells.items() if k.startswith("prefill_")), 0))
        res["decode_tps"] = cells["decode_code"]
        res["samples"], res["spread"], res["shared"] = b["runs"], b["spread"], b["shared"]
    # derive settings from the window (not from the speed): answer room and compaction reserve
    if ctx:
        res["maxTokens"] = int(min(model_profile(model_id)["maxTokens"], max(1024, ctx // 8)))
        res["reserveTokens"] = reserve_for(ctx)
    cache = os.path.join(AGENT, "harness-tuned.json")
    c = jget(cache, {})
    c[hw_key(engine, model_id)] = res
    jput(cache, c)
    return res


# ---------- bench: fixed protocol, comparable across engines ----------
BENCH_ID = "bench-v1"  # bump when the prompts or the method change: results of different ids are not comparable
BENCH_WORDS = ("river lamp stone market garden window paper engine silver coast bridge harvest ladder copper forest signal "
               "morning thread orchard tunnel mirror harbor canvas furnace meadow compass lantern quarry violin pepper glacier").split()
BENCH_CODE = "Write a Python function that reverses a singly linked list, with a short docstring."
BENCH_PROSE = "Explain in plain words how a B-tree stays balanced as keys are inserted."


def bench_text(tokens, seed):
    """~tokens tokens of non-repeating filler (seeded: the same text on every engine, never served from a cache by accident)."""
    import random
    r = random.Random(seed)
    return " ".join(r.choice(BENCH_WORDS) + str(r.randrange(100)) for _ in range(int(tokens / 1.8)))


def power_profile():
    try:
        return open("/sys/firmware/acpi/platform_profile").read().strip()
    except OSError:
        return ""


def bench(engine, model_id, runs=3, depths=(2048, 8192, 32768), quick=False):
    """-> result dict. Warm-up (two 128-token code answers), then per run: a short code answer (256 tokens, greedy) at near-zero
    context, and unless quick a short prose answer, and for each depth a cold prefill (token counts from the server's usage) and a
    code answer after it (the prefix is cached, so that is decode at depth). quick (tune): one depth (8192, or 2048 on a window under
    16k) and one cold prefill, decode repeated. Medians over runs. Filler tokens are approximate: prefill divides by the server's count."""
    import statistics
    port, ctx = PROFILES["engines"][engine]["port"], engine_ctx(engine)
    depths = [d for d in ((8192, 2048) if quick else depths) if not ctx or d * 2 <= ctx][:1 if quick else None]
    busy = []  # another client's requests between ours: an agent on the same engine halves decode
    s = lambda p, n: busy.append(server_busy(f"http://127.0.0.1:{port}", None)) or stream_once(port, model_id, p, n, 300 if quick else 900)
    for _ in range(2):
        s(f"[{uuid.uuid4().hex[:8]}] {BENCH_CODE}", 128)
    cells = {}
    add = lambda k, v: cells.setdefault(k, []).append(v)
    for i in range(runs):
        n = uuid.uuid4().hex[:8]
        add("decode_code", s(f"[{n}] {BENCH_CODE}", 256)[2])
        if not quick:
            add("decode_prose", s(f"[{n}] {BENCH_PROSE}", 256)[2])
        for d in depths:
            if quick and i:
                break  # quick: one cold prefill, the rest are decode repeats
            base = f"[{n}] Read this and answer the question after it.\n{bench_text(d, f'{n}{d}')}"
            ptok, ttft, _ = s(base, 1)
            add(f"prefill_{d}", ptok / ttft if ptok and ttft else 0)
            if not quick:
                add(f"decode_code_at_{d}", s(f"{base}\n\n{BENCH_CODE}", 256)[2])
    return {"protocol": BENCH_ID, "engine": engine, "model": model_id, "ctx": ctx, "runs": runs, "quick": quick, "power": power_profile(),
            "shared": any(busy[2:]),  # the two warm-ups excluded
            "when": time.strftime("%Y-%m-%d %H:%M"), "median": {k: round(statistics.median(v), 1) for k, v in cells.items()},
            "spread": {k: round(max(v) - min(v), 1) for k, v in cells.items()}}


# ---------- bench --share: ~45 s, one row for the community matrix (scripts/bench-ingest.py takes it in) ----------
SHARE_ID = "share-v1"  # its own protocol: never compare its numbers with bench-v1's
SHARE_DEPTH, SHARE_SMALL = 16384, 4096
SHARE_REPO = "aic0d3r/local-ai-harness"
SHARE_URL = "https://github.com/aic0d3r/local-ai-harness/discussions"  # shortcut: the Discussions index until the pinned results thread exists, then its URL
SHARE_COLS = ("GPU", "Memory", "CPU", "RAM", "OS", "Engine", "Model", "Window", "Depth", "Prefill t/s", "Decode t/s @depth",
              "Decode t/s code", "Decode t/s prose", "Power", "Protocol", "Date")


def run_out(*cmd):
    """stdout of a probe command, '' when it is missing or fails (every fingerprint field is best effort)."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def fingerprint():
    """Coarse hardware for a public row: model names and sizes only. No hostname, user name, path or serial goes in."""
    import platform
    h, c = hardware(), capacity()
    gpu, ram, cpu = c["gpu_name"], h["ram_gb"], ""
    try:
        cpu = re.search(r"model name\s*:\s*(.+)", open("/proc/cpuinfo").read()).group(1)
    except (OSError, AttributeError):
        pass
    unified = h["gpu"] == "apple" or "Strix Halo" in gpu or (h["gpu"] == "amd" and c["vram_gb"] < 8)  # an APU's VRAM is a BIOS carve-out
    if sys.platform == "darwin":
        cpu = gpu = run_out("sysctl", "-n", "machdep.cpu.brand_string")  # "Apple M3 Max": one chip
        ram = int(run_out("sysctl", "-n", "hw.memsize") or 0) // 2**30
        osname = f"macOS {platform.mac_ver()[0]}"
    elif os.name == "nt":
        q = lambda cls, f: run_out("powershell", "-NoProfile", "-Command", f"(Get-CimInstance {cls}).{f}").splitlines()
        gpu, cpu = gpu or next(iter(q("Win32_VideoController", "Name")), ""), next(iter(q("Win32_Processor", "Name")), "")
        ram = int(next(iter(q("Win32_ComputerSystem", "TotalPhysicalMemory")), "0") or 0) // 2**30
        osname = f"Windows {platform.release()}"
    else:
        osname = "Linux " + ".".join(platform.release().split(".")[:2])
        # MemTotal leaves out the kernel's share and an APU's carve-out: 121 GB + 4 GB VRAM is the 128 GB box people know
        total = ram + (c["vram_gb"] if unified and h["gpu"] == "amd" else 0)
        ram = next((s for s in (8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024) if s >= total), int(total)) if total else 0
        if not gpu:  # Intel Arc and others capacity() does not name
            vga = [l for l in run_out("lspci").splitlines() if re.search(r"VGA|Display|3D", l)]
            gpu = vga[0].split(": ", 1)[-1] if vga else ""
    drv = run_out("nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader").split(".")[0] if h["gpu"] == "nvidia" else ""
    mem = f"{ram} GB unified" if unified else f"{c['vram_gb']:g} GB VRAM" if c["vram_gb"] else "?"
    return {"gpu": re.sub(r"\s+", " ", gpu).strip() or "?", "memory": mem, "cpu": re.sub(r"\s+", " ", cpu).strip() or "?",
            "ram": f"{ram} GB" if ram else "?", "os": osname + (f", driver {drv}" if drv else ""), "power": power_profile() or "?"}


def server_engine(base, key):
    """What a server you started says it is: 'Ollama 0.12.3', 'vLLM 0.11.0', 'llama.cpp b6500', 'LM Studio', else 'custom'."""
    def get(path):
        try:
            return json.load(http(base + path, key=key, timeout=5))
        except Exception:
            return {}
    owner = ((get("/v1/models").get("data") or [{}])[0]).get("owned_by", "")
    if v := get("/api/version").get("version"):
        return f"Ollama {v}"
    if owner == "vllm":
        return f"vLLM {get('/version').get('version', '')}".strip()
    build = str(get("/props").get("build_info") or "")
    if build:
        return f"llama.cpp {build.split('-')[0]}"
    return "LM Studio" if owner == "organization_owner" else owner if owner and owner not in ("system", "user", "owner", "library") else "custom"


def server_busy(base, key):
    """Requests running on the server right now (vLLM's /metrics, llama.cpp's /slots), None when it reports neither. Called
    between our own requests, so any count is another client's: a pi session on the same engine halves a measured decode."""
    try:
        m = re.findall(r"^vllm:num_requests_running\{[^}]*\} ([\d.]+)", http(base + "/metrics", key=key).read().decode(), re.M)
        if m:
            return sum(map(float, m))
    except Exception:
        pass
    try:
        return sum(bool(s.get("is_processing")) for s in json.load(http(base + "/slots", key=key)))
    except Exception:
        return None


# share-v1's decode prompts: fixed, no random tag (greedy, so every run and every machine writes the same texts; a drafting
# engine's speed depends on the text, 71-104 t/s across these three on CIRU, each stable to ~1 t/s). The mean covers all three.
SHARE_CODE = (BENCH_CODE, "Write a Python function that merges two sorted lists into one sorted list, with a short docstring.",
              "Write a Python class for an LRU cache with get and put, with a short docstring.")
SHARE_PROSE = (BENCH_PROSE, "Explain in plain words how a hash table handles collisions.",
               "Explain in plain words what happens between typing a web address and seeing the page.")


def quant_in(name):
    """The quant a file or model name carries (UD-Q4_K_XL, IQ3_S, SQ-20, NVFP4, ...), upper-cased, else '?'."""
    q = re.search(r"(?i)(?<![a-z0-9])((?:UD-)?I?Q\d(?:_[A-Z0-9]+)*|G?SQ-\d+|[BF]F?16|FP8|INT[48]|AWQ|GPTQ|MXFP[48]|NVFP4)(?![a-z0-9])", name or "")
    return q.group(1).upper() if q else "?"


def weights_of(eng, mid):
    """stock or abliterated: served under the same model id, so only the saved answer tells them apart (as tune records it).
    shortcut: a served id the catalog cannot map counts as the default model, which has a build; add its served id to the catalog."""
    return weights_pref() if has_abl(eng, catalog_id(mid)) else "stock"


def engine_weights(eng, quant):
    """quant, or for our engines whose weights name none, what identifies them: osmos's pack, halogen's checkpoint file."""
    flag = {"osmos": "--print-pack", "halogen": "--print-ckpt"}.get(eng) if quant == "?" else None
    out = run_out("bash", os.path.join(REPO, PROFILES["engines"][eng]["script"]), flag) if flag else ""
    return f"{ename(eng)} {os.path.basename(out)}" if out else quant


def server_quant(base, key, model_id):
    """The quant as the server knows it: llama.cpp-style /props model_path (llama.cpp, Strata, gufo), /v1/models' own `quantization` (osmos 0.22.1+), vLLM's weights folder
    (/v1/models root, its config.json; this machine only), Ollama's /api/show, LM Studio's /api/v0/models; else the model id."""
    def get(path, body=None):
        try:
            return json.load(http(base + path, body, timeout=5, key=key))
        except Exception:
            return {}
    if (q := quant_in(os.path.basename(str(get("/props").get("model_path") or "")))) != "?":
        return q
    entry = next((m for m in get("/v1/models").get("data") or [] if m.get("id") == model_id), {})
    if isinstance(entry.get("quantization"), str) and entry["quantization"]:  # osmos 0.22.1+: every tensor type held, most first
        return entry["quantization"][:120]
    root = entry.get("root")
    if root and os.path.isfile(os.path.join(root, "config.json")):
        try:
            c = json.load(open(os.path.join(root, "config.json")))
            qc = c.get("quantization_config") or {}
            if q := qc.get("quant_algo") or qc.get("quant_method") or c.get("torch_dtype") or c.get("dtype"):
                return {"bfloat16": "BF16", "float16": "F16"}.get(q, str(q).upper())
        except (OSError, ValueError):
            pass
    q = get("/api/show", {"model": model_id}).get("details", {}).get("quantization_level") or get(f"/api/v0/models/{model_id}").get("quantization")
    return str(q).upper() if q else quant_in(model_id)


def share_bench(base, key, model_id, ctx):
    """share-v1: warm-up, the three fixed code and three fixed prose answers (means: a drafting engine's decode moves with the
    text, and it guesses code far better than prose), one cold prefill at 16k, then a code answer after it (the prefix is cached: decode at
    depth). 4k instead when the window is under 32k, the 16k prompt is refused, or it takes over 60 s; the Depth cell carries the
    server's own token count. Speeds come from the server's own timings when it sends them (llama.cpp and its forks), else the
    client clock. status: complete, partial (4k, the server cut the prompt, or another client used it mid-run), nonconforming
    (another machine's server)."""
    import statistics
    used, busy = [], []  # per measured call: did the server time it itself; did another client have requests running
    tty, step = sys.stdout.isatty(), [0]

    def s(p, mt, label, kind="predicted"):
        step[0] += 1  # one line redrawn in place on a terminal, plain lines when piped
        msg = f"  {step[0]}/{max(9, step[0])} {label}"  # 9: warm-up, 3 code, 3 prose, prefill, decode at depth (a 4k fallback adds one)
        print(f"\r\033[K{msg}…" if tty else msg, end="" if tty else "\n", flush=True)
        busy.append(server_busy(base, key))
        t = {}
        ptok, ttft, tps = stream_once(0, model_id, p, mt, 600, base=base, key=key, timings=t)
        own = t.get(f"{kind}_per_second") if t.get(f"{kind}_n", 0) > 1 else None
        used.append(bool(own))
        return ptok, ttft, own or (tps if kind == "predicted" else ptok / ttft if ptok and ttft else 0)
    try:
        return {**_share_bench(s, used, busy, base, model_id, ctx, statistics), "quant": server_quant(base, key, model_id)}
    finally:
        if tty:
            print("\r\033[K", end="", flush=True)


def _share_bench(s, used, busy, base, model_id, ctx, statistics):
    n = uuid.uuid4().hex[:8]
    s(f"[{n}w] {BENCH_CODE}", 64, "warm-up")  # also loads the model on servers that load on first request (Ollama, LM Studio)
    used.clear()
    busy.clear()
    runs = {k: [round(s(q, 256, f"{w} answer {i + 1}/3")[2], 1) for i, q in enumerate(qs)]
            for k, qs, w in (("decode", SHARE_CODE, "code"), ("decode_prose", SHARE_PROSE, "prose"))}

    def cold(d):
        # the tag up front keeps the prompt out of any prefix cache; the filler is fixed, so the answer after it repeats
        prompt = f"[{n}] Read this and answer the question after it.\n{bench_text(d, f'share{d}')}"
        return (prompt, *s(prompt, 1, f"{d // 1024}K prompt", "prompt"))
    depth = SHARE_DEPTH if not ctx or ctx >= 2 * SHARE_DEPTH else SHARE_SMALL
    try:
        prompt, ptok, ttft, prefill = cold(depth)
    except OSError:  # a window smaller than reported (or unreported) refuses the prompt; a very slow box times out
        if depth == SHARE_SMALL:
            raise
        depth, (prompt, ptok, ttft, prefill) = SHARE_SMALL, cold(SHARE_SMALL)
    if depth == SHARE_DEPTH and ttft > 60:
        depth, (prompt, ptok, ttft, prefill) = SHARE_SMALL, cold(SHARE_SMALL)
    at_depth = s(f"{prompt}\n\n{BENCH_CODE}", 256, f"code answer after {depth // 1024}K")[2]
    remote = urllib.parse.urlsplit(base).hostname not in ("127.0.0.1", "localhost", "::1")
    shared = any(busy)
    status = "nonconforming" if remote else "partial" if depth < SHARE_DEPTH or (ptok and ptok < depth // 2) or shared else "complete"
    return {"protocol": SHARE_ID, "status": status, "shared": shared, "timing": "engine" if all(used) else "client" if not any(used) else "mixed",
            "depth": depth, "prompt_tokens": ptok, "prefill": round(prefill, 1), "decode_at_depth": round(at_depth, 1),
            **{k: round(statistics.fmean(v), 1) for k, v in runs.items()}, "runs": runs, "when": time.strftime("%Y-%m-%d")}


def share_row(r, fp, engine, model_id, ctx):
    """Header, separator and one row: paste as is. Cells lose '|' and newlines; a model id that is a file path keeps its file name."""
    cell = lambda v: " ".join(re.sub(r"[|\r\n]", " ", str(v)).split()) or "?"
    depth = f"{r['prompt_tokens'] / 1000:.1f}k" if r["prompt_tokens"] else f"~{r['depth'] // 1024}k"
    vals = (fp["gpu"], fp["memory"], fp["cpu"], fp["ram"], fp["os"], engine, re.split(r"[\\/]", model_id)[-1], ctx or "?", depth,
            r["prefill"], r["decode_at_depth"], r["decode"], r["decode_prose"], fp["power"], f"{r['protocol']} {r['status']}", r["when"])
    line = lambda xs: "| " + " | ".join(map(cell, xs)) + " |"
    return "\n".join((line(SHARE_COLS), "|" + "---|" * len(SHARE_COLS), line(vals)))


def share_payload(r, fp, engine, model_id, ctx):
    """The machine-readable row an issue carries and the ingest Action validates: share-v1 numbers plus the coarse fingerprint."""
    model = re.split(r"[\\/]", model_id)[-1]
    return {"v": 1, **fp, "engine": engine, "model": model, "quant": quant_in(model), "weights": "?", "ctx": ctx or 0,
            "commit": run_out("git", "-C", REPO, "rev-parse", "--short", "HEAD") or "?", **r}


def share_summary(p):
    """Two lines a person reads before posting; v at the prompt shows the exact post."""
    return (f"  {p['gpu']}, {p['memory']} · {p['engine']} · {p['model']}{' (abliterated)' if p['weights'] == 'abliterated' else ''} · {p['status']}\n"
            f"  decode {p['decode']} t/s code, {p['decode_prose']} prose, {p['decode_at_depth']} after {p['depth'] // 1024}K · prefill {p['prefill']} t/s")


def ask_post(payload, table):
    """Post only on an explicit yes, which also attests it was measured here; v shows the exact post first. True when sent."""
    if not sys.stdin.isatty():
        return False
    while (a := input("Post it publicly as a GitHub issue? Measured on this machine; nothing in it identifies you or this machine,\n"
                      "  but like any issue it shows the GitHub account that opens it. [y/N, v = view the exact post] ").strip().lower()) == "v":
        print("\n" + table + "\n\n" + json.dumps(payload) + "\n")
    if a != "y":
        return False
    print("  " + publish_share(payload, table))
    return True


def publish_share(payload, table):
    """Open a bench issue with gh when it is logged in, else a prefilled browser URL. Returns what to tell the user."""
    title = f"[bench] {payload['gpu']} · {payload['model']} · {payload['engine']}"
    body = f"{table}\n\nMeasured locally: yes (confirmed at the prompt). Withdraw it: comment `/remove`.\n\n```json\n{json.dumps(payload, indent=1)}\n```\n"
    if shutil.which("gh") and subprocess.run(["gh", "auth", "status"], capture_output=True).returncode == 0:
        r = subprocess.run(["gh", "issue", "create", "-R", SHARE_REPO, "-t", title, "-b", body], capture_output=True, text=True)
        if r.returncode == 0:
            return f"posted: {r.stdout.strip()}\n  in the matrix in about a minute; comment /remove there to withdraw it"
    url = f"https://github.com/{SHARE_REPO}/issues/new?" + urllib.parse.urlencode({"title": title, "body": body})
    try:
        import webbrowser
        webbrowser.open(url)
    except Exception:
        pass
    return f"open and submit: {url}"


def share_pref():
    """'0' = the post-probe offer is off (./harness config); anything else = on."""
    try:
        return open(os.path.join(AGENT, "harness-share-pref")).read().strip()
    except OSError:
        return ""


def want_share(eng, mod, always=False):
    """Before a probe: offer the community run instead (one ~45 s share-v1 run feeds the probe and the post). Asks once per
    engine+model (the answer is kept); always (./harness tune, asked for by hand) asks every time. Never without a terminal or
    with bench sharing off; HARNESS_NO_SHARE=1 skips. True on yes."""
    f, k, ver = os.path.join(AGENT, "harness-share.json"), hw_key(eng, mod), installed_version(eng)
    seen = jget(f, {})
    st = seen.get(k) or {}
    # declined is final; posted asks again only for another engine version; asked (never answered) asks again
    if share_pref() == "0" or os.environ.get("HARNESS_NO_SHARE") or not (sys.stdin.isatty() and sys.stdout.isatty()) \
            or not always and (st.get("a") == "declined" or st.get("a") == "posted" and st.get("ver") == ver):
        return False
    seen[k] = {"a": "asked", "ver": ver}
    jput(f, seen)
    again = f"Engine updated ({st['ver']} -> {ver}). " if st.get("a") == "posted" and st.get("ver") != ver else ""
    if input(f"\n{again}Also add this hardware to the community benchmark matrix? ~45 s instead of ~25 s;\n  you see the result before anything is sent, and it holds no identifying data. [y/N] ").strip().lower() != "y":
        seen[k] = {"a": "declined", "ver": ver}
        jput(f, seen)
        return False
    return True


def share_measure(eng, mod):
    """The share-v1 run on one of our engines, with a header: (result, engine label, model id, window), None if it failed."""
    port = PROFILES["engines"][eng]["port"]
    ids = served_models(port, eng)
    if not ids:
        return print("  the engine is not answering; probing without the community run")
    mid = mod if mod in ids else ids[0]
    ctx, label = budget(eng, mid)[0], f"{ename(eng)} {installed_version(eng)}".strip()
    print(f"== probing {engine_title(eng, mod)} for the speed line and the community matrix (~45 s) ==")
    try:
        r = share_bench(f"http://127.0.0.1:{port}", engine_key(eng), mid, ctx)
        return {**r, "quant": engine_weights(eng, r["quant"]), "weights": weights_of(eng, mid)}, label, mid, ctx
    except OSError as e:
        return print(f"  the run stopped ({e}); probing without it")


def share_post(eng, mod, m):
    """After the probe's own lines: the summary, then the post prompt; a post is remembered per engine version."""
    r, label, mid, ctx = m
    fp = fingerprint()
    payload = share_payload(r, fp, label, mid, ctx)
    print("\n" + share_summary(payload))
    if ask_post(payload, share_row(r, fp, label, mid, ctx)):
        f, k = os.path.join(AGENT, "harness-share.json"), hw_key(eng, mod)
        jput(f, {**jget(f, {}), k: {"a": "posted", "ver": installed_version(eng)}})


def cmd_share(a):
    """./harness bench --share [--url U] [--model M]: the active engine, the saved custom endpoint, or any OpenAI-compatible
    server given by --url (no setup needed: Ollama, LM Studio, vLLM, llama.cpp)."""
    p, eng, label = active() or {}, None, None
    if a.url:
        base = a.url.strip().rstrip("/")
        base, key = base[:-3] if base.endswith("/v1") else base, a.key or os.environ.get("HARNESS_ENDPOINT_KEY") or None
    elif p.get("engine") == CUSTOM and custom_endpoint():
        ep = custom_endpoint()
        base, key = ep["url"], ep["key"]
    elif p.get("engine") in PROFILES["engines"]:
        eng = p["engine"]
        base, key = f"http://127.0.0.1:{PROFILES['engines'][eng]['port']}", engine_key(eng)
        label = f"{ename(eng)} {installed_version(eng)}".strip()
    else:
        sys.exit("nothing to measure: give the server, e.g. ./harness bench --share --url http://127.0.0.1:11434 (Ollama), or run ./harness setup")
    ids = served_models(PROFILES["engines"][eng]["port"], eng) if eng else served_models(0, base=base, key=key)
    if not ids:
        sys.exit(f"{base}/v1/models did not answer: start the server first" + (" (./start.sh)" if eng else ""))
    mid = a.model or (p.get("model") if not a.url and p.get("model") in ids else ids[0])
    if not a.model and len(ids) > 1 and (a.url or p.get("model") not in ids):
        print(f"  {len(ids)} models listed; measuring {mid} (another: --model ID)")
    ctx = server_ctx(0, base, key) if a.url else budget(eng or CUSTOM, mid)[0]
    label = label or server_engine(base, key)
    print(f"== {SHARE_ID}: {label} · {mid} (about 45 s; close other GPU work first) ==")
    if urllib.parse.urlsplit(base).hostname not in ("127.0.0.1", "localhost", "::1"):
        print(f"  ! {base} is another machine: the hardware columns describe this one, so the row is marked nonconforming")
    try:
        r = share_bench(base, key, mid, ctx)
    except OSError as e:
        sys.exit(f"the server stopped answering mid-run ({e})")
    if eng:
        r["quant"], r["weights"] = engine_weights(eng, r["quant"]), weights_of(eng, mid)
    if r["shared"]:
        print("  ! another client had requests running on the server during the run (an agent session?): the speeds are low and the row is marked partial. Stop it and re-run.")
    if r["prompt_tokens"] and r["prompt_tokens"] < r["depth"] // 2:
        print(f"  ! the server read only {r['prompt_tokens']} of ~{r['depth']} tokens: it cuts long prompts (Ollama: OLLAMA_CONTEXT_LENGTH=32768). Fix that and re-run before posting.")
    f = os.path.join(AGENT, "harness-bench.json")
    c = jget(f, {})
    c[f"{SHARE_ID}|{mid}|{r['when']} {time.strftime('%H:%M')}"] = r
    jput(f, c)
    fp = fingerprint()
    payload, table = share_payload(r, fp, label, mid, ctx), share_row(r, fp, label, mid, ctx)
    print(share_summary(payload))
    if not sys.stdin.isatty():  # piped: the exact row and JSON, to paste by hand
        print("\n" + table + "\n" + json.dumps(payload))
    if not ask_post(payload, table):
        print(f"\nnot posted; ./harness bench --share in a terminal posts it, or paste the row at {SHARE_URL}")


def cmd_bench(a):
    if a.share:
        return cmd_share(a)
    p = active() or sys.exit("no active profile: run ./harness setup")
    if p["engine"] == CUSTOM:
        sys.exit("./harness bench measures the engines this harness starts")
    if not served_models(PROFILES["engines"][p["engine"]]["port"], p["engine"]):
        sys.exit(f"{ename(p['engine'])} is not answering: start it first (./start.sh)")
    depths = tuple(int(x) for x in a.depths.split(","))
    print(f"== {BENCH_ID}: {engine_title(p['engine'], p['model'])}, {a.runs} runs, depths {list(depths)} (minutes; nothing else should be running) ==")
    r = bench(p["engine"], p["model"], a.runs, depths)
    for k, v in r["median"].items():
        print(f"  {k:22s} {v:8.1f} t/s   (spread {r['spread'][k]})")
    f = os.path.join(AGENT, "harness-bench.json")
    c = jget(f, {})
    c[f"{p['engine']}|{p['model']}|{r['when']}"] = r
    jput(f, c)
    print(f"  saved {f}; power profile: {r['power'] or 'unknown'} (watts are not read: note them yourself)")


# ---------- commands ----------
def active():
    return jget(os.path.join(AGENT, "harness-profile.json"))


def cmd_recommend(a):
    h, cap = hardware(), capacity()
    rec = recommend(h, cap)
    if a.json:
        print(json.dumps({"hardware": h, "capacity": cap, "recommendation": rec}, indent=1))
    else:
        print("\n".join(describe(rec, cap)))


def cmd_model_info(a):
    """One catalog field of a model (start-strata.sh and install-strata.sh read it); exit 1 when the model or field is not there."""
    v = catalog().get(a.id, {}).get(a.field)
    if v is None:
        sys.exit(1)
    print(" ".join(v) if isinstance(v, list) else v)


def cmd_ctx_info(a):
    print(gufo_ctx(a.name, capacity()))


def cmd_quant_info(a):
    gb = quant_gb(a.name)
    if gb is None:
        sys.exit(f"unknown quant {a.name}; known: {', '.join(q['name'] for q in PROFILES['recommend']['quants'])}")
    print(gb)


def cmd_detect(_):
    d = detect()
    d["gguf"] = ggufs()
    print(json.dumps(d, indent=1))


def catalog_id(served):
    """The catalog id a served model id is (qwen3.8-27b-q8 -> qwen38-27b-q8; Strata's qwen3.6-35b-a3b-ud-q4_k_xl ->
    qwen36-q4, from the catalog's own strata [family, size]): longest catalog id inside the served name, DEFAULT_MODEL
    when nothing matches."""
    norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())  # noqa: E731
    # an id the catalog names exactly: osmos's osmos-<pack> (osmos-inkling-2-mini-liberated-s is not stock Inkling)
    exact = next((k for k, v in catalog().items() if served and served in (v.get("served"), v.get("osmos") and "osmos-" + v["osmos"])), None)
    if exact:
        return exact
    s = norm(served)
    hit = next((k for k, v in catalog().items()  # Strata serves its own ids: family and size both have to be in them
                if len(v.get("strata") or ()) == 2 and norm(v["strata"][0]) in s and norm(v["strata"][1]) in s), None)
    return hit or max((k for k in catalog() if norm(k) in s), key=len, default=DEFAULT_MODEL)


def speeds(engine, model=None):
    """{weights: newest ./harness tune result} for engine, stock and abliterated apart ("?" when an old result's key cannot
    tell). model: a served or catalog id; only results of that model."""
    if engine == "osmos" and model == "deepseek":  # catalog_id() files osmos's osmos-evo results under the default id
        model = DEFAULT_MODEL
    out = {}
    for k, v in sorted(jget(os.path.join(AGENT, "harness-tuned.json"), {}).items(), key=lambda kv: kv[1].get("when", "")):
        if v.get("engine") != engine or not v.get("decode_tps") or (model and catalog_id(v.get("model")) != catalog_id(model)):
            continue
        w = v.get("weights")
        if not has_abl(engine, catalog_id(v.get("model"))):
            w = ""  # no abliterated build of the other models: older results labelled one by the saved answer
        elif not w:  # results before "weights" was saved: the weights are only in the key
            keys = {x: hw_key(engine, v.get("model"), x, catalog_id(v.get("model"))) for x in ("stock", "abliterated")}
            w = next((x for x, kx in keys.items() if kx == k), "?") if keys["stock"] != keys["abliterated"] else "?"
        out[w] = v
    if len(out) > 1:
        out.pop("?", None)  # an unlabelled old result beside labelled ones only confuses
    return out


def speed_text(engine, model=None):
    """'stock 34.3 t/s decode, 469 prefill (2026-11-15); abliterated ...', or '' when nothing was measured."""
    return "; ".join(f"{'' if w in ('?', '') else w + ' '}{tps(v['decode_tps'])} decode, {v.get('prefill_tps', '?')} prefill "
                     f"({v.get('when', '?')}{'' if v.get('protocol') == BENCH_ID else ', old probe'})" for w, v in speeds(engine, model).items())


def heap_holder(running):
    """Every engine we ship a launcher for that is up: only one stays loaded, so starting another stops these first."""
    return [e for e in running if PROFILES["engines"].get(e, {}).get("script")]


def engine_menu(running, esc=None):
    """One screen: state, model, last speed, what you lose, memory conflicts. -> engine name, or BACK."""
    cur = (active() or {}).get("engine")
    hw = hardware()  # fresh box: the recommended engine, halogen where it can run, then the NVIDIA engines on an NVIDIA box, then engines we can start for you
    rec = recommend(hw, capacity())["engine"]
    order = sorted(PROFILES["engines"], key=lambda e: (e != cur, e not in running, e != rec, not (hw["npu"] and e == "halogen"),
                                                       not (hw["gpu"] == "nvidia" and e == "strata"),
                                                       "script" not in PROFILES["engines"][e], e))
    holder = heap_holder(running)
    # an engine without a launcher is yours to start: listed only while it answers, the rest share one row
    others = [e for e in order if not PROFILES["engines"][e].get("script") and e not in running]
    shown = [e for e in order if e not in others]
    vers = {e: installed_version(e) for e in shown}
    # the model each would run: what it serves, else the saved answer (start-qwen36.sh serves Qwen3.6 unless that answer is flash-next or Ornith)
    would = lambda e: (running.get(e, {}).get("models") or [None])[0] or ("qwen36-q4" if e == "llamacpp" and model_pref() != DEFAULT_MODEL and engine_model(e) == DEFAULT_MODEL else engine_model(e))  # noqa: E731
    speed = {e: decode_text(e, would(e)) for e in shown}
    # the family only (the quant is in the model menu), except the 27B, whose Q4/Q8 differ a lot
    mod = {e: short_model(catalog_id(would(e))) if "27B" in model_name(catalog_id(would(e))) else
           engine_title(e, would(e)).split(" · ", 1)[1].split(" (")[0].split(", ")[0] for e in shown}
    mod = {e: n if len(n) <= 24 else n[:23] + "…" for e, n in mod.items()}  # a served id can be ~40 columns: gum cuts a row at the window edge
    tag = {e: ", ".join(t for t, on in (("current", e == cur), ("running", e in running), ("recommended", e == rec)) if on) for e in shown}
    cols = [{e: ename(e) for e in shown}, vers, mod, speed, tag]
    w = [max(map(len, c.values())) for c in cols]
    labels = {"  ".join(f"{c[e]:<{w[i]}}" for i, c in enumerate(cols) if w[i]).rstrip(): e for e in shown}
    other = f"Another server on this box ({', '.join(map(ename, others))})"
    keep = [ename(e) for e in order if PROFILES["engines"][e].get("loses") == "nothing"]
    lost = sorted({PROFILES["engines"][e].get("loses") for e in order} - {"nothing", None})
    lost = [x.split(" (")[0] for x in lost]  # 'NPU tools (guard, triage, dedup)': the name is enough on one line
    notes = ["; ".join(([f"only {', '.join(keep)} keep{'s' if len(keep) == 1 else ''} the {', '.join(lost)}"] if keep and lost else [])
                       + ([f"starting another stops {', '.join(map(ename, holder))}"] if holder else []))]
    if any(speed.values()):
        notes.append("model = what each would run; t/s measured here, blank = not yet")
    while True:
        choice = choose("Which engine?", [*labels] + ([other] if others else []), False, esc, [n for n in notes if n])
        if choice is BACK or choice in labels:
            return BACK if choice is BACK else labels[choice]
        ports = {f"{ename(e)} on :{PROFILES['engines'][e]['port']}": e for e in others}
        pick = choose("Which server will you run? the harness connects to it, you start it", list(ports), False, BACK)
        if pick is not BACK:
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


def engine_containers(engine):
    """Ids of the containers serving engine. halogen and gufo run in containers whose image name says so, so an unrelated
    container on the same port is left alone; any other engine is matched by port alone."""
    port = PROFILES["engines"][engine]["port"]
    ids = tool("docker", "ps", "-q", "--filter", f"publish={port}").stdout.split()
    if engine not in ("halogen", "gufo"):
        return ids
    return [i for i in ids if engine in tool("docker", "inspect", "-f", "{{.Config.Image}}", i).stdout.lower()]


def stop_engine(engine, running):
    port = PROFILES["engines"][engine]["port"]
    cid = engine_containers(engine)
    if cid:
        tool("docker", "stop", "-t", "30", *cid)
    elif not stop_process(port):  # Strata runs as a plain process, not a container
        print(f"  could not find what serves {ename(engine)} on :{port}; stop it yourself")
        return False
    # the ling-tiny sidecar is a GPU llama-server holding ~8 GiB too (measured: GTT 9.7 -> 1.5 GiB when stopped);
    # it restarts on demand, so stopping it here frees the memory for the next engine
    tool("systemctl", "--user", "stop", "ling-tiny.service")
    for _ in range(10):
        if gtt_gb() < 3:
            break
        time.sleep(2)
    print(f"  {mem_after_stop()}")
    return True


def free_gb(path):
    """GB free where path is, or would be created: the nearest existing parent."""
    while not os.path.isdir(path) and path != os.path.dirname(path):
        path = os.path.dirname(path)
    return shutil.disk_usage(path).free // 2**30


def halogen_ckpt():
    """The stock checkpoint: its folder also holds what every halogen checkpoint needs (tokenizer, n-gram, npu/)."""
    return subprocess.run(["bash", os.path.join(REPO, "server", "start-halogen.sh"), "--print-stock"], capture_output=True, text=True).stdout.strip()


# ---------- weights (stock / abliterated), one saved answer the halogen and gufo launchers read ----------
WEIGHTS = os.path.join(AGENT, "harness-weights")
WEIGHTS_ENGINES = {"halogen": ("--print-ckpt", 89), "gufo": ("--print-model", 112), "osmos": ("--print-weights", 1),
                   "llamacpp": ("--print-lora", 1), "ciru": ("--print-model", 1)}  # launcher flag, download GB (llamacpp: a 2.3 MB LoRA over
# the stock GGUF; ciru: ~0.3 GB of SC117's edit patched into a copy of the stock weights)
WEIGHTS_ASK = (*WEIGHTS_ENGINES, "strata")  # strata: the answer picks which model scripts/install-strata.sh installs and starts
WEIGHTS_LABELS = {"stock": "stock Qwen3.8-Flash-Next (default)",
                  "abliterated": "abliterated (refusals removed; docs/ENGINES.md)"}


def has_abl(engine, m):
    """engine loads an abliterated build of catalog model m: the Qwen rows on the engines that ask, Inkling on CIRU only."""
    return engine == "ciru" and m == "inkling2-mini" or engine in WEIGHTS_ASK and m in ABLITERATED


def weights_pref():
    try:
        return open(WEIGHTS).read().strip() or "stock"
    except OSError:
        return "stock"


def weights_file(engine):
    """The main weights file the engine's launcher will load with the saved answer (it may not exist yet)."""
    c = PROFILES["engines"][engine]
    return subprocess.run(["bash", os.path.join(REPO, c["script"]), WEIGHTS_ENGINES[engine][0]], capture_output=True, text=True).stdout.strip()


def weights_download_gb(engine):
    """GB scripts/download-abliterated.sh still has to fetch: 0 when complete; gufo also needs the stock MTP head."""
    if engine == "osmos":  # libosmos's installer (run by start-osmos.sh) reuses its own cache or fetches the 0.6 GB patch itself
        return 0
    f = weights_file(engine)
    if not os.path.isfile(f):
        return WEIGHTS_ENGINES[engine][1]
    mtp = os.path.join(os.path.dirname(os.path.dirname(f)), "mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf")
    return 5 if engine == "gufo" and not os.path.isfile(mtp) else 0


def weights_labels(engine):
    """The stock/abliterated labels to offer: a profile's own (osmos runs DeepSeek, not Qwen), else the Qwen ones."""
    return PROFILES["engines"].get(engine, {}).get("weights_labels") or WEIGHTS_LABELS


def ask_weights(engine, back=False):
    """Which weights the engine loads by default; current answer first. -> True if the answer changed, or BACK.
    Not asked for a model without an abliterated build (Qwen3.6, Strata's packs, Inkling off CIRU): the model menu switches to one."""
    m = engine_model(engine)
    if engine not in WEIGHTS_ASK or not sys.stdin.isatty() or engine == "osmos" and osmos_own() or \
            engine in ("halogen", "gufo", "strata", "llamacpp") and m not in ABLITERATED or engine == "ciru" and not has_abl(engine, m):
        return False
    cur = weights_pref()
    labels = {"stock": f"stock {quant_of(m)} (Unsloth)", "abliterated": f"abliterated {quant_of(m)} (huihui-ai; refusals removed)"} \
        if m != DEFAULT_MODEL and engine != "ciru" else weights_labels(engine)
    opts = sorted(labels, key=lambda k: k != cur)
    measured = speeds(engine, m)  # this model only: another model's speed is not what these weights give
    got = " · ".join(f"{w + ' ' if w else ''}{tps(v['decode_tps'])}" for w, v in measured.items() if w != "?")
    notes = ["one answer for every engine, used on its next start" + ("; Strata's abliterated = gufo's shards" if engine == "strata" else "")]
    w = max(map(len, labels.values()))
    rows = {(f"{labels[k]:<{w}}  current" if k == cur else labels[k]): k for k in opts}
    choice = choose(f"Which weights for {ename(engine)}?", list(rows), False, BACK if back else None,
                    notes + ([f"measured here: {got}"] if got else []))
    if choice is BACK:
        return BACK
    pick = rows[choice]
    os.makedirs(AGENT, exist_ok=True)
    open(WEIGHTS, "w").write(pick + "\n")
    return pick != cur


def stock_ready(quant=DEFAULT_QUANT):
    """Every shard of the stock quant is on disk (scripts/download-stock.sh puts them there; Strata and an unpicked
    gufo use UD-Q4_K_XL). Shard 1 is tiny and lands first, so it alone proves nothing."""
    first = subprocess.run(["bash", os.path.join(REPO, "server", "start-gufo-flashnext.sh"), "--print-model"], capture_output=True, text=True,
                           env=dict(os.environ, GUFO_WEIGHTS="stock", GUFO_QUANT=quant)).stdout.strip()
    m = re.search(r"-00001-of-(\d{5})\.gguf$", first)
    return bool(m) and all(os.path.isfile(first.replace("-00001-of-", f"-{i:05d}-of-")) for i in range(1, int(m.group(1)) + 1))


G27_DRAFT = "Qwen3.8-27B-DFlash2-Q4_K_M.gguf"  # same name in server/start-gufo-flashnext.sh and scripts/download-qwen38-27b.sh


def is_27b(m):
    return m in ("qwen38-27b", "qwen38-27b-q8")


def g27_ready(model="qwen38-27b"):
    """The 27B target (Q4 or Q8), its DFlash2 draft and the vision projector are all in the folder the gufo launcher reads."""
    first = subprocess.run(["bash", os.path.join(REPO, "server", "start-gufo-flashnext.sh"), "--print-model"], capture_output=True, text=True,
                           env=dict(os.environ, GUFO_FAMILY=model)).stdout.strip()
    d = os.path.dirname(first)
    return bool(first) and all(os.path.isfile(os.path.join(d, f)) for f in (os.path.basename(first), G27_DRAFT, "mmproj-BF16.gguf"))


def strata_installed():
    """Strata's setup already installed the saved model (--print-run: its run-<model>.sh exists; Flash-Next also needs the saved weights answer)."""
    return bool(subprocess.run(["bash", os.path.join(REPO, "server", "start-strata.sh"), "--print-run"], capture_output=True, text=True).stdout.strip())


def strata_how():
    """How scripts/install-strata.sh installs Strata here: its Docker image by default, a source build otherwise."""
    img = subprocess.run(["bash", os.path.join(REPO, "server", "start-strata.sh"), "--print-image"], capture_output=True, text=True).stdout.strip()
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


def plan_start(engine, running, ask_start=True, ask=True):
    """Ask everything starting engine needs (stop the memory holder, download, start); nothing runs yet.
    ask_start=False (start.sh): starting the saved engine needs no question, only stopping another one does.
    ask=False (./setup.sh): no question at all, its "about to" list and Continue? confirm the whole plan.
    -> plan dict, or None when there is no launcher or the user declined."""
    yes = ask_yn if ask else (lambda q, default=False, notes=(): True)
    c = PROFILES["engines"][engine]
    if not c.get("script"):
        print(f"{ename(engine)} is not running on :{c['port']}: {c.get('start', 'start it yourself, then pick it again')}")
        return None
    plan = {"stop": [], "download": False, "weights": None}
    if engine == "osmos":  # its expert cache is sized from what is free at start: ~6 GiB less measured 34 -> 24 t/s
        print("Tip: close browsers and other big apps before osmos starts. It caches\n"
              "  experts in whatever memory is free, and every GiB it misses is read from the SSD, slowing decode.")
    flint = engine == "halogen" and engine_model(engine) != DEFAULT_MODEL  # Flint's preview image: GPU only, its own weights
    if engine == "halogen" and not flint:
        problems = halogen_preflight()
        if problems:
            print(f"halogen cannot start on this box yet (nothing was downloaded):" + "".join(f"\n  \u2717 {p}" for p in problems))
            return None
    holder = [e for e in heap_holder(running) or [] if e != engine]
    if holder:
        if not yes(f"Stop {', '.join(map(ename, holder))}? only one engine stays loaded, {ename(engine)} needs the GPU memory; the ling-tiny sidecar stops too"):
            return None
        plan["stop"] = holder
    if flint and subprocess.run(["bash", os.path.join(REPO, c["script"]), "--check"], capture_output=True).returncode:
        free = free_gb(os.path.expanduser("~"))
        if not yes(f"Download Flint's int4 weights for halogen's preview image? RecursiveSI's, ~{catalog()['flint-q4']['halogen_gb']} GB, {free} GB free, resumable"):
            return None
        plan["halogen_flint"] = True
    if engine == "halogen" and not flint and not os.path.isfile(halogen_ckpt()):
        base = os.environ.get("HALOGEN_MODELS") or os.path.expanduser("~/models")  # scripts/download-halogen.sh's folder
        free, need = free_gb(base), PROFILES["recommend"]["halogen_download_gb"] + 11  # the script's margin: 135 for 124
        if free < need:  # before the question: nobody should agree to a download that cannot finish
            print(f"halogen needs ~{need} GB for its download and only {free} GB are free where {base} is.\n"
                  f"  Free some space, or put it on a bigger disk: HALOGEN_MODELS=/path/to/models ./setup.sh (the folder is remembered).")
            return None
        if not yes(f"Download the halogen checkpoint? not on this box yet: ~124 GB into {base}, {free} GB free, "
                      "resumable, checked against the repo afterwards"):
            return None
        plan["download"] = True
    m = engine_model(engine)
    own = m != DEFAULT_MODEL  # another model than Flash-Next: the stock/abliterated answer and its downloads do not apply
    if engine == "strata" and not strata_installed() and own:
        free = free_gb(os.path.expanduser("~"))
        e = catalog()[m]
        if not yes(f"Install Strata for {model_name(m)}? not installed yet; it downloads ~{e['download_gb']} GB, {free} GB free, resumable",
                   False, [f"the install {strata_how()}"]):
            return None
        plan["install"] = "strata"
    elif engine == "strata" and not strata_installed():
        free = free_gb(os.path.expanduser("~"))
        what = "uses gufo's orca-uncensored shards in place" if weights_pref() == "abliterated" else "uses the stock UD-Q4_K_XL that gufo shares in place"
        if not yes(f"Install Strata for the {weights_pref()} weights? not installed yet; it {what}",
                   False, [f"the install {strata_how()}; no weights download"]):
            return None
        plan["install"] = "strata"
        # abliterated Strata runs gufo's orca-uncensored shards in place: say so now, not when the install fails
        if weights_pref() == "abliterated" and not os.path.isfile(weights_file("gufo")):
            if not yes(f"Download gufo's abliterated GGUF? the abliterated Strata model; ~{WEIGHTS_ENGINES['gufo'][1]} GB, {free} GB free, resumable",
                       False, ["gated: accept its terms on Hugging Face and run `hf auth login` first"]):
                return None
            plan["weights"], plan["weights_gb"] = "gufo", WEIGHTS_ENGINES["gufo"][1]
    # gufo and Strata share one stock GGUF (Unsloth's UD-Q4_K_XL, latest Dynamic): fetch it once, whichever comes first.
    # gufo may follow the hardware pick to a smaller quant; Strata only runs UD-Q4_K_XL.
    q = saved_quant(engine)
    # llama.cpp needs the stock GGUF for both answers: abliterated is a LoRA on top of it
    if (engine in ("gufo", "strata") and weights_pref() == "stock" or engine == "llamacpp") and not own and not stock_ready(q):
        free = free_gb(os.path.expanduser("~"))
        if not yes(f"Download the stock weights? Unsloth {q}, "
                      f"{'shared by gufo and Strata' if q == DEFAULT_QUANT else 'picked for this hardware'}; "
                      f"~{quant_gb(q)} GB, {free} GB free, resumable"):
            return None
        plan["stock"] = q
    if engine == "gufo" and is_27b(m) and not g27_ready(m):
        free = free_gb(os.path.expanduser("~"))
        # Q4 and Q8 share the draft and projector: the script counts only the missing files
        r = subprocess.run(["bash", os.path.join(REPO, "scripts", "download-qwen38-27b.sh"), "--print-gb"], capture_output=True, text=True,
                           env=dict(os.environ, GUFO_FAMILY=m)).stdout.strip()
        gb = int(r) if r.isdigit() else catalog()[m]["download_gb"]
        if not yes(f"Download Qwen3.8 27B {'UD-Q8_K_XL' if m.endswith('-q8') else 'UD-Q4_K_XL'}{' abliterated (huihui-ai)' if m in ABLITERATED and weights_pref() == 'abliterated' else ''}? "
                      f"~{gb} GB of {catalog()[m]['download_gb']} still to fetch (target, DFlash2 draft, vision projector), {free} GB free, resumable"):
            return None
        plan["g27"], plan["g27_gb"] = m, gb
    if engine == "gufo" and catalog().get(m, {}).get("gufo_min"):  # Inkling 2 Mini: a model newer gufo releases added
        have, need = engine_have("gufo"), catalog()[m]["gufo_min"]
        if (_ver(have) or ("v", ())) < _ver(need):
            print(f"gufo {have or '?'} cannot load {model_name(m)}: it needs gufo {need} or newer. Upgrade first: scripts/upgrade-gufo.sh")
            return None
        if subprocess.run(["bash", os.path.join(REPO, c["script"]), "--check"], capture_output=True).returncode:
            free = free_gb(os.path.expanduser("~"))
            if not yes(f"Download {model_name(m)} for gufo? Unsloth's UD-Q4_K_XL + its DSpark drafter, ~{catalog()[m]['download_gb']} GB, {free} GB free, "
                       "fetched and checked by `gufo model install`"):
                return None
            plan["gufo_model"] = True
    if engine == "osmos" and osmos_own() and subprocess.run(["bash", os.path.join(REPO, c["script"]), "--check"], capture_output=True).returncode:
        free = free_gb(os.path.expanduser("~"))
        if not yes(f"Download osmos's {model_name(m)} pack ({catalog()[m]['osmos']})? ~{catalog()[m]['download_gb']} GB, {free} GB free, "
                      "fetched and checked by libosmos's installer"):
            return None
        plan["osmos_pack"] = True
    if engine == "ciru" and subprocess.run(["bash", os.path.join(REPO, c["script"]), "--check"], capture_output=True,
                                           env=dict(os.environ, CIRU_WEIGHTS="stock")).returncode:  # the abliterated folder is asked below
        free = free_gb(os.path.expanduser("~"))
        what = f"its vLLM ROCm runtime (a Python venv, ~20 GB) and {model_name(m)} with the DFlash 2 drafter (~23 GB)"
        if not yes(f"Install CIRU for {model_name(m)}? {what}, {free} GB free, no sudo; CIRU's installer checks every checksum"):
            return None
        plan["ciru_install"] = True
    gb = weights_download_gb(engine) if engine in WEIGHTS_ENGINES and (not own or engine == "ciru" and has_abl(engine, m)) and weights_pref() != "stock" else 0
    if gb:
        free = free_gb(os.path.expanduser("~"))
        if not yes(f"Download the {weights_pref()} {ename(engine)} weights? not on this box yet{' (or their MTP head)' * (engine == 'gufo')}; "
                      f"~{gb} GB{', written into a 19 GB copy of the stock weights' * (engine == 'ciru')}, {free} GB free, resumable"):
            return None
        plan["weights"], plan["weights_gb"] = engine, gb
    if engine == "osmos" and not osmos_own() and weights_pref() == "abliterated" and weights_file(engine) == "stock":
        print("  osmos switches to the abliterated patch on start: libosmos reuses it if on disk, else fetches it (0.6 GB)")
    if ask_start and not yes(f"Start {ename(engine)}? it runs in the background", True):  # the log path is printed if it does not answer
        return None
    return plan


def prepare_start(plan, running):
    """The parts of a start plan an upgrade also needs first: stop the memory holder, download. Runs once (clears them)."""
    stop, dl, wd = plan["stop"], plan["download"], plan.get("weights")
    plan["stop"], plan["download"], plan["weights"] = [], False, None
    if any(not stop_engine(e, running) for e in stop or []):
        return False
    if dl and subprocess.run(["bash", os.path.join(REPO, "scripts", "download-halogen.sh"), "--yes"]).returncode:
        return False
    if plan.pop("ciru_install", False) and subprocess.run(["bash", os.path.join(REPO, PROFILES["engines"]["ciru"]["script"]), "--install"]).returncode:
        return False  # before the weights: abliterated CIRU is patched from the stock folder
    if wd and subprocess.run(["bash", os.path.join(REPO, "scripts", "download-abliterated.sh"), wd, "--yes"]).returncode:
        return False  # before the install: abliterated Strata installs on top of gufo's shards
    g27 = plan.pop("g27", False)
    plan.pop("g27_gb", None)
    if g27 and subprocess.run(["bash", os.path.join(REPO, "scripts", "download-qwen38-27b.sh"), "--yes"], env=dict(os.environ, GUFO_FAMILY=g27)).returncode:
        return False
    if plan.pop("osmos_pack", False) and subprocess.run(["bash", os.path.join(REPO, PROFILES["engines"]["osmos"]["script"]), "--install"]).returncode:
        return False
    if plan.pop("halogen_flint", False) and subprocess.run(["bash", os.path.join(REPO, PROFILES["engines"]["halogen"]["script"]), "--install"]).returncode:
        return False
    if plan.pop("gufo_model", False) and subprocess.run(["bash", os.path.join(REPO, PROFILES["engines"]["gufo"]["script"]), "--install"]).returncode:
        return False
    sq = plan.pop("stock", False)
    if sq and subprocess.run(["bash", os.path.join(REPO, "scripts", "download-stock.sh"), "--yes"], env=dict(os.environ, GUFO_QUANT=sq)).returncode:
        return False  # same for stock: Strata installs on top of the shared UD-Q4_K_XL
    inst = plan.pop("install", None)
    return not (inst and subprocess.run(["bash", os.path.join(REPO, "scripts", f"install-{inst}.sh"), "--yes"]).returncode)


def engine_log(engine):
    os.makedirs(LOGDIR, exist_ok=True)
    return os.path.join(LOGDIR, f"{engine}.log")


def start_engine(engine, running, plan=None, wait_s=900):
    """Start an engine we ship a launcher for (halogen, gufo, osmos); asks first unless given a plan. -> True once it answers."""
    plan = plan or plan_start(engine, running)
    if plan is None or not prepare_start(plan, running):
        return False
    c = PROFILES["engines"][engine]
    log = open(engine_log(engine), "w")
    env = dict(os.environ)
    pick = jget(PICK, {}) or {}
    if engine == "gufo" and pick.get("engine") == "gufo" and pick.get("ctx"):
        env.setdefault("GUFO_CTX", str(pick["ctx"]))  # the accepted hardware pick; an explicit GUFO_CTX still wins
    fit = ciru_fit(capacity()) if engine == "ciru" else None
    if fit:  # a 128 GB box gets CIRU's own defaults (1M, 48 GiB); a smaller one a KV pool that fits; explicit values still win
        env.setdefault("CIRU_CTX", str(fit[0]))
        env.setdefault("CIRU_KV_MIB", str(fit[1]))
    proc = subprocess.Popen(["bash", os.path.join(REPO, c["script"])], stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True, env=env)
    t0 = time.time()
    ready = (PROFILES["engines"][engine].get("ready") or "").strip()  # e.g. osmos lists its model while still loading
    try:
        while time.time() - t0 < wait_s:
            # identify() tells the :8080 engines apart: a llama-server of your own there must not pass for the Strata we launched
            if {x["engine"]: x["models"] for x in running_engines()}.get(engine) and not (ready and not answers_ready(c["port"], ready)):
                print(f"\r\033[K  {ename(engine)} is up after {int(time.time() - t0)}s")  # replaces the waiting line and its log excerpt
                return True
            if proc.poll() is not None:  # launchers exec the server: an exited launcher means the start failed
                whole = open(engine_log(engine)).read()
                tail = whole.strip().splitlines()[-3:]
                print(f"\n  {ename(engine)} failed to start:" + "".join(f"\n    {l}" for l in tail))
                if engine == "strata":
                    print("".join(f"\n  -> {x}" for x in strata_doctor.explain(whole)), end="")
                return False
            print("\r\033[K" + wait_line(engine, c["port"], int(time.time() - t0), proc.pid), end="", flush=True)
            time.sleep(3)
    except KeyboardInterrupt:
        print(f"\n  {ename(engine)} keeps loading in the background (pid {proc.pid}); log: {engine_log(engine)}"
              f"\n  up once this answers: curl -s localhost:{c['port']}/v1/models"
              f"\n  then re-run ./setup.sh for what needs it (model pick, speed probe); it reuses the running {ename(engine)}")
        sys.exit(130)  # what is left needs the engine; not_answering's "start it" would start a second one
    print(f"\n  {ename(engine)} did not answer in {wait_s}s; it may still be loading (pid {proc.pid}), see {engine_log(engine)}")
    return False


def wait_line(engine, port, secs, pid):
    """One status line cut to the terminal width (a wrapped line breaks the \\r rewrite): elapsed, disk read so far
    (a load or a checksum is mostly reads), the log's last line."""
    try:
        gb = int(next(l for l in open(f"/proc/{pid}/io") if l.startswith("read_bytes")).split()[1]) / 2**30
    except (OSError, StopIteration, ValueError):
        gb = 0  # not Linux, or the process is gone
    try:
        last = next((l.strip() for l in reversed(open(engine_log(engine), errors="replace").read().splitlines()) if l.strip()), "")
    except OSError:
        last = ""
    s = f"  waiting for {ename(engine)} on :{port} {secs}s" + (f", read {gb:.0f} GB" if gb >= 1 else "") + " (Ctrl-C keeps it loading)"
    return (s + (f" | {last}" if last else ""))[:shutil.get_terminal_size((100, 20)).columns - 1]


def gufo_memory(served):
    """'81 of 124 GiB GPU memory in use', from gufo's last load in its log ('' when the log has none). gufo reserves every
    session's context at load, so a big number at idle is expected, not a second model."""
    try:
        lines = open(engine_log("gufo"), errors="replace").read().splitlines()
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
        route = None if engine_first else ask_route(esc)
        if route is BACK:
            return BACK
        if route and route is not ENGINE_MENU:
            return route
        eng = engine_menu(running, BACK if route else esc)
        if eng is not BACK:
            return eng, None
        if not route:  # the engine menu was the first menu
            return BACK


def not_started(eng, esc):
    """plan_start said no for a named engine (a question declined, or the box cannot run it; it printed why): back, else leave."""
    if esc is BACK:
        print(f"  {ename(eng)} not started; back to the menu")
        return BACK
    sys.exit(f"{ename(eng)} not started. Run ./setup.sh or ./harness config to pick again.")


def not_answering(eng):
    e = PROFILES["engines"][eng]
    return f"{ename(eng)} is not answering on :{e['port']} - {e.get('start', 'start it first')}"


def pick_engine(d, yes, want=None, on_pick=None, esc=None, engine_first=False, ask=True):
    """Questions only: -> (engine, start plan or None if it is already up). Nothing starts here.
    on_pick(engine) runs right after the choice, before any start/stop/download question (the update check).
    ask=False (./setup.sh): no restart/stop/download/start question, its "about to" list confirms them all.
    With esc=BACK every menu inside returns (BACK, None) instead of quitting, so ./harness config can go back."""
    running = {x["engine"]: x for x in d["engines"]}
    if want:
        eng = want.partition("/")[0]
        if eng not in PROFILES["engines"]:
            sys.exit(f"unknown engine {eng}; known: {', '.join(PROFILES['engines'])}")
        c = PROFILES["engines"][eng]
        if serves_other(eng, running):  # ./harness use gufo after a model change in ./harness config
            now, saved = model_name(catalog_id(running[eng]["models"][0])), model_name(engine_model(eng))
            if not (sys.stdin.isatty() and ask_yn(f"Restart {ename(eng)}? it runs {now}, your saved model is {saved}", True)):
                print(f"  ! {ename(eng)} keeps running {now} until it restarts on {saved}")
                return eng, None
            plan = plan_start(eng, {k: v for k, v in running.items() if k != eng}, ask_start=False) or not_started(eng, esc)
            if plan is BACK:
                return BACK, None
            plan["stop"].append(eng)
            return eng, plan
        if c.get("script") and not any(x["port"] == c["port"] for x in d["engines"]):
            # named but down: ask what the wizard asks (stop the memory holder, download) and start it, instead of telling the user to do it by hand
            plan = plan_start(eng, running) or not_started(eng, esc)
            return (BACK, None) if plan is BACK else (eng, plan)
        return eng, None
    if yes or not sys.stdin.isatty():  # unattended: only what is already up, halogen first
        if not running:
            sys.exit("no engine answering on the usual ports. Start one (see docs/ENGINES.md, or `./setup.sh --halogen auto`), then re-run.")
        return next(iter(sorted(running, key=lambda e: e != "halogen"))), None
    if not running:
        yours = [ename(e) for e, c in PROFILES["engines"].items() if not c.get("script")]
        print("\n".join(textwrap.wrap("No engine is running yet. The one you pick is downloaded, installed and started for you, "
                                      f"except {', '.join(yours)}: start those yourself.", term_width())))
    before_pref = model_pref()
    while True:  # Esc in any menu below, or a start that did not happen, comes back to the first menu
        pick = choose_engine(running, esc, engine_first)
        if pick is BACK:
            return BACK, None
        eng, route_model = pick
        # the model answer before this run: ask_route has already saved the new one
        before = before_pref if eng in catalog().get(before_pref, {}).get("engines", ()) else DEFAULT_MODEL
        if not (route_model and route_model != DEFAULT_MODEL) and not offer_recommendation(eng):  # a model picked by name is already answered
            if ask_model(eng, back=True) is BACK:
                continue
        # weights stock/abliterated only mean something for a model with an abliterated build
        weights_changed = ask_weights(eng, back=True) if has_abl(eng, engine_model(eng)) else False
        if weights_changed is BACK:
            continue
        upgrading = on_pick(eng) if on_pick else False
        # the server keeps what it loaded at start: a new default needs a restart (an upgrade restarts it anyway)
        what = "weights" if weights_changed else "model"
        restart = (weights_changed or engine_model(eng) != before or serves_other(eng, running)) and eng in running and not upgrading and (
            not ask or ask_yn(f"Restart {ename(eng)}? it runs other {what} than your new default", True))
        if eng in running and not restart:
            return eng, None
        if upgrading:  # every upgrader starts the engine itself: "Start?" would be a question with only one answer
            print(f"  the {ename(eng)} upgrade starts it")
        plan = plan_start(eng, {k: v for k, v in running.items() if k != eng}, ask_start=not (upgrading or restart), ask=ask)
        if plan:
            break
        print(f"  {ename(eng)} not started; pick again, or Esc at the first menu to {'go back' if esc is BACK else 'quit'}")
    if restart:
        plan["stop"].append(eng)  # prepare_start stops it, start_engine brings it back on the new weights
    return eng, plan


def bring_up(d, eng, plan, yes, mod="", esc=None):
    """Run the start plan (if any), then pick the model. -> (engine, model), or (BACK, None)."""
    if plan:
        if not start_engine(eng, {x["engine"]: x for x in d["engines"]}, plan):
            sys.exit(not_answering(eng))
        d["engines"] = detect()["engines"]
    running = {x["engine"]: x for x in d["engines"]}
    port = PROFILES["engines"][eng]["port"]
    if eng not in running:  # strata / llama.cpp / gufo share :8080: whatever answers there is what you started
        same = [x for x in d["engines"] if x["port"] == port]
        if not same:
            sys.exit(not_answering(eng))
        running[eng] = same[0]  # we started (or you named) eng: keep it, whatever detect calls that port
    models = running[eng]["models"]
    if not models:
        sys.exit(f"{ename(eng)} lists no models")
    if mod and mod not in models:  # a typo'd `use gufo/<model>` used to be written as the model id: pi got 404s until the next use
        sys.exit(f"{ename(eng)} serves {', '.join(models)}, not {mod}")
    # Esc here (the wizard's last question, after install and start) takes the first model: cancel() left the profile on the old engine
    m = mod or choose("Which model?", models, yes, esc if esc is not None else models[0])
    return (BACK, None) if m is BACK else (eng, m)


def pick_target(d, yes, want=None, esc=None, engine_first=False):
    eng, plan = pick_engine(d, yes, want, esc=esc, engine_first=engine_first)
    if eng is BACK:
        return BACK, None
    return bring_up(d, eng, plan, yes, (want or "").partition("/")[2], esc)


# ---------- extras (asked once, answers saved) ----------
EXTRAS = os.path.join(AGENT, "harness-extras.json")
# file extension -> serena language_servers name
LANGS = {".py": "python", ".ts": "typescript", ".tsx": "typescript", ".js": "typescript", ".jsx": "typescript",
         ".go": "go", ".rs": "rust", ".java": "java", ".kt": "kotlin", ".rb": "ruby", ".cs": "csharp",
         ".php": "php", ".swift": "swift", ".c": "cpp", ".cc": "cpp", ".cpp": "cpp", ".h": "cpp"}


IN_MENU = False  # ./harness config: Esc at a yes/no answers No (back to the menu) instead of quitting it


def ask_yn(question, default=False, notes=()):
    """Every yes/no in the wizard: gum choose Yes/No when installed (same look as choose()), else a plain prompt.
    question: 'Headline? one line of detail'; notes: at most one more short line, as in choose()."""
    if not sys.stdin.isatty():
        no_terminal(question, "yes" if default else "no")
        return default
    if shutil.which("gum"):
        # gum choose, not gum confirm: confirm exits 1 for both "No" and Esc, so Esc could not cancel
        print(question_text(question, notes))  # our headline and detail: gum cuts a --header off, and would put it under them
        print(gum_hint("no" if IN_MENU else None))
        # stdout only: gum draws its menu on stderr, so capturing stderr leaves a blank prompt
        r = subprocess.run([*GUM_CHOOSE, "--selected", "Yes" if default else "No", "Yes", "No"],
                           stdout=subprocess.PIPE, text=True)
        out = r.stdout.strip()
        if out in ("Yes", "No"):
            print(out.lower())
            return out == "Yes"
        if r.returncode == 1 and IN_MENU:  # Esc in ./harness config: No, back to the menu like its submenus
            print("no")
            return False
        if r.returncode in (1, 130):  # Esc / Ctrl-C cancel the wizard: a yes/no is not a menu, there is no level above
            cancel()
    print(question_text(question, notes))
    esc = "Esc = no" if IN_MENU else "Esc cancels"
    prompt = ("[Y/n]" if default else "[y/N]") + " " + paint("2", f"(Enter = {'yes' if default else 'no'}, {esc})") + " "
    print(prompt, end="", flush=True)
    while True:
        k = key().lower()
        if k == "\x1b" and IN_MENU:
            print("no")
            return False
        if k == "\x1b":
            cancel()
        if k in ("\r", "\n", "y", "n"):
            a = default if k in ("\r", "\n") else k == "y"
            print("yes" if a else "no")
            return a
        print("\n" + paint("2", f"  y or n, Enter for the default, {esc}") + "\n" + prompt, end="", flush=True)


def sidecar_pref():
    """'1' / '0' / '' (never asked) from the file setup.sh reads."""
    try:
        return open(os.path.join(AGENT, "harness-sidecar")).read().strip()
    except OSError:
        return ""


SIDECAR_MIN_GB = 24  # the sidecar holds ~8 GiB of GPU memory: below this it competes with the main model for the card


def sidecar_default():
    """Default answer for the sidecar: on where the GPU has room (Strix Halo, big cards, or a failed probe), off on small cards."""
    fast = capacity()["fast_gb"]
    return not 0 < fast < SIDECAR_MIN_GB


def set_sidecar(on):
    os.makedirs(AGENT, exist_ok=True)
    open(os.path.join(AGENT, "harness-sidecar"), "w").write("1\n" if on else "0\n")


def ask_sidecar(reconfigure=False):
    """Ask once whether to run the ling-tiny sidecar (default: the GPU size); setup.sh reads the saved answer. Later runs show
    it in the summary and ./harness config changes it; --reconfigure asks again, pre-filled with the saved answer."""
    if not sys.stdin.isatty() or sidecar_pref() and not reconfigure:
        return
    dl = "" if glob.glob(os.path.expanduser("~/.models/ling3.0-tiny/*.gguf")) + glob.glob(os.path.join(REPO, "models/ling3.0-tiny/*.gguf")) else ", first run downloads 4.5 GB"
    saved = sidecar_pref()
    default, fast = (saved == "1") if saved else sidecar_default(), capacity()["fast_gb"]
    room = f"; your GPU has {fast:g} GB, so the default is No" if not default and not saved else ""
    set_sidecar(ask_yn(f"Run the ling-tiny sidecar? ~2x faster commits and compaction, holds ~8 GiB GPU memory{dl}", default,
                       [f"No = the main model writes them{room}"]))


def no_pi():
    """True when the user opted out of pi wiring (file setup.sh reads: 'none'; absent = pi)."""
    try:
        return open(os.path.join(AGENT, "harness-agent")).read().strip() == "none"
    except OSError:
        return False


def ask_agent(reconfigure):
    """Ask once whether to wire pi; No = engine + sidecar only, for opencode or any OpenAI-compatible agent."""
    f = os.path.join(AGENT, "harness-agent")
    if (os.path.exists(f) and not reconfigure) or not sys.stdin.isatty():
        return
    on = ask_yn("Wire pi as your coding agent? No = engine + sidecar only; point opencode or another "
                "OpenAI-compatible agent at the endpoint", True)
    os.makedirs(AGENT, exist_ok=True)
    open(f, "w").write("pi\n" if on else "none\n")


def ask_once(key, question, reconfigure):
    """y/N asked on a terminal, then remembered; --reconfigure asks again."""
    st = jget(EXTRAS, {})
    if (key in st and not reconfigure) or not sys.stdin.isatty():
        return bool(st.get(key))
    st[key] = ask_yn(question)
    jput(EXTRAS, st)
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
            lang = LANGS.get(os.path.splitext(f)[1])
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


def git(*a, timeout=15):
    r = subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout.strip()


def harness_release():
    """Newest release tag (vX.Y.Z) this checkout does not contain yet -> (tag, commits it adds), or None (also offline)."""
    if git("fetch", "--quiet", "--tags", timeout=10)[0]:
        return None
    rc, tags = git("tag", "--list", "v*", "--sort=-v:refname")
    tag = "" if rc else tags.split("\n")[0]
    rc, n = git("rev-list", "--count", f"HEAD..{tag}") if tag else (1, "")
    return (tag, int(n)) if not rc and n.isdigit() and int(n) else None


def harness_update_offer():
    """If a newer harness release is out, offer a fast-forward to it, then restart the wizard on the new code."""
    if not sys.stdin.isatty() or os.environ.get("HARNESS_NO_UPDATE_CHECK") == "1":
        return
    try:
        rel = harness_release()
        if not rel:
            return
        tag, n = rel
        if git("status", "--porcelain")[1]:
            return print(f"harness {tag} is out, but local edits in {REPO} block the update: commit or stash them, then rerun setup")
        print(f"harness {tag} is out ({n} commit(s) newer):")
        print(git("log", "--oneline", "-8", f"HEAD..{tag}")[1])
        if not ask_yn(f"Update to {tag} now? git merge --ff-only, then setup restarts"):
            return
        if git("merge", "--ff-only", "--quiet", tag, timeout=60)[0]:
            return print(f"! update failed (local commits?): run git merge --ff-only {tag} yourself")
        print("updated; restarting setup on the new code\n")
        os.execv(sys.executable, [sys.executable, "-u", *sys.argv])
    except (subprocess.TimeoutExpired, OSError):
        return


def harness_release_notice():
    """start.sh without pi (no harness-update extension): the same once-a-day release check, as one line."""
    stamp = os.path.join(AGENT, "harness-update-stamp")  # shared with extensions/harness-update.ts
    if os.environ.get("HARNESS_NO_UPDATE_CHECK") == "1":
        return
    try:
        if time.time() - os.path.getmtime(stamp) < 86400:
            return
    except OSError:
        pass
    try:
        rel = harness_release()
        os.makedirs(AGENT, exist_ok=True)
        open(stamp, "w").close()
    except (subprocess.TimeoutExpired, OSError):
        return
    if rel:
        notice(f"harness {rel[0]} is out: run ./setup.sh to update")


UPDATE_PREF = os.path.join(AGENT, "harness-update-check")  # same answer file setup.sh and start.sh use


def update_pref():
    """'1' / '0' / '' (never asked); HALOGEN_CHECK_UPDATES=1|0 overrides (name kept for old setups)."""
    try:
        return os.environ.get("HALOGEN_CHECK_UPDATES") or open(UPDATE_PREF).read().strip()
    except OSError:
        return ""


def _ver(s):
    """'Strata 0.1.44.1' / 'v0.40.6' / 'b6312-abc' -> (kind, numbers) to compare, or None."""
    m = re.search(r"\bb(\d{3,})\b|(\d+(?:\.\d+)+)", str(s or ""))
    return None if not m else ("b", (int(m.group(1)),)) if m.group(1) else ("v", tuple(map(int, m.group(2).split("."))))


def pin_value(name, default):
    """scripts/lib-pins.sh in Python: the stored upgrade pin if it was made on top of this launcher default, else the default."""
    try:
        kv = dict(l.split("=", 1) for l in open(os.path.join(AGENT, "harness-pins")).read().splitlines() if "=" in l)
    except OSError:
        return default
    return kv[name] if kv.get(name) and kv.get(f"BASE_{name}") == default else default


def engine_have(engine):
    """The version of engine that is installed here (profiles.json engines.<e>.update.have), or '' when it has none / cannot be told."""
    u = PROFILES["engines"].get(engine, {}).get("update")  # .get: a custom endpoint has no profile entry
    if not u:
        return ""
    # "A | B": the first source that tells (Strata: its Docker image, else its source checkout)
    return next((v for v in (_have(engine, s.split()) for s in u["have"].split(" | ")) if v), "")


def _have(engine, spec):
    kind, *rest = spec
    if kind == "image":  # the image our launcher runs (--print-image): its own version label, '' until it is pulled
        img = subprocess.run(["bash", os.path.join(REPO, rest[0]), "--print-image"], capture_output=True, text=True).stdout.strip()
        v = tool("docker", "image", "inspect", "-f", '{{index .Config.Labels "org.opencontainers.image.version"}}', img).stdout.strip() if img else ""
        return "" if v == "<no value>" else v
    if kind == "pin":  # version pinned in our launcher: known even while the engine is down
        # "pin FILE DEFAULT_VAR PIN_NAME": the launcher's tracked DEFAULT_VAR=0.19.1, unless an upgrade stored a newer pin on top of it
        return pin_value(rest[2], re.search(rf"^{rest[1]}=([0-9.]+)", open(os.path.join(REPO, rest[0])).read(), re.M).group(1))
    if kind == "dir":  # a git checkout our launcher starts (Strata, osmos): its tag, known while the engine is down
        src = subprocess.run(["bash", os.path.join(REPO, rest[0]), "--print-dir"], capture_output=True, text=True).stdout.strip()
        return subprocess.run(["git", "-C", src, "describe", "--tags"], capture_output=True, text=True).stdout.strip()
    return json.load(http(f"http://127.0.0.1:{PROFILES['engines'][engine]['port']}{kind}"))[rest[0]]  # what the running server reports


def installed_version(engine):
    """engine_have for a menu row: 'v0.11.3', or '' when it has none, cannot be told, or the engine is down and only
    its server reports it (llama-server, vLLM, Ollama)."""
    try:
        return vtag(engine_have(engine))
    except Exception:
        return ""


def vtag(v):
    """'Strata 0.2.22' / '0.2.22' / 'v0.2.22' -> 'v0.2.22'; 'b13600' stays as it is."""
    v = (str(v or "").split() or [""])[-1]
    return f"v{v}" if v[:1].isdigit() else v


def image_version(ref):
    """The org.opencontainers.image.version label of a ghcr.io image tag, read from the registry without pulling it."""
    repo, tag = ref.removeprefix("ghcr.io/").rsplit(":", 1)
    tok = json.load(http(f"https://ghcr.io/token?scope=repository:{repo}:pull"))["token"]
    get = lambda path, accept: json.load(urllib.request.urlopen(urllib.request.Request(  # noqa: E731
        f"https://ghcr.io/v2/{repo}/{path}", headers={"Authorization": f"Bearer {tok}", "Accept": accept}), timeout=3))
    m = get(f"manifests/{tag}", "application/vnd.oci.image.index.v1+json,application/vnd.docker.distribution.manifest.list.v2+json,"
                                "application/vnd.oci.image.manifest.v1+json,application/vnd.docker.distribution.manifest.v2+json")
    if "manifests" in m:  # multi-arch index: the amd64 image (every engine image here is x86 only)
        m = get(f"manifests/{next(x['digest'] for x in m['manifests'] if x.get('platform', {}).get('architecture') == 'amd64')}",
                "application/vnd.oci.image.manifest.v1+json,application/vnd.docker.distribution.manifest.v2+json")
    return get(f"blobs/{m['config']['digest']}", "*/*")["config"]["Labels"]["org.opencontainers.image.version"]


def engine_update(engine):
    """-> 'Strata v0.2.22 → v0.2.23 · notes: <release url>' if a newer release of engine exists (engines without an upgrader
    get how to update instead of the notes); '' when current, unknown or offline. Never installs."""
    u = PROFILES["engines"].get(engine, {}).get("update")
    if not u:
        return ""
    notes = ""
    try:
        have = engine_have(engine)
        src, repo = u["latest"].split(":", 1)
        # a Docker install updates by image, published after the GitHub release: ask the registry what the moving tag holds
        img = u.get("image") and subprocess.run(["bash", os.path.join(REPO, u["image"]), "--print-image"], capture_output=True,
                                                text=True, env=dict(os.environ, STRATA_FLOAT="1")).stdout.strip()
        if img:
            new = image_version(img)
            notes = src == "gh" and f"https://github.com/{repo}/releases/tag/{vtag(new)}"
        elif src in ("gh", "ghrev"):
            rel = json.load(http(f"https://api.github.com/repos/{repo}/releases/latest"))
            new, notes = rel["tag_name"], rel.get("html_url")
        if src == "ghrev":  # strix-llama.cpp: releases (v1.1.0), but images are tagged by build: does the image's commit contain it?
            img = subprocess.run(["bash", os.path.join(REPO, u["have"].split()[1]), "--print-image"], capture_output=True, text=True).stdout.strip()
            rev = tool("docker", "image", "inspect", "-f", '{{index .Config.Labels "org.opencontainers.image.revision"}}', img).stdout.strip()
            if json.load(http(f"https://api.github.com/repos/{repo}/compare/{new}...{rev}"))["status"] in ("ahead", "identical"):
                return remember_update(engine, "")
            return remember_update(engine, update_line(engine, have, new, notes))
        if src == "ghcr" and not img:  # highest x.y.z tag
            tok = json.load(http(f"https://ghcr.io/token?scope=repository:{repo}:pull"))["token"]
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
    u = PROFILES["engines"][engine]["update"]
    notes = notes or u.get("notes", "").format(new=vtag(new).lstrip("v"))  # halogen, gufo: their changelog, not a ghcr page
    line = f"{ename(engine)} {vtag(have)} → {vtag(new)}" + (f" · notes: {notes}" if notes else "")
    return line if upgrader(engine) else f"{line} · {u['how'].format(new=vtag(new).lstrip('v'))}"


ENGINE_UPDATE = os.path.join(AGENT, "harness-engine-update.json")  # the last answer, for pi's footer (extensions/harness-status)


def remember_update(engine, line):
    """Save a definite answer of engine_update (newer or current; never offline/unknown) and return it."""
    try:
        jput(ENGINE_UPDATE, {"engine": engine, "line": line})
    except OSError:
        pass  # the footer hint is a nicety: a read-only agent dir must not break the check
    return line


def run_upgrade(eng):
    """Run eng's upgrader. -> True on success, which also drops the saved update line (it names what is now installed)."""
    if subprocess.run(["bash", upgrader(eng)]).returncode:
        return False
    if os.path.exists(ENGINE_UPDATE):
        os.remove(ENGINE_UPDATE)
    return True


def upgrader(eng):
    """scripts/upgrade-<engine>.sh (halogen, gufo, strata, osmos, llamacpp): pull, restart, check, pin, roll back on failure. -> path or None."""
    p = os.path.join(REPO, "scripts", f"upgrade-{eng}.sh")
    return p if os.path.exists(p) else None


# engines whose upgrader stores pins (scripts/lib-pins.sh): launcher, {pin: the launcher's default variable}.
# Strata (Docker): the default is the moving tag its launcher runs; only a rollback pins a digest on top of it.
# osmos: no launcher pin; upgrade-osmos.sh records the tag it checked out (default "") and the tag before it.
ROLLBACK_PINS = {
    "halogen": ("server/start-halogen.sh", {"HALOGEN_IMAGE_TAG": "DEFAULT_TAG", "HALOGEN_IMAGE_DIGEST": "DEFAULT_DIGEST"}),
    "gufo": ("server/start-gufo-flashnext.sh", {"GUFO_VERSION": "DEFAULT_VERSION", "GUFO_DIGEST": "DEFAULT_DIGEST"}),
    "llamacpp": ("server/start-qwen36.sh", {"LLAMACPP_VULKAN_IMAGE": "VULKAN_IMAGE", "LLAMACPP_ROCM_IMAGE": "ROCM_IMAGE"}),
    "strata": ("server/start-strata.sh", {"STRATA_IMAGE": None}),
    "osmos": ("server/start-osmos.sh", {"OSMOS_TAG": None})}


def launcher_out(f, *a, **env):
    return subprocess.run(["bash", os.path.join(REPO, f), *a], capture_output=True, text=True, env={**os.environ, **env}).stdout.strip()


def rollback_pins(eng):
    """-> {pin: (now, prev, default)} for eng's upgrade pins made on the launcher's current default that remember the
    version they replaced."""
    if eng not in ROLLBACK_PINS:
        return {}
    f, names = ROLLBACK_PINS[eng]
    try:
        kv = dict(l.split("=", 1) for l in open(os.path.join(AGENT, "harness-pins")).read().splitlines() if "=" in l)
        if not any(kv.get(f"PREV_{n}") for n in names):  # the common case: no launcher run for Strata / osmos
            return {}
        src = open(os.path.join(REPO, f)).read()
    except OSError:
        return {}
    if eng == "strata":
        default = launcher_out(f, "--print-image", STRATA_FLOAT="1")  # empty for a source install: not covered
    elif eng == "osmos":  # only while the checkout is still the tag the upgrade left
        default = ""
        tag = subprocess.run(["git", "-C", launcher_out(f, "--print-dir"), "describe", "--tags", "--exact-match"], capture_output=True, text=True).stdout.strip()
        if kv.get("OSMOS_TAG") != tag:
            return {}
    out = {}
    for n, var in names.items():
        if var:
            m = re.search(rf"^{var}=(\S+)", src, re.M)
            default = m and m.group(1)
        if (default or eng == "osmos") and kv.get(f"PREV_{n}") and n in kv and kv.get(f"BASE_{n}") == default:
            out[n] = (kv[n], kv[f"PREV_{n}"], default)
    return out


def short_pin(v):
    """'0.21.0' stays; an image ref 'ghcr.io/x@sha256:30370c2067...' -> '30370c206723'."""
    return v.rsplit("@sha256:", 1)[1][:12] if "@sha256:" in v else v


def pin_label(v):
    """A menu label: an image ref by its version label when docker has it ('0.2.22'), else short_pin."""
    lbl = tool("docker", "image", "inspect", "-f", '{{index .Config.Labels "org.opencontainers.image.version"}}', v).stdout.strip() if "/" in v else ""
    return lbl if lbl and lbl != "<no value>" else short_pin(v)


def write_rollback(pins, forget=False):
    """Put each pin back on its PREV value (the launcher default = no stored pin). One step: PREV is dropped.
    forget: only drop PREV (keep the version in force; the rollback row goes away)."""
    path = os.path.join(AGENT, "harness-pins")
    drop = {x for n in pins for x in ((f"PREV_{n}",) if forget else (n, f"BASE_{n}", f"PREV_{n}"))}
    lines = [l for l in open(path).read().splitlines() if l.split("=", 1)[0] not in drop]
    for n, (_, prev, default) in ({} if forget else pins).items():
        if prev != default:
            lines += [f"BASE_{n}={default}", f"{n}={prev}"]
    open(path + ".tmp", "w").write("".join(l + "\n" for l in lines))
    os.replace(path + ".tmp", path)


def halogen_npu():
    """halogen's NPU model dir (beside the stock checkpoint, as scripts/upgrade-halogen.sh finds it), or ''."""
    stock = subprocess.run(["bash", os.path.join(REPO, "server/start-halogen.sh"), "--print-stock"], capture_output=True, text=True).stdout.strip()
    return os.path.join(os.path.dirname(stock), "npu") if stock else ""


def pin_images(eng, pins):
    """-> (image now, image before the upgrade) as docker refs, from the digest pins; (None, None) if there is none."""
    if eng in ("llamacpp", "strata"):
        return next(iter(pins.values()))[:2]
    if eng not in ("halogen", "gufo"):  # osmos: a git checkout, no old build is kept
        return None, None
    n = {"halogen": "HALOGEN_IMAGE_DIGEST", "gufo": "GUFO_DIGEST"}[eng]
    return tuple(f"{ENGINE_REPOS[eng]}@{d}" for d in pins[n][:2]) if n in pins else (None, None)


# the image repos the harness pulls per engine: the only images ./harness prune ever deletes
ENGINE_REPOS = {"halogen": "ghcr.io/peonist-ai/halogen-flash-server", "gufo": "ghcr.io/gufo-org/toolboxes/gufo-runtime",
                "strata": "ghcr.io/niko1221/strata", "llamacpp": "ghcr.io/halo-box/strix-llama.cpp"}
PRUNE_ENGINES = [*ENGINE_REPOS, "ciru", "osmos", "sidecar"]  # ./harness prune with no engine: images where an engine has a repo, weights everywhere


def image_id(ref):
    return tool("docker", "image", "inspect", "-f", "{{.Id}}", ref).stdout.strip() if ref else ""


def current_images(eng):
    """The image refs eng's launcher runs now. strix-llama.cpp: Vulkan (also the sidecar's), and ROCm only while it is in
    use (LLAMACPP_BACKEND=rocm, or a container from it): an opt-in backend, slower here (docs/LLAMACPP.md), ~32 GB."""
    f = ROLLBACK_PINS[eng][0]
    if eng == "gufo":  # no --print-image: the launcher's own pin_value on its default digest
        d = re.search(r"^DEFAULT_DIGEST=(\S+)", open(os.path.join(REPO, f)).read(), re.M)
        return [f"{ENGINE_REPOS[eng]}@{pin_value('GUFO_DIGEST', d.group(1))}"] if d else []
    if eng == "llamacpp":
        vk, rc = (launcher_out(f, "--print-image", LLAMACPP_BACKEND=b) for b in ("vulkan", "rocm"))
        rid = image_id(rc)
        used = os.environ.get("LLAMACPP_BACKEND") == "rocm" or rid and tool("docker", "ps", "-aq", "--filter", f"ancestor={rid}").stdout.strip()
        return [vk, rc] if used else [vk]
    return [launcher_out(f, "--print-image")]


def prune_plan(eng):
    """-> ([(image id, label, bytes)], [halogen NPU backup dirs]) that are neither the version in force nor the rollback.
    Nothing when the version in force cannot be found locally: never guess what is safe to delete."""
    if eng not in ENGINE_REPOS:
        return [], []
    pins = rollback_pins(eng)
    now = {image_id(r) for r in current_images(eng)} - {""}
    if not now:
        return [], []
    # the rollback: halogen/gufo by their digest pin, strix-llama.cpp (each backend) and Strata by the stored image ref
    back = [pin_images(eng, pins)[1]] if eng in ("halogen", "gufo") else [p[1] for p in pins.values()]
    keep = now | {image_id(r) for r in back}
    rocm = image_id(launcher_out(ROLLBACK_PINS[eng][0], "--print-image", LLAMACPP_BACKEND="rocm")) if eng == "llamacpp" else ""
    imgs = []
    for i in dict.fromkeys(tool("docker", "images", "--no-trunc", "-q", ENGINE_REPOS[eng]).stdout.split()):
        if i not in keep:
            info = tool("docker", "image", "inspect", "-f", '{{index .Config.Labels "org.opencontainers.image.version"}}|{{.Size}}', i).stdout.strip()
            ver, _, size = info.rpartition("|")
            lbl = ver if ver and ver != "<no value>" else i.split(":")[-1][:12]
            imgs.append((i, f"{lbl} (ROCm, unused)" if i == rocm else lbl, int(size or 0)))
    dirs = []
    if eng == "halogen" and (npu := halogen_npu()):
        prev = pins.get("HALOGEN_IMAGE_TAG", (None, None))[1]
        dirs = [d for d in glob.glob(f"{glob.escape(npu)}-*") if os.path.isdir(d) and d != f"{npu}-{prev}-backup"
                and re.search(r"-(backup|failed|backup\.part)$", d)]
    return imgs, dirs


def prune_plans(engs):
    """-> {engine: (images, {dir: bytes})} for the engines with something old (prune_plan), and the total bytes."""
    plans = {}
    for e in engs:
        imgs, dirs = prune_plan(e)
        if imgs or dirs:
            plans[e] = (imgs, {d: int((tool("du", "-sb", d).stdout.split() or [0])[0]) for d in dirs})
    return plans, sum(s for imgs, dirs in plans.values() for s in [*(x[2] for x in imgs), *dirs.values()])


GUFO_QUANTS = ("UD-Q4_K_XL", "UD-Q3_K_XL", "UD-IQ3_XXS", "UD-Q5_K_XL")  # start-gufo-flashnext.sh's case
SHARED_Q4 = ("gufo", "strata", "llamacpp")  # who reads gufo's stock UD-Q4_K_XL shards: Strata builds its pack from them, strix-llama.cpp runs Flash-Next on them


def halogen_models_dir():
    """Where scripts/download-halogen.sh fills halogen-qwen3.8-flash-next: HALOGEN_MODELS, the folder it was told (harness-models-dir), else ~/models."""
    try:
        return os.environ.get("HALOGEN_MODELS") or open(os.path.join(AGENT, "harness-models-dir")).read().strip() or os.path.expanduser("~/models")
    except OSError:
        return os.path.expanduser("~/models")


def strata_data_dir():
    """start-strata.sh's data dir: its packs (packs/, built from gufo's shards) and, for a source install, its model folders."""
    return os.environ.get("STRATA_DATA") or os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "local-ai-harness/strata-data")


def osmos_models_dir():
    """start-osmos.sh's OSMOS_MODELS: one folder per pack libosmos laid out, each with its osmos.json."""
    home = os.path.expanduser("~")
    return os.environ.get("OSMOS_MODELS") or os.path.join(home, "LLMBench/models" if os.path.isdir(os.path.join(home, "LLMBench/models")) else "models")


def sidecar_ggufs():
    """The Ling-3.0-tiny GGUF setup.sh downloads (start-ling-tiny.sh's default, or the repo's models/ folder)."""
    return glob.glob(os.path.join(os.path.expanduser("~"), ".models/ling3.0-tiny/*.gguf")) + glob.glob(os.path.join(REPO, "models/ling3.0-tiny/*.gguf"))


def _set_dir(path):
    """The set a launcher's --print-model names: the folder itself (gufo's Inkling install prints it), else the file's folder."""
    return path if os.path.isdir(path) else os.path.dirname(path)


def weight_sets():
    """-> [(engine, label, path, readers)] of the weight sets the harness's scripts downloaded that are on disk, each found through its
    launcher with the answer spelled out (stock and abliterated, every quant); readers: the engines that load it, the one that downloaded
    it first. Never a checkpoint you placed yourself: halogen's folder counts only where download-halogen.sh puts it (the abliterated .hgn
    beside your own stock file does: our script wrote it)."""
    gufo = lambda **env: launcher_out("server/start-gufo-flashnext.sh", "--print-model", **env)
    ciru = lambda w: launcher_out("server/start-ciru.sh", "--print-model", CIRU_WEIGHTS=w)
    q36 = lambda fam, *a: launcher_out("server/start-qwen36.sh", *a, LLAMACPP_FAMILY=fam)
    stock = halogen_ckpt()
    sets = [("halogen", "Flash-Next folder (checkpoint, tokenizer, npu/)", os.path.join(halogen_models_dir(), "halogen-qwen3.8-flash-next"), ("halogen",)),
            ("halogen", "Flash-Next abliterated .hgn", os.path.join(os.path.dirname(stock), "qwen38-flash-next-v2-abliterated.hgn") if stock else "", ("halogen",))]
    sets += [("gufo", f"Flash-Next stock {q}", _set_dir(gufo(GUFO_WEIGHTS="stock", GUFO_QUANT=q)), SHARED_Q4 if q == DEFAULT_QUANT else ("gufo",)) for q in GUFO_QUANTS]
    sets += [("gufo", "Flash-Next abliterated", _set_dir(gufo(GUFO_WEIGHTS="abliterated")), ("gufo", "strata")),  # Strata's abliterated pack = gufo's abliterated shards
             ("gufo", "27B (Q4, Q8, abliterated, draft, projector)", _set_dir(gufo(GUFO_FAMILY="qwen38-27b")), ("gufo",)),
             ("gufo", "Inkling 2 Mini", gufo(GUFO_FAMILY="inkling2-mini"), ("gufo",)),  # the launcher prints the folder here
             ("ciru", "Inkling 2 Mini stock", _set_dir(ciru("stock")), ("ciru",)), ("ciru", "Inkling 2 Mini abliterated", _set_dir(ciru("abliterated")), ("ciru",)),
             ("llamacpp", "Flash-Next abliterated LoRA", q36("flash-next", "--print-lora"), ("llamacpp",))]
    sets += [("llamacpp", f"{os.path.basename(d)} GGUF", d, ("llamacpp",)) for d in (_set_dir(q36(f, "--print-model")) for f in ("qwen36", "flint-q4", "ornith-q4"))
             if d and not d.startswith(strata_data_dir())]  # a GGUF under Strata's data dir is Strata's
    sets += [("strata", f"pack {os.path.basename(d.rstrip('/'))}", d, ("strata",)) for d in glob.glob(os.path.join(glob.escape(strata_data_dir()), "Strata-data/packs/*")) if os.path.isdir(d)]
    sets += [("osmos", f"pack {os.path.basename(d)}", d, ("osmos",)) for d in glob.glob(os.path.join(glob.escape(osmos_models_dir()), "*")) if os.path.isfile(os.path.join(d, "osmos.json"))]
    sets += [("sidecar", "Ling-3.0-tiny GGUF", f, ("sidecar",)) for f in sidecar_ggufs()]
    return [s for s in sets if s[2] and os.path.exists(s[2])]


def in_use_engines():
    """The saved engine and the running ones: their weights stay, whoever's download they read."""
    return {e for e in (saved_engine(), *(x["engine"] for x in running_engines())) if e}


def weight_plan(engs, live=None):
    """-> [(engine, label, path, bytes, readers)] of the engs' downloaded weight sets (weight_sets) that nothing in use loads. In use: what
    the saved and running engines' launchers resolve with the saved answers (Strata and the Flash-Next LoRA read gufo's UD-Q4_K_XL shards)
    and the sidecar's GGUF while the sidecar is on or up. live: the engines to treat as in use (a switch names its own)."""
    live = in_use_engines() if live is None else live
    try:
        quant = open(QUANT_FILE).read().strip() or DEFAULT_QUANT
    except OSError:
        quant = DEFAULT_QUANT
    # what gufo loads: --print-model alone answers about Flash-Next whatever the saved model, so the saved answers go in explicitly
    saved = lambda **env: launcher_out("server/start-gufo-flashnext.sh", "--print-model", **{**dict(GUFO_FAMILY=engine_model("gufo"), GUFO_WEIGHTS=weights_pref(), GUFO_QUANT=quant), **env})
    loads = {"halogen": lambda: [halogen_ckpt(), launcher_out("server/start-halogen.sh", "--print-ckpt")],
             "gufo": lambda: [saved()],
             "strata": lambda: [saved(GUFO_FAMILY=DEFAULT_MODEL, GUFO_QUANT=DEFAULT_QUANT), *glob.glob(os.path.join(glob.escape(strata_data_dir()), "Strata-data/packs/*"))],
             "ciru": lambda: [launcher_out("server/start-ciru.sh", "--print-model")],
             "llamacpp": lambda: [launcher_out("server/start-qwen36.sh", "--print-model"), launcher_out("server/start-qwen36.sh", "--print-lora")],
             "osmos": lambda: [os.path.join(osmos_models_dir(), launcher_out("server/start-osmos.sh", "--print-pack"))]}
    used = [p for e in live for p in loads.get(e, lambda: [])()] + (sidecar_ggufs() if sidecar_pref() != "0" or sidecar_up() else [])
    out = [(e, l, p, r) for e, l, p, r in weight_sets() if e in engs and not any(u == p or u.startswith(p + "/") for u in used if u)]
    return [(e, l, p, int((tool("du", "-sb", p).stdout.split() or [0])[0]), r) for e, l, p, r in out
            if not any(p != q and p.startswith(q + "/") for _, _, q, _ in out)]  # a file inside a folder that goes too is counted with it


def prune(engs, yes=False, weights=True):
    """Delete the engines' old images and NPU backups and, with weights, the downloaded weight sets nothing in use loads (weight_plan).
    A terminal ticks the rows to delete (pick_rows: Enter on nothing deletes nothing); no terminal only lists them. yes: every row, no
    question (after a passing upgrade, images only). -> bytes freed."""
    size = lambda b: f"{b / 1e9:.1f} GB" if b >= 10**9 else f"{b / 10**6:.0f} MB"
    saved, running = saved_engine(), {x["engine"] for x in running_engines()}
    live = {saved} | (running - {None})
    plans, _ = prune_plans(engs)
    unused = weight_plan(engs, live=live) if weights else []  # [(engine, label, path, bytes, readers)]
    # a halogen NPU backup inside a folder the weights step deletes goes with it: listed and counted once
    plans = {e: (imgs, {d: b for d, b in dirs.items() if not any(d.startswith(p + "/") for _, _, p, _, _ in unused)}) for e, (imgs, dirs) in plans.items()}
    rows = [(e, f"{lbl} [{i.split(':')[-1][:12]}], old version", s, "image", i, (e,)) for e, (imgs, _) in plans.items() for i, lbl, s in imgs]
    rows += [(e, f"NPU backup {os.path.basename(d)}", s, "dir", d, (e,)) for e, (_, dirs) in plans.items() for d, s in dirs.items()]
    rows += [(e, l, s, "weights", p, r) for e, l, p, s, r in unused]
    if not rows:
        return 0 if yes else print("  nothing old to delete") or 0
    item = lambda l, s, r: f"{l} ({size(s)})" + (f" · also read by {', '.join(map(ename, r[1:]))}" if len(r) > 1 else "")  # a row: the set, then who else loads it
    ours = {e for e in live if PROFILES["engines"].get(e, {}).get("script")}  # vllm, ollama, your own llama-server run weights that are not ours
    who = lambda e: f"{ename(e)} ({', '.join(t for t, ok in (('saved', e == saved), ('running', e in running)) if ok)})"
    in_use = f"in use now: {', '.join(map(who, sorted(ours)))}; {'its' if len(ours) == 1 else 'their'} weights and every engine's version in force and rollback stay" if ours \
        else "nothing of ours is in use; every engine's version in force and rollback stay"
    if not yes:
        if not sys.stdin.isatty():
            print(f"  {in_use}")
            print(f"  nothing in use anymore, {size(sum(r[2] for r in rows))}:")
            for e in dict.fromkeys(r[0] for r in rows):
                print(f"    {ename(e)}: " + "; ".join(item(l, s, r) for x, l, s, _, _, r in rows if x == e))
            return print("  ./harness prune --yes deletes them") or 0
        menu = [f"everything ({size(sum(r[2] for r in rows))})"] + [f"{ename(e)}: {item(l, s, r)}" for e, l, s, _, _, r in rows]
        picked = pick_rows("Delete which? only the ticked rows go; Enter on nothing deletes nothing", menu, esc=BACK if IN_MENU else None,
                           notes=[in_use] + (["a deleted weight set is a fresh download again; gufo's abliterated build is a gated repo"] if unused else []))
        if picked is BACK:
            return 0
        rows = rows if menu[0] in picked else [r for r, m in zip(rows, menu[1:]) if m in picked]
        if not rows:
            return 0
    freed = 0
    for _, lbl, s, kind, key, _ in rows:
        if kind == "image":  # untag it everywhere, then the id; no -f: docker refuses an image a container uses
            tags = tool("docker", "image", "inspect", "-f", '{{join .RepoTags " "}}', key).stdout.split()
            r = tool("docker", "rmi", *tags, key)
            if tool("docker", "image", "inspect", key).returncode:
                freed += s
            else:
                print(f"  ! kept {lbl}: {((r.stderr or r.stdout).strip().splitlines() or ['docker refused'])[-1]}")
        elif kind == "dir":
            shutil.rmtree(key, ignore_errors=True)
            freed += 0 if os.path.exists(key) else s
        else:
            try:
                shutil.rmtree(key, ignore_errors=True) if os.path.isdir(key) and not os.path.islink(key) else os.remove(key)
            except OSError:
                pass
            freed += 0 if os.path.lexists(key) else s
    print(f"  freed {size(freed)}")
    return freed


def cmd_prune(a):
    """./harness prune [engine] [--yes]: delete old engine versions and the downloaded weights nothing in use loads (every engine by default)."""
    prune([a.engine] if a.engine else PRUNE_ENGINES, a.yes)


def forget_rollback(eng, pins):
    """Keep the version in force: drop PREV, then delete every older version (its image, halogen's NPU backups)."""
    write_rollback(pins, forget=True)
    prune([eng], yes=True, weights=False)
    print(f"  {ename(eng)} stays on {pin_label(next(iter(pins.values()))[0])}; no rollback until the next upgrade")


def rollback_engine(eng):
    """./harness config: undo eng's last upgrade (no checks: the previous version passed them when it was pinned),
    or keep the new version and delete the previous one."""
    pins = rollback_pins(eng)
    now, prev, _ = next(iter(pins.values()))
    ln, lp = pin_label(now), pin_label(prev)
    opt_back, opt_keep = (f"Roll back to {lp}  (rebuilds and checks it, a few minutes)", f"Keep {ln}  (nothing to delete: osmos builds in place)") if eng == "osmos" else \
        (f"Roll back to {lp}  (restarts {ename(eng)} if running)", f"Keep {ln}, delete older versions  (frees their disk)")
    pick = choose(f"{ename(eng)} {ln}: roll back, or keep it?", [opt_back, opt_keep], False, esc=BACK)
    if pick is BACK:
        return
    if pick == opt_keep:
        return forget_rollback(eng, pins)
    if eng == "osmos":  # a source build: upgrade-osmos.sh checks out, rebuilds, checks, and goes back to now if that fails
        if subprocess.run(["bash", upgrader(eng), prev]).returncode:
            return print(f"! the rollback to {lp} failed; osmos stays on {ln}")
        return write_rollback(rollback_pins(eng), forget=True)  # one step: no row offering {ln} again
    running = {x["engine"]: x for x in detect()["engines"]}
    others = {k: v for k, v in running.items() if k != eng}
    plan = plan_start(eng, others, ask_start=False) if eng in running else None
    if eng in running and (plan is None or not stop_engine(eng, running)):
        return
    write_rollback(pins)
    if eng == "halogen":  # the upgrade refreshed the NPU files and kept the old set: give the old image what it was validated on
        npu = halogen_npu()
        old, keep = f"{npu}-{prev}-backup", f"{npu}-{now}-backup"
        if npu and os.path.isdir(old) and os.path.isdir(npu):
            shutil.rmtree(keep, ignore_errors=True)
            os.rename(npu, keep)
            os.rename(old, npu)
            print(f"  NPU files restored ({now}'s set kept at {keep})")
    print(f"  {ename(eng)} pinned to {lp}" + ("" if eng in running else "; applies on its next start"))
    if eng in running:
        start_engine(eng, others, plan)


def update_offer(eng):
    """Ask once whether to check for engine updates, then check eng. -> 'Strata v0.2.22 → v0.2.23' if the user wants the safe
    upgrade (engines with an upgrader; run later, after all questions), else ''; others get a notice with the command."""
    pref = update_pref()
    if not pref and sys.stdin.isatty():
        pref = "1" if ask_yn("Check for engine updates on setup/start? one short network call; never installs without asking") else "0"
        os.makedirs(AGENT, exist_ok=True)
        open(UPDATE_PREF, "w").write(pref + "\n")
    if pref != "1" or not sys.stdin.isatty():
        return ""
    msg = engine_update(eng)
    return msg.split(" · ")[0] if msg and offer_upgrade(eng, msg) else ""


def offer_upgrade(eng, msg):
    """The update notice, then 'Upgrade now?' when eng has an upgrader. -> True if yes."""
    notice(msg)
    return bool(upgrader(eng)) and ask_yn(f"Upgrade {ename(eng)} now? restarts it, checks it, rolls back on failure")


def monitor_cmd(eng, url=None, once=False):
    """argv of the live monitor for an engine, or None. Strata: its own `strata monitor` (Textual, optional: Strata's
    venv has it when its setup installed the monitor requirements; --once needs none), else our scripts/halogen-top.sh
    --strata. halogen: halogen-top.sh. Any other engine whose /metrics is vLLM-style (CIRU, osmos, vLLM): halogen-top.sh
    --vllm (not for --once: that one's tail below prints and returns). Else none."""
    top = os.path.join(REPO, "scripts", "halogen-top.sh")
    if eng == "halogen":
        return ["bash", top, *([url] if url else [])]
    if eng != "strata":
        url = url or f"http://127.0.0.1:{PROFILES['engines'].get(eng, {}).get('port', 8000)}"
        try:
            vllm = not once and "vllm:" in urllib.request.urlopen(url.rstrip("/") + "/metrics", timeout=2).read().decode("utf-8", "ignore")
        except (OSError, ValueError):
            vllm = False  # down, or no /metrics
        return ["bash", top, "--vllm", url] if vllm else None
    d = subprocess.run(["bash", os.path.join(REPO, "server", "start-strata.sh"), "--print-dir"], capture_output=True, text=True).stdout.strip()
    py = os.path.join(d, ".venv", "bin", "python")
    if d and os.path.isfile(os.path.join(d, "strata.py")) and os.access(py, os.X_OK) and (
            once or subprocess.run([py, "-c", "import textual"], capture_output=True).returncode == 0):
        return [py, os.path.join(d, "strata.py"), "monitor", "--url", url or f"http://127.0.0.1:{PROFILES['engines']['strata']['port']}", *(["--once"] if once else [])]
    return ["bash", top, "--strata", *([url] if url else [])]


def cmd_monitor(a):
    eng = a.engine or (active() or {}).get("engine") or next((x["engine"] for x in detect()["engines"]), "halogen")
    argv = monitor_cmd(eng, a.url, a.once)
    if not argv:
        return speed_tail(a.once, PROFILES["engines"].get(eng, {}).get("provider", eng))
    os.execvp(argv[0], argv)


SPEED_LOG = os.path.join(AGENT, "harness-speed.jsonl")  # extensions/harness-status writes one line per reply


def speed_row(r):
    """One reply as pi's footer shows it ('12:34:56  speed pf 1.2k/s (9.0k tok, 7.5s) · 41 t/s'), None when it has no rate
    (one burst, or too short): the footer skips those too. Keep in step with speedText in extensions/harness-status."""
    if not (r.get("pf_tps") or r.get("tps")):
        return None
    k = lambda n: f"{n / 1000:.1f}k" if n >= 1000 else str(int(n + 0.5))  # noqa: E731
    parts = ([f"pf {k(r['pf_tps'])}/s ({k(r['prompt'])} tok, {r['ttft']:.1f}s)"] if r.get("pf_tps") else []) + (
        [f"{k(r['tps'])} t/s"] if r.get("tps") else [])
    return f"{r['t'][11:19]}  speed {' · '.join(parts)}"


def speed_tail(once=False, provider=None):
    """Engines without a metrics endpoint: per-reply speeds pi measured client-side for provider (None: all); the last 10,
    then follow."""
    print(f"{provider or 'every'} reply speed timed by pi (prefill includes queueing, so it reads a little low): {SPEED_LOG}")
    if not os.path.exists(SPEED_LOG):
        print("no replies logged yet: start pi (./start.sh ~/your-project) and send a prompt")
        if once:
            return
        open(SPEED_LOG, "a").close()
    def row(line):
        try:
            r = json.loads(line)
            return speed_row(r) if provider in (None, r.get("provider")) else None
        except (ValueError, KeyError, TypeError):
            return None  # a line cut mid-write or from an older format
    f = open(SPEED_LOG)
    every = f.readlines()
    lines, follow, seen = [x for x in every if row(x)][-10:], not once, every[-1] if every else None
    try:
        while True:
            for line in lines:
                if s := row(line):
                    print(s, flush=True)
            if not follow:
                return
            lines = [line] if (line := f.readline()) else []
            if lines:
                seen = line
            elif os.path.exists(SPEED_LOG) and os.stat(SPEED_LOG).st_ino != os.fstat(f.fileno()).st_ino:
                # harness-status rotated the log (renamed a trimmed copy in): carry on after the last line read
                f.close()
                f = open(SPEED_LOG)
                every = f.readlines()
                lines = every[every.index(seen) + 1:] if seen in every else every
                seen = every[-1] if every else seen
            else:
                time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        f.close()


def saved_engine():
    """The engine ./setup.sh chose, or None on a box that was never set up. A pre-wizard halogen install has no profile but has the NPU extension."""
    p = active()
    if p:
        return p["engine"]
    return "halogen" if os.path.exists(os.path.join(AGENT, "extensions", "npu-retrieval.ts")) else None


def cmd_refresh(_):
    """Re-run the installer quietly for the engine already chosen (what /harness-update does after a pull). Never picks an engine."""
    eng = saved_engine()
    if not eng:
        sys.exit("not set up yet: run ./setup.sh first")
    sys.exit(0 if install_extensions(eng, verbose=False, show_ok=False, launch=False) else 1)


def cmd_up(_):
    """start.sh: bring the saved engine up (start it if we ship a launcher; ask before stopping another engine
    that holds the GPU memory), refresh the install quietly, then the update notice + upgrade offer."""
    eng = saved_engine()
    if not eng:
        sys.exit("not set up yet: run ./setup.sh first (nothing was started or installed)")
    ep = custom_endpoint()
    if ep:  # a custom endpoint is not ours to start: say if it is not answering, refresh the install, done
        if not served_models(0, base=ep["url"], key=ep["key"]):
            print(f"! custom endpoint {ep['url']} is not answering; {'continuing' if no_pi() else 'pi opens anyway'}", file=sys.stderr)
        if not install_extensions(CUSTOM, verbose=False, show_ok=False):
            print(f"! setup.sh reported problems (details: {SETUP_LOG})", file=sys.stderr)
        if no_pi():
            harness_release_notice()
        return
    running = {x["engine"]: x for x in detect()["engines"]}
    if eng not in running:
        plan = plan_start(eng, running, ask_start=False)
        if plan is None or not start_engine(eng, running, plan):
            print(f"! {not_answering(eng)}; {'continuing' if no_pi() else 'pi opens anyway'}", file=sys.stderr)
    if not install_extensions(eng, verbose=False, show_ok=False):
        print(f"! setup.sh reported problems (details: {SETUP_LOG})", file=sys.stderr)
    sync_ctx(eng)
    if no_pi():
        print(f"{ename(eng)}: http://127.0.0.1:{PROFILES['engines'][eng]['port']}/v1  (pi not wired; ./harness config to change)")
        harness_release_notice()
    if update_pref() == "1":
        msg = engine_update(eng)
        if msg and offer_upgrade(eng, msg) and not run_upgrade(eng):
            print("! upgrade failed; continuing on the pinned version", file=sys.stderr)


def cmd_update_check(a):
    """start.sh: one line if the active (or named) engine has a newer release; silent when off/offline."""
    if update_pref() == "1":
        eng = a.engine or saved_engine() or "halogen"
        msg = engine_update(eng)
        if msg:
            notice(msg + (f" · upgrade: {os.path.relpath(upgrader(eng), REPO)}" if upgrader(eng) else ""))


def notice(msg):
    """Update notices in bold yellow on a terminal, plain when piped (start.sh colours its own copy)."""
    print(paint("1;33", msg))


def engine_title(eng, mod):
    """`engine · model` for people: an engine that serves one model names it (osmos: DeepSeek-V4.1-Flash (osmos-evo)), the rest name
    the model they run. The raw id stays what the server and pi use."""
    cfg = PROFILES["engines"].get(eng, {})
    entry = catalog().get(mod or "") or (catalog()[catalog_id(mod)] if eng in ("gufo", "strata", "osmos", "ciru") and mod else {})  # gufo serves qwen3.8-27b-q8 for qwen38-27b-q8
    pack = eng in ("osmos", "ciru") and eng in entry.get("engines", ())  # osmos-inkling-2-mini: a pack named in the catalog; else its DeepSeek model_label
    name = (pack and entry["label"].split(" (")[0]) or cfg.get("model_label") or (entry.get("label") or mod or "").split(" (")[0]  # catalog labels carry a parenthesis of notes
    return f"{ename(eng)} · {name or 'no model'}"


def versioned_title(eng, mod):
    """engine_title with the installed version after the engine (osmos v0.11.3 · DeepSeek-...), for the screens that show it."""
    t, v = engine_title(eng, mod), installed_version(eng)
    return t.replace(" · ", f" {v} · ", 1) if v else t


def choices_items(eng=None):
    """Every saved answer as its own item. An engine that serves one model only (osmos: DeepSeek-V4.1-Flash) names it, so the
    saved preference for the Qwen engines is not shown as what osmos runs."""
    ink = eng == "ciru" or eng == "osmos" and osmos_own()
    model = model_name(engine_model(eng)) if ink else PROFILES["engines"].get(eng or "", {}).get("model_label") or model_pref()
    # the weights answer means nothing to a model without an abliterated build (Qwen3.6, Inkling off CIRU)
    weights = [] if ink and not has_abl(eng, engine_model(eng)) or eng in ("halogen", "gufo", "strata", "llamacpp") and engine_model(eng) not in ABLITERATED else [f"weights {weights_pref()}"]
    return [f"model {model}", *weights, f"sidecar {'off' if sidecar_pref() == '0' else 'on'}",
            f"voice {'on' if jget(EXTRAS, {}).get('voice') else 'off'}", f"update check {'on' if update_pref() == '1' else 'off'}", f"bench sharing {'off' if share_pref() == '0' else 'ask'}"]


def choices_line(eng=None):
    """One line with every saved answer, for the config menu and the wizard's steps list."""
    return " · ".join(choices_items(eng))


BRAND = "#ff7a1a"  # docs/brand palette orange; gum maps hex down on 256-colour terminals itself
# every gum menu (choose() and ask_yn()) goes through this, so none falls back to gum's default pink
GUM_CHOOSE = ["gum", "choose", "--no-show-help", "--header", "", f"--cursor.foreground={BRAND}", f"--selected.foreground={BRAND}"]
GUM_FILTER = ["gum", "filter", "--no-show-help", "--header", "", "--placeholder", "type to search", f"--indicator.foreground={BRAND}",
              f"--match.foreground={BRAND}", f"--cursor-text.foreground={BRAND}"]
SEARCH_ROWS = 9  # more rows than this and a menu gets a search line (the numbered fallback needs two digits past 9 too)


def orange():
    """The brand orange as an ANSI code: exact on truecolor terminals, the nearest 256-colour (208) elsewhere."""
    return "38;2;255;122;26" if os.environ.get("COLORTERM") in ("truecolor", "24bit") else "38;5;208"


def paint(code, text):
    """ANSI colour for a terminal only; NO_COLOR (no-color.org) and piped output get plain text."""
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"\033[{code}m{text}\033[0m"


def summary_row(label, text, width=None):
    """One labelled row of the wizard summary. With a width it wraps at word boundaries (a list passes its own break points)
    and every continuation keeps the label column; without one (piped output) it stays one line. The label is dimmed after
    wrapping, so the escape codes never count toward the width."""
    lead = f"  {label:<9}"
    units = text if isinstance(text, list) else text.split()
    if width is None:
        return lead + " ".join(units)
    lines, line = [], None
    for u in units:
        if line is None:
            line = lead + u
        elif len(line) + 1 + len(u) > width:
            lines.append(line)
            line = " " * len(lead) + u
        else:
            line += " " + u
    lines = lines + [line or lead]
    lines[0] = "  " + paint("2", f"{label:<9}") + lines[0][len(lead):]
    return "\n".join(lines)


SETUP_LOG = os.path.join(AGENT, "setup.log")


def launch_offer(eng, prov, mid):
    """End of the wizard: start pi right here instead of printing a command to copy."""
    if not (sys.stdin.isatty() and shutil.which("pi")):
        return
    cwd = os.getcwd()
    if cwd == REPO:  # the ready screen's next block already says ./start.sh ~/your-project
        return
    if ask_yn(f"Start pi in {cwd} now?", True):
        os.environ["PONYTAIL_HIDE_STATUS"] = "1"  # same as start.sh
        os.execvp("pi", ["pi", "--provider", prov, "--model", mid])


CUSTOM = "custom"  # the engine name of a profile written by ./harness endpoint: any OpenAI-compatible server, no port table, no launcher


def custom_endpoint():
    """{url, provider, key} when the saved profile is a custom endpoint, else None. The key stays in models.json, where pi reads it."""
    p = active() or {}
    if p.get("engine") != CUSTOM or not p.get("url"):
        return None
    key = (((jget(os.path.join(AGENT, "models.json"), {}) or {}).get("providers") or {}).get(p.get("provider")) or {}).get("apiKey")
    return {"url": p["url"], "provider": p["provider"], "key": None if key in (None, "", "dummy") else key}


def live_reply(eng, model_id, timeout=120):
    """Ask the engine itself for a few tokens over HTTP (no agent needed) -> (ok, detail)."""
    ep = custom_endpoint() if eng == CUSTOM else None
    port = "" if ep else PROFILES["engines"][eng]["port"]
    base, key, where = (ep["url"], ep["key"], ep["url"]) if ep else (f"http://127.0.0.1:{port}", engine_key(eng), f":{port}")
    body = {"model": model_id, "stream": True, "max_tokens": 64, "temperature": 0,
            "messages": [{"role": "user", "content": "Reply with exactly: OK"}]}
    t0 = time.time()
    try:
        with http(f"{base}/v1/chat/completions", body, timeout=timeout, key=key) as r:
            for line in r:
                line = line.decode().strip()
                if not line.startswith("data:") or line.endswith("[DONE]"):
                    continue
                for c in json.loads(line[5:]).get("choices") or []:
                    d = c.get("delta") or {}
                    if d.get("content") or d.get("reasoning_content") or d.get("reasoning"):  # a thinking model may answer in reasoning first
                        return True, f"{ename(eng)} answered in {time.time() - t0:.1f}s"
    except urllib.error.HTTPError as e:
        return False, f"{ename(eng)} on {where} returned HTTP {e.code} for model {model_id}" + (" (wrong or missing key?)" if e.code in (401, 403) else "")
    except (OSError, ValueError) as e:
        return False, f"no reply from {ename(eng)} on {where} ({e})"
    return False, f"{ename(eng)} on {where} sent no text"


def cmd_verify(a):
    """./harness verify [engine] [model]: a live reply from the engine; exit 0 only if it answered."""
    p = active() or {}
    eng, mod = a.engine or p.get("engine"), a.model or p.get("model")
    if not eng or (eng not in PROFILES["engines"] and eng != CUSTOM) or not mod:
        sys.exit("fail: nothing configured to check (run ./harness setup)")
    ok, msg = live_reply(eng, mod)
    print(msg)
    sys.exit(0 if ok else 1)


def budget(eng, mid):
    """-> (window, max output, compaction reserve) in tokens for any agent: what pi was set up with (models.json) when the server
    will not say, the output limit derived from the window as apply() does when pi was never wired. 0 = unknown."""
    prov = (active() or {}).get("provider") or PROFILES["engines"].get(eng, {}).get("provider")
    ent = next((x for x in ((((jget(os.path.join(AGENT, "models.json"), {}) or {}).get("providers") or {}).get(prov) or {}).get("models") or [])
                if x.get("id") == mid), {})
    ep = custom_endpoint() if eng == CUSTOM else None
    ctx = (server_ctx(0, ep["url"], ep["key"]) if ep else engine_ctx(eng) if eng in PROFILES["engines"] else 0) or ent.get("contextWindow") or 0
    out = ent.get("maxTokens") or (int(min(model_profile(mid)["maxTokens"], max(1024, ctx // 8))) if ctx else 0)
    return ctx, out, reserve_for(ctx) if ctx else 0


BRIDGE_PORT = 8788  # ./harness serve's Anthropic/Responses bridge (setup/apiproxy.py)


def cmd_serve(a):
    """./harness serve [--export-env] [--port N]: the saved engine up and answering, then what other agents need: the engine's
    OpenAI-compatible URL (OpenCode, Aider, Continue), and in the foreground a bridge that speaks Anthropic Messages (Claude Code)
    and the Responses API (Codex CLI) on 127.0.0.1. Never installs; the engine keeps running after it exits."""
    import contextlib, shlex
    p, eng = active() or {}, saved_engine()
    if not eng or not p.get("model"):
        sys.exit("not set up yet: run ./harness setup and pick no agent (or ./setup.sh --no-pi) to choose the engine and model. Nothing was started.")
    mid, ep = p["model"], custom_endpoint()
    with contextlib.redirect_stdout(sys.stderr if a.export_env else sys.stdout):  # --export-env: stdout is for eval, progress goes to stderr
        if not ep:
            running = {x["engine"]: x for x in detect()["engines"]}
            if eng not in running:
                plan = plan_start(eng, running, ask_start=False)
                if plan is None or not start_engine(eng, running, plan):
                    sys.exit(not_answering(eng))
        ok, msg = live_reply(eng, mid)
        print(msg)
        if not ok:
            sys.exit(1)
    base, key = (ep["url"], ep["key"]) if ep else (f"http://127.0.0.1:{PROFILES['engines'][eng]['port']}", engine_key(eng))
    ctx, out, reserve = budget(eng, mid)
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
    rows = (("engine", f"custom endpoint · {mid}" if ep else versioned_title(eng, mid)),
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
        return json.load(http(url + "/v1/models", timeout=10, key=key))["data"], ""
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
    name = a.name or CUSTOM
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", name):
        sys.exit(f"--name {name!r}: lower-case letters, digits, - and _ (it names the pi provider)")
    if name in PROFILES["engines"] or name == "llamacpp-tiny":
        sys.exit(f"--name {name}: that is one of this harness' own engines/providers; pick another (default: {CUSTOM})")
    key = a.key or os.environ.get("HARNESS_ENDPOINT_KEY") or None
    models, why = probe_endpoint(url, key)
    if why.startswith("HTTP 40") and not key and sys.stdin.isatty():
        key = getpass.getpass("  this server wants an API key (not echoed): ").strip() or None
        models, why = probe_endpoint(url, key)
    if not models and not (a.model and a.ctx):
        sys.exit(f"{url}/v1/models did not answer ({why or 'no models listed'}). Fix that, or give both --model and --ctx to configure it anyway.")
    ids = [m["id"] for m in models]
    mid = a.model or (choose("Which model?", ids, False) if len(ids) > 1 and sys.stdin.isatty() else ids[0])
    if len(ids) > 1 and not a.model and not sys.stdin.isatty():
        print(f"  {len(ids)} models listed ({', '.join(ids[:6])}{', ...' if len(ids) > 6 else ''}); using {mid} - pick another with --model")
    mdl = next((m for m in models if m["id"] == mid), {})
    ctx = a.ctx or next((int(x) for x in (mdl.get("meta", {}).get("n_ctx"), mdl.get("context_length"), mdl.get("max_model_len"), mdl.get("max_context_length")) if x), 0) \
        or (server_ctx(0, url, key) if models else 0)
    if not ctx and sys.stdin.isatty():
        ans = input("  the server does not report its context window. Tokens? [32768]: ").strip()
        ctx = int(ans) if ans.isdigit() else 0
    if not ctx:
        print(f"  ! the context window is unknown; assuming 32768. Set it with --ctx N (or contextWindow for {mid} in models.json)")
        ctx = 32768
    inputs = mdl.get("architecture", {}).get("input_modalities") or ["text"]
    mj = os.path.join(AGENT, "models.json")
    m = jget(mj, {})
    if os.path.exists(mj) and not os.path.exists(mj + ".pre-harness"):
        shutil.copy(mj, mj + ".pre-harness")
    prov = entries.build_provider(url + "/v1", name, mid, ctx, inputs, PROFILES, name=f"{mid} ({name})")
    prov["apiKey"] = key or "dummy"  # pi sends this as the bearer token
    m.setdefault("providers", {})[name] = prov  # an explicit command replaces an earlier entry of the same name
    m["providers"].setdefault("llamacpp-tiny", entries.tiny_provider(PROFILES))
    jput(mj, m)
    if key:
        os.chmod(mj, 0o600)  # the key is a secret: owner only, like pi's auth.json
    sj = os.path.join(AGENT, "settings.json")
    if os.path.exists(sj) and not os.path.exists(sj + ".pre-harness"):
        shutil.copy(sj, sj + ".pre-harness")
    s = jget(sj, {})
    s["defaultProvider"], s["defaultModel"] = name, mid
    comp = s.setdefault("compaction", {})
    comp.setdefault("enabled", True)  # the rule apply() and sync_ctx follow: off stays off, a /tune reserve that fits stays
    if reserve_is_ours(comp.get("reserveTokens"), ctx):
        comp["reserveTokens"] = reserve_for(ctx)
    jput(sj, s)
    jput(os.path.join(AGENT, "harness-profile.json"), {"engine": CUSTOM, "provider": name, "model": mid, "url": url, "npu": False,
                                                     "npuUrl": "http://127.0.0.1:8731", "sidecarUrl": "http://127.0.0.1:8090"})
    print(f"  endpoint {url}/v1 -> pi provider '{name}', model {mid}, context {ctx}{', key saved in models.json' if key else ''}")
    if not install_extensions(CUSTOM, verbose=False, show_ok=False, launch=False):
        print(f"! setup.sh reported problems (details: {SETUP_LOG})")
    ok, msg = live_reply(CUSTOM, mid, timeout=120)
    print(("  ✓ " if ok else "  ✗ ") + msg)
    if not ok:
        sys.exit(1)
    print("  ready: start pi in a project with ./start.sh (the sidecar and the NPU tools are not part of a custom endpoint)")


def run_doctor():
    """./setup.sh --doctor, quietly -> (passed, its failing lines). The doctor's exit code is the verdict; it includes the live reply."""
    r = subprocess.run(["bash", os.path.join(REPO, "setup.sh"), "--doctor"], capture_output=True, text=True)
    return r.returncode == 0, [l.strip() for l in r.stdout.splitlines() if "\u2717" in l]


def verified(eng):
    """Last step of setup: the doctor (health + live reply). Prints what failed; True only if it passed."""
    print(f"\n== checking: ./setup.sh --doctor (includes a live reply from {ename(eng)}) ==")
    passed, bad = run_doctor()
    for l in bad or ([] if passed else ["\u2717 the doctor failed - run ./setup.sh --doctor for details"]):
        print("  ", l)
    return passed


def speed_line(eng, mod, tuned, weights=None):
    """'59.5 t/s decode · 1564 t/s prefill (stock, measured 2026-11-27)' plus the other weights' last decode, for the ready
    screen and ./harness config. weights: the ones tuned is for (default your answer)."""
    w = weights if weights in WEIGHTS_LABELS else weights_pref()
    abl = has_abl(eng, catalog_id(mod))  # only these have a weights answer worth naming
    at = f" at {tuned['prefill_depth'] // 1024}K" if tuned.get("prefill_depth") else ""  # a probe fed by the community run: 16K
    s = (f"{tps(tuned['decode_tps'])} decode · {tuned['prefill_tps']} t/s prefill{at} "
         f"({w + ', ' if abl else ''}measured {tuned.get('when', 'now')})") if tuned.get("decode_tps") else "not measured yet (./harness tune)"
    if abl:  # the other weights' last result beside this one
        s += "".join(f"; {x} {tps(v['decode_tps'])} ({v.get('when', '?')})" for x, v in speeds(eng, mod).items() if x not in ("?", w))
    return s


def finish(eng, mod, no_tune, launch=False, share=False):
    saved = jget(os.path.join(AGENT, "harness-tuned.json"), {}).get(hw_key(eng, mod), {})
    tuned = saved if no_tune else {}
    if not no_tune:
        m = share_measure(eng, mod) if want_share(eng, mod, share) else None  # yes: one share-v1 run feeds the probe and the post
        if not m:
            print(f"== probing {engine_title(eng, mod)} (prefill + decode, <2 min) ==")
        tuned = tune(eng, mod, m[0]) if m else tune(eng, mod)
        if "error" in tuned:
            print(f"  probe failed ({tuned['error']}) - keeping shipped defaults")
            tuned = {}
        else:
            # same engine, model, hardware and method: after an upgrade, the version before it
            was = saved.get("decode_tps") if saved.get("protocol", BENCH_ID) == tuned.get("protocol", BENCH_ID) else None
            if not m:  # a community run prints its own summary below
                print(f"  {tuned['prefill_tps']} t/s prefill ({tuned.get('prefill_depth', 8192) // 1024}K prompt), {f'{was} → ' if was else ''}{tuned['decode_tps']} t/s decode (short code), median of {tuned['samples']}")
            if was and tuned["decode_tps"] < 0.95 * was:
                print(f"  ! decode is {round(100 - 100 * tuned['decode_tps'] / was)}% slower than the last probe"
                      + (": ./harness config → rollback restores the version before the upgrade" if rollback_pins(eng) else ""))
            sp = tuned["spread"].get("decode_code", 0)
            if tuned.get("shared"):
                print(f"  ! another client used {ename(eng)} during the probe (an agent session?): these speeds are low. Stop it and re-run ./harness tune")
            if tuned["decode_tps"] and sp > 0.25 * tuned["decode_tps"]:  # drafters vary ~18% by text alone: above that, something else
                print(f"  ! decode varied by {sp} t/s between runs (more than the text alone moves it): if other apps were busy, close them and re-run ./harness tune")
            if m:
                share_post(eng, mod, m)
    if no_pi():
        e = PROFILES["engines"][eng]
        passed = verified(eng)
        print("\n" + paint("1;32" if passed else "1;31", f"{'ready' if passed else 'NOT ready'} (pi not wired)") + "\n  engine   {ename(eng)}: http://127.0.0.1:{e['port']}/v1  (OpenAI-compatible, key: any)\n  sidecar  http://127.0.0.1:8090/v1")
        print("  re-enable pi: ./setup.sh --pi   (then ./setup.sh)")
        jput(os.path.join(AGENT, "harness-profile.json"), {"engine": eng, "provider": e["provider"], "model": mod,
                                                           "npu": bool(e["npu"]), "npuUrl": "http://127.0.0.1:8731", "sidecarUrl": "http://127.0.0.1:8090"})  # so start.sh knows the engine
        if not passed:
            sys.exit(1)
        return
    prov, mid, ctx = apply(eng, mod, tuned)
    speed = speed_line(eng, mod, tuned)
    passed = verified(eng)
    width = shutil.get_terminal_size().columns if sys.stdout.isatty() else None  # narrow windows wrap; piped output stays one line
    print("\n" + paint("1;32" if passed else "1;31", "ready" if passed else "NOT ready"))
    print(summary_row("engine", versioned_title(eng, mod), width))
    print(summary_row("context", (f"{ctx >> 20}M" if ctx % 2**20 == 0 else f"{ctx >> 10}K" if ctx % 1024 == 0 else f"{ctx:,}") + " tokens" if ctx else "unknown", width))
    print(summary_row("speed", speed, width))
    mem = gufo_memory(mod) if eng == "gufo" else ""
    if mem:
        print(summary_row("memory", mem, width))
    cmd, what = ("./start.sh ~/your-project", "start pi on a project") if passed else ("./setup.sh --doctor", "what failed, in full")
    print("\n" + paint("1", "next") + f"\n  {cmd}   " + paint("2", what))
    also = ["./harness monitor", "tune", "bench", "status", "config"] + ["./setup.sh --doctor"] * passed  # failed: the doctor is the next step
    print(summary_row("also", [f"{c} ·" for c in also[:-1]] + also[-1:], width))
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
            snap[f] = open(os.path.join(AGENT, f)).read()
        except OSError:
            snap[f] = None
    return snap


def restore_answers(snap):
    for f, txt in snap.items():
        p = os.path.join(AGENT, f)
        if txt is None:
            if os.path.exists(p):
                os.remove(p)
        else:
            open(p, "w").write(txt)


def cmd_setup(a):
    global UNDO
    UNDO = snapshot_answers() if not a.yes and sys.stdin.isatty() else None
    d = detect()
    h = d["hardware"]
    verbose = a.verbose or active() is None  # first run shows everything; later runs only what needs you
    gpu = {"amd": "AMD GPU", "nvidia": "NVIDIA GPU", "apple": "Apple GPU"}.get(h["gpu"], "no supported GPU") + (" + NPU" if h["npu"] else "")
    print(f"hardware: {h['ram_gb']} GB RAM, {gpu}; running: {', '.join(ename(x['engine']) for x in d['engines']) or 'nothing'}")
    cap = capacity()
    if a.yes or not sys.stdin.isatty() or "Strix Halo" not in cap.get("gpu_name", ""):  # Strix Halo: the model menu's first row is the recommendation
        print("\n".join(describe(recommend(h, cap), cap)[1:]))
    # 1. every question first ...
    if not a.yes:
        # the update offer may exec the wizard on the new code (no `finally`: UNDO never runs), so it goes first: after it,
        # the snapshot taken above still covers every answer written below
        harness_update_offer()
        ask_agent(a.reconfigure)
    if not d["pi"] and not no_pi():
        print("! pi not found on PATH")
        if not a.yes and sys.stdin.isatty():  # offers pi and Serena as [y/N]; Docker and engines stay manual
            subprocess.run(["bash", os.path.join(REPO, "scripts", "install-tools.sh")])
            d = detect()
    up = []  # the update check runs as soon as the engine is chosen, before "Start <engine>?"
    # ask=False: no stop/download/start question one by one, the "about to" list below names them all and Continue? confirms
    eng, plan = pick_engine(d, a.yes, on_pick=None if a.yes else lambda e: up.append(update_offer(e)) or up[0], ask=False)
    upgrade = up[0] if up else ""  # 'Strata v0.2.22 → v0.2.23' when chosen
    if not a.yes:
        ask_sidecar(a.reconfigure)
    if not sidecar_pref() and not sidecar_default():  # not asked (--yes, no terminal) on a small card: do not reserve 8 GiB of it unasked
        set_sidecar(False)
    voice = not a.yes and ask_once("voice", "Set up voice? local STT/TTS via Lemonade", a.reconfigure)
    if not a.yes and sys.stdin.isatty():
        # shortcut: this reads speeds() by model and weights while finish() checks the exact tune key (gufo quant included), so a
        # quant change can probe without being listed; pass that key here if it confuses anyone
        tuned = bool(measured(eng, engine_model(eng))) and not upgrade
        free = f"{free_gb(os.path.expanduser('~'))} GB free"  # every download but halogen's lands under ~
        stops = [e for e in plan["stop"] if e != eng] if plan else []  # eng itself in there = a restart onto the new answer
        steps = [("skip pi wiring (engine + sidecar only)" if no_pi() else "update pi extensions, providers, skills")] + (
            [f"stop {', '.join(map(ename, stops))} and the ling-tiny sidecar"] if stops else []) + (
            [f"download halogen (~124 GB, {free_gb(os.environ.get('HALOGEN_MODELS') or os.path.expanduser('~/models'))} GB free, resumable)"] if plan and plan["download"] else []) + (
            [f"install Strata with {catalog()[engine_model('strata')]['label']} (its setup downloads ~{catalog()[engine_model('strata')]['download_gb']} GB, resumable)" if engine_model("strata") != DEFAULT_MODEL else
             f"install Strata for the {weights_pref()} weights (" + ("orca-uncensored in place" if weights_pref() == "abliterated" else "shared stock UD-Q4_K_XL in place") + ")"] if plan and plan.get("install") == "strata" else []) + (
            [f"download {catalog()[plan['g27']]['label'].split(' (')[0]} (~{plan.get('g27_gb', catalog()[plan['g27']]['download_gb'])} GB, {free}, resumable)"] if plan and plan.get("g27") else []) + (
            [f"download osmos's Inkling 2 Mini pack (~{catalog()['inkling2-mini']['download_gb']} GB, {free})"] if plan and plan.get("osmos_pack") else []) + (
            [f"install CIRU and Inkling 2 Mini (~43 GB with its venv, {free}, resumable)"] if plan and plan.get("ciru_install") else []) + (
            [f"download the stock {plan['stock']} (~{quant_gb(plan['stock'])} GB, {free}, resumable)"] if plan and plan.get("stock") else []) + (
            [f"download the abliterated {ename(eng)} weights (~{plan.get('weights_gb')} GB, {free}, resumable"
             + ("; gated: accept its terms on Hugging Face and run `hf auth login` first)" if eng == "strata" else ")")] if plan and plan.get("weights") else []) + (
            [f"upgrade {upgrade}"] if upgrade else []) + (
            [f"restart {ename(eng)} on {model_name(engine_model(eng))}" if eng in plan["stop"] else f"start {ename(eng)}"] if plan else [f"use the running {ename(eng)}"]) + (
            [] if a.no_tune or tuned else ["measure speed (<2 min)"])
        items = choices_items(eng)
        mine = [i for i in items if i.startswith(("model ", "weights "))]
        width = term_width() + 2
        print("\n" + paint("1", "your choices") + "\n" + summary_row("engine", [f"{it} ·" for it in [ename(eng), *mine][:-1]] + [mine[-1]], width)
              + "\n" + summary_row("extras", " · ".join(i for i in items if i not in mine) + " (change: ./harness config)", width))
        print("\n" + paint("1", "about to") + "\n" + "".join(textwrap.fill(s, term_width(), initial_indent=f"  {n}. ", subsequent_indent="     ") + "\n" for n, s in enumerate(steps, 1)))
        if not ask_yn("Continue?", True):
            sys.exit("nothing changed")  # main() puts the answers back
    UNDO = None
    # 2. ... then run without stopping: install, free memory/download, upgrade, and start the engine last
    if not install_extensions(eng, ["--voice"] if voice else [], verbose, launch=False):
        print(f"! setup.sh reported problems (see above{'' if verbose else ' and ' + SETUP_LOG})")
    added = [] if no_pi() else serena_languages()
    if added:
        print(f"serena: enabled language servers {added} in .serena/project.yml (restart serena to load them)")
    stopped = plan and plan.get("stop")
    if plan and not prepare_start(plan, {x["engine"]: x for x in d["engines"]}):
        sys.exit(f"\n! a step before starting {ename(eng)} failed (output above); nothing was started." + (f" {', '.join(map(ename, stopped))} was stopped for it: ./start.sh brings the saved engine back." if stopped else "")
                 + " Re-run ./setup.sh to resume: downloads continue where they stopped.")
    if upgrade:  # a gufo upgrade needs halogen already stopped; the upgraders start/restart the server themselves
        print(f"\n== upgrading {ename(eng)} ==")
        if not run_upgrade(eng):
            print("! upgrade failed; continuing on the pinned version")
        d["engines"] = detect()["engines"]
        if plan and served_models(PROFILES["engines"][eng]["port"], eng):
            plan = None  # the upgrade left it running: nothing to start
    eng, mod = bring_up(d, eng, plan, a.yes)
    saved = jget(os.path.join(AGENT, "harness-tuned.json"), {}).get(hw_key(eng, mod), {}).get("decode_tps")
    finish(eng, mod, a.no_tune or (bool(saved) and not upgrade), launch=not a.yes)


def cmd_use(a):
    eng, mod = pick_target(detect(), True, a.target)
    install_extensions(eng)
    finish(eng, mod, a.no_tune or bool(jget(os.path.join(AGENT, "harness-tuned.json"), {}).get(hw_key(eng, mod))))


def cmd_tune(_):
    p = active() or sys.exit("no active profile: run ./harness setup")
    if p["engine"] == CUSTOM:
        sys.exit("./harness tune measures the engines this harness starts; a custom endpoint is not measured (set --ctx when you add it)")
    finish(p["engine"], p["model"], False, share=True)  # asked for by hand: offer even after an earlier no


def cmd_status(_):
    p = active()
    if not p:
        return print("not configured: run ./harness setup")
    ep = custom_endpoint()
    if ep:
        up = bool(served_models(0, base=ep["url"], key=ep["key"]))
        return print(f"engine custom {ep['url']} {'UP' if up else 'DOWN'}  model {p['model']}  provider {ep['provider']}  (a custom endpoint: not started, stopped or tuned by this harness)")
    port = PROFILES["engines"][p["engine"]]["port"]
    up = bool(served_models(port, p["engine"]))
    print(f"engine {versioned_title(p['engine'], p['model'])} :{port} {'UP' if up else 'DOWN'}  npu {p['npu']}")
    print("speed:", speed_text(p["engine"], p["model"]) or "not measured yet (./harness tune)")
    print(f"memory: {mem_line({e['engine']: e['port'] for e in running_engines()}, sidecar_up())})")
    if sidecar_pref() == "0":
        return print("sidecar: off (opted out; ./harness config turns it on)")
    try:
        http(p["sidecarUrl"] + "/health")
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
    p = active() or {}
    eng = p.get("engine")
    hw, cap = hardware(), capacity()

    def out(*cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    cpu = next((l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), "") if os.path.exists("/proc/cpuinfo") else platform.processor()
    try:
        have = engine_have(eng) if eng else ""
    except Exception:
        have = ""
    port = PROFILES["engines"][eng]["port"] if eng in PROFILES["engines"] else 0
    tuned = jget(os.path.join(AGENT, "harness-tuned.json"), {}).get(hw_key(eng, p.get("model", "")), {}) if eng else {}
    up = [e["engine"] for e in detect()["engines"]]
    ep = custom_endpoint()
    if ep:  # remote: say it is one, never where (the host may be private)
        is_up = bool(served_models(0, base=ep["url"], key=ep["key"]))
        where, ctx = f"custom endpoint, {ep['url'].split('://')[0]}://<host>, {'up' if is_up else 'DOWN'}", (server_ctx(0, ep["url"], ep["key"]) if is_up else 0)
    else:
        where, ctx = f"port {port}, {'up' if eng in up else 'DOWN'}", (engine_ctx(eng) if eng in up else 0)
    L = ["local-ai-harness report (./harness report: no prompts, keys or paths; home folder and user name redacted)", "",
         f"harness:  {out('git', '-C', REPO, 'describe', '--tags', '--always', '--dirty') or 'unknown (not a git checkout)'}",
         f"OS:       {platform.platform()} / python {platform.python_version()}",
         f"CPU:      {cpu or 'unknown'} ({hw['cpus']} threads)",
         f"RAM:      {hw['ram_gb']} GB",
         f"GPU:      {cap['gpu_name'] or hw['gpu']}, {cap['vram_gb']:g} GB VRAM, {cap['fast_gb']:g} GB GPU-addressable",
         f"NPU:      {'yes' if hw['npu'] else 'no'}    disk free: {cap['disk_free_gb']} GB",
         f"engine:   {eng or 'not set up'}{' ' + have if have else ''} ({where}); local engines answering: {', '.join(up) or 'none'}",
         f"model:    {p.get('model', '-')}    context: {ctx or 'unknown'}    weights: {weights_pref() if eng in WEIGHTS_ENGINES else '-'}",
         f"speed:    {tuned.get('prefill_tps', '?')} t/s prefill, {tuned.get('decode_tps', '?')} t/s decode on short code (./harness tune, a quick probe; ./harness bench for comparable numbers, {tuned.get('when', 'not measured')})",
         f"pi:       {out('pi', '--version') or 'not found'}"]
    if doctor:
        passed, bad = run_doctor()
        L += [f"doctor:   {'all checks passed' if passed else str(len(bad) or 1) + ' problem(s)'}", *[f"            {b}" for b in bad]]
    return redact("\n".join(L))


def cmd_report(a):
    """Print a report to paste into a GitHub issue (.github/ISSUE_TEMPLATE/bug_report.yml asks for it)."""
    print(report_text(not a.no_doctor))


OSMOS_BUDGET_MODE = os.path.join(AGENT, "harness-osmos-budget")  # remember (default) | auto; server/osmos-budget.py reads it


def osmos_budget_mode():
    try:
        return open(OSMOS_BUDGET_MODE).read().strip() or "remember"
    except OSError:
        return "remember"


def osmos_budget_row():
    """The config row's (value, what it means): the mode, and the newest remembered budget (server/osmos-budget.py keeps one per config)."""
    if osmos_budget_mode() != "remember":
        return "size every start", "~3 min, adapts to what else runs"
    saved = sorted(jget(os.path.join(LOGDIR, "osmos-budget.json"), {}).values(), key=lambda v: v.get("when", ""))
    size = f", {saved[-1]['budget_gib']:.0f} GiB" if saved else ""
    return f"reuse last sizing{size}", "saves ~3 min per start"


def model_name(m):
    return catalog().get(m, {}).get("label", m).split(" (")[0]


def short_model(m):
    """A menu label: the 27B quants get a short name, so a weights row stays inside an 80-column window."""
    lbl = model_name(m)
    return f"Qwen3.8 27B {'Q8' if m.endswith('-q8') else 'Q4'}" if "27B" in lbl else lbl


def quant_of(m):
    """'UD-Q8_K_XL' from the catalog label ('Qwen3.8 27B dense, UD-Q8_K_XL (+ DFlash2 draft; ...)')."""
    return model_name(m).partition(", ")[2] if m in catalog() else ""


def switch_now(eng):
    """After a model change in ./harness config: download what is missing, (re)start eng on the new model, then rewire pi."""
    if not ask_yn(f"Switch {ename(eng)} to {model_name(engine_model(eng))} now? downloads what is missing, then (re)starts it", True):
        return print("  saved; ./setup.sh downloads what is missing and (re)starts it")
    running = {x["engine"]: x for x in detect()["engines"]}
    others = {k: v for k, v in running.items() if k != eng}
    plan = plan_start(eng, others, ask_start=False)  # download questions before anything stops; starting needs no question here
    if plan is None:
        return
    served = None
    if eng in running:        # strata: its served ids are not ours to map, so a changed model always restarts it
        if eng == "gufo" and not serves_other(eng, running):
            print(f"  {ename(eng)} already serves {engine_model(eng)}")
        elif not stop_engine(eng, running) or not start_engine(eng, others, plan):
            return
    elif not start_engine(eng, others, plan):
        return
    served = (served_models(PROFILES["engines"][eng]["port"], eng) or [""])[0]
    install_extensions(eng, verbose=False)
    finish(eng, served, bool(jget(os.path.join(AGENT, "harness-tuned.json"), {}).get(hw_key(eng, served))))
    unused = weight_plan([eng], live=in_use_engines() | {eng})
    if unused:
        print(f"  kept: {ename(eng)} weights nothing loads now, {sum(x[3] for x in unused) / 1e9:.0f} GB - ./harness prune deletes them")


def cmd_config(a):
    """Menu of every saved answer; change one, applied right away."""
    if not sys.stdin.isatty():
        return print(choices_line((active() or {}).get("engine")))
    global IN_MENU
    IN_MENU = True
    hints = os.path.join(AGENT, "harness-hints-shown")
    last = None  # (key, row) picked last round: its row changed = say so above the redrawn menu
    newer = None  # the engine update line, checked once (network) and again after an upgrade
    while True:
        p = active() or {}
        upd = update_pref()
        sc = sidecar_pref() != "0"
        voice = bool(jget(EXTRAS, {}).get("voice"))
        eng = p.get("engine")
        multi = bool(eng) and sum(eng in v["engines"] for v in catalog().values()) > 1  # loads the model answer: a model row
        own = eng and not multi and eng != CUSTOM  # serves its own model: the model answer is not its
        notes = []
        if eng and eng != CUSTOM:  # a row stays short (80 columns); the numbers go under the question
            w, tuned = measured(eng, p.get("model")) or (None, {})
            notes.append(f"{ename(eng)}: {speed_line(eng, p.get('model'), tuned, w)}")
        if eng == "osmos" and not osmos_own() and (weights_file("osmos") != "stock") != (weights_pref() == "abliterated"):  # osmos.json = its last start
            notes.append("! osmos runs the other weights until its next start")
        elif own:
            notes.append(f"{ename(eng)} runs {engine_title(eng, p.get('model')).split(' · ', 1)[1]} only; other engines offer other models")
        no_abl = eng in ("halogen", "gufo", "strata", "llamacpp") and engine_model(eng) not in ABLITERATED or eng == "osmos" and osmos_own() \
            or eng == "ciru" and not has_abl(eng, engine_model(eng))
        live = {e["engine"]: e["port"] for e in running_engines()}
        ours = [e for e in live if PROFILES["engines"][e].get("script")]  # vllm, ollama, lmstudio, your own llama-server: not ours to stop
        tiny = sidecar_up()
        rb = next(iter(rollback_pins(eng).values()), None)
        if newer is None:
            newer = engine_update(eng) if eng and upd == "1" and upgrader(eng) else ""
        old = prune_plans(ENGINE_REPOS)[1] + sum(x[3] for x in weight_plan(PRUNE_ENGINES))  # ~1 s: docker inspects, the launchers' --print-image and --print-model
        # (key, name, value, what it means), grouped under a title row each; Esc or q closes, so there is no done row
        groups = {"what runs": [
            # gufo, Strata, strix-llama.cpp: the model row below names the model
            ("engine", "engine", (f"{ename(eng)} {installed_version(eng)}".rstrip() if multi else versioned_title(eng, p["model"])) if eng else "-", ""),
            *([("model", "model", model_name(menu_model(eng)), "")] if multi else []),
            # vllm, ollama, lmstudio, a custom endpoint: their weights are not ours; a model without an abliterated build has one
            *([("weights", "weights", weights_pref(), "every engine, next start")] if (not eng or eng in WEIGHTS_ASK) and not no_abl else []),
            ("running", "running", mem_line(live, tiny, ports=False), "")],
            "extras": [
            ("agent", "agent", "none" if no_pi() else "pi", "engine only" if no_pi() else "extensions, providers, MCP"),
            ("sidecar", "sidecar", "on" if sc else "off", "ling-tiny, ~8 GiB"),
            ("voice", "voice", "on" if voice else "off", "Lemonade STT/TTS"),
            ("update", "update check", "on" if upd == "1" else "off", "never installs"),
            ("share", "bench sharing", "off" if share_pref() == "0" else "ask", "offer to post speeds after a probe"),
            *([("osmos-budget", "osmos memory", *osmos_budget_row())] if eng == "osmos" else [])],
            "upkeep": [
            *([("upgrade", "upgrade", newer.split(" · ")[0], "restarts, rolls back on failure")] if newer else []),
            *([("rollback", "rollback", f"{ename(eng)} {pin_label(rb[0])} -> {pin_label(rb[1])}", "undoes the last upgrade")] if rb else []),
            *([("prune", "reclaim", f"{old / 1e9:.1f} GB", "old engine versions, weights nothing loads")] if old else []),
            *([("hints", "sudo hints", "shown", "one-time system tips")] if os.path.exists(hints) else [])]}
        cells = [c for g in groups.values() for c in g]
        # what a value means lines up over the rows that have one: running's long memory line goes past it
        w = [max(len(c[1]) for c in cells), max((len(c[2]) for c in cells if c[3]), default=0)]
        build = lambda desc: {k: f"{n:<{w[0]}}  " + (f"{v:<{w[1]}}  {d}" if desc and d else v) for k, n, v, d in cells}  # noqa: E731
        row = build(True)
        if not fits(list(row.values())):  # an 80-column window: the values stay, what they mean goes
            row = build(False)
        titles = [f"── {t}" for t, g in groups.items() if g]
        options = [o for t, g in groups.items() if g for o in (f"── {t}", *(row[c[0]] for c in g))]
        if last and last[0] != "running" and row.get(last[0], last[1]) != last[1]:  # running: memory moves by itself; its step says what it did
            print(paint("32", "✓ " + " ".join(next(c for c in cells if c[0] == last[0])[1:3])))  # 'sidecar on': the row's value, not its help
        pick = choose("Change which setting?", options, False, esc="done", notes=notes[:2], headers=titles,  # Esc at the top closes quietly
                      start=last and row.get(last[0]))
        if pick == "done":
            return
        k = next(key for key, r in row.items() if r == pick)
        last = (k, row[k])
        if k == "running":
            names = [ename(e) for e in ours] + (["the ling-tiny sidecar"] if tiny else [])
            if not names:
                print("  nothing the harness started is running")
            elif ask_yn(f"Stop {', '.join(names)}? frees the GPU memory; a pi session using it loses its engine until ./start.sh", True):
                for e in ours:
                    stop_engine(e, live)
                stop_sidecar()
                print(f"  stopped; {mem_after_stop()}")
        elif k == "engine":
            eng, mod = pick_target(detect(), False, esc=BACK, engine_first=True)  # the row says engine: the engine menu, not the model one
            if eng is BACK:
                continue  # Esc in a submenu: back to "Change which setting?", nothing changed
            install_extensions(eng, verbose=False)
            finish(eng, mod, bool(jget(os.path.join(AGENT, "harness-tuned.json"), {}).get(hw_key(eng, mod))))
        elif k == "model":
            changed = ask_model(eng, back=True)
            if changed is BACK:
                continue
            if changed:
                switch_now(eng)
        elif k == "weights":
            eng = p.get("engine", "halogen")
            changed = ask_weights(eng if eng in WEIGHTS_ASK else "halogen", back=True)
            if changed is BACK or not changed or eng not in WEIGHTS_ASK:
                continue
            running = {x["engine"]: x for x in detect()["engines"]}
            if ask_yn(f"{'Restart' if eng in running else 'Start'} {ename(eng)} on the {weights_pref()} weights now? downloads them first if missing", True):
                others = {k: v for k, v in running.items() if k != eng}
                plan = plan_start(eng, others, ask_start=False)  # download questions before anything stops
                if plan is None or (eng in running and not stop_engine(eng, running)):
                    continue
                start_engine(eng, others, plan)
        elif k == "agent":
            was_off = no_pi()  # read before open("w") truncates the file
            open(os.path.join(AGENT, "harness-agent"), "w").write("pi\n" if was_off else "none\n")
            if was_off:
                install_extensions(p.get("engine", "halogen"), verbose=False, launch=False)  # never start an engine from a toggle
                print("  pi wired; ./harness setup finishes the provider setup")
            else:
                print("  pi wiring off (nothing uninstalled; ./start.sh now only brings the engine up)")
        elif k == "sidecar":
            open(os.path.join(AGENT, "harness-sidecar"), "w").write("0\n" if sc else "1\n")
            r = tool("systemctl", "--user", "stop" if sc else "start", "ling-tiny.service")
            print(f"  sidecar {'off, stopped' if sc else 'on, started'}" if not r.returncode else
                  f"  saved; {'stop' if sc else 'start'} failed - run ./setup.sh to {'stop' if sc else 'install'} it")
        elif k == "voice":
            st = jget(EXTRAS, {})
            st["voice"] = not voice
            jput(EXTRAS, st)
            if voice:
                print("  voice off (nothing uninstalled; /speak and /talk stay available)")
            else:
                install_extensions((active() or {}).get("engine", "halogen"), ["--voice"], verbose=False)
        elif k == "osmos-budget":
            os.makedirs(AGENT, exist_ok=True)
            remember = osmos_budget_mode() == "remember"
            open(OSMOS_BUDGET_MODE, "w").write("auto\n" if remember else "remember\n")
            print("  osmos sizes its memory on every start (~3 min, adapts to what else runs)" if remember else
                  "  osmos reuses the last sized memory when as much is free (one build; sizes again when less is)")
        elif k == "update":
            os.makedirs(AGENT, exist_ok=True)
            open(UPDATE_PREF, "w").write("0\n" if upd == "1" else "1\n")
        elif k == "share":
            os.makedirs(AGENT, exist_ok=True)
            on = share_pref() == "0"  # read before open("w") empties the file
            open(os.path.join(AGENT, "harness-share-pref"), "w").write("1\n" if on else "0\n")
            if on:  # back to ask: earlier no's are forgotten, so the next probe asks again
                f = os.path.join(AGENT, "harness-share.json")
                jput(f, {k: v for k, v in jget(f, {}).items() if v.get("a") != "declined"})
        elif k == "upgrade":
            if offer_upgrade(eng, newer) and not run_upgrade(eng):
                print("! upgrade failed; still on the previous version")
            newer = None
        elif k == "rollback":
            rollback_engine(eng)
        elif k == "prune":
            prune(PRUNE_ENGINES)
        elif k == "hints" and os.path.exists(hints):
            os.remove(hints)
            print("  sudo hints will show on the next ./setup.sh run")


def main():
    import argparse
    ap = argparse.ArgumentParser(prog="harness")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n, f in (("detect", cmd_detect), ("setup", cmd_setup), ("use", cmd_use), ("tune", cmd_tune), ("bench", cmd_bench), ("status", cmd_status), ("config", cmd_config), ("update-check", cmd_update_check), ("up", cmd_up), ("recommend", cmd_recommend), ("quant-info", cmd_quant_info), ("ctx-info", cmd_ctx_info), ("model-info", cmd_model_info), ("monitor", cmd_monitor), ("verify", cmd_verify), ("refresh", cmd_refresh), ("report", cmd_report), ("endpoint", cmd_endpoint), ("prune", cmd_prune), ("serve", cmd_serve)):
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
            p.add_argument("--share", action="store_true", help=f"~45 s {SHARE_ID} run (16k prefill, code and prose decode) that prints a row and offers to post it")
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
            p.add_argument("--name", help=f"the pi provider's name (default: {CUSTOM})")
            p.add_argument("--key", help="API key (or set HARNESS_ENDPOINT_KEY: a flag shows in the process list and shell history)")
            p.add_argument("--model", help="model id (default: the server's first, or a menu when there are several)")
            p.add_argument("--ctx", type=int, help="context window in tokens (default: what the server reports, else asked)")
        if n == "report":
            p.add_argument("--no-doctor", action="store_true", help="skip the doctor run (a few seconds, includes a live reply from the engine)")
        if n == "prune":
            p.add_argument("engine", nargs="?", choices=PRUNE_ENGINES, help="default: every engine")
            p.add_argument("--yes", action="store_true", help="no question (the upgrade scripts run it after a passing upgrade, images only)")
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
        cancel()
    finally:
        if UNDO is not None:  # left the wizard before "Continue?": put the saved answers back as they were
            restore_answers(UNDO)


if __name__ == "__main__":
    main()
