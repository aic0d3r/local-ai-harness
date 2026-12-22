"""Hardware/memory inspection, live engine probing, and model/quant recommendations."""
import glob, hashlib, json, os, re, shutil, subprocess, sys, time
import common, entries, tui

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
    # mem_gb: what a model can live in. On an APU (Strix Halo) the BIOS carve-out is cut out of MemTotal but holds weights
    # just the same: a 128 GB box set to 96 GB VRAM reports ~30 GB. ram_gb stays MemTotal (it keys measured speeds)
    pools = mem_pools() if gpu == "amd" else {}
    big = (pools["ram_total"] + pools["vram_total"]) // 2**30 if pools.get("unified") else mem
    return {"cpus": os.cpu_count(), "ram_gb": mem, "mem_gb": max(mem, big), "gpu": gpu, "npu": bool(glob.glob("/dev/accel/accel*"))}


def mem_gb(hw):
    """hardware()'s mem_gb; a dict without it (an older caller, a test) counts its ram_gb."""
    return hw.get("mem_gb", hw["ram_gb"])


_gpu_cap = {}


def capacity():
    """What hardware() leaves out. fast_gb: memory the GPU reads at full speed (NVIDIA VRAM; AMD VRAM+GTT, the whole
    shared pool on an APU; Apple unified RAM). Best effort: a failed probe gives 0/"" and the recommendation says so."""
    h = hardware()
    gkey = (h["gpu"], h["ram_gb"])
    if gkey in _gpu_cap:
        name, vram, fast = _gpu_cap[gkey]
    else:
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
                # Strix Halo is gfx1151 (KFD gfx_target_version 110501): check kernel first so Strix Halo skips slow lspci
                if any("gfx_target_version 110501" in open(p).read() for p in glob.glob("/sys/class/kfd/kfd/topology/nodes/*/properties")):
                    name = "Strix Halo"
                else:
                    try:  # pciutils is not installed everywhere; the name is a label, the sizes above do not need it
                        lines = [l for l in subprocess.run(["lspci"], capture_output=True, text=True).stdout.splitlines() if re.search(r"VGA|Display|3D", l) and "AMD" in l]
                        name = re.sub(r"\s*(\[[^\]]*\]|\(rev [^)]*\))", "", lines[0].split("[AMD/ATI]", 1)[-1].split(": ", 1)[-1]).strip() if lines else ""
                    except OSError:
                        name = ""
                name = name or "AMD GPU"
        except Exception:
            pass
        _gpu_cap[gkey] = (name, vram, fast)
    d = os.environ.get("ENGINE_DIR") or next((p for p in map(os.path.expanduser, ("~/LLMBench/models", "~/models")) if os.path.isdir(p)), os.path.expanduser("~/models"))
    while d != os.path.dirname(d) and not os.path.isdir(d):
        d = os.path.dirname(d)
    return {"gpu_name": name, "vram_gb": round(vram, 1), "fast_gb": round(fast, 1), "disk_free_gb": shutil.disk_usage(d).free // 2**30}


def osmos_own():
    """osmos serves another catalog pack than DeepSeek's (Inkling 2 Mini, Flash-Next; server/start-osmos.sh reads the same
    saved answer): stock weights only."""
    return menu_model("osmos") != "deepseek"


def ctx_for_spare(spare):
    """Context the spare memory (GB left after weights and extras) buys, or None when it is under the smallest tier."""
    return next((t["ctx"] for t in common.PROFILES["recommend"]["ctx_tiers"] if spare >= t["spare_gb"]), None)


def gufo_ctx(quant, cap):
    """Context a gufo launch on this hardware gets for a stock quant: the same table as recommend(). The smallest tier when
    even that does not fit (the launch then fails loudly rather than being refused here); the model maximum when the quant is unknown."""
    q = next((q for q in common.PROFILES["recommend"]["quants"] if q["name"] == quant), None)
    tiers = common.PROFILES["recommend"]["ctx_tiers"]
    if not q or not cap["fast_gb"]:
        return tiers[0]["ctx"]
    return ctx_for_spare(cap["fast_gb"] - q["gib"] - common.PROFILES["recommend"]["extras_gb"]) or tiers[-1]["ctx"]


def maya_target(model, hw=None, cap=None):
    """Maya setup id/config/label/download for model on this box: the variant that fits VRAM+RAM (GLM and Hy4
    have XS/S/M/L sizes; MiniMax and Ling have two), else the catalog's static default. -> {id, cfg, label, gb}."""
    entry = common.catalog().get(model) or common.catalog().get(common.catalog_id(model)) or {}
    opts = entry.get("maya_opts") or []
    fallback = {"id": entry.get("maya"), "cfg": entry.get("maya_cfg"), "label": "Maya", "gb": entry.get("download_gb")}
    if not opts:
        return fallback
    want = common.maya_size_pref()
    if want and (o := next((o for o in opts if o["id"].rsplit("-", 1)[-1] == want), None)):
        return o  # the user's size beats the RAM+VRAM pick
    hw, cap = hw or hardware(), cap or capacity()
    if hw.get("gpu") not in ("amd", "nvidia") or not cap:
        return fallback
    vram, ram = float(cap.get("vram_gb") or 0), mem_gb(hw)
    unified = "Strix Halo" in str(cap.get("gpu_name", "")) or "Gorgon Halo" in str(cap.get("gpu_name", ""))
    if not unified and vram <= 0:
        return fallback  # failed probe: keep the static default rather than guess
    total = ram if unified else ram + vram
    if unified and total >= 120:  # a 128 GB Halo reports ~124 GB for system RAM
        total += 4
    if total <= 0:
        return fallback
    if model == "glm-5.3-flash":
        if total >= 192: want = "glm-maya-l"
        elif total >= 160: want = "glm-maya-m"
        elif total >= 128: want = "glm-maya-s24" if (not unified and 0 < vram <= 24) else "glm-maya-s"
        else: want = "glm-maya-xs"
        return next((o for o in opts if o["id"] == want), fallback)
    fits = [o for o in opts if total >= o.get("min_gb", 0)]
    return fits[-1] if fits else opts[0]


def maya_sizes(model):
    """'S 42 GB, M 49 GB, L 63 GB' for a model with Maya sizes (the picked one in brackets), '' when it has one."""
    opts = (common.catalog().get(model) or common.catalog().get(common.catalog_id(model)) or {}).get("maya_opts") or []
    if len(opts) < 2:
        return ""
    pick = maya_target(model).get("id")
    return ", ".join((f"[{o['label'].removeprefix('Maya-')} {o['gb']} GB]" if o["id"] == pick else f"{o['label'].removeprefix('Maya-')} {o['gb']} GB") for o in opts)


def recommend(hw, cap):
    """-> {engine|None, model, quant, ctx, kv, tested, download_gb, why}. Table in config/profiles.json ("recommend" and
    "catalog"). Flash-Next on a 128 GB Strix Halo or 128 GB+ of VRAM, Inkling 2 Mini below that (CIRU on a Strix Halo,
    Strata elsewhere). Only halogen on a Strix Halo with ~124 GB follows a measurement; the rest is arithmetic on published
    shard sizes or Strata's own docs and says tested=False. Context is a heuristic on spare memory (KV size per token is
    unmeasured). gufo and CIRU target Strix Halo (gfx1151) only; every other AMD/NVIDIA box goes to Strata."""
    R = common.PROFILES["recommend"]
    fast, ram, vram = cap["fast_gb"], mem_gb(hw), cap["vram_gb"]
    out = lambda **kw: {"engine": None, "model": None, "quant": None, "ctx": None, "kv": None, "tested": False, "download_gb": 0, **kw}
    none = lambda why: out(why=why)
    strix = "Strix Halo" in cap.get("gpu_name", "")
    if hw["gpu"] == "amd" and strix:
        if ram >= R["halogen_min_ram_gb"]:  # a 128 GB box (it reports ~121 GB): Flash-Next
            if hw["npu"]:
                return out(engine="halogen", model=common.DEFAULT_MODEL, tested=True, download_gb=R["halogen_download_gb"],
                           why=f"AMD NPU + GPU with {ram} GB shared memory: halogen runs the whole model and the NPU guard/triage/dedup tools (its launcher sets context and KV slots)")
            for q in R["quants"]:
                spare = fast - q["gib"] - R["extras_gb"]
                ctx = ctx_for_spare(spare)
                if ctx:
                    return out(engine="gufo", model=common.DEFAULT_MODEL, quant=q["name"], ctx=ctx, download_gb=int(q["gib"]) + R["extras_gb"] + 1,
                               why=f"Strix Halo, {fast:.0f} GB addressable: {q['name']} ({q['gib']} GiB) leaves {spare:.0f} GB for context -> {ctx} tokens (gufo has no KV-cache flag)")
        fit = ciru_fit(cap)
        if fit:
            return out(engine="ciru", model="inkling2-mini", ctx=fit[0], kv=f"{fit[1] // 1024} GiB", download_gb=R["ciru"]["download_gb"],
                       why=f"Strix Halo, {fast:.0f} GB addressable: Inkling 2 Mini on CIRU, the fastest engine for it here; the KV pool is sized to what is left")
        cat = common.catalog()
        if ram >= cat["inkling2-mini"]["ram_gb"]:
            return out(engine="strata", model="inkling2-mini", download_gb=cat["inkling2-mini"]["download_gb"],
                       why=f"Strix Halo, {fast:.0f} GB addressable: too little for CIRU, so Inkling 2 Mini on Strata (19.4 GB pack, 128K context)")
        return none(f"Strix Halo with {ram} GB RAM: under the {cat['inkling2-mini']['ram_gb']} GB Inkling 2 Mini needs")
    if hw["gpu"] in ("amd", "nvidia"):
        cat = common.catalog()
        # Strata does not state a VRAM minimum; the smallest card its published speeds list is 12 GB. Say so, do not refuse (0 = probe failed)
        small = f" Only {vram:g} GB VRAM: Strata's published speeds start at {R['strata_listed_vram_gb']} GB cards, so expect it to be slow." if 0 < vram < R["strata_listed_vram_gb"] else ""
        if common.weights_pref() == "abliterated":  # only the Unsloth-layout Flash-Next has an abliterated build
            if ram + vram < R["strata_min_gb"]:
                return none(f"{vram} GB VRAM + {ram} GB RAM: Strata's UD-Q4_K_XL (the abliterated weights) needs ~{R['strata_min_gb']} GB of RAM and VRAM together to keep every expert in memory (Strata's figure)")
            return out(engine="strata", model=common.DEFAULT_MODEL, download_gb=common.quant_gb(common.DEFAULT_QUANT),
                       why=f"{vram} GB VRAM + {ram} GB RAM: Strata runs the abliterated Flash-Next you chose (UD-Q4_K_XL layout).{small}")
        # desktop GPUs with enough VRAM+RAM for a big model (GLM-5.3-Flash, DeepSeek-1214, MiniMax about 128 GB
        # recommended): Maya; Strata keeps the small-model boxes and the 128 GB-VRAM Flash-Next route
        # smaller desktop boxes (32-63 GB RAM) where Hy4-Flash Maya-XS fits keep Maya too; GLM-XS needs 64 GB RAM
        maya_mid = ("glm-5.3-flash" if ram >= 64 and ram + vram >= 128 else
                    "hy4-flash" if 32 <= ram < 64 and ram + vram >= 56 else None)
        if hw.get("gpu") in ("amd", "nvidia") and 0 < vram < R["flash_next_min_vram_gb"] and maya_mid:
            mid = maya_mid
            mt = maya_target(mid, hw, cap)
            return out(engine="maya", model=mid, quant=mt.get("label"), ctx=cat[mid].get("ctx"), download_gb=mt.get("gb") or 0,
                       why=f"{vram:g} GB VRAM + {ram:g} GB RAM: Maya {mt.get('label')} runs {common.model_name(mid)} (big-model engine: GLM-5.3-Flash, DeepSeek-V4.1-Flash-1214, MiniMax, Hy4; Strata stays the small-model pick)")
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
    c = common.PROFILES["recommend"]["ciru"]
    kv = min(c["kv_max_gib"], int(cap["fast_gb"] - c["base_gib"] - c["headroom_gib"]))
    if kv < c["kv_min_gib"]:
        return None
    return min(1048576, kv * c["tokens_per_kv_gib"] // 65536 * 65536), kv * 1024


def serves_other(engine, running):
    """gufo or halogen is up on another model than the saved answer (their served names map back via catalog_id).
    Not Strata: its served ids are not ours to map."""
    served = running.get(engine, {}).get("models") or []
    return engine in ("gufo", "halogen", "maya") and bool(served) and common.catalog_id(served[0]) != common.engine_model(engine)


STRIX_ONLY = ("halogen", "gufo", "ciru", "kyojin")  # built for gfx1151 only (docs/ENGINES.md)


def is_strix_halo(cap=None):
    """True when the detected GPU is a Strix Halo / Gorgon Halo APU."""
    name = str((cap if cap is not None else capacity()).get("gpu_name", ""))
    return "Strix Halo" in name or "Gorgon Halo" in name


def hw_class(hw=None, cap=None):
    """Short hardware class label for menu recommendations ('Strix Halo', 'desktop GPU', 'Apple Silicon', 'CPU')."""
    hw, cap = hw or hardware(), cap if cap is not None else capacity()
    if is_strix_halo(cap):
        return "Strix Halo"
    if hw.get("gpu") == "apple":
        return "Apple Silicon"
    if hw.get("gpu") in ("nvidia", "amd", "intel"):
        return "desktop GPU"
    return "CPU"


def hw_summary(hw=None, cap=None):
    """One-line hardware summary for TUI headers: 'Strix Halo · 128 GB unified · NPU' or 'RTX 4090 · 24 GB VRAM · 64 GB RAM'."""
    hw, cap = hw or hardware(), cap if cap is not None else capacity()
    ram = mem_gb(hw)
    vram = float(cap.get("vram_gb") or 0)
    name = str(cap.get("gpu_name") or "").strip()
    if is_strix_halo(cap):
        mem = f"{ram:g} GB unified" if ram else "unified"
        return " · ".join(p for p in ("Strix Halo", mem, "NPU" if hw.get("npu") else "") if p)
    if hw.get("gpu") == "apple":
        return " · ".join(p for p in (name or "Apple Silicon", f"{ram:g} GB unified" if ram else "") if p)
    if hw.get("gpu") in ("nvidia", "amd", "intel"):
        gpu = name or f"{hw['gpu'].upper()} GPU"
        return " · ".join(p for p in (gpu, f"{vram:g} GB VRAM" if vram else "", f"{ram:g} GB RAM" if ram else "") if p)
    return f"{ram:g} GB RAM · no supported GPU" if ram else "no supported GPU"


def _gpu_ok(engine, hw, strix):
    """True when `engine` can run on this GPU family (ignoring RAM/VRAM size)."""
    if strix:
        return True
    if engine in STRIX_ONLY:
        return False
    gpu = hw.get("gpu")
    if engine == "llamacpp":
        return gpu == "amd"
    if engine == "maya":
        return gpu in ("nvidia", "amd", "intel")
    return True


def _avail_mem_gb(engine, hw, cap, strix):
    """Memory pool (GB) available to `engine`: unified RAM on Strix Halo/Mac, RAM+VRAM for Maya/Strata on desktop GPUs."""
    ram = mem_gb(hw)
    vram = float((cap or {}).get("vram_gb") or 0)
    if strix or hw.get("gpu") == "apple":
        return ram
    return ram + vram if engine in ("maya", "strata") else ram


def model_fits(engine, model, hw=None, cap=None):
    """-> (fits: bool, need_gb: int) for `model` on `engine` on this hardware."""
    hw, cap = hw or hardware(), cap if cap is not None else capacity()
    strix = is_strix_halo(cap)
    avail = _avail_mem_gb(engine, hw, cap, strix)
    if not avail:
        return True, 0
    cat = common.catalog().get(model, {})
    need = cat.get("min_ram_gb") or 0
    if engine == "strata":
        need = max(need, cat.get("ram_gb") or 0)
    elif engine == "osmos":
        need = max(need, cat.get("osmos_ram_gb") or 0)
    elif engine == "maya":
        opts = cat.get("maya_opts") or []
        if opts:
            mt = maya_target(model, hw, cap)
            need = max(need, int(mt.get("min_gb") or mt.get("gb") or 0))
        else:
            need = max(need, int(cat.get("download_gb") or 0))
    return (avail >= need if need else True), int(need)


def runnable(route, hw, cap=None):
    """The engines of a profiles.json route this box can run, in hardware-appropriate order."""
    cap = capacity() if cap is None else cap
    strix = is_strix_halo(cap)
    ram = mem_gb(hw)

    def ok(e):
        if not _gpu_ok(e["engine"], hw, strix):
            return False
        if e.get("needs") == "npu" and not (hw.get("npu") and ram >= common.PROFILES["recommend"]["halogen_min_ram_gb"]):
            return False
        min_ram = e.get("min_ram_gb", 0)
        return _avail_mem_gb(e["engine"], hw, cap, strix) >= min_ram

    es = [e for e in route["engines"] if ok(e)]
    if not strix and hw.get("gpu") in ("nvidia", "amd", "intel"):
        # Desktop GPUs: prefer Maya/Strata over osmos (osmos is Strix Halo first; Maya is the desktop GPU big-model engine)
        prio = {"maya": 0, "strata": 1, "llamacpp": 2, "osmos": 3}
        es.sort(key=lambda e: prio.get(e["engine"], 4))
    return es


def best_engine(route, hw, cap=None):
    """The engine of a route this box runs fastest by ./harness tune results, else its first usable one: -> {engine, why, ...} or None."""
    es = runnable(route, hw, cap)
    fast = [(float(m[1]["decode_tps"]), e) for e in es for m in [measured(e["engine"], e.get("model", route.get("model")))] if m]
    return max(fast, key=lambda x: x[0])[1] if fast else next(iter(es), None)


def speed_num(s):
    """'114.5 t/s', '~59 t/s', '~27.4-36.8 t/s' -> its first number; '' -> 0 (sorts last)."""
    m = re.search(r"\d+(?:\.\d+)?", s or "")
    return float(m.group()) if m else 0.0


ENGINE_MENU = object()  # ask_route's top row: the user wants the engine menu instead

# Shared GGUF models readable in place by multiple engines (strata, gufo, llamacpp):
# model_id -> (mdir, subdir, filename, strata_dirs, hf_repo)
SHARED_GGUFS = {
    "qwen4-q4": ("qwen4-35b-a3b", "UD-Q4_K_XL", "Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", ("qwen4-35b-a3b",), "unsloth/Qwen4-35B-A3B-GGUF"),
    "qwen36-q4": ("qwen36-35b-a3b", "", "Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf", ("qwen36-UD-Q4_K_XL", "qwen36"), "unsloth/Qwen3.6-35B-A3B-GGUF"),
    "qwen38-27b": ("qwen38-27b", "", "Qwen3.8-27B-UD-Q4_K_XL.gguf", (), "unsloth/Qwen3.8-27B-GGUF"),
    "ornith-q4": ("ornith-1.5-35b-a3b", "", "Ornith-1.5-35B-Q4_K_M.gguf", ("ornith-1.5-35b-a3b-Q4_K_M", "ornith"), "ornith-ai/Ornith-1.5-35B-A3B-GGUF"),
    "flint-q4": ("flint-40b-a2.5b", "", "Flint-Q4_K_M.gguf", (), "ggml-org/Flint-GGUF"),
}


def _all_shards(path):
    if not path or not os.path.isfile(path):
        return False
    m = re.search(r"-00001-of-0*(\d+)\.gguf$", path)
    return not m or all(os.path.isfile(path.replace("-00001-of-", f"-{i:05d}-of-")) for i in range(2, int(m.group(1)) + 1))


def find_shared_gguf(model, extra_dir="", alt_name="", allow_incomplete=False, exclude_strata=False):
    """Find a complete compatible GGUF on disk across harness dirs, Strata's data dir, and HF cache snapshots."""
    spec = SHARED_GGUFS.get(model)
    if not spec:
        return ""
    mdir, sub, fname, sdirs, hf_repo = spec
    fname = alt_name or fname
    home = os.path.expanduser("~")
    sroot = os.path.join(common.strata_data_dir(), "Strata-data", "models")
    hub = os.environ.get("HF_HUB_CACHE") or os.path.join(os.environ.get("HF_HOME") or os.path.join(home, ".cache", "huggingface"), "hub")
    dirs = [*([extra_dir] if extra_dir else ()), os.path.join(home, "LLMBench", "models", mdir), os.path.join(home, "models", mdir),
            *([] if exclude_strata else [os.path.join(sroot, sd) for sd in sdirs]),
            *(sorted(glob.glob(os.path.join(hub, f"models--{hf_repo.replace('/', '--')}", "snapshots", "*"))) if hf_repo else ())]
    first = ""
    for d in dirs:
        for cand in ([os.path.join(d, sub, fname)] if sub else []) + [os.path.join(d, fname)]:
            if not os.path.isfile(cand):
                continue
            if _all_shards(cand):
                return cand
            if allow_incomplete and not first:
                first = cand
    return first


def has_weights(engine, model):
    """True when compatible weights for (engine, model) are already on disk (fast filesystem check, no subprocesses)."""
    if not model:
        return False
    cat = common.catalog()
    if model in SHARED_GGUFS and engine in ("strata", "gufo", "llamacpp") and engine in cat.get(model, {}).get("engines", ()) \
            and not (engine == "gufo" and model == "qwen38-27b" and common.weights_pref() == "abliterated"):
        return bool(find_shared_gguf(model))
    home = os.path.expanduser("~")
    hroot = common.halogen_models_dir()  # the launcher's root for Qwen4 and Flint too
    if model == common.DEFAULT_MODEL:
        if engine == "halogen":
            return os.path.isfile(common.halogen_ckpt())
        if engine in ("gufo", "strata", "llamacpp"):
            base = os.path.join(home, "LLMBench", "models", "qwen38-flash-next")
            if not os.path.isdir(base):
                base = os.path.join(home, "models", "qwen38-flash-next")
            q = common.saved_quant(engine) if engine == "gufo" else common.DEFAULT_QUANT
            rel = "orca-uncensored/Qwen3.8-Flash-Next-Uncensored-Gufo-00001-of-00005.gguf" if (engine != "llamacpp" and common.weights_pref() == "abliterated") else \
                f"{q}/Qwen3.8-Flash-Next-{q}-00001-of-0000{6 if q == 'UD-Q5_K_XL' else 4}.gguf"
            return _all_shards(os.path.join(base, rel))
    if engine == "halogen" and model == "qwen4-q4":
        return os.path.isfile(os.path.join(os.environ.get("HALOGEN_QWEN4_DIR") or os.path.join(hroot, "halogen-qwen4-35b-a3b-ht4"), "qwen4-35b-a3b-ht4.hgn"))
    if engine == "halogen" and model == "qwen38-27b":
        return os.path.isfile(os.path.join(os.environ.get("HALOGEN_27B_DIR") or os.path.join(hroot, "halogen-qwen3.8-27b-ht4"), "qwen38-27b-ht4.hgn"))
    if engine == "halogen" and model == "inkling2-mini":
        return os.path.isfile(os.path.join(os.environ.get("HALOGEN_INKLING_DIR") or os.path.join(hroot, "halogen-inkling-2-mini"), "inkling2-mini.hgn"))
    if engine == "halogen" and model == "flint-q4":
        fw = os.environ.get("HALOGEN_FLINT_DIR") or os.path.join(hroot, "flint-v1.1-int4")  # start-halogen.sh --check's five files
        return all(os.path.isfile(os.path.join(fw, f"model-0000{i}.safetensors")) for i in range(5))
    if engine == "gufo" and model in ("qwen38-27b", "qwen38-27b-q8"):
        q = "Q8" if model.endswith("-q8") else "Q4"
        fn = f"{'Huihui-' if common.weights_pref() == 'abliterated' else ''}Qwen3.8-27B{'-abliterated' if common.weights_pref() == 'abliterated' else ''}-UD-{q}_K_XL.gguf"
        return any(os.path.isfile(os.path.join(d, fn)) for d in (os.path.join(home, "LLMBench", "models", "qwen38-27b"), os.path.join(home, "models", "qwen38-27b")))
    if engine == "maya":
        d = common.maya_dir()
        if not d or not os.path.isdir(d):
            return False
        e = cat.get(model, {})
        configs = [e.get("maya_cfg")] + [o.get("cfg") for o in e.get("maya_opts", ())]
        ids = [e.get("maya")] + [o.get("id") for o in e.get("maya_opts", ())]
        bases = [c[:-5] for c in configs if c and c.endswith(".json")] + ["maya-" + i for i in ids if i]
        return any(os.path.isfile(os.path.join(d, base + suf + ".json")) for base in bases for suf in ("", "-hip", "-metal", "-intel"))
    if engine == "strata" and cat.get(model, {}).get("strata"):
        fam, size = cat[model]["strata"][:2]  # a family folder holds every size of it (Inkling-2-Mini-SQ-20.strata.done): match the size
        done = glob.glob(os.path.join(glob.escape(common.strata_data_dir()), "Strata-data", "models", f"{fam}*", "*.done"))
        return any(size.lower() in os.path.basename(f).lower() for f in done)
    if engine == "ciru" and model in ("qwen4-q4", "qwen4-crown", "qwen4-ultra"):
        croot = os.environ.get("CIRU_MODELS") or (os.path.join(home, "LLMBench", "models") if os.path.isdir(os.path.join(home, "LLMBench", "models")) else os.path.join(home, "models"))
        pkg, shard = {"qwen4-ultra": ("Qwen4-35B-A3B-CiruHaloUltra", "Qwen4-35B-A3B-CiruHaloUltra"),
                      "qwen4-crown": ("Qwen4-35B-A3B-Ciru-CROWN", "sovereign78-core-00001-of-00002")}.get(model, ("Qwen4-35B-A3B-Ciru-MASTERCLASS", "winner-v5e-core-00001-of-00002"))
        return os.path.isfile(os.path.join(croot, pkg, "parameter", f"{shard}.gguf"))
    if engine == "ciru" and model in ("mistral-5-nano", "mistral-5-nano-crown"):
        croot = os.environ.get("CIRU_MODELS") or (os.path.join(home, "LLMBench", "models") if os.path.isdir(os.path.join(home, "LLMBench", "models")) else os.path.join(home, "models"))
        pkg = "Mistral-5-Nano-95B-A7B-Ciru-CROWN" if model == "mistral-5-nano-crown" else "Mistral-5-Nano-95B-A7B-Ciru-MASTERCLASS"
        return os.path.isfile(os.path.join(croot, pkg, "parameter", "nemochonk-mx.safetensors"))
    if engine == "ciru" and model in ("inkling2-mini", "tess-4.5"):
        croot = os.environ.get("CIRU_MODELS") or (os.path.join(home, "LLMBench", "models") if os.path.isdir(os.path.join(home, "LLMBench", "models")) else os.path.join(home, "models"))
        pkg = "Tess-4.5-26B-A3B-CIRU-Halo-Agent-gfx1151" if model == "tess-4.5" else "Inkling-2-Mini-CIRU-Halo-Agent-gfx1151"
        return os.path.isfile(os.path.join(croot, pkg, "model-00001-of-00001.safetensors"))
    if engine == "gufo" and model in ("inkling2-mini", "deepseek-1214-gufo", "deepseek-1214-gufo-q2", "deepseek-1214-gufo-q4", "mistral-5-nano", "qwen4-q8"):
        groot = os.environ.get("GUFO_MODELS_DIR") or os.path.join(home, "LLMBench" if os.path.isdir(os.path.join(home, "LLMBench", "models")) else "", "models", "gufo-models")
        pat = {"inkling2-mini": "*inkling*", "deepseek-1214-gufo": "*deepseek41*", "deepseek-1214-gufo-q2": "*deepseek41-q2*",
               "deepseek-1214-gufo-q4": "*deepseek41-q4*", "mistral-5-nano": "*nemochonk*", "qwen4-q8": "*qwen4*q8*"}[model]
        return os.path.isdir(groot) and bool(glob.glob(os.path.join(glob.escape(groot), "**", pat), recursive=True))
    if engine == "kyojin" and model in ("glm-5.3-flash", "flash-next", "mimo-v2.6-flash"):
        kbase = os.environ.get("KYOJIN_MODELS") or (os.path.join(home, "LLMBench", "models") if os.path.isdir(os.path.join(home, "LLMBench", "models")) else os.path.join(home, "models"))
        sub = {"flash-next": "qwen38-flash-next-exl3", "mimo-v2.6-flash": "mimo-v2.6-flash"}.get(model, "glm-5.3-flash")
        kdir = os.environ.get("KYOJIN_MODEL_DIR") or os.path.join(kbase, sub)
        return os.path.isfile(os.path.join(kdir, "config.json")) and os.path.isfile(os.path.join(kdir, "model.safetensors.index.json"))
    if engine == "osmos":
        pack = cat.get(model, {}).get("osmos") or ("osmos-evo" if model == "deepseek" else "")
        odir = os.environ.get("OSMOS_MODELS") or os.path.join(home, "LLMBench", "models")
        if not os.environ.get("OSMOS_MODELS") and not os.path.isdir(odir):
            odir = os.path.join(home, "models")
        return bool(pack and os.path.isfile(os.path.join(odir, pack, "osmos.json")))
    return False


def other_weights_note(engine, model):
    """When another engine already has weights for `model` on disk that `engine` cannot reuse, return a short note explaining why."""
    if not model or has_weights(engine, model):
        return ""
    others = [e for e in common.catalog().get(model, {}).get("engines", ()) if e != engine and has_weights(e, model)]
    if not others:
        return ""
    if model in SHARED_GGUFS and engine not in ("strata", "gufo", "llamacpp") and find_shared_gguf(model):
        return f"separate from {common.quant_of(model) or 'GGUF'} on disk"
    return f"separate from {common.ename(others[0])}'s copy on disk"


def _model_fam(m):
    """Family prefix before ', ' for a catalog id (separates deepseek-1214 from deepseek, groups variants under one route)."""
    return common.model_name(m).partition(", ")[0] if m and m in common.catalog() else ""


def ask_route(esc=None, running=()):
    """Ask which MODEL to run and pick its best engine for the detected hardware (profiles.json \"routes\").
    Works on Strix Halo and desktop GPUs alike. -> (engine, model), None when no terminal or no GPU routes fit,
    ENGINE_MENU when the user picks 'Pick an engine instead', or esc (BACK) for Esc."""
    if not sys.stdin.isatty():
        return None
    show_too_big = False
    while True:
        hw, cap = hardware(), capacity()
        strix = is_strix_halo(cap)
        routes = {k: v for k, v in common.PROFILES["routes"].items() if not k.startswith("_")}
        other = "Pick an engine instead"
        prof = common.active() or {}
        cur = prof.get("engine")
        prof_m = common.catalog_id(prof.get("model")) if prof.get("model") else ""
        # prefer the active profile's real model over harness-model so a concurrent setup run cannot mis-tag current
        cur_m = prof_m if (prof_m in common.catalog() and cur in common.catalog()[prof_m].get("engines", ())) else (menu_model(cur) if cur else "")
        runs = lambda k: bool(cur and routes[k]["model"] and (cur_m == routes[k]["model"] or _model_fam(cur_m) == _model_fam(routes[k]["model"])))  # noqa: E731
        stay = {}  # route -> (your engine's entry, the fastest one): the model you run stays on your engine
        for k, r in routes.items():
            es = runnable(r, hw, cap)
            mine, best = next((e for e in es if e["engine"] == cur), None), best_engine(r, hw, cap)
            if runs(k) and mine and best and mine is not best:
                stay[k] = (mine, best)
        # one row per model on your engine (if current) or its fastest/best engine for this hardware
        rows, too_big = [], []
        for k, r in routes.items():
            es = runnable(r, hw, cap)
            if not es:
                gpu_es = [e for e in r["engines"] if _gpu_ok(e["engine"], hw, strix) and (e.get("needs") != "npu" or hw.get("npu"))]
                if gpu_es:
                    too_big.append((k, gpu_es[0], gpu_es[0].get("min_ram_gb", 0)))
                continue
            b = stay[k][0] if k in stay else best_engine(r, hw, cap)
            if b:
                rows.append((k, b, route_speed(b, r["model"]), route_prefill(b, r["model"])))
        if not rows:
            return None
        # recommendation: Strix Halo = Flash-Next (128 GB) or Inkling 2 Mini (<128 GB); desktop GPU = recommend()'s model
        if strix:
            rec_k = "inkling2" if mem_gb(hw) < common.PROFILES["recommend"]["halogen_min_ram_gb"] else next(iter(routes))
        else:
            rec_m = recommend(hw, cap).get("model")
            rec_k = next((k for k, *_ in rows if routes[k].get("model") == rec_m or _model_fam(routes[k].get("model")) == _model_fam(rec_m)), rows[0][0])
        is_cur = lambda k, b: b["engine"] == cur and runs(k)  # noqa: E731
        # pin current & recommended at the top, then downloaded models, then the rest fastest-first
        on_disk = {k: has_weights(b["engine"], b.get("model", routes[k]["model"])) for k, b, *_ in rows}
        rows.sort(key=lambda x: (not is_cur(x[0], x[1]), x[0] != rec_k, not on_disk[x[0]], -speed_num(x[2]), x[0]))
        w = [max(len(c) for c in col) for col in zip(*[(routes[k]["label"].split(" (")[0], common.ename(b["engine"]), tg(s), p) for k, b, s, p in rows])]
        def _row_tags(k, b, mode):
            if not mode:
                return []
            cur_hit, rec_hit = is_cur(k, b), k == rec_k
            disk_hit = not cur_hit and (mode != "short" or not rec_hit) and on_disk[k]
            return [t for t, on in (("current", cur_hit), ("recommended", rec_hit), ("on disk", disk_hit)) if on]
        build = lambda mode: {(f"{routes[k]['label'].split(' (')[0]:<{w[0]}}  {common.ename(b['engine']):<{w[1]}}  {tg(s):>{w[2]}}  {p:>{w[3]}}  "  # noqa: E731
                               + tui.tags_str(_row_tags(k, b, mode))).rstrip(): (k, b)
                              for k, b, s, p in rows}
        labels, first = build("full"), ""
        if not tui.fits([*labels]):
            labels = build("short")  # drop ', on disk' on the recommended row first so 80-col terminals keep inline badges
        if not tui.fits([*labels]):  # narrower than 80 columns: move tags to the detail line
            now = next((routes[k]["label"].split(" (")[0] for k, b, *_ in rows if is_cur(k, b)), None)
            labels, first = build(False), f"recommended = {routes[rec_k]['label'].split(' (')[0]}; " + (f"current = {now}; " if now else "")
        notes = [f"{first}tg/pp = tok/s" + (" · ~ = published" if any(x.startswith("~") for r in rows for x in r[2:]) else "") + f" · {common.weights_pref()} weights"]
        notes += [f"{routes[k]['label'].split(' (')[0]} stays on {common.ename(cur)}, your engine; {common.ename(b['engine'])} runs it faster ({route_speed(b, routes[k]['model'])})"
                  for k, (m, b) in stay.items() if speed_num(route_speed(b, routes[k]["model"])) > speed_num(route_speed(m, routes[k]["model"]))]
        models_title = "── models"
        tools_title = common.TOOLS_TITLE
        tools = dict((r, k) for k, r in common.tool_rows(include_config=not tui.IN_MENU))
        headers = [models_title, tools_title]
        too_big_toggle = f"Too big for this machine ({len(too_big)}) — {'hide' if show_too_big else 'show'}" if too_big else None
        too_big_rows = {f"{routes[k]['label'].split(' (')[0]:<{w[0]}}  {common.ename(e['engine']):<{w[1]}}  {tui.paint('2', f'needs {need} GB')}": (k, e)
                        for k, e, need in too_big} if (too_big and show_too_big) else {}
        opts = [other, models_title, *labels] + ([too_big_toggle, *too_big_rows] if too_big_toggle else []) + [tools_title, *tools]
        start_row = next(iter(labels))
        while True:
            pick = tui.choose("Which model do you want to run?", opts, False, esc, notes, headers=headers, start=start_row)
            if pick is tui.BACK:
                return tui.BACK
            if pick in tools:
                common.run_tool(tools[pick])
                if tools[pick] == "config" and isinstance(running, dict):
                    running.clear()
                    running.update({e["engine"]: e for e in running_engines()})
                break
            if pick in headers:
                continue
            if pick == too_big_toggle:
                show_too_big = not show_too_big
                break
            if pick == other:
                return ENGINE_MENU
            if common._ensure_undo:
                common._ensure_undo()
            k, b = labels.get(pick) or too_big_rows[pick]
            model = b.get("model", routes[k]["model"])  # an engine can run its own build of the route's model (osmos's Flash-Next pack)
            if model:
                model = ask_variant(model, b["engine"], tui.BACK)
                if model is tui.BACK:
                    continue
            return b["engine"], model


def ask_variant(model, engine, esc=None):
    """A route's model has quants the engine loads as their own catalog ids (qwen38-27b, qwen38-27b-q8): ask which, the saved
    one first, and save it. One variant: keep a saved quant of the same family (flash-next-iq3_s) or save the route's model."""
    cat, cur = common.catalog(), common.model_pref()
    # the label's family, as ask_model groups them: an id prefix missed Strata's hy4-flash-sq96 beside the route's hy4-flash-sq64
    fam = lambda m: common.model_name(m).partition(", ")[0]  # noqa: E731
    ram = mem_gb(hardware())
    ids = [m for m in cat if fam(m) == fam(model) and engine in cat[m]["engines"] and (not ram or ram >= cat[m].get("min_ram_gb", 0))]
    if len(ids) > 1:
        ids.sort(key=lambda m: m != cur)
        pick, note = model_rows(ids, engine, cur, lambda m: common.engine_model_label(engine, m).partition(", ")[2] or common.engine_model_label(engine, m))  # the quant: the family is in the question
        choice = tui.choose(f"Which {routes_label(model)} for {common.ename(engine)}?", list(pick), False, esc, note)
        if choice is tui.BACK:
            return tui.BACK
        model = pick[choice]
    # keep a saved variant this engine loads, or one whose fallback is this model anyway (osmos's Flash-Next pack on gufo);
    # not Strata's hy4-flash-sq64 on osmos, which would fall back to Flash-Next
    elif _model_fam(cur) == _model_fam(model) and common.engine_model(engine, cur) in (cur, model):
        return model
    if model != cur:
        os.makedirs(common.AGENT, exist_ok=True)
        open(common.MODEL_FILE, "w").write(model + "\n")
    return model


def model_rows(ids, engine, cur, name=None, groups=None):
    """-> ({row: catalog id}, notes) for a model menu on engine: name, download, RAM (Strata's figure, so Strata only), the
    catalog's tag for this engine, t/s and 'current', in aligned columns. Empty columns are left out.
    groups: {id: its quants}, a row per model: download and RAM span the quants, 'current' if any of them is."""
    cat, name, groups = common.catalog(), name or common.model_name, groups or {}
    dl = lambda m: (common.PROFILES["recommend"]["halogen_download_gb"] if m == common.DEFAULT_MODEL else cat[m].get("halogen_gb")) if engine == "halogen" else \
        maya_target(m).get("gb") if engine == "maya" and cat[m].get("maya_opts") else \
        common.engine_download_gb(engine, m) or (common.quant_gb(common.DEFAULT_QUANT) if m == common.DEFAULT_MODEL else None)  # noqa: E731
    ram = lambda m: (cat[m].get("ram_gb") or (common.PROFILES["recommend"]["strata_min_gb"] if m == common.DEFAULT_MODEL else None)) if engine == "strata" else None  # noqa: E731

    def span(f, m, unit):
        v = sorted({f(x) for x in groups.get(m, [m])} - {None})
        return f"~{v[0]}" + f"-{v[-1]}" * (len(v) > 1) + unit if v else ""
    def dl_cell(m):
        ms = groups.get(m, [m])
        if ms and all(has_weights(engine, x) for x in ms):
            if engine == "ciru" and len(ms) == 1 and ms[0].startswith("qwen4"):
                croot = os.environ.get("CIRU_MODELS") or (os.path.join(os.path.expanduser("~"), "LLMBench", "models") if os.path.isdir(os.path.join(os.path.expanduser("~"), "LLMBench", "models")) else os.path.join(os.path.expanduser("~"), "models"))
                pkg = {"qwen4-ultra": "Qwen4-35B-A3B-CiruHaloUltra", "qwen4-crown": "Qwen4-35B-A3B-Ciru-CROWN"}.get(ms[0], "Qwen4-35B-A3B-Ciru-MASTERCLASS")
                try:
                    mv = re.search(r"^# .*\b(v\d+(?:\.\d+)+)\b", open(os.path.join(croot, pkg, "README.md")).read(2048), re.M)
                    if mv:
                        return f"on disk ({mv.group(1)})"
                except OSError:
                    pass
            return "on disk"
        return span(dl, m, " GB")
    rows = [[name(m), dl_cell(m), span(ram, m, " GB RAM"), cat[m].get("tags", {}).get(engine, ""), model_speed(engine, m),
             "current" * (cur in groups.get(m, [m]))] for m in ids]
    w = [max(len(r[i]) for r in rows) for i in range(6)]
    pub = any(r[4].startswith("~") for r in rows)
    meas = any(r[4] and not r[4].startswith("~") for r in rows)
    has_w = engine in common.WEIGHTS_ASK and any(common.has_abl(engine, x) for m in ids for x in groups.get(m, [m]))
    sep = "  "
    build = lambda n: {sep.join(f"{c:<{w[i]}}" for i, c in enumerate(r[:n]) if w[i]).rstrip(): m for r, m in zip(rows, ids)}  # noqa: E731
    first = ""
    if not tui.fits(list(build(6))):  # an 80-column window: the tag moves to a note, as in the model menu
        w[5], first = 0, "first = current; " * (cur in ids)
    if not tui.fits(list(build(6))):  # still over 80 cols (e.g. "on disk (v6.1)"): drop the version suffix
        for r in rows:
            if r[1].startswith("on disk ("):
                r[1] = "on disk"
        w[1] = max(len(r[1]) for r in rows)
    if not tui.fits(list(build(6))):  # still wide: one space between columns instead of two
        sep = " "
    has_dl = any(" GB" in r[1] for r in rows)
    rows = build(6)
    note_parts = [p for p in ("GB = download" if has_dl else "", "RAM = Strata's figure (Flash-Next: RAM+VRAM)" if engine == "strata" and w[2] else "") if p]
    note = "; ".join(p for p in ([first.rstrip("; ")] if first else []) + note_parts if p)
    speed = (f"t/s = decode measured here" + (f" ({common.weights_pref()} weights)" if has_w else "") + (", ~ = published" if pub else "")
             if meas else ("t/s = decode, ~ = published" if pub else "")) if w[4] else ""
    if not first and note and speed and len(f"{note}; {speed}") <= 76:
        return rows, [f"{note}; {speed}"]
    return rows, [n for n in (note, speed) if n]


def routes_label(model):
    return next((r["label"].split(" (")[0] for k, r in common.PROFILES["routes"].items() if not k.startswith("_") and r.get("model") == model),
                common.model_name(model).partition(", ")[0])


def route_model(b, model):
    """The catalog id a model menu row's speeds are for: the engine's own build, the saved variant (27B Q8) over the route's first one."""
    model = b.get("model", model)
    return common.model_pref() if model and _model_fam(common.model_pref()) == _model_fam(model) else model


def route_speed(b, model):
    """Decode speed for a model menu row: this box's ./harness tune result for the saved variant and weights, else the published one with ~."""
    return decode_text(b["engine"], route_model(b, model)) or published(b["why"])


def route_prefill(b, model):
    """Prefill for a model menu row, as route_speed: '3.1k pp' measured here, else '~3.4k pp' from the route's why."""
    return prefill_text(b["engine"], route_model(b, model)) or published_pp(b["why"])


def tg(s):
    """A menu's decode cell: '114.5 t/s' -> '114.5 tg', beside the pp column."""
    return s.replace(" t/s", " tg")


def kilo(n):
    return f"{n / 1000:.1f}k" if n >= 1000 else f"{n:.0f}"


def prefill_text(engine, model):
    """'3.1k pp' from the newest ./harness tune result (its depth varies: bench-v1 8K, share-v1 16K), '' when unmeasured."""
    m = measured(engine, model)
    return f"{kilo(float(m[1]['prefill_tps']))} pp" if m and m[1].get("prefill_tps") else ""


def published_pp(why):
    """'~3.4k pp' from a route's why ('~3,400 t/s prefill at 8K', '1,811 / 1,667 t/s prefill', '2,117 t/s pp512'), '' when it names none."""
    m = re.search(r"([\d,]+(?:\.\d+)?)(?: / [\d,.]+)* t/s (?:prefill|pp)", why or "")
    return f"~{kilo(float(m.group(1).replace(',', '')))} pp" if m else ""


def published(why):
    """'~65 t/s' from a profiles.json route's why ('65 t/s decode, ...'), '' when it names no speed."""
    m = re.search(r"~?[\d.]+(?:-[\d.]+)? t/s", why or "")
    return "~" + m.group().lstrip("~") if m else ""


def model_speed(engine, m):
    """A model menu row's t/s: measured here, else the route's published figure for this model on engine (or its catalog label when single-engine), else ''."""
    why = next((e.get("why") for k, r in common.PROFILES["routes"].items() if not k.startswith("_")
                for e in r["engines"] if e["engine"] == engine and e.get("model", r.get("model")) == m), None)
    if not why and (c := common.catalog().get(m)) and c.get("engines") == [engine]:
        why = c.get("label")
    return decode_text(engine, m) or published(why)


def tps(v):
    """Every measured speed the menus show: one decimal, so 35.0 and 70.4 line up."""
    return f"{float(v):.1f} t/s"


def measured(engine, model):
    """-> (weights, newest ./harness tune result) for engine running model (a catalog or served id), the weights you run
    first; None when nothing was measured."""
    got = speeds(engine, model)
    w = next((x for x in (common.weights_pref(), "stock") if x in got), next(iter(got), None))
    return None if w is None else (w, got[w])


def decode_text(engine, model):
    """'35 t/s' measured here, the weights named only when they are not the ones you run ('60 t/s stock'); '' when unmeasured."""
    m = measured(engine, model)
    return tps(m[1]["decode_tps"]) + (f" {m[0]}" if m[0] in common.WEIGHTS_LABELS and m[0] != common.weights_pref() else "") if m else ""


def describe(rec, cap):
    gpu = f"{cap['gpu_name'] or 'no GPU'}, {cap['fast_gb']:g} GB GPU-addressable, {cap['disk_free_gb']} GB disk free"
    if not rec["engine"]:
        return [f"hardware: {gpu}", f"recommended: nothing - {rec['why']}"]
    label = common.catalog().get(rec["model"], {}).get("label") if rec["model"] and rec["model"] != common.DEFAULT_MODEL else None
    out = [f"hardware: {gpu}",
           f"recommended: {common.ename(rec['engine'])}" + (f", model {label}" if label else "") + (f", weights {rec['quant']}" if rec["quant"] else "") + (f", context {rec['ctx']}" if rec["ctx"] else "") + (f", {rec['kv']} KV cache" if rec["kv"] else "")
           + ("" if rec["tested"] else "  (untested on this class of hardware)"), f"  why: {rec['why']}"]
    if rec["download_gb"] and cap["disk_free_gb"] < rec["download_gb"] + 5:
        out.append(f"  ! a fresh download is ~{rec['download_gb']} GB, only {cap['disk_free_gb']} GB free (fine if the weights are already on disk)")
    return out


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
    if common.jget(common.PICK, None) == want and common.engine_model(eng) == rec["model"] and (eng != "gufo" or common.saved_quant() == rec["quant"]):
        return True
    what = common.catalog()[rec["model"]]["label"] + (f", {rec['quant']}" if rec["quant"] else "") + (f", context {rec['ctx']}" if rec["ctx"] else "")
    if not tui.ask_yn(f"Use the recommended settings? {what}", True, [rec["why"]]):
        return False
    os.makedirs(common.AGENT, exist_ok=True)
    open(common.MODEL_FILE, "w").write(rec["model"] + "\n")
    if eng == "gufo" and rec["quant"]:
        open(common.QUANT_FILE, "w").write(rec["quant"] + "\n")
    common.jput(common.PICK, want)
    return True


def ask_model(engine, back=False):
    """Which model the engine loads, when it can load more than one; fitting models first (current on top), too-big collapsed. -> True if it changed, or BACK."""
    cat = common.catalog()
    ids = [m for m in cat if engine in cat[m]["engines"]]
    if len(ids) < 2 or not sys.stdin.isatty():
        return False
    cur = menu_model(engine)
    hw, cap = hardware(), capacity()
    # a row per model, then its quants: 'Qwen3.6-35B-A3B, Q8_0' is family 'Qwen3.6-35B-A3B', quant 'Q8_0'
    fam = lambda m: common.model_name(m).partition(", ")[0]  # noqa: E731
    fams = {}
    for m in sorted(ids, key=lambda m: m != cur):
        fams.setdefault(fam(m), []).append(m)
    groups = {g[0]: g for g in fams.values()}  # keyed by the current quant, else the catalog's first: its tag and t/s show
    fit_ids, big_ids = [], []
    for k, g in groups.items():
        if cur in g or any(model_fits(engine, x, hw, cap)[0] for x in g):
            fit_ids.append(k)
        else:
            big_ids.append(k)
    if not fit_ids:
        fit_ids, big_ids = big_ids, []
    choice, show_big = None, False
    while True:
        shown_ids = fit_ids + (big_ids if show_big else [])
        pick, notes = model_rows(shown_ids, engine, cur, fam, groups)  # the label's (aside) is about every engine: the row carries this engine's tag
        big_toggle = f"Too big for this machine ({len(big_ids)}) — {'hide' if show_big else 'show'}" if big_ids else None
        opts = list(pick)
        if big_toggle:
            idx = len(fit_ids)
            opts = opts[:idx] + [big_toggle] + opts[idx:]
        choice = tui.choose(f"Which model for {common.ename(engine)}?", opts, False, tui.BACK if back else None, notes, start=choice)  # Esc in quants: cursor stays
        if choice is tui.BACK:
            return tui.BACK
        if choice == big_toggle:
            show_big = not show_big
            choice = None
            continue
        g = groups[pick[choice]]
        if len(g) == 1:
            m = g[0]
            break
        qpick, qnotes = model_rows(g, engine, cur, lambda m: common.engine_model_label(engine, m).partition(", ")[2] or common.engine_model_label(engine, m))
        q = tui.choose(f"Which {fam(g[0])} for {common.ename(engine)}?", list(qpick), False, tui.BACK, qnotes)
        if q is not tui.BACK:  # Esc: back to the model rows
            m = qpick[q]
            break
    os.makedirs(common.AGENT, exist_ok=True)
    open(common.MODEL_FILE, "w").write(m + "\n")
    return m != cur


def menu_model(engine):
    """The catalog id engine runs, for the menus: engine_model, except osmos, whose fallback is its DeepSeek pack (engine_model
    keeps Flash-Next there, which its tune keys are filed under)."""
    m = common.engine_model(engine)
    return "deepseek" if engine == "osmos" and m == common.DEFAULT_MODEL else m


def served_models(port, engine=None, base=None, key=None):
    """Model ids the server lists, minus helper models the engine hides (halogen's NPU sidecars). base/key: a custom endpoint's."""
    hide = common.PROFILES["engines"].get(engine or "", {}).get("hide")
    key = key or common.engine_key(engine or "")
    try:
        ids = [m["id"] for m in json.load(common.http(f"{base or f'http://127.0.0.1:{port}'}/v1/models", key=key))["data"]]
    except (OSError, ValueError, LookupError):
        return []
    return [i for i in ids if not (hide and re.search(hide, i))]


def answers_ready(port, path):
    """A server that lists models before it can answer (osmos loads 91 GiB first) is not up yet: its ready path says."""
    try:
        return b"ok" in common.http(f"http://127.0.0.1:{port}{path}", timeout=2).read().lower()
    except Exception:
        return False


def strix_container(port):
    """True when server/start-qwen36.sh's container (llamacpp-<port>) is up: strix-llama.cpp, not a llama-server of your own."""
    try:
        return bool(common.tool("docker", "ps", "-q", "--filter", f"name=^llamacpp-{port}$", timeout=10).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return False


def maya_at(port):
    """True when :port answers Project Maya's /health (its max_context field), or lists a maya-* model id.
    Strata 0.2.37+ sends max_context too, but names itself in service."""
    try:
        h = json.load(common.http(f"http://127.0.0.1:{port}/health"))
        if isinstance(h, dict) and h.get("service", "maya") != "maya":
            return False
        if isinstance(h, dict) and ("max_context" in h or "model_label" in h):
            return True
    except Exception:
        pass
    try:
        ids = [str(m.get("id") or "").lower() for m in json.load(common.http(f"http://127.0.0.1:{port}/v1/models")).get("data", [])]
        return any(i.startswith("maya-") for i in ids)
    except Exception:
        return False


SHARED = ("strata", "maya", "gufo", "llamacpp", "llama-server")  # the engines on :8080


def engine_at(port):
    """Which of the SHARED engines answers on port, None for a server that is none of them. What the server calls itself decides
    (owned_by, /health's service), then the image of the container on the port; fields like max_context are the last resort,
    because engines copy them from each other. One answer per port, so two engines can never both claim it."""
    said = ""
    for path, pick in (("/v1/models", lambda d: next((m["owned_by"] for m in d["data"] if m.get("owned_by")), "")), ("/health", lambda d: d.get("service"))):
        try:
            said = said or str(pick(json.load(common.http(f"http://127.0.0.1:{port}{path}"))) or "").lower()
        except (OSError, ValueError, LookupError, AttributeError, TypeError):
            pass
    if said == "llamacpp":  # every llama.cpp build says so: ours is the one in our container
        return "llamacpp" if strix_container(port) else "llama-server"
    if said in SHARED:
        return said
    ours = next((e for e in SHARED if common.PROFILES["engines"][e]["port"] == port and engine_containers(e)), None)
    if ours or maya_at(port):
        return ours or "maya"
    return None if said else "strata"  # Strata before 0.2 gives no name; a server with a name we do not know is not ours to stop


def identify(name, port):
    """True when the server on port is engine name; an engine with a port of its own is taken at its word."""
    return name not in SHARED or engine_at(port) == name


def running_engines():
    found = []
    for name, e in common.PROFILES["engines"].items():
        try:
            common.http(f"http://127.0.0.1:{e['port']}{e['probe']}")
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
    cids = engine_containers(engine) if engine else common.tool("docker", "ps", "-q", "--filter", f"publish={port}").stdout.split()
    if cids:
        return {int(p) for c in cids for p in common.tool("docker", "top", c, "-eo", "pid").stdout.split()[1:]}
    pids = {int(p) for p in re.findall(r"pid=(\d+)", common.tool("ss", "-ltnpH", f"sport = :{port}").stdout)}  # common.tool: no ss on macOS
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
    rows = [(common.ename(e), port_pids(port, e)) for e, port in live.items()] + ([("sidecar", port_pids(8090))] if sidecar else [])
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
    names = {common.ename(e): f"{common.ename(e)}{f' :{p}' if ports else ''}{'' if common.PROFILES['engines'][e].get('script') else ' (not ours)'}" for e, p in live.items()}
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
        common.http("http://127.0.0.1:8090/health")
        return True
    except Exception:
        return False


def stop_sidecar():
    """ling-tiny runs as a user service, or as a bare container / llama-server from an older start (as stop-all.sh stops it)."""
    common.tool("systemctl", "--user", "stop", "ling-tiny.service")
    common.tool("docker", "rm", "-f", "ling-tiny")
    common.tool("pkill", "-f", "--", "-a ling3.0-tiny")


def ggufs():
    """Up to 20 *.gguf under the model folders: what ./harness detect prints. Not part of detect(): a recursive walk of the
    Hugging Face cache on every ./start.sh, for a key nothing else reads."""
    found = []
    for d in common.MODEL_DIRS:
        found += glob.glob(os.path.join(os.path.expanduser(d), "**", "*.gguf"), recursive=True)[:20]
    return found[:20]


def detect():
    return {"hardware": hardware(), "engines": running_engines(), "docker": bool(shutil.which("docker")), "pi": bool(shutil.which("pi"))}


# ---------- profile ----------
def model_profile(model_id):
    return entries.model_profile(model_id, common.PROFILES)


def server_ctx(port, base=None, key=None):
    """Real context window from the server, or 0 if it will not say. base/key: a custom endpoint's."""
    key = key or next(filter(None, (common.engine_key(e) for e, p in common.PROFILES["engines"].items() if p["port"] == port)), None)
    for path, pick in (("/props", lambda d: d["default_generation_settings"]["n_ctx"]), ("/v1/models", lambda d: d["data"][0]["meta"]["n_ctx"]),
                       ("/v1/models", lambda d: d["data"][0]["context_length"]),  # gufo
                       ("/v1/models", lambda d: d["data"][0]["max_model_len"])):  # vLLM
        try:
            return int(pick(json.load(common.http(f"{base or f'http://127.0.0.1:{port}'}{path}", key=key))))
        except Exception:
            pass
    return 0


def engine_ctx(engine):
    """The window the engine serves: what the server says, else the profile's `ctx` (osmos reads its pack's osmos.json
    and serves 1M without reporting it), else 0 = unknown."""
    return server_ctx(common.PROFILES["engines"][engine]["port"]) or int(common.catalog().get(common.engine_model(engine), {}).get("ctx") or common.PROFILES["engines"][engine].get("ctx") or 0)


def server_input(port):
    """Input modalities from the running server (gufo >=0.32 serves images via the adjacent mmproj); text-only if it will not say."""
    try:
        mods = json.load(common.http(f"http://127.0.0.1:{port}/v1/models"))["data"][0].get("architecture", {}).get("input_modalities")
        if mods:
            return mods
    except Exception:
        pass
    return ["text"]


def build_entry(engine, model_id, ctx, tuned):
    e = common.PROFILES["engines"][engine]
    if not ctx:
        print(f"  ! {common.ename(engine)} did not report its context window; assuming 32768. If it runs a different size, set contextWindow for {model_id} in models.json")
        ctx = 32768
    inp = e.get("input") or server_input(e["port"])  # vLLM does not report it
    if common.vision_switch(engine) and not common.vision_on():
        inp = ["text"]  # the launcher left the vision part out; a server started before the toggle still reports image
    p = entries.build_provider(f"http://127.0.0.1:{e['port']}/v1", engine, model_id, ctx, inp, common.PROFILES)
    if common.engine_key(engine):
        p["apiKey"] = common.engine_key(engine)  # Strata's Docker image rejects anything else; pi sends it as the bearer token
    return p


def reserve_for(ctx):
    """Compaction reserve for a window: a quarter of it, at most 60k (what the halogen launcher sets at 262k)."""
    return int(min(60000, ctx // 4))


def reserve_is_ours(r, ctx, ours=None):
    """Is the compaction reserve ours to move with the window? Unset, the value we last wrote (harness-profile.json), this
    window's default, or one that no longer fits half the window. A /tune value (/tune writes settings.json only) differs
    from all of those and stays. One rule for sync_ctx and apply(), which used to disagree."""
    return r is None or r == ours or r == reserve_for(ctx) or r >= ctx // 2


def known_ctx(engine, model_id, old):
    """The server will not say what window it runs (Ollama and LM Studio do not report the loaded one, and load far less than
    the model maximum by default). Keep what models.json already holds for this model, else ask. 0 = unknown: build_entry assumes
    32768 and says so."""
    prev = next((x.get("contextWindow") for x in (old or {}).get("models", []) if x.get("id") == model_id), 0)
    if prev or not sys.stdin.isatty():
        return prev or 0
    hint = {"ollama": "num_ctx, or OLLAMA_CONTEXT_LENGTH", "lmstudio": "the context length the model is loaded with"}.get(engine, "the server's context setting")
    ans = input(f"  {common.ename(engine)} does not report its context window. What is it set to? ({hint}) [32768] ").strip()
    return int(ans) if ans.isdigit() and int(ans) >= 2048 else 0


# ---------- tune ----------
def hw_key(engine, model_id, weights=None, model=None):
    """weights/model: the key a result had under other answers (speeds() reads old results back); default the saved ones."""
    h = hardware()
    m = model or common.engine_model(engine)
    if engine == "osmos" and m == "deepseek":  # osmos-evo's default key matches empty/flash-next saved model
        m = common.DEFAULT_MODEL
    abl = engine in common.WEIGHTS_ENGINES and common.has_abl(engine, m) and (weights or common.weights_pref()) == "abliterated"
    w = "|abliterated" if abl else ""  # stock keeps its old key
    if m != common.DEFAULT_MODEL:
        w = "|" + m + w  # another model is another speed
    elif engine == "gufo" and not w and common.saved_quant() != common.DEFAULT_QUANT:
        w = "|" + common.saved_quant()  # another quant is another speed; the default quant keeps its old key
    if head := mtp_head(engine, m):
        w += "|mtp-" + head  # another draft head is another speed (Qwen's 2026-12-07 MTP update)
    return hashlib.sha1(f"{engine}|{model_id}|{h['gpu']}|{h['ram_gb']}{w}".encode()).hexdigest()[:12]


MTP_SHARED = ("gufo", "llamacpp", "strata")  # run the stock Qwen4 GGUF: Qwen's 2026-12-07 MTP head reaches them with the files
_mtp = {}


def _read_qwen4_mtp():
    """Read the memoized Qwen4 MTP head (1204/1207) directly in Python instead of spawning update-qwen4-mtp.sh -> start-qwen36.sh -> python3."""
    shard = os.environ.get("QWEN36_GGUF") or find_shared_gguf("qwen4-q4", extra_dir=os.environ.get("QWEN36_DIR", ""),
                                                              alt_name=os.environ.get("QWEN36_ALT_MODEL", ""), allow_incomplete=True)
    if not shard or not os.path.isfile(shard) or "/models--" in shard and "/snapshots/" in shard or "/Strata-data/" in shard:
        return ""
    parent = os.path.dirname(shard)
    if os.path.basename(parent) != "UD-Q4_K_XL":
        return ""
    root = os.path.dirname(parent)
    sha = (common.jget(os.path.join(root, ".hf-verified.json"), {}) or {}).get(f"UD-Q4_K_XL/{os.path.basename(shard)}", {}).get("sha256")
    if not sha:
        return ""
    try:
        txt = open(os.path.join(common.REPO, "scripts", "update-qwen4-mtp.sh")).read(4096)
    except OSError:
        return ""
    shas = dict(re.findall(r"^(OLD_SHA|NEW_SHA)=([0-9a-f]{64})\b", txt, re.M))
    return "1204" if sha == shas.get("OLD_SHA") else "1207" if sha == shas.get("NEW_SHA") else ""


def mtp_head(engine, model):
    """Which MTP head the stock Qwen4-35B-A3B copy carries: '1204' (before Qwen's 2026-12-07 update) or '1207', for the engines
    that read the shared GGUF; '' for own packs and until the copy has been hashed once. Tune keys and results carry it.
    shortcut: it names the stock files only (llama.cpp's abliterated run drafts with the stock sidecar, gufo's with its own new
    head), label those apart if that misleads anyone."""
    if engine not in MTP_SHARED or common.catalog_id(model) != "qwen4-q4":
        return ""
    if "mtp" not in _mtp:
        _mtp["mtp"] = _read_qwen4_mtp()
    return _mtp["mtp"]


def mtp_label(head):
    """'1207' -> 'MTP 12-07', as the community tables write a draft head; '' for none."""
    return f"MTP {head[:2]}-{head[2:]}" if head else ""


def speeds(engine, model=None):
    """{weights: newest ./harness tune result} for engine, stock and abliterated apart ("?" when an old result's key cannot
    tell). model: a served or catalog id; only results of that model."""
    if engine == "osmos" and model == "deepseek":  # catalog_id() files osmos's osmos-evo results under the default id
        model = common.DEFAULT_MODEL
    out = {}
    for k, v in sorted(common.jget(os.path.join(common.AGENT, "harness-tuned.json"), {}).items(), key=lambda kv: kv[1].get("when", "")):
        if v.get("engine") != engine or not v.get("decode_tps") or (model and common.catalog_id(v.get("model")) != common.catalog_id(model)):
            continue
        if (head := mtp_head(engine, v.get("model"))) and (v.get("mtp") or "1204") != head:
            continue  # another draft head is another speed: a result without the label was measured before the update
        w = v.get("weights")
        if not common.has_abl(engine, common.catalog_id(v.get("model"))):
            w = ""  # no abliterated build of the other models: older results labelled one by the saved answer
        elif not w:  # results before "weights" was saved: the weights are only in the key
            keys = {x: hw_key(engine, v.get("model"), x, common.catalog_id(v.get("model"))) for x in ("stock", "abliterated")}
            w = next((x for x, kx in keys.items() if kx == k), "?") if keys["stock"] != keys["abliterated"] else "?"
        out[w] = v
    if len(out) > 1:
        out.pop("?", None)  # an unlabelled old result beside labelled ones only confuses
    return out


def speed_text(engine, model=None):
    """'stock 34.3 t/s decode, 469 prefill (2026-11-15); abliterated ...', or '' when nothing was measured."""
    return "; ".join(f"{'' if w in ('?', '') else w + ' '}{tps(v['decode_tps'])} decode, {v.get('prefill_tps', '?')} prefill "
                     f"({v.get('when', '?')}{'' if v.get('protocol') == common.BENCH_ID else ', old probe'})" for w, v in speeds(engine, model).items())


def engine_containers(engine):
    """Ids of the containers serving engine: those publishing its port whose image is the engine's own (its word or its repo's
    name is in the image ref), so an unrelated container on the same port is left alone, as stop-all.sh leaves it.
    osmos and CIRU run as plain processes: never a container, whatever publishes their port."""
    if engine not in common.ENGINE_REPOS:
        return []
    port = common.PROFILES["engines"][engine]["port"]
    names = (engine.lower(), common.ENGINE_REPOS[engine].rsplit("/", 1)[-1].lower())
    return [i for i in common.tool("docker", "ps", "-q", "--filter", f"publish={port}").stdout.split()
            if any(n in common.tool("docker", "inspect", "-f", "{{.Config.Image}}", i).stdout.lower() for n in names)]


def engine_title(eng, mod):
    """`engine · model` for people: an engine that serves one model names it (osmos: DeepSeek-V4.1-Flash (osmos-evo)), the rest name
    the model they run. The raw id stays what the server and pi use."""
    cfg = common.PROFILES["engines"].get(eng, {})
    cid = common.catalog_id(mod) if mod else ""
    entry = common.catalog().get(mod or "") or (common.catalog()[cid] if eng in ("halogen", "gufo", "strata", "maya", "osmos", "ciru") and mod else {})  # gufo serves qwen3.8-27b-q8 for qwen38-27b-q8
    pack = (eng in ("osmos", "ciru") or (eng == "halogen" and cid != common.DEFAULT_MODEL)) and eng in entry.get("engines", ())  # non-default catalog models override engine model_label
    name = (pack and (entry.get("ciru_label") if eng == "ciru" else None)) or (pack and entry["label"].split(" (")[0]) or cfg.get("model_label") or (entry.get("label") or mod or "").split(" (")[0]  # catalog labels carry a parenthesis of notes
    return f"{common.ename(eng)} · {name or 'no model'}"
