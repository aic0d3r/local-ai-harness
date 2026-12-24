#!/usr/bin/env python3
"""osmos's GPU budget, remembered so a start skips the sizing (start-osmos.sh calls this).

osmos-api with budget auto sizes the expert budget by building the engine up to 7 times: ~200 s of a ~207 s start
measured here (3 builds of 63-73 s). A start with a budget builds once. So: a sizing start's result is saved
(watch), and the next start reuses it (pick) while the memory free before launch is at least what it was then, less
the margin that sizing left past osmos's 1 GiB headroom. Less free: size again (fit.h's headroom is the safety; a
budget does not check it). Much more free (> MORE_ROOM): size again too, the extra room is decode speed.

  osmos-budget.py pick  CFG OSMOS_DIR   -> prints the config to start (CFG, or a copy with drafted_budget_gib/budget_gib)
                                           and, on stderr, why
  osmos-budget.py watch PID CFG OSMOS_DIR ROOM   -> (background) saves the sized budget once PID's log says it

Off with harness-osmos-budget = auto (./harness config). State: ~/.cache/local-ai-harness/osmos-budget.json."""
import glob, hashlib, json, os, re, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "setup"))
from common import AGENT, EXTRAS
MODE = os.path.join(AGENT, "harness-osmos-budget")  # remember (default) | auto
SIDECAR = os.path.join(AGENT, "harness-sidecar")    # "0" = the ling-tiny sidecar is off (setup.sh's answer)
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "local-ai-harness")  # harness.py's LOGDIR
STATE = os.path.join(CACHE, "osmos-budget.json")
RUN = os.path.join(CACHE, "osmos-run.json")
GiB = 1 << 30
HEADROOM = 1 * GiB      # libosmos fit.h FIT_HEADROOM: what a sizing leaves free past the build
MORE_ROOM = 4 * GiB     # this much more free than at the sizing: size again rather than leave it unused
PARALLEL_DEFAULT = 8    # matches probe_streams() (1, 2, 4, 8) and CIRU/halogen's 8 slots; osmos shares one paged KV pool
SIZED = re.compile(r"the budget sized to this GPU: ([\d.]+) GiB \(([\d.]+) GiB left free")


def mode():
    try:
        return open(MODE).read().strip() or "remember"
    except OSError:
        return "remember"


def fill_preset():
    try:
        v = json.load(open(EXTRAS)).get("osmos_fill")
        return v if v in ("default", "tight") else "default"
    except (OSError, ValueError, AttributeError):
        return "default"


def fill_default():
    """fill_gib for a pack that sets none: OSMOS_FILL_GIB (>0) if set, else desktop headroom (8 default, 4 tight via
    ./harness config -> osmos memory) plus 6 GiB when the ling-tiny sidecar is on."""
    raw = os.environ.get("OSMOS_FILL_GIB", "").strip()
    if raw:
        try:
            v = float(raw)
            if v > 0:
                return int(v) if v.is_integer() else v
        except ValueError:
            pass
    base = 4 if fill_preset() == "tight" else 8
    try:
        off = open(SIDECAR).read().strip() == "0"
    except OSError:
        off = False
    return base if off else base + 6


def parallel_default():
    """parallel lanes for a pack that sets none: OSMOS_PARALLEL (1..64), else PARALLEL_DEFAULT."""
    raw = os.environ.get("OSMOS_PARALLEL", "").strip()
    return int(raw) if raw.isdigit() and 1 <= int(raw) <= 64 else PARALLEL_DEFAULT


def int4_override():
    """opt-in W4A4 override (libosmos v0.34.0+): OSMOS_INT4=1|on|true|yes -> True, dense -> 'dense', 0|off|false|no -> False, else None."""
    raw = os.environ.get("OSMOS_INT4", "").strip().lower()
    if raw in ("1", "on", "true", "yes"):
        return True
    if raw == "dense":
        return "dense"
    if raw in ("0", "off", "false", "no"):
        return False
    return None


def kv_q4_override():
    """opt-in Mistral 5 Q4_0 KV cache override (libosmos v0.35.0+): OSMOS_KV_Q4=1|on|true|yes -> True, 0|off|false|no -> False, else None."""
    raw = os.environ.get("OSMOS_KV_Q4", "").strip().lower()
    if raw in ("1", "on", "true", "yes"):
        return True
    if raw in ("0", "off", "false", "no"):
        return False
    return None


