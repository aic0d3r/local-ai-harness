"""Shared paths, config JSON/HTTP/subprocess helpers, and catalog lookups for setup/."""
import functools, glob, hashlib, json, os, re, shutil, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jsonio

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


AGENT = os.environ.get("PI_CODING_AGENT_DIR") or os.path.join(os.environ.get("PI_HOME") or os.path.expanduser("~/.pi"), "agent")


PROFILES = json.load(open(os.path.join(REPO, "config", "profiles.json")))


LOGDIR = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "local-ai-harness")  # not /tmp: a planted symlink there would be followed


STRATA_DATA = os.path.join(LOGDIR, "strata-data")  # Strata's Docker /data: packs, settings, the API key


def strata_data_dir():
    """start-strata.sh's data dir: its packs (packs/, built from gufo's shards) and, for a source install, its model folders."""
    return os.environ.get("STRATA_DATA") or STRATA_DATA


def halogen_models_dir():
    """Where scripts/download-halogen.sh fills halogen-qwen3.8-flash-next: HALOGEN_MODELS, the folder it was told (harness-models-dir), else ~/models."""
    try:
        return os.environ.get("HALOGEN_MODELS") or open(os.path.join(AGENT, "harness-models-dir")).read().strip() or os.path.expanduser("~/models")
    except OSError:
        return os.path.expanduser("~/models")


def maya_dir():
    """Project Maya's checkout: $MAYA_DIR, else the first of the usual folders that has maya.py; "" when none is installed."""
    env = os.environ.get("MAYA_DIR")
    if env:
        return os.path.expanduser(env)
    for p in ("~/coding/project-maya", "~/project-maya", "~/maya", "~/src/project-maya"):
        d = os.path.expanduser(p)
        if os.path.isfile(os.path.join(d, "maya.py")) or os.path.isfile(os.path.join(d, "maya.sh")):
            return d
    return ""


def strata_key():
    """The bearer token Strata's Docker image serves with (docs/DOCKER.md: always a key); server/start-strata.sh drops it in the volume."""
    try:
        return open(os.path.join(strata_data_dir(), "harness-key")).read().strip() or None
    except OSError:
        return None


def engine_key(engine):
    """The token an engine wants, or None when it serves without one."""
    return strata_key() if engine == "strata" else None


MODEL_DIRS = ["~/models", "~/.cache/huggingface/hub", "/models", "~/llm"]

# the image repos the harness pulls per engine: the only images ./harness prune ever deletes (upkeep), and the name a container
# of ours runs under (hw.engine_containers). osmos and CIRU run as plain processes and have none
ENGINE_REPOS = {"halogen": "ghcr.io/peonist-ai/halogen-flash-server", "gufo": "ghcr.io/gufo-org/toolboxes/gufo-runtime",
                "kyojin": "ghcr.io/yamz-labs/kyojin-glm", "strata": "ghcr.io/niko1221/strata",
                "llamacpp": "ghcr.io/halo-box/strix-llama.cpp"}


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


def pmap(fn, items, max_workers=8):
    """Parallel map on daemon threads (avoids concurrent.futures import and its atexit join blocking CLI exit)."""
    items = list(items)
    if len(items) <= 1:
        return [fn(x) for x in items]
    import threading
    out, err, nxt, lock = [None] * len(items), [], [0], threading.Lock()
    def worker():
        while not err:
            with lock:
                i = nxt[0]
                if i >= len(items):
                    return
                nxt[0] = i + 1
            try:
                out[i] = fn(items[i])
            except Exception as e:
                err.append(e)
    ts = [threading.Thread(target=worker, daemon=True) for _ in range(min(max_workers, len(items)))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    if err:
        raise err[0]
    return out


def http(url, body=None, timeout=3, key=None):
    import urllib.parse, urllib.request
    if not key:  # Strata in Docker serves only with its key: every probe of a local engine port has to carry it
        u = urllib.parse.urlsplit(url)
        if u.hostname in ("127.0.0.1", "localhost"):
            key = next(filter(None, (engine_key(e) for e, p in PROFILES["engines"].items() if u.port == p["port"])), None)
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})}  # key: a custom endpoint's
    return urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode() if body else None, headers=headers), timeout=timeout)