def devices_override():
    """opt-in multi-GPU pipeline split (libosmos v0.35.0+): OSMOS_DEVICES='auto' or '0,1', else None."""
    raw = os.environ.get("OSMOS_DEVICES", "").strip()
    return raw or None


def cpu_threads_override():
    """opt-in hybrid AVX-512 CPU offload threads (libosmos v0.35.0+): OSMOS_CPU_THREADS in 0..64, else None."""
    raw = os.environ.get("OSMOS_CPU_THREADS", "").strip()
    return int(raw) if raw.isdigit() and 0 <= int(raw) <= 64 else None


def slot_shared_override():
    """opt-in shared-prefix slot checkpointing (libosmos v0.35.2+): OSMOS_SLOT_SHARED=1|on|true|yes -> True, 0|off|false|no -> False, else None."""
    raw = os.environ.get("OSMOS_SLOT_SHARED", "").strip().lower()
    if raw in ("1", "on", "true", "yes"):
        return True
    if raw in ("0", "off", "false", "no"):
        return False
    return None


def dense_quant_override():
    """opt-in engine-wide on-the-fly GPU dense quantization (libosmos v0.36.0+): OSMOS_DENSE_QUANT=q8|q5k -> 'q8'|'q5k', 0|off|false|no|none -> False, else None."""
    raw = os.environ.get("OSMOS_DENSE_QUANT", "").strip().lower()
    if raw in ("q8", "q5k"):
        return raw
    if raw in ("0", "off", "false", "no", "none"):
        return False
    return None


def calib_override():
    """opt-in activation calibration GGUF imatrix path (libosmos v0.36.0+): OSMOS_CALIB=<path> -> path, 0|off|false|no|none -> False, else None."""
    raw = os.environ.get("OSMOS_CALIB", "").strip()
    if not raw:
        return None
    if raw.lower() in ("0", "off", "false", "no", "none"):
        return False
    return raw


def adapter_override():
    """opt-in runtime residual-direction adapter GGUF (libosmos v0.37.0+): OSMOS_ADAPTER=<path> -> path, 0|off|false|no|none -> False, else None."""
    raw = os.environ.get("OSMOS_ADAPTER", "").strip()
    if not raw:
        return None
    if raw.lower() in ("0", "off", "false", "no", "none"):
        return False
    return raw


def adapter_strength_override():
    """opt-in adapter projection strength override in (0, 2] (libosmos v0.37.0+): OSMOS_ADAPTER_STRENGTH=<float> -> float, 0|off|false|no|none -> False, else None."""
    raw = os.environ.get("OSMOS_ADAPTER_STRENGTH", "").strip()
    if not raw:
        return None
    if raw.lower() in ("0", "off", "false", "no", "none"):
        return False
    try:
        v = float(raw)
        return v if 0.0 < v <= 2.0 else None
    except ValueError:
        return None


def adapter_rank_override():
    """opt-in adapter rank override in 1..8 (libosmos v0.37.0+): OSMOS_ADAPTER_RANK=<1..8> -> int, 0|off|false|no|none -> False, else None."""
    raw = os.environ.get("OSMOS_ADAPTER_RANK", "").strip()
    if not raw:
        return None
    if raw.lower() in ("0", "off", "false", "no", "none"):
        return False
    return int(raw) if raw.isdigit() and 1 <= int(raw) <= 8 else None


def adapter_layers_override():
    """opt-in adapter active layer range override 'lo:hi' (libosmos v0.37.0+): OSMOS_ADAPTER_LAYERS=<lo:hi> -> str, 0|off|false|no|none -> False, else None."""
    raw = os.environ.get("OSMOS_ADAPTER_LAYERS", "").strip()
    if not raw:
        return None
    if raw.lower() in ("0", "off", "false", "no", "none"):
        return False
    if re.fullmatch(r"\d+:\d+", raw):
        lo, hi = map(int, raw.split(":"))
        if lo < hi:
            return raw
    return None


def stream_ngram_override():
    """opt-in 3-state Qwen4 Engram placement override (libosmos v0.37.1+): OSMOS_STREAM_NGRAM=1 -> True (stream), 0 -> False (resident), auto -> 'auto', else None."""
    raw = os.environ.get("OSMOS_STREAM_NGRAM", "").strip().lower()
    if raw in ("1", "on", "true", "yes"):
        return True
    if raw in ("0", "off", "false", "no"):
        return False
    if raw == "auto":
        return "auto"
    return None