# ---------- recommend: hardware -> engine, weights quant, context ----------
PICK = os.path.join(AGENT, "harness-pick.json")    # accepted recommendation: {engine, quant, ctx}; start_engine passes ctx as GUFO_CTX


MODEL_FILE = os.path.join(AGENT, "harness-model")  # catalog id; the gufo and Strata launchers read it


DEFAULT_MODEL = "flash-next"


ABLITERATED = (DEFAULT_MODEL, "qwen38-27b", "qwen38-27b-q8")  # models with an abliterated build the launchers load (27B: huihui-ai's)
# models whose abliterated build only some engines load: {model: {engine: GB scripts/download-abliterated.sh fetches}}
# Qwen4: Quat3rnion's ht4 on halogen (text only), SC117's UD-Q4_K_XL shard 1 on gufo and llama.cpp (shard 2 linked from stock)
ABL_MORE = {"qwen4-q4": {"halogen": 30, "gufo": 25, "llamacpp": 25}}


QUANT_FILE = os.path.join(AGENT, "harness-quant")  # stock quant gufo loads; server/start-gufo-flashnext.sh reads it


DEFAULT_QUANT = "UD-Q4_K_XL"


def ename(e):
    """What menus and messages call an engine (profiles.json name: llamacpp is strix-llama.cpp); the id stays what files and pi use."""
    return PROFILES["engines"].get(e or "", {}).get("name", e)


def catalog():
    """{id: entry} of the models the wizard can set up (profiles.json "catalog", minus its _doc)."""
    return {k: v for k, v in PROFILES["catalog"].items() if not k.startswith("_")}


def saved_model():
    """The saved model answer as written, "" when there is none."""
    try:
        return open(MODEL_FILE).read().strip()
    except OSError:
        return ""


def model_pref():
    return saved_model() or DEFAULT_MODEL


def engine_model(engine, pref=None):
    """The model a saved answer (pref, default: the one on disk) means for this engine: the answer when this engine can load
    it, else the engine's own default (profiles.json engines.<e>.model: CIRU's Inkling 2 Mini, strix-llama.cpp's Qwen3.6,
    what its launcher serves then) or the one model it loads, else Flash-Next."""
    m = saved_model() if pref is None else pref
    only = [k for k, v in catalog().items() if engine in v.get("engines", ())]
    return m if engine in catalog().get(m, {}).get("engines", ()) else \
        PROFILES["engines"].get(engine, {}).get("model") or (only[0] if len(only) == 1 else DEFAULT_MODEL)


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


# ---------- bench: fixed protocol, comparable across engines ----------
BENCH_ID = "bench-v1"  # bump when the prompts or the method change: results of different ids are not comparable