def cache_prompt_override():
    """opt-in prompt prefix cache override (libosmos v0.37.1+): OSMOS_CACHE_PROMPT=0 -> False (--no-cache-prompt), 1 -> True (default), else None."""
    raw = os.environ.get("OSMOS_CACHE_PROMPT", "").strip().lower()
    if raw in ("1", "on", "true", "yes"):
        return True
    if raw in ("0", "off", "false", "no"):
        return False
    return None


def room(cfg):
    """What a sizing can fill, measured the way fit_room bounds it: GPU memory free, or RAM available past the kept."""
    gpu = 0
    for d in glob.glob("/sys/class/drm/card*/device"):
        try:
            r = lambda k: int(open(f"{d}/mem_info_{k}").read())  # noqa: E731
            gpu = max(gpu, r("gtt_total") - r("gtt_used") + r("vram_total") - r("vram_used"))
        except OSError:
            continue
    avail = int(re.search(r"MemAvailable:\s+(\d+)", open("/proc/meminfo").read()).group(1)) * 1024
    kept = int(cfg.get("fill_gib", fill_default()) * GiB)
    return min(gpu, max(0, avail - kept) + HEADROOM)


def key(cfg_path, osmos_dir):
    """The remembered budget is this config's on this build of osmos: weights, context, fill, parallel or a rebuild change it."""
    raw = open(cfg_path, "rb").read()
    h = hashlib.sha1(raw)
    cfg = json.loads(raw)
    if "fill_gib" not in cfg:
        h.update(f"fill{fill_default()}".encode())  # the injected fill sizes differently: its own remembered budget
    if "parallel" not in cfg:
        h.update(f"par{parallel_default()}".encode())  # lane count changes scratch/pool sizing: its own remembered budget
    i4 = int4_override()
    if i4 is not None:
        h.update(f"int4{i4}".encode())  # W4A4 mode changes dense/expert VRAM footprint: its own remembered budget
    kvq4 = kv_q4_override()
    if kvq4 is not None:
        h.update(f"kvq4{kvq4}".encode())
    dev = devices_override()
    if dev is not None:
        h.update(f"dev{dev}".encode())
    ct = cpu_threads_override()
    if ct is not None:
        h.update(f"cput{ct}".encode())
    dq = dense_quant_override()
    if dq is not None:
        h.update(f"dq{dq}".encode())
    sn = stream_ngram_override()
    if sn is not None:
        h.update(f"sn{sn}".encode())
    for b in ("osmos-serve", "osmos-api"):
        try:
            st = os.stat(os.path.join(osmos_dir, "bin", b))
            h.update(f"{b}{st.st_size}{st.st_mtime_ns}".encode())
        except OSError:
            pass
    return h.hexdigest()[:16]


def load():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {}


def save(s):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".new"
    json.dump(s, open(tmp, "w"), indent=1)
    os.replace(tmp, STATE)


def decide(saved, now):
    """-> (budget GiB or None to size, why). saved: {budget_gib, left_gib, room}; now: room in bytes."""
    if not saved:
        return None, "no size remembered for this config yet: sizing (~3 min, once)"
    slack = max(0.0, saved["left_gib"] * GiB - HEADROOM)  # what the sized build left past the headroom
    if now < saved["room"] - slack:
        return None, f"{(saved['room'] - now) / GiB:.1f} GiB less memory free than at the last sizing: sizing again"
    if now > saved["room"] + MORE_ROOM:
        return None, f"{(now - saved['room']) / GiB:.1f} GiB more memory free than at the last sizing: sizing again to use it"
    return saved["budget_gib"], f"the remembered budget {saved['budget_gib']} GiB (sized {saved['when']}; ./harness config: size every start)"