def run_out(*cmd):
    """stdout of a probe command, '' when it is missing or fails (every fingerprint field is best effort)."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


# ---------- commands ----------
def active():
    return jget(os.path.join(AGENT, "harness-profile.json"))


@functools.lru_cache(maxsize=256)
def catalog_id(served):
    """The catalog id a served model id is (qwen3.8-27b-q8 -> qwen38-27b-q8; Strata's qwen3.6-35b-a3b-ud-q4_k_xl ->
    qwen36-q4, from the catalog's own strata [family, size]): longest catalog id inside the served name, DEFAULT_MODEL
    when nothing matches."""
    norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())  # noqa: E731
    # an id the catalog names exactly: osmos's osmos-<pack> (osmos-inkling-2-mini-liberated-s is not stock Inkling)
    exact = next((k for k, v in catalog().items() if served and served in (
        *(v["served"] if isinstance(v.get("served"), list) else (v.get("served"),)), v.get("osmos") and "osmos-" + v["osmos"])), None)
    if exact:
        return exact
    s = norm(served)
    hit = next((k for k, v in catalog().items()  # Strata serves its own ids: family and size both have to be in them
                if len(v.get("strata") or ()) == 2 and norm(v["strata"][0]) in s and norm(v["strata"][1]) in s), None)
    if not hit and served and served.lower().startswith("maya-"):  # another quant of a Maya family (maya-maya-s24 -> GLM-5.3-Flash)
        fam = next((k for key, k in (("glm-5.3-maya", "glm-5.3"), ("glm-5.3-ud", "glm-5.3"), ("glm", "glm-5.3-flash"), ("maya-maya", "glm-5.3-flash"),
                                      ("minimax", "minimax-m3.1-flash"), ("hy4", "hy4-flash"),
                                      ("deepseek-1214", "deepseek-1214-maya-xs"), ("deepseek", "deepseek"),
                                      ("inkling-2-small", "inkling2-small"), ("inkling", "inkling2-mini"),
                                      ("qwen4", "qwen4-q4"), ("ling-3.2", "ling-3.2-air-maya-s"), ("nemochonk", "mistral-5-nano"), ("cyber-frost", "flash-next"))
                     if key in served.lower()), None)
        if fam and "maya" in catalog().get(fam, {}).get("engines", ()):
            hit = fam
    return hit or max((k for k in catalog() if norm(k) in s), key=len, default=DEFAULT_MODEL)


def free_gb(path):
    """GB free where path is, or would be created: the nearest existing parent."""
    path = os.path.abspath(path)
    while not os.path.isdir(path) and path != os.path.dirname(path):
        path = os.path.dirname(path)
    return shutil.disk_usage(path).free // 2**30


def halogen_ckpt():
    """The stock checkpoint: its folder also holds what every halogen checkpoint needs (tokenizer, n-gram, npu/)."""
    return launcher_out("server/start-halogen.sh", "--print-stock")


# ---------- weights (stock / abliterated), one saved answer the halogen and gufo launchers read ----------
WEIGHTS = os.path.join(AGENT, "harness-weights")


WEIGHTS_ENGINES = {"halogen": ("--print-ckpt", 89), "gufo": ("--print-model", 112), "osmos": ("--print-weights", 1),
                   "llamacpp": ("--print-lora", 1), "ciru": ("--print-model", 1)}  # launcher flag, download GB (llamacpp: a 2.3 MB LoRA over


# the stock GGUF; ciru: ~0.3 GB of SC117's edit patched into a copy of the stock weights)
WEIGHTS_ASK = (*WEIGHTS_ENGINES, "strata")  # strata: the answer picks which model scripts/install-strata.sh installs and starts


WEIGHTS_LABELS = {"stock": "stock Qwen3.8-Flash-Next (default)",
                  "abliterated": "abliterated (refusals removed; docs/ENGINES.md)"}


def has_abl(engine, m):
    """engine loads an abliterated build of catalog model m: Flash-Next on the engines that ask, 27B on gufo, DeepSeek on osmos, Inkling on CIRU."""
    return engine == "ciru" and m == "inkling2-mini" or engine == "osmos" and m == "deepseek" or engine in WEIGHTS_ASK and m == DEFAULT_MODEL or engine == "gufo" and m in ("qwen38-27b", "qwen38-27b-q8") or engine in ABL_MORE.get(m, {})


def weights_pref():
    try:
        return open(WEIGHTS).read().strip() or "stock"
    except OSError:
        return "stock"


# ---------- vision on/off, one saved answer the halogen and strix-llama.cpp launchers read ("0" = off) ----------
VISION = os.path.join(AGENT, "harness-vision")


# ---------- Maya refusal ablation: one saved answer, applied by Maya's own --ablation setup ----------
MAYA_ABLATION = os.path.join(AGENT, "harness-maya-ablation")
MAYA_ABLATE_MODELS = ("glm-5.3-flash", "deepseek", "deepseek-1214-maya-xs", "mistral-5-nano", "minimax-m3.1-flash", "inkling2-mini", "qwen4-q4")


def maya_ablation_pref():
    """Saved Maya ablation answer: 'on', 'off', or '' when not asked yet."""
    try:
        v = open(MAYA_ABLATION).read().strip()
        return v if v in ("on", "off") else ""
    except OSError:
        return ""


MAYA_SIZE = os.path.join(AGENT, "harness-maya-size")


def maya_size_pref():
    """Maya size the user chose (xs/s/s24/m/l: the id's last part), MAYA_SIZE first, else the saved file; '' = pick by RAM+VRAM."""
    try:
        v = (os.environ.get("MAYA_SIZE") or open(MAYA_SIZE).read()).strip().lower()
    except OSError:
        return ""
    return v if v.isalnum() else ""


def maya_supports_ablation(model):
    """Catalog model Maya can load a refusal-direction file for (the setup downloads it, ~few KB)."""
    cid = catalog_id(model) if model else ""
    return "maya" in catalog().get(cid, {}).get("engines", ()) and cid in MAYA_ABLATE_MODELS


def maya_ablation_on(model=None):
    """Whether Maya's refusal direction defaults on: saved answer, else the installed config's ablate.default."""
    p = maya_ablation_pref()
    if p:
        return p == "on"
    cfg = launcher_out("server/start-maya.sh", "--print-config", MAYA_MODEL=model or "")
    if cfg:
        try:
            a = json.load(open(cfg)).get("ablate")
            return isinstance(a, dict) and a.get("default") is True
        except (OSError, ValueError):
            pass
    return False


def vision_on():
    try:
        return open(VISION).read().strip() != "0"
    except OSError:
        return True


def vision_switch(engine):
    """engine loads a vision part for its saved model that its launcher can leave out: halogen's Flash-Next tower, its stock Qwen4
    tower (the abliterated pack has none), strix-llama.cpp's Qwen4 mmproj. Not gufo: it auto-discovers the mmproj beside the
    model and has no off flag (0.40 serve llm --help)."""
    m = engine_model(engine)
    return engine == "halogen" and (m in (DEFAULT_MODEL, "qwen4-ht5") or m == "qwen4-q4" and weights_pref() != "abliterated") \
        or engine == "llamacpp" and m == "qwen4-q4"


def weights_file(engine):
    """The main weights file the engine's launcher will load with the saved answer (it may not exist yet)."""
    c, m = PROFILES["engines"][engine], engine_model(engine)
    env = dict(HALOGEN_FAMILY=m, GUFO_FAMILY=m, LLAMACPP_FAMILY=m) if m in ABL_MORE else {}  # --print-model alone answers for Flash-Next
    return launcher_out(c["script"], WEIGHTS_ENGINES[engine][0], **env)


def weights_labels(engine):
    """The stock/abliterated labels to offer: a profile's own (osmos runs DeepSeek, not Qwen), else the Qwen ones."""
    return PROFILES["engines"].get(engine, {}).get("weights_labels") or WEIGHTS_LABELS


G27_DRAFT = "Qwen3.8-27B-DFlash2-Q4_K_M.gguf"  # same name in server/start-gufo-flashnext.sh and scripts/download-qwen38-27b.sh


def engine_log(engine):
    os.makedirs(LOGDIR, exist_ok=True)
    return os.path.join(LOGDIR, f"{engine}.log")


# ---------- extras (asked once, answers saved) ----------
EXTRAS = os.path.join(AGENT, "harness-extras.json")

# CIRU models served by hrx-loom (own ~/.venvs/ciru-loom venv, Hugging Face package rev)
CIRU_LOOM_MODELS = ("qwen4-q4", "qwen4-crown", "qwen4-ultra", "mistral-5-nano", "mistral-5-nano-crown")

# CIRU MASTERCLASS v6.1 / CROWN coding presets: name -> (loom preset, pool, mem_bytes, auto parallel, description)
CIRU_PRESETS = {
    "balanced": ("vision-mtp-256k", "fixed", "", 4, "vision-mtp-256k, 256K fixed"),
    "interactive": ("vision-dflash-256k", "fixed", "", 2, "vision-dflash-256k, 256K fixed, fastest 1-stream"),
    "long-1m": ("vision-dflash-1m-c8", "elastic", "100000000000", 2, "vision-dflash-1m-c8, 1M elastic 100 GB"),
    "64gb": ("vision-dflash-64gb", "fixed", "", 2, "vision-dflash-64gb, 256K fixed, fits 64 GB"),
}


def ciru_preset():
    v = jget(EXTRAS, {}).get("ciru_preset", "balanced")
    return v if v in CIRU_PRESETS else "balanced"


def ciru_preset_switch(engine):
    return engine == "ciru" and engine_model(engine) in ("qwen4-q4", "qwen4-crown")


# file extension -> serena language_servers name
LANGS = {".py": "python", ".ts": "typescript", ".tsx": "typescript", ".js": "typescript", ".jsx": "typescript",
         ".go": "go", ".rs": "rust", ".java": "java", ".kt": "kotlin", ".rb": "ruby", ".cs": "csharp",
         ".php": "php", ".swift": "swift", ".c": "cpp", ".cc": "cpp", ".cpp": "cpp", ".h": "cpp"}


def sidecar_pref():
    """'1' / '0' / '' (never asked) from the file setup.sh reads."""
    try:
        return open(os.path.join(AGENT, "harness-sidecar")).read().strip()
    except OSError:
        return ""


def sidecar_on(eng=None):
    """Effective sidecar state: saved '1'/'0', else off on halogen (fast enough without it) and on elsewhere."""
    p = sidecar_pref()
    return p != "0" if p else (eng or saved_engine()) != "halogen"


def no_pi():
    """True when the user opted out of pi wiring (file setup.sh reads: 'none'; absent = pi)."""
    try:
        return open(os.path.join(AGENT, "harness-agent")).read().strip() == "none"
    except OSError:
        return False


UPDATE_PREF = os.path.join(AGENT, "harness-update-check")  # same answer file setup.sh and start.sh use


def update_pref():
    """'1' / '0' / '' (never asked); HALOGEN_CHECK_UPDATES=1|0 overrides (name kept for old setups)."""
    try:
        return os.environ.get("HALOGEN_CHECK_UPDATES") or open(UPDATE_PREF).read().strip()
    except OSError:
        return ""


ENGINE_UPDATE = os.path.join(AGENT, "harness-engine-update.json")  # the last answer, for pi's footer (extensions/harness-status)
UPDATE_OFFERED = os.path.join(AGENT, "harness-update-offered")  # the engine start.sh last checked and offered an upgrade for (upkeep.offer_due)


def launcher_out(f, *a, **env):
    return subprocess.run(["bash", os.path.join(REPO, f), *a], capture_output=True, text=True, env={**os.environ, **env}).stdout.strip()


SPEED_LOG = os.path.join(AGENT, "harness-speed.jsonl")  # extensions/harness-status writes one line per reply


def saved_engine():
    """The engine ./setup.sh chose, or None on a box that was never set up. A pre-wizard halogen install has no profile but has the NPU extension."""
    p = active()
    if p:
        return p["engine"]
    return "halogen" if os.path.exists(os.path.join(AGENT, "extensions", "npu-retrieval.ts")) else None


SETUP_LOG = os.path.join(AGENT, "setup.log")


CUSTOM = "custom"  # the engine name of a profile written by ./harness endpoint: any OpenAI-compatible server, no port table, no launcher


def custom_endpoint():
    """{url, provider, key} when the saved profile is a custom endpoint, else None. The key stays in models.json, where pi reads it."""
    p = active() or {}
    if p.get("engine") != CUSTOM or not p.get("url"):
        return None
    key = (((jget(os.path.join(AGENT, "models.json"), {}) or {}).get("providers") or {}).get(p.get("provider")) or {}).get("apiKey")
    return {"url": p["url"], "provider": p["provider"], "key": None if key in (None, "", "dummy") else key}


OSMOS_BUDGET_MODE = os.path.join(AGENT, "harness-osmos-budget")  # remember (default) | auto; server/osmos-budget.py reads it


def model_name(m):
    return catalog().get(m, {}).get("label", m).split(" (")[0]


def engine_model_label(engine, m):
    """Per-engine pack/quant name when an engine fetches a different format than the shared catalog label."""
    return catalog().get(m, {}).get(f"{engine}_label") or model_name(m)


def engine_download_gb(engine, m):
    """Per-engine download size in GB, falling back to the shared catalog download_gb."""
    c = catalog().get(m, {})
    return c.get(f"{engine}_gb") or c.get("download_gb")


def short_model(m):
    """A menu label: the 27B quants get a short name, so a weights row stays inside an 80-column window."""
    lbl = model_name(m)
    return f"Qwen3.8 27B {'Q8' if m.endswith('-q8') else 'Q4'}" if "27B" in lbl else lbl


def quant_of(m):
    """'UD-Q8_K_XL' from the catalog label ('Qwen3.8 27B dense, UD-Q8_K_XL (+ DFlash2 draft; ...)')."""
    return model_name(m).partition(", ")[2] if m in catalog() else ""


TOOLS_TITLE = "── tools"
TOOLS = (  # (menu key, command, one-line description): the `── tools` group in setup and ./harness config
    ("monitor", "./harness monitor", "live speed dashboard"),
    ("tune", "./harness tune", "re-measure speed (~25 s)"),
    ("bench", "./harness bench", "speed benchmark"),
    ("status", "./harness status", "what is active, is it answering"),
    ("doctor", "./setup.sh --doctor", "health check and live reply"),
    ("prune", "./harness prune", "old versions, unused weights"),
)
SETUP_TOOLS = (("config", "./harness config", "change saved settings and extras"), *TOOLS)
_after_config = None  # hooked by harness.py so edits made via ./harness config survive Esc in setup
_ensure_undo = None   # hooked by harness.py: lazily snapshot UNDO before first answer write so idle setup Esc never clobbers another run


def tool_rows(include_config=False):
    """The wizard menus' tool rows: (key, aligned label) in TOOLS order (with config first in setup)."""
    items = SETUP_TOOLS if include_config else TOOLS
    w = max(len(k) for k, _, _ in items)
    free = f"{free_gb(os.path.expanduser('~'))} GB free"  # where weights and docker images live
    return [(k, f"{k:<{w}}  {d}" + (f" · {free}" if k == "prune" else "")) for k, _, d in items]


def run_tool(name):
    """Run a tools row's command in this terminal; Ctrl-C stops it and returns to the menu."""
    cmd = next(c for k, c, _ in SETUP_TOOLS if k == name)
    try:
        subprocess.run(cmd.split(), cwd=REPO)
    except KeyboardInterrupt:
        pass
    if name == "config" and _after_config:
        _after_config()


def next_hint(running=()):
    """One line for a menu's notes: what to run next, from the saved profile and the engines already known to be up."""
    eng = (active() or {}).get("engine")
    if not eng or (eng not in PROFILES["engines"] and not (eng == CUSTOM and custom_endpoint())):
        return "next  ./setup.sh   run setup"
    if eng not in running and not (eng == CUSTOM and custom_endpoint()):
        return "next  ./setup.sh --doctor   check why it is not ready"
    if no_pi():
        return "next  ./start.sh   start the engine (pi wiring off)"
    return "next  ./start.sh ~/your-project   start pi on a project"