def pick(cfg_path, osmos_dir):
    cfg = json.load(open(cfg_path))
    run = {**cfg, "fill_gib": cfg.get("fill_gib", fill_default()), "parallel": cfg.get("parallel", parallel_default())}  # user keys in osmos.json win
    i4 = int4_override()
    if i4 is True or i4 == "dense":
        run["int4"] = i4
        if run.get("int8") is False:
            run.pop("int8", None)  # osmos-api refuses int4 when int8 is false
        run.pop("npu", None)       # W4A4 runs on the GPU alone; osmos-api refuses int4 + npu
    elif i4 is False:
        run.pop("int4", None)
    kvq4 = kv_q4_override()
    if kvq4 is True:
        run["kv_q4"] = True
        run.pop("kv_q8", None)     # libosmos v0.35.2+: osmos-api refuses kv_q8 + kv_q4 together
    elif kvq4 is False:
        run.pop("kv_q4", None)
    dev = devices_override()
    if dev is not None:
        run["devices"] = dev
    ct = cpu_threads_override()
    if ct is not None:
        if ct > 0:
            run["cpu_threads"] = ct
        else:
            run.pop("cpu_threads", None)
    ss = slot_shared_override()
    if ss is True:
        slots = dict(run["slots"]) if isinstance(run.get("slots"), dict) else {}
        slots["shared"] = True
        run["slots"] = slots
    elif ss is False and isinstance(run.get("slots"), dict) and "shared" in run["slots"]:
        slots = {k: v for k, v in run["slots"].items() if k != "shared"}
        if slots:
            run["slots"] = slots
        else:
            run.pop("slots", None)
    dq = dense_quant_override()
    if dq in ("q8", "q5k"):
        run["dense_quant"] = dq
    elif dq is False:
        run.pop("dense_quant", None)
    cal = calib_override()
    if isinstance(cal, str):
        run["calib"] = cal
    elif cal is False:
        run.pop("calib", None)
    if (dq is False or cal) and not run.get("dense_quant") and run.pop("calib", None) and cal:  # osmos-api refuses calib without dense_quant
        print("osmos: OSMOS_CALIB ignored, it needs OSMOS_DENSE_QUANT=q8 or q5k", file=sys.stderr)
    ad = adapter_override()
    if isinstance(ad, str):
        run["adapter"] = ad
    elif ad is False:
        run.pop("adapter", None)
    ad_s = adapter_strength_override()
    if isinstance(ad_s, float):
        run["adapter_strength"] = ad_s
    elif ad_s is False:
        run.pop("adapter_strength", None)
    ad_r = adapter_rank_override()
    if isinstance(ad_r, int) and not isinstance(ad_r, bool):
        run["adapter_rank"] = ad_r
    elif ad_r is False:
        run.pop("adapter_rank", None)
    ad_l = adapter_layers_override()
    if isinstance(ad_l, str):
        run["adapter_layers"] = ad_l
    elif ad_l is False:
        run.pop("adapter_layers", None)
    if (ad is False or ad_s or ad_r or ad_l) and not run.get("adapter"):
        dropped = [k for k in ("adapter_strength", "adapter_rank", "adapter_layers") if run.pop(k, None) is not None]
        if dropped and (ad_s or ad_r or ad_l):  # osmos-api refuses adapter_* overrides without adapter
            print("osmos: OSMOS_ADAPTER_* ignored, they need OSMOS_ADAPTER or adapter in osmos.json", file=sys.stderr)
    sn = stream_ngram_override()
    if sn is True or sn is False:
        run["stream_ngram"] = sn
    elif sn == "auto":
        run.pop("stream_ngram", None)
    cp = cache_prompt_override()
    if cp is False:
        run["cache_prompt"] = False
    elif cp is True:
        run.pop("cache_prompt", None)
    why = None
    # libosmos v0.34.0+: --int4 (full, not "dense") takes all routed experts as W4H32 or refuses, skipping auto-sizing
    if not (mode() == "auto" or cfg.get("budget_gib") or cfg.get("drafted_budget_gib") or run.get("int4") is True):  # else sizing asked for, or the user's budget
        budget, why = decide(load().get(key(cfg_path, osmos_dir)), room(run))
        if budget is not None:
            run["drafted_budget_gib" if cfg.get("drafter") else "budget_gib"] = budget
    if run == cfg:
        return cfg_path, why
    os.makedirs(os.path.dirname(RUN), exist_ok=True)
    json.dump(run, open(RUN, "w"), indent=2)
    return RUN, why


def watch(pid, cfg_path, osmos_dir, room_before):
    """Follow pid's stdout (the log start_engine gives it): a sizing line -> saved; pid gone before ready on a
    remembered budget -> forgotten, so the next start sizes."""
    try:
        log = os.readlink(f"/proc/{pid}/fd/1")
    except OSError:
        return
    if not os.path.isfile(log):
        return  # a terminal or a pipe: nothing to read back
    t0 = time.time()  # the key is taken when saving: the installer path rewrites osmos.json before it execs the api
    while time.time() - t0 < 1800:
        time.sleep(3)
        try:
            text = open(log, errors="replace").read()
        except OSError:
            return
        m = SIZED.search(text)
        if m:
            s = load()
            s[key(cfg_path, osmos_dir)] = {"budget_gib": float(m.group(1)), "left_gib": float(m.group(2)), "room": room_before,
                    "when": time.strftime("%Y-%m-%d %H:%M")}
            return save(s)
        if "the engine is ready" in text:
            return  # started on a remembered budget: nothing new to save
        if not os.path.exists(f"/proc/{pid}"):
            s = load()
            if s.pop(key(cfg_path, osmos_dir), None):
                save(s)  # it died on the remembered budget: size next time
            return


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "pick":
        path, why = pick(*args)
        if why:
            print(f"osmos: {why}", file=sys.stderr)
        print(path)
    elif cmd == "room":
        print(room(json.load(open(args[0]))))
    elif cmd == "watch":
        watch(int(args[0]), args[1], args[2], int(args[3]))
    elif cmd == "test":  # self-check of the decision
        s = {"budget_gib": 95.88, "left_gib": 1.94, "room": 100 * GiB, "when": "x"}
        assert decide(None, 0)[0] is None
        assert decide(s, 100 * GiB)[0] == 95.88
        assert decide(s, int(99.1 * GiB))[0] == 95.88            # within the 0.94 GiB the sizing left spare
        assert decide(s, 99 * GiB)[0] is None                    # past it: size again
        assert decide(s, 105 * GiB)[0] is None                   # much more room: size again to use it
        assert decide({**s, "left_gib": 1.0}, 100 * GiB - 1)[0] is None  # no spare at all: any less is too little
        import tempfile
        d = tempfile.mkdtemp()
        SIDECAR, RUN, STATE, MODE, EXTRAS = (os.path.join(d, n) for n in ("sidecar", "run.json", "state.json", "mode", "extras.json"))
        old_par = os.environ.pop("OSMOS_PARALLEL", None)
        old_fill = os.environ.pop("OSMOS_FILL_GIB", None)
        old_int4 = os.environ.pop("OSMOS_INT4", None)
        old_kvq4 = os.environ.pop("OSMOS_KV_Q4", None)
        old_dev = os.environ.pop("OSMOS_DEVICES", None)
        old_ct = os.environ.pop("OSMOS_CPU_THREADS", None)
        old_ss = os.environ.pop("OSMOS_SLOT_SHARED", None)
        old_dq = os.environ.pop("OSMOS_DENSE_QUANT", None)
        old_cal = os.environ.pop("OSMOS_CALIB", None)
        old_ad = os.environ.pop("OSMOS_ADAPTER", None)
        old_ads = os.environ.pop("OSMOS_ADAPTER_STRENGTH", None)
        old_adr = os.environ.pop("OSMOS_ADAPTER_RANK", None)
        old_adl = os.environ.pop("OSMOS_ADAPTER_LAYERS", None)
        old_sn = os.environ.pop("OSMOS_STREAM_NGRAM", None)
        old_cp = os.environ.pop("OSMOS_CACHE_PROMPT", None)
        try:
            assert fill_default() == 14  # sidecar never asked: it may wake (~6 GiB over the 8 GiB desktop reserve)
            open(SIDECAR, "w").write("0")
            assert fill_default() == 8
            c = os.path.join(d, "osmos.json")
            json.dump({"model": "m"}, open(c, "w"))
            k8 = key(c, d)
            assert pick(c, d)[0] == RUN and json.load(open(RUN))["fill_gib"] == 8 and json.load(open(RUN))["parallel"] == PARALLEL_DEFAULT and "fill_gib" not in json.load(open(c))
            json.dump({"osmos_fill": "tight"}, open(EXTRAS, "w"))
            assert fill_default() == 4 and key(c, d) != k8 and json.load(open(pick(c, d)[0]))["fill_gib"] == 4
            open(SIDECAR, "w").write("1")
            assert fill_default() == 10 and json.load(open(pick(c, d)[0]))["fill_gib"] == 10  # tight + 6 GiB sidecar
            os.environ["OSMOS_FILL_GIB"] = "12"
            assert key(c, d) != k8 and json.load(open(pick(c, d)[0]))["fill_gib"] == 12
            os.environ.pop("OSMOS_FILL_GIB", None)
            json.dump({"osmos_fill": "default"}, open(EXTRAS, "w"))
            open(SIDECAR, "w").write("0")
            os.environ["OSMOS_PARALLEL"] = "4"
            assert key(c, d) != k8 and json.load(open(pick(c, d)[0]))["parallel"] == 4
            os.environ["OSMOS_PARALLEL"] = "99"  # out of osmos-api's 1..64 range: falls back to default
            assert parallel_default() == PARALLEL_DEFAULT
            os.environ.pop("OSMOS_PARALLEL", None)
            open(SIDECAR, "w").write("1")
            assert key(c, d) != k8 and json.load(open(pick(c, d)[0]))["fill_gib"] == 14  # sidecar on: its own budget, 14
            json.dump({"model": "m", "fill_gib": 6, "parallel": 2}, open(c, "w"))
            assert pick(c, d)[0] == c  # the user's own fill_gib and parallel, nothing to add: their file as it is
            # OSMOS_INT4 (libosmos v0.34.0+): 1 -> True (skips sizing message, strips int8:false and npu), dense -> "dense", 0 -> pops int4
            json.dump({"model": "m", "fill_gib": 6, "parallel": 2, "int8": False, "npu": "/x"}, open(c, "w"))
            os.environ["OSMOS_INT4"] = "1"
            p_i4, why_i4 = pick(c, d)
            r_i4 = json.load(open(p_i4))
            assert p_i4 == RUN and why_i4 is None and r_i4.get("int4") is True and "int8" not in r_i4 and "npu" not in r_i4
            os.environ["OSMOS_INT4"] = "dense"
            p_i4d, why_i4d = pick(c, d)
            assert p_i4d == RUN and why_i4d is not None and json.load(open(p_i4d)).get("int4") == "dense"
            assert key(c, d) != k8
            json.dump({"model": "m", "fill_gib": 6, "parallel": 2, "int4": True}, open(c, "w"))
            os.environ["OSMOS_INT4"] = "0"
            p_i4off, _ = pick(c, d)
            assert p_i4off == RUN and "int4" not in json.load(open(p_i4off))
            os.environ.pop("OSMOS_INT4", None)
            assert pick(c, d) == (c, None)  # int4: true in osmos.json skips sizing message too
            # libosmos v0.35.0+: OSMOS_KV_Q4, OSMOS_DEVICES, OSMOS_CPU_THREADS; v0.35.2+: kv_q8+kv_q4 conflict, OSMOS_SLOT_SHARED
            json.dump({"model": "m", "fill_gib": 6, "parallel": 2, "kv_q4": True, "kv_q8": True, "cpu_threads": 16}, open(c, "w"))
            os.environ["OSMOS_KV_Q4"] = "0"
            os.environ["OSMOS_DEVICES"] = "0,1"
            os.environ["OSMOS_CPU_THREADS"] = "0"
            p_v35, _ = pick(c, d)
            r_v35 = json.load(open(p_v35))
            assert p_v35 == RUN and "kv_q4" not in r_v35 and r_v35.get("devices") == "0,1" and "cpu_threads" not in r_v35
            os.environ["OSMOS_KV_Q4"] = "1"
            os.environ["OSMOS_CPU_THREADS"] = "24"
            os.environ["OSMOS_SLOT_SHARED"] = "1"
            r_v35b = json.load(open(pick(c, d)[0]))
            assert r_v35b.get("kv_q4") is True and "kv_q8" not in r_v35b and r_v35b.get("cpu_threads") == 24
            assert r_v35b.get("slots") == {"shared": True}
            json.dump({"model": "m", "fill_gib": 6, "parallel": 2, "slots": {"cap": 8, "shared": True}}, open(c, "w"))
            os.environ["OSMOS_SLOT_SHARED"] = "0"
            r_v35c = json.load(open(pick(c, d)[0]))
            assert r_v35c.get("slots") == {"cap": 8}
            json.dump({"model": "m", "fill_gib": 6, "parallel": 2, "slots": {"shared": True}}, open(c, "w"))
            r_v35d = json.load(open(pick(c, d)[0]))
            assert "slots" not in r_v35d
            for k_env in ("OSMOS_KV_Q4", "OSMOS_DEVICES", "OSMOS_CPU_THREADS", "OSMOS_SLOT_SHARED"):
                os.environ.pop(k_env, None)
            # libosmos v0.36.0+: OSMOS_DENSE_QUANT=q8|q5k|0, OSMOS_CALIB=<path>|0
            json.dump({"model": "m", "fill_gib": 6, "parallel": 2}, open(c, "w"))
            k_base = key(c, d)
            os.environ["OSMOS_DENSE_QUANT"] = "q5k"
            os.environ["OSMOS_CALIB"] = "/tmp/imatrix.gguf"
            assert key(c, d) != k_base
            r_v36 = json.load(open(pick(c, d)[0]))
            assert r_v36.get("dense_quant") == "q5k" and r_v36.get("calib") == "/tmp/imatrix.gguf"
            json.dump({"model": "m", "fill_gib": 6, "parallel": 2, "dense_quant": "q8", "calib": "/tmp/imatrix.gguf"}, open(c, "w"))
            os.environ["OSMOS_DENSE_QUANT"] = "0"
            os.environ.pop("OSMOS_CALIB", None)
            r_v36b = json.load(open(pick(c, d)[0]))
            assert "dense_quant" not in r_v36b and "calib" not in r_v36b
            os.environ["OSMOS_CALIB"] = "/tmp/imatrix.gguf"  # a calibration file alone would stop osmos from starting
            r_v36d = json.load(open(pick(c, d)[0]))
            assert "dense_quant" not in r_v36d and "calib" not in r_v36d
            os.environ.pop("OSMOS_DENSE_QUANT", None)
            os.environ["OSMOS_CALIB"] = "0"
            r_v36c = json.load(open(pick(c, d)[0]))
            assert r_v36c.get("dense_quant") == "q8" and "calib" not in r_v36c
            os.environ.pop("OSMOS_CALIB", None)
            # libosmos v0.37.0+: OSMOS_ADAPTER, OSMOS_ADAPTER_STRENGTH, OSMOS_ADAPTER_RANK, OSMOS_ADAPTER_LAYERS
            json.dump({"model": "m", "fill_gib": 6, "parallel": 2}, open(c, "w"))
            os.environ["OSMOS_ADAPTER"] = "/tmp/adapter.gguf"
            os.environ["OSMOS_ADAPTER_STRENGTH"] = "1.2"
            os.environ["OSMOS_ADAPTER_RANK"] = "4"
            os.environ["OSMOS_ADAPTER_LAYERS"] = "10:30"
            r_v37 = json.load(open(pick(c, d)[0]))
            assert r_v37.get("adapter") == "/tmp/adapter.gguf" and r_v37.get("adapter_strength") == 1.2
            assert r_v37.get("adapter_rank") == 4 and r_v37.get("adapter_layers") == "10:30"
            # disabling adapter strips adapter_* overrides too (osmos-api refuses overrides without adapter)
            json.dump({"model": "m", "fill_gib": 6, "parallel": 2, "adapter": "/tmp/a.gguf",
                       "adapter_strength": 1.1, "adapter_rank": 2, "adapter_layers": "5:20"}, open(c, "w"))
            os.environ["OSMOS_ADAPTER"] = "0"
            for k_env in ("OSMOS_ADAPTER_STRENGTH", "OSMOS_ADAPTER_RANK", "OSMOS_ADAPTER_LAYERS"):
                os.environ.pop(k_env, None)
            r_v37b = json.load(open(pick(c, d)[0]))
            assert all(k not in r_v37b for k in ("adapter", "adapter_strength", "adapter_rank", "adapter_layers"))
            # orphan adapter_* overrides without an active adapter are ignored
            json.dump({"model": "m", "fill_gib": 6, "parallel": 2}, open(c, "w"))
            os.environ.pop("OSMOS_ADAPTER", None)
            os.environ["OSMOS_ADAPTER_STRENGTH"] = "1.5"
            os.environ["OSMOS_ADAPTER_RANK"] = "3"
            os.environ["OSMOS_ADAPTER_LAYERS"] = "8:24"
            r_v37c = json.load(open(pick(c, d)[0]))
            assert all(k not in r_v37c for k in ("adapter", "adapter_strength", "adapter_rank", "adapter_layers"))
            # out-of-range values are ignored; "0" clears individual overrides while keeping adapter
            json.dump({"model": "m", "fill_gib": 6, "parallel": 2, "adapter": "/tmp/a.gguf",
                       "adapter_strength": 1.1, "adapter_rank": 2, "adapter_layers": "5:20"}, open(c, "w"))
            os.environ["OSMOS_ADAPTER_STRENGTH"] = "2.5"  # > 2.0: ignored
            os.environ["OSMOS_ADAPTER_RANK"] = "9"        # > 8: ignored
            os.environ["OSMOS_ADAPTER_LAYERS"] = "20:10"  # lo >= hi: ignored
            r_v37d = json.load(open(pick(c, d)[0]))
            assert r_v37d.get("adapter_strength") == 1.1 and r_v37d.get("adapter_rank") == 2 and r_v37d.get("adapter_layers") == "5:20"
            os.environ["OSMOS_ADAPTER_STRENGTH"] = "0"
            os.environ["OSMOS_ADAPTER_RANK"] = "0"
            os.environ["OSMOS_ADAPTER_LAYERS"] = "0"
            r_v37e = json.load(open(pick(c, d)[0]))
            assert r_v37e.get("adapter") == "/tmp/a.gguf" and all(k not in r_v37e for k in ("adapter_strength", "adapter_rank", "adapter_layers"))
            for k_env in ("OSMOS_ADAPTER", "OSMOS_ADAPTER_STRENGTH", "OSMOS_ADAPTER_RANK", "OSMOS_ADAPTER_LAYERS"):
                os.environ.pop(k_env, None)
            # libosmos v0.37.1+: OSMOS_STREAM_NGRAM=1|0|auto, OSMOS_CACHE_PROMPT=0|1
            json.dump({"model": "m", "fill_gib": 6, "parallel": 2, "stream_ngram": True}, open(c, "w"))
            k_sn = key(c, d)
            os.environ["OSMOS_STREAM_NGRAM"] = "0"
            os.environ["OSMOS_CACHE_PROMPT"] = "0"
            assert key(c, d) != k_sn
            r_v371 = json.load(open(pick(c, d)[0]))
            assert r_v371.get("stream_ngram") is False and r_v371.get("cache_prompt") is False
            os.environ["OSMOS_STREAM_NGRAM"] = "auto"
            os.environ["OSMOS_CACHE_PROMPT"] = "1"
            r_v371b = json.load(open(pick(c, d)[0]))
            assert "stream_ngram" not in r_v371b and "cache_prompt" not in r_v371b
            os.environ["OSMOS_STREAM_NGRAM"] = "1"
            r_v371c = json.load(open(pick(c, d)[0]))
            assert r_v371c.get("stream_ngram") is True
            for k_env in ("OSMOS_STREAM_NGRAM", "OSMOS_CACHE_PROMPT"):
                os.environ.pop(k_env, None)
        finally:
            if old_par is not None:
                os.environ["OSMOS_PARALLEL"] = old_par
            if old_fill is not None:
                os.environ["OSMOS_FILL_GIB"] = old_fill
            if old_int4 is not None:
                os.environ["OSMOS_INT4"] = old_int4
            if old_kvq4 is not None:
                os.environ["OSMOS_KV_Q4"] = old_kvq4
            if old_dev is not None:
                os.environ["OSMOS_DEVICES"] = old_dev
            if old_ct is not None:
                os.environ["OSMOS_CPU_THREADS"] = old_ct
            if old_ss is not None:
                os.environ["OSMOS_SLOT_SHARED"] = old_ss
            if old_dq is not None:
                os.environ["OSMOS_DENSE_QUANT"] = old_dq
            if old_cal is not None:
                os.environ["OSMOS_CALIB"] = old_cal
            if old_ad is not None:
                os.environ["OSMOS_ADAPTER"] = old_ad
            if old_ads is not None:
                os.environ["OSMOS_ADAPTER_STRENGTH"] = old_ads
            if old_adr is not None:
                os.environ["OSMOS_ADAPTER_RANK"] = old_adr
            if old_adl is not None:
                os.environ["OSMOS_ADAPTER_LAYERS"] = old_adl
            if old_sn is not None:
                os.environ["OSMOS_STREAM_NGRAM"] = old_sn
            if old_cp is not None:
                os.environ["OSMOS_CACHE_PROMPT"] = old_cp
        print("ok")
