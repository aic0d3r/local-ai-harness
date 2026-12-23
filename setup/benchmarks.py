"""Benchmarks, ./harness tune, community --share rows, speed logs, and live monitoring."""
import json, os, re, shutil, subprocess, sys, time, uuid
import common, entries, hw as _hw, tui, upkeep

def _term_width():
    return shutil.get_terminal_size().columns if sys.stdout.isatty() else None

def stream_once(port, model_id, prompt, max_tokens, timeout=None, base=None, key=None, timings=None):
    """-> (prompt_tokens, ttft_s, decode_tps) for one streamed chat completion. Decode counts tokens, not chunks: an
    engine that drafts (osmos, halogen/gufo with a drafter) verifies several tokens per chunk, and counting chunks
    reported a third of the real rate. base/key: a server that is not one of ours on 127.0.0.1."""
    t0, first, n, ptok, ctok = time.time(), None, 0, 0, 0
    body = {"model": model_id, "stream": True, "max_tokens": max_tokens, "temperature": 0,
            "stream_options": {"include_usage": True}, "messages": [{"role": "user", "content": prompt}]}
    for line in common.http(f"{base or f'http://127.0.0.1:{port}'}/v1/chat/completions", body, timeout=timeout or common.TUNE_BUDGET_S, key=key):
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
    ctx = _hw.engine_ctx(engine)
    res = {"engine": engine, "model": model_id, "ctx": ctx, "when": time.strftime("%Y-%m-%d"), "protocol": common.BENCH_ID,
           **({"weights": common.weights_pref()} if common.has_abl(engine, common.catalog_id(model_id)) else {}),  # only these have an abliterated build
           **({"mtp": mtp} if (mtp := _hw.mtp_head(engine, model_id)) else {})}  # Qwen4: the draft head the speed was measured with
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
    tty, t0 = sys.stdout.isatty(), time.monotonic()
    def _stream_prog(b):
        s = f"{b} stream{'s' if b != 1 else ''}"
        print(f"\r\033[K  parallel: testing {s} · {int(time.monotonic() - t0)}s elapsed…", end="", flush=True)
    try:
        res["streams"], res["streams_tps"] = pick_streams(lambda b: aggregate_tps(engine, model_id, b), progress=_stream_prog if tty else None)
    except Exception:
        pass  # no stream count: subagents keep the default
    finally:
        if tty:
            print("\r\033[K", end="", flush=True)
    # derive the compaction reserve from the window (not from the speed); maxTokens is not cached, apply() derives it
    if ctx:
        res["reserveTokens"] = _hw.reserve_for(ctx)
    cache = os.path.join(common.AGENT, "harness-tuned.json")
    c = common.jget(cache, {})
    key = _hw.hw_key(engine, model_id)
    prev = c.get(key, {})
    same_proto = prev.get("protocol", common.BENCH_ID) == res.get("protocol", common.BENCH_ID)
    prev_best = (prev.get("best_decode_tps") or prev.get("decode_tps") or 0) if same_proto else 0
    res["best_decode_tps"] = max(res.get("decode_tps", 0), prev_best)
    c[key] = res
    common.jput(cache, c)
    return res


def aggregate_tps(engine, model_id, b, tokens=256):
    """Decode t/s summed over b requests sent at once: completion tokens / wall time."""
    from concurrent.futures import ThreadPoolExecutor
    url, key = f"http://127.0.0.1:{common.PROFILES['engines'][engine]['port']}/v1/chat/completions", common.engine_key(engine)
    def one(_):  # a salt line keeps every request off the prefix cache
        body = {"model": model_id, "max_tokens": tokens, "temperature": 0,
                "messages": [{"role": "user", "content": f"[{uuid.uuid4().hex}]\n{BENCH_CODE}"}]}
        with common.http(url, body, timeout=common.TUNE_BUDGET_S, key=key) as r:
            return json.load(r)["usage"]["completion_tokens"]
    t = time.time()
    with ThreadPoolExecutor(b) as ex:
        n = sum(ex.map(one, range(b)))
    return n / (time.time() - t)


def pick_streams(agg, gain=1.15, progress=None):
    """-> (streams, aggregate t/s): the most of 1/2/4/8 streams where each doubling still added 15%. One-slot engines stop at 2."""
    if progress:
        progress(1)
    best, rate = 1, agg(1)
    for b in (2, 4, 8):
        if progress:
            progress(b)
        r = agg(b)
        if r < rate * gain:
            break
        best, rate = b, r
    return best, round(rate, 1)


def auto_parallel(eng, streams):
    """Default parallel subagent count when config is 'auto': CIRU preset override, else max(1, streams - 1) (capped at 4 on osmos), else 4."""
    if eng and common.ciru_preset_switch(eng):
        return common.CIRU_PRESETS[common.ciru_preset()][3]
    n = max(1, streams - 1) if type(streams) is int and streams >= 1 else 4
    return min(4, n) if eng == "osmos" else n


def parallel_rows(eng, tuned):
    """Labeled parallel summary rows shown under single-stream results, empty when only 1 stream scaled."""
    n, tps = tuned.get("streams", 1), tuned.get("streams_tps")
    if n <= 1 or not tps:
        return []
    par = common.jget(common.EXTRAS, {}).get("parallel", "auto")
    sub = f"auto={auto_parallel(eng, n)}" if par == "auto" else str(par)
    w = _term_width()
    return [tui.summary_row("streams", f"{n} streams -> {tps} t/s total ({tps / n:.1f}/stream)", w),
            tui.summary_row("parallel", f"subagents {sub}  (./harness config -> parallel)", w)]


def parallel_line(eng, tuned):
    """The parallel rows as one string (empty when only 1 stream scaled)."""
    return "\n".join(parallel_rows(eng, tuned))


def bench_streams(engine, model_id, runs=3, counts=None, gain=1.15):
    """Parallel decode sweep: counts=None auto-ramps 1/2/4/8 (stopping when doubling adds <15%); explicit counts runs all."""
    import statistics
    tty, auto, t0 = sys.stdout.isatty(), counts is None, time.monotonic()
    levels = (1, 2, 4, 8) if auto else tuple(counts)
    aggregate_tps(engine, model_id, 1, tokens=64)  # warm-up
    rows, best_b, best_tps, prev = {}, None, 0.0, None
    try:
        for b in levels:
            vals = []
            for i in range(runs):
                msg = f"  {b} stream{'s' if b != 1 else ''} ({i + 1}/{runs}) · {int(time.monotonic() - t0)}s elapsed"
                print(f"\r\033[K{msg}…" if tty else msg, end="" if tty else "\n", flush=True)
                vals.append(aggregate_tps(engine, model_id, b))
            med = round(statistics.median(vals), 1)
            rows[b] = {"median": med, "per_stream": round(med / b, 1), "spread": round(max(vals) - min(vals), 1)}
            if auto and prev is not None and med < prev * gain:
                break
            if med >= best_tps:
                best_b, best_tps = b, med
            prev = med
    finally:
        if tty:
            print("\r\033[K", end="", flush=True)
    return {"protocol": "streams-v1", "engine": engine, "model": model_id, "runs": runs, "power": power_profile(),
            "when": time.strftime("%Y-%m-%d %H:%M"), "streams": rows, "best": best_b, "best_tps": best_tps}


BENCH_WORDS = ("river lamp stone market garden window paper engine silver coast bridge harvest ladder copper forest signal "
               "morning thread orchard tunnel mirror harbor canvas furnace meadow compass lantern quarry violin pepper glacier").split()


BENCH_CODE = "Write a Python function that reverses a singly linked list, with a short docstring."


BENCH_PROSE = "Explain in plain words how a B-tree stays balanced as keys are inserted."


def bench_text(tokens, seed):
    """~tokens tokens of non-repeating filler (seeded: the same text on every engine, never served from a cache by accident)."""
    import random
    r = random.Random(seed)
    return " ".join(r.choice(BENCH_WORDS) + str(r.randrange(100)) for _ in range(int(tokens / 1.8)))


def power_profile(_sys="/sys"):
    """GPU/APU power limit in watts when readable without root (NVIDIA, amdgpu/xe/i915 hwmon, ASUS/Lenovo firmware, Intel RAPL PL1), else Linux ACPI profile."""
    if _sys == "/sys" and shutil.which("nvidia-smi"):
        w = common.run_out("nvidia-smi", "--query-gpu=power.limit", "--format=csv,noheader,nounits").splitlines()
        try:
            if w and float(w[0]) > 0:
                return f"{round(float(w[0]))}W"
        except ValueError:
            pass
    import glob
    hwmons = {}
    for name_path in sorted(glob.glob(f"{_sys}/class/hwmon/hwmon*/name")):
        try:
            hwmons.setdefault(open(name_path).read().strip(), []).append(os.path.dirname(name_path))
        except OSError:
            pass
    for drv, files in (("amdgpu", ("power1_cap",)), ("xe", ("power1_cap", "power1_max")), ("i915", ("power1_cap", "power1_max"))):
        for d in hwmons.get(drv, ()):
            for f in files:
                try:
                    uw = int(open(os.path.join(d, f)).read().strip())
                    if uw > 0:
                        return f"{round(uw / 1e6)}W"
                except (OSError, ValueError):
                    pass
    for p in (f"{_sys}/devices/platform/asus-nb-wmi/ppt_pl1_spl",
              f"{_sys}/class/firmware-attributes/asus-armoury/attributes/ppt_pl1_spl/current_value",
              f"{_sys}/class/firmware-attributes/lenovo-wmi-other/attributes/ppt_pl1_spl/current_value"):
        try:
            w = int(open(p).read().strip())
            if w > 0:
                return f"{w}W"
        except (OSError, ValueError):
            pass
    for p in (f"{_sys}/class/powercap/intel-rapl-mmio:0/constraint_0_power_limit_uw",
              f"{_sys}/class/powercap/intel-rapl:0/constraint_0_power_limit_uw"):
        try:
            uw = int(open(p).read().strip())
            if uw > 0:
                return f"{round(uw / 1e6)}W"
        except (OSError, ValueError):
            pass
    try:
        return open(f"{_sys}/firmware/acpi/platform_profile").read().strip()
    except OSError:
        return ""


def bench(engine, model_id, runs=3, depths=(2048, 8192, 32768), quick=False):
    """-> result dict. Warm-up (two 128-token code answers), then per run: a short code answer (256 tokens, greedy) at near-zero
    context, and unless quick a short prose answer, and for each depth a cold prefill (token counts from the server's usage) and a
    code answer after it (the prefix is cached, so that is decode at depth). quick (tune): one depth (8192, or 2048 on a window under
    16k) and one cold prefill, decode repeated. Medians over runs. Filler tokens are approximate: prefill divides by the server's count."""
    import statistics
    port, ctx = common.PROFILES["engines"][engine]["port"], _hw.engine_ctx(engine)
    depths = [d for d in ((8192, 2048) if quick else depths) if not ctx or d * 2 <= ctx][:1 if quick else None]
    busy = []  # another client's requests between ours: an agent on the same engine halves decode
    tty, step, t0 = sys.stdout.isatty(), [0], time.monotonic()
    total = 2 + (runs + (1 if depths else 0) if quick else runs * (2 + 2 * len(depths)))
    def s(p, n, label):
        if tty:  # one line redrawn in place, like --share
            step[0] += 1
            print(f"\r\033[K  {step[0]}/{total} {label} · {int(time.monotonic() - t0)}s elapsed…", end="", flush=True)
        busy.append(server_busy(f"http://127.0.0.1:{port}", None))
        return stream_once(port, model_id, p, n, 300 if quick else 900)
    try:
        for _ in range(2):
            s(f"[{uuid.uuid4().hex[:8]}] {BENCH_CODE}", 128, "warm-up")
        cells = {}
        add = lambda k, v: cells.setdefault(k, []).append(v)
        for i in range(runs):
            n = uuid.uuid4().hex[:8]
            add("decode_code", s(f"[{n}] {BENCH_CODE}", 256, f"code answer {i + 1}/{runs}")[2])
            if not quick:
                add("decode_prose", s(f"[{n}] {BENCH_PROSE}", 256, f"prose answer {i + 1}/{runs}")[2])
            for d in depths:
                if quick and i:
                    break  # quick: one cold prefill, the rest are decode repeats
                base = f"[{n}] Read this and answer the question after it.\n{bench_text(d, f'{n}{d}')}"
                ptok, ttft, _ = s(base, 1, f"{d // 1024}K prompt")
                add(f"prefill_{d}", ptok / ttft if ptok and ttft else 0)
                if not quick:
                    add(f"decode_code_at_{d}", s(f"{base}\n\n{BENCH_CODE}", 256, f"code answer after {d // 1024}K")[2])
    finally:
        if tty:
            print("\r\033[K", end="", flush=True)
    return {"protocol": common.BENCH_ID, "engine": engine, "model": model_id, "ctx": ctx, "runs": runs, "quick": quick, "power": power_profile(),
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


def fingerprint():
    """Coarse hardware for a public row: model names and sizes only. No hostname, user name, path or serial goes in."""
    import platform
    h, c = _hw.hardware(), _hw.capacity()
    gpu, ram, cpu = c["gpu_name"], h["ram_gb"], ""
    try:
        cpu = re.search(r"model name\s*:\s*(.+)", open("/proc/cpuinfo").read()).group(1)
    except (OSError, AttributeError):
        pass
    unified = h["gpu"] == "apple" or "Strix Halo" in gpu or (h["gpu"] == "amd" and c["vram_gb"] < 8)  # an APU's VRAM is a BIOS carve-out
    if sys.platform == "darwin":
        cpu = gpu = common.run_out("sysctl", "-n", "machdep.cpu.brand_string")  # "Apple M3 Max": one chip
        ram = int(common.run_out("sysctl", "-n", "hw.memsize") or 0) // 2**30
        osname = f"macOS {platform.mac_ver()[0]}"
    elif os.name == "nt":
        q = lambda cls, f: common.run_out("powershell", "-NoProfile", "-Command", f"(Get-CimInstance {cls}).{f}").splitlines()
        gpu, cpu = gpu or next(iter(q("Win32_VideoController", "Name")), ""), next(iter(q("Win32_Processor", "Name")), "")
        ram = int(next(iter(q("Win32_ComputerSystem", "TotalPhysicalMemory")), "0") or 0) // 2**30
        osname = f"Windows {platform.release()}"
    else:
        osname = "Linux " + ".".join(platform.release().split(".")[:2])
        # MemTotal leaves out the kernel's share and an APU's carve-out: 121 GB + 4 GB VRAM is the 128 GB box people know
        total = ram + (c["vram_gb"] if unified and h["gpu"] == "amd" else 0)
        ram = next((s for s in (8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024) if s >= total), int(total)) if total else 0
        if not gpu:  # Intel Arc and others capacity() does not name
            vga = [l for l in common.run_out("lspci").splitlines() if re.search(r"VGA|Display|3D", l)]
            gpu = vga[0].split(": ", 1)[-1] if vga else ""
    drv = common.run_out("nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader").split(".")[0] if h["gpu"] == "nvidia" else ""
    mem = f"{ram} GB unified" if unified else f"{c['vram_gb']:g} GB VRAM" if c["vram_gb"] else "?"
    return {"gpu": re.sub(r"\s+", " ", gpu).strip() or "?", "memory": mem, "cpu": re.sub(r"\s+", " ", cpu).strip() or "?",
            "ram": f"{ram} GB" if ram else "?", "os": osname + (f", driver {drv}" if drv else ""), "power": power_profile() or "?"}


def server_engine(base, key):
    """What a server you started says it is: 'Ollama 0.12.3', 'vLLM 0.11.0', 'llama.cpp b6500', 'LM Studio', else 'custom'."""
    def get(path):
        try:
            return json.load(common.http(base + path, key=key, timeout=5))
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
        m = re.findall(r"^vllm:num_requests_running\{[^}]*\} ([\d.]+)", common.http(base + "/metrics", key=key).read().decode(), re.M)
        if m:
            return sum(map(float, m))
    except Exception:
        pass
    try:
        return sum(bool(s.get("is_processing")) for s in json.load(common.http(base + "/slots", key=key)))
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
    q = re.search(r"(?i)(?<![a-z0-9])((?:UD-)?I?Q\d(?:_[A-Z0-9]+)*|G?SQ-\d+|EXL\d+|[BF]F?16|FP8|INT[48]|AWQ|GPTQ|MXFP[48]|NVFP4)(?![a-z0-9])", name or "")
    if q:
        return q.group(1).upper()
    s = (name or "").lower()
    for tag, val in (("mistral-5-nano-ciru-masterclass", "G4/G6U+MXFP4"), ("mistral-5-nano-ciru-crown", "G7U+MXFP4"),
                     ("ciru-masterclass", "G4/G3+Q8_0"), ("ciru-crown", "G7U/G6U+Q8_0"), ("ciruhalo-fast102", "H32+IQ4_NL+Q8_0"), ("ciruhaloultra", "Q8_0")):
        if tag in s:
            return val
    return "?"


def weights_of(eng, mid):
    """stock or abliterated: served under the same model id, so only the saved answer tells them apart (as tune records it).
    shortcut: a served id the catalog cannot map counts as the default model, which has a build; add its served id to the catalog."""
    return common.weights_pref() if common.has_abl(eng, common.catalog_id(mid)) else "stock"


def engine_weights(eng, quant):
    """quant, or for our engines whose weights name none, what identifies them: osmos's pack, halogen's checkpoint file."""
    flag = {"osmos": "--print-pack", "halogen": "--print-ckpt"}.get(eng) if quant == "?" else None
    out = common.run_out("bash", os.path.join(common.REPO, common.PROFILES["engines"][eng]["script"]), flag) if flag else ""
    return f"{common.ename(eng)} {os.path.basename(out)}" if out else quant


def server_quant(base, key, model_id):
    """The quant as the server knows it: llama.cpp-style /props model_path (llama.cpp, Strata, gufo), /v1/models' own `quantization` (osmos 0.22.1+), vLLM's weights folder
    (/v1/models root, its config.json; this machine only), Ollama's /api/show, LM Studio's /api/v0/models; else the model id."""
    def get(path, body=None):
        try:
            return json.load(common.http(base + path, body, timeout=5, key=key))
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
    tty, step, t0 = sys.stdout.isatty(), [0], time.monotonic()

    def s(p, mt, label, kind="predicted"):
        step[0] += 1  # one line redrawn in place on a terminal, plain lines when piped
        # 9: warm-up, 3 code, 3 prose, prefill, decode at depth (a 4k fallback adds one)
        msg = f"  {step[0]}/{max(9, step[0])} {label} · {int(time.monotonic() - t0)}s elapsed"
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
    import urllib.parse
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
            "commit": common.run_out("git", "-C", common.REPO, "rev-parse", "--short", "HEAD") or "?", **r}


def share_summary(p, prev=None):
    """Labeled summary rows a person reads before posting; 'View exact post' shows the table and JSON."""
    w, d = _term_width(), f"{p['depth'] // 1024}K"
    tps = lambda k: f"{p[k]} t/s{change(p[k], (prev or {}).get(k))}"
    abl = " (abliterated)" if p["weights"] == "abliterated" else ""
    return "\n".join((
        tui.summary_row("tune", f"{p['status']} · measured {p['when']}", w),
        tui.summary_row("system", f"{p['gpu']}, {p['memory']} · {p['engine']} · {p['model']}{abl}", w),
        tui.summary_row("decode", f"{tps('decode')} writing code · {tps('decode_prose')} writing prose · {tps('decode_at_depth')} writing code after {d} of context", w),
        tui.summary_row("prefill", f"{tps('prefill')} reading ({d} prompt)", w),
        *([tui.summary_row("change", f"(%) is since {prev['when']}", w)] if prev else []),
    ))


def probe_summary(tuned, was=None):
    """Labeled summary rows for a quick probe result; was: the decode before it, when there is one."""
    w = _term_width()
    parts = ["near-empty context"] + ([_hw.mtp_label(tuned["mtp"])] if tuned.get("mtp") else []) + ([f"median of {tuned['samples']}"] if tuned.get("samples") else [])
    dec = f"{tuned['decode_tps']} t/s writing code ({', '.join(parts)})"
    if was:
        dec = f"{was} → {dec}"
    return "\n".join((
        tui.summary_row("tune", f"{'partial' if tuned.get('shared') else 'complete'} · measured {tuned.get('when', 'now')}", w),
        tui.summary_row("decode", dec, w),
        tui.summary_row("prefill", f"{tuned['prefill_tps']} t/s reading ({tuned.get('prefill_depth', 8192) // 1024}K prompt)", w),
    ))


def print_notes(notes):
    """Warnings under a tune or share summary; a note's second line is the fix."""
    for n in notes:
        msg, _, fix = n.partition("\n")
        print(f"  {tui.paint('33', '!')} {msg}")
        if fix:
            print(tui.paint("2", f"    {fix}"))


POST_NO, POST_VIEW, POST_YES = "Don't post", "View the exact post first", "Post as a public GitHub issue"


def ask_post(payload, table):
    """Post only on an explicit choice, which also attests it was measured here; viewing shows the exact post first. True when sent."""
    if not sys.stdin.isatty():
        return False
    q = f"Post this row to {SHARE_REPO} as a public GitHub issue?"
    notes = ("It states the run was measured on this machine; the row holds no identifying data.",
             "Like any issue, it shows the GitHub account that opens it.")
    while True:
        a = tui.choose(q, [POST_NO, POST_VIEW, POST_YES], False, esc=POST_NO, notes=notes)
        if a == POST_VIEW:
            print("\n" + table + "\n\n" + json.dumps(payload) + "\n")
        elif a == POST_YES:
            print("  " + publish_share(payload, table))
            return True
        else:
            return False


def publish_share(payload, table):
    """Open a bench issue with gh when it is logged in, else a prefilled browser URL. Returns what to tell the user."""
    title = f"[bench] {payload['gpu']} · {payload['model']} · {payload['engine']}"
    body = f"{table}\n\nMeasured locally: yes (confirmed at the prompt). Withdraw it: comment `/remove`.\n\n```json\n{json.dumps(payload, indent=1)}\n```\n"
    if shutil.which("gh") and subprocess.run(["gh", "auth", "status"], capture_output=True).returncode == 0:
        r = subprocess.run(["gh", "issue", "create", "-R", SHARE_REPO, "-t", title, "-b", body], capture_output=True, text=True)
        if r.returncode == 0:
            return f"✓ posted: {r.stdout.strip()}\n  the row appears in the matrix in about a minute; comment /remove on it to withdraw"
    import urllib.parse
    url = f"https://github.com/{SHARE_REPO}/issues/new?" + urllib.parse.urlencode({"title": title, "body": body})
    try:
        import webbrowser
        webbrowser.open(url)
    except Exception:
        pass
    return f"open and submit: {url}"


def offer_star():
    """One-time post-win offer to star the repo: silent gh check, gh api PUT on yes, browser fallback. Never repeats."""
    flag = os.path.join(common.AGENT, "harness-star")
    if os.environ.get("HARNESS_NO_STAR") or os.environ.get("CI") or os.path.exists(flag) \
            or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return
    repo = SHARE_REPO
    gh = shutil.which("gh")
    authed = False
    if gh:
        try:
            authed = subprocess.run([gh, "auth", "status"], capture_output=True, stdin=subprocess.DEVNULL, timeout=4).returncode == 0
            if authed and subprocess.run([gh, "api", f"user/starred/{repo}"], capture_output=True, stdin=subprocess.DEVNULL, timeout=4).returncode == 0:
                os.makedirs(common.AGENT, exist_ok=True)
                open(flag, "w").write("already\n")
                return
        except (OSError, subprocess.TimeoutExpired):
            authed = False
    note = "uses gh; helps other local-LLM users find it" if authed else "opens GitHub in your browser; helps others find it"
    prev = tui.IN_MENU
    tui.IN_MENU = True  # Esc declines instead of aborting a finished command
    try:
        yes = tui.ask_yn(f"Star {repo.split('/')[-1]} on GitHub? ({note})", False, no="Not now")
    except (KeyboardInterrupt, EOFError):
        yes = False
    finally:
        tui.IN_MENU = prev
    os.makedirs(common.AGENT, exist_ok=True)
    if not yes:
        open(flag, "w").write("later\n")
        return
    if authed:
        try:
            if subprocess.run([gh, "api", "-X", "PUT", f"user/starred/{repo}"], capture_output=True, stdin=subprocess.DEVNULL, timeout=8).returncode == 0:
                open(flag, "w").write("starred\n")
                print(f"  {tui.paint('32', '✓')} starred {repo} — thank you!")
                return
        except (OSError, subprocess.TimeoutExpired):
            pass
    url = f"https://github.com/{repo}"
    opened = False
    try:
        import webbrowser
        opened = bool(webbrowser.open(url))
    except Exception:
        pass
    open(flag, "w").write("opened\n")
    print(f"  {'opened' if opened else 'star here:'} {url} — thank you!")


def share_pref():
    """'0' = the post-probe offer is off (./harness config); anything else = on."""
    try:
        return open(os.path.join(common.AGENT, "harness-share-pref")).read().strip()
    except OSError:
        return ""


TUNE_ONLY, TUNE_SHARE = "Tune only (about 25 s)", "Tune + community row (about 45 s)"


def want_share(eng, mod, always=False):
    """Before a probe: offer the community run instead (one ~45 s share-v1 run feeds the probe and the post). Asks once per
    engine+model (the answer is kept); always (./harness tune, asked for by hand) asks every time. Never without a terminal or
    with bench sharing off; HARNESS_NO_SHARE=1 skips. True on yes."""
    f, k, ver = os.path.join(common.AGENT, "harness-share.json"), _hw.hw_key(eng, mod), upkeep.installed_version(eng)
    seen = common.jget(f, {})
    st = seen.get(k) or {}
    # declined is final; posted asks again only for another engine version; asked (never answered) asks again
    if share_pref() == "0" or os.environ.get("HARNESS_NO_SHARE") or not (sys.stdin.isatty() and sys.stdout.isatty()) \
            or not always and (st.get("a") == "declined" or st.get("a") == "posted" and st.get("ver") == ver):
        return False
    seen[k] = {"a": "asked", "ver": ver}
    common.jput(f, seen)
    again = f"Engine updated ({st['ver']} -> {ver}). " if st.get("a") == "posted" and st.get("ver") != ver else ""
    q = "Also measure a row for the community benchmark matrix?"
    notes = ([again.strip()] if again else []) + [
        "About 45 s instead of about 25 s; one run feeds both your tune result and the row.",
        "You see the numbers before anything is posted. The row holds no identifying data."]
    if tui.choose(q, [TUNE_ONLY, TUNE_SHARE], False, notes=notes) != TUNE_SHARE:
        seen[k] = {"a": "declined", "ver": ver}
        common.jput(f, seen)
        return False
    return True


def share_measure(eng, mod):
    """The share-v1 run on one of our engines: (result, engine label, model id, window), None if it failed."""
    port = common.PROFILES["engines"][eng]["port"]
    ids = _hw.served_models(port, eng)
    if not ids:
        return print("  the engine is not answering; probing without the community run")
    mid = mod if mod in ids else ids[0]
    ctx, label = budget(eng, mid)[0], f"{common.ename(eng)} {upkeep.installed_version(eng)}".strip()
    try:
        r = share_bench(f"http://127.0.0.1:{port}", common.engine_key(eng), mid, ctx)
        return {**r, "quant": engine_weights(eng, r["quant"]), "weights": weights_of(eng, mid), **({"mtp": m} if (m := _hw.mtp_head(eng, mid)) else {})}, label, mid, ctx
    except OSError as e:
        return print(f"  the run stopped ({e}); probing without it")


def remember_share(r, label, mid):
    """remember() for a share-v1 run. The saved copy names the engine and model; r itself goes into the public post unchanged."""
    return remember(f"{SHARE_ID}|{mid}|{r['when']} {time.strftime('%H:%M')}", {**r, "engine": label, "model": mid})


def share_post(eng, mod, m, notes=(), rows=()):
    """Print the community summary, parallel rows, any local probe notes, then the post prompt; a post is remembered per engine version."""
    r, label, mid, ctx = m
    fp = fingerprint()
    payload = share_payload(r, fp, label, mid, ctx)
    print(share_summary(payload, remember_share(r, label, mid)))
    for row in rows:
        print(row)
    if notes:
        print()
        print_notes(notes)
    if ask_post(payload, share_row(r, fp, label, mid, ctx)):
        f, k = os.path.join(common.AGENT, "harness-share.json"), _hw.hw_key(eng, mod)
        common.jput(f, {**common.jget(f, {}), k: {"a": "posted", "ver": upkeep.installed_version(eng)}})


def cmd_share(a):
    """./harness bench --share [--url U] [--model M]: the active engine, the saved custom endpoint, or any OpenAI-compatible
    server given by --url (no setup needed: Ollama, LM Studio, vLLM, llama.cpp)."""
    p, eng, label = common.active() or {}, None, None
    if a.url:
        base = a.url.strip().rstrip("/")
        base, key = base[:-3] if base.endswith("/v1") else base, a.key or os.environ.get("HARNESS_ENDPOINT_KEY") or None
    elif p.get("engine") == common.CUSTOM and common.custom_endpoint():
        ep = common.custom_endpoint()
        base, key = ep["url"], ep["key"]
    elif p.get("engine") in common.PROFILES["engines"]:
        eng = p["engine"]
        base, key = f"http://127.0.0.1:{common.PROFILES['engines'][eng]['port']}", common.engine_key(eng)
        label = f"{common.ename(eng)} {upkeep.installed_version(eng)}".strip()
    else:
        sys.exit("nothing to measure: give the server, e.g. ./harness bench --share --url http://127.0.0.1:11434 (Ollama), or run ./harness setup")
    ids = _hw.served_models(common.PROFILES["engines"][eng]["port"], eng) if eng else _hw.served_models(0, base=base, key=key)
    if not ids:
        sys.exit(f"{base}/v1/models did not answer: start the server first" + (" (./start.sh)" if eng else ""))
    mid = a.model or (p.get("model") if not a.url and p.get("model") in ids else ids[0])
    if not a.model and len(ids) > 1 and (a.url or p.get("model") not in ids):
        print(f"  {len(ids)} models listed; measuring {mid} (another: --model ID)")
    ctx = _hw.server_ctx(0, base, key) if a.url else budget(eng or common.CUSTOM, mid)[0]
    label = label or server_engine(base, key)
    print(f"== {SHARE_ID}: {label} · {mid} (about 45 s; close other GPU work first) ==")
    import urllib.parse
    if urllib.parse.urlsplit(base).hostname not in ("127.0.0.1", "localhost", "::1"):
        print(f"  ! {base} is another machine: the hardware columns describe this one, so the row is marked nonconforming")
    try:
        r = share_bench(base, key, mid, ctx)
    except OSError as e:
        sys.exit(f"the server stopped answering mid-run ({e})")
    if eng:
        r["quant"], r["weights"] = engine_weights(eng, r["quant"]), weights_of(eng, mid)
        if m := _hw.mtp_head(eng, mid):
            r["mtp"] = m
    notes = []
    if r["shared"]:
        notes.append("another client had requests running on the server during the run (an agent session?): the speeds are low and the row is marked partial. Stop it and re-run.")
    if r["prompt_tokens"] and r["prompt_tokens"] < r["depth"] // 2:
        notes.append(f"the server read only {r['prompt_tokens']} of ~{r['depth']} tokens: it cuts long prompts (Ollama: OLLAMA_CONTEXT_LENGTH=32768). Fix that and re-run before posting.")
    prev = remember_share(r, label, mid)
    fp = fingerprint()
    payload, table = share_payload(r, fp, label, mid, ctx), share_row(r, fp, label, mid, ctx)
    print(share_summary(payload, prev))
    if notes:
        print()
        print_notes(notes)
    if not sys.stdin.isatty():  # piped: the exact row and JSON, to paste by hand
        print("\n" + table + "\n" + json.dumps(payload))
    if not ask_post(payload, table):
        print(f"\nnot posted; ./harness bench --share in a terminal posts it, or paste the row at {SHARE_URL}")
    offer_star()


NOISY = 0.10  # runs further apart than this share of the median get a mark


def remember(key, r):
    """Save a result in harness-bench.json; -> the latest earlier one it can be compared with, or None."""
    f = os.path.join(common.AGENT, "harness-bench.json")
    c = common.jget(f, {})
    # the engine's version is not part of the match: an upgrade is what people want to see. Results saved before weights were recorded still count
    ident = lambda o: (*(o.get(k) for k in ("protocol", "model", "status", "depth")), str(o.get("engine")).split()[0])
    prev = None
    if not r.get("shared") and r.get("status") != "nonconforming":  # nonconforming: another machine, maybe not the same one as last time
        prev = next((o for k, o in reversed(list(c.items())) if k != key and ident(o) == ident(r) and not o.get("shared")
                     and o.get("weights", r.get("weights")) == r.get("weights")), None)
    c[key] = r
    common.jput(f, c)
    return prev


def change(now, was, noise=0):
    """' (+4%)' against an earlier value, ' (same)' within the runs' own variation, '' without one."""
    if not was:
        return ""
    pct = round(100 * now / was - 100)
    return " (same)" if not pct or abs(now - was) <= noise else f" ({pct:+d}%)"


def print_footer(r, prev, noisy):
    if noisy:
        print(f"  * runs differed by more than {NOISY:.0%}: close other apps and re-run for a steadier number")
    if prev:
        power = f", power {prev.get('power') or 'unknown'} then, {r['power'] or 'unknown'} now" if prev.get("power") != r["power"] else ""
        print(f"  (%) = change since {prev['when']}{power}; same = within run-to-run variation")
    print(f"  saved {os.path.join(common.AGENT, 'harness-bench.json')}; power profile: {r['power'] or 'unknown'} (watts are not read: note them yourself)")


def print_bench(r, prev=None):
    """One row per context depth, median of the runs."""
    med, spread, old = r["median"], r["spread"], prev or {"median": {}, "spread": {}}
    noisy = False

    def cell(k):
        nonlocal noisy
        if k not in med:
            return "-"
        mark = spread[k] > NOISY * med[k]
        noisy = noisy or mark
        return f"{med[k]:.1f} t/s{change(med[k], old['median'].get(k), max(spread[k], old['spread'].get(k, 0)))}{' *' if mark else ''}"
    row = lambda *c: print(f"  {c[0]:<8}" + "".join(f"{x:>22}" for x in c[1:]))
    row("context", "reading (prefill)", "writing code", "writing prose")
    row("~0", "-", cell("decode_code"), cell("decode_prose"))
    for d in (int(k.split("_")[1]) for k in med if k.startswith("prefill_")):
        row(f"{d // 1024}K" if d >= 1024 else str(d), cell(f"prefill_{d}"), cell(f"decode_code_at_{d}"), "-")
    print_footer(r, prev, noisy)


def print_streams(r, prev=None):
    old, noisy = (prev or {}).get("streams", {}), False
    for b, row in r["streams"].items():
        was = old.get(str(b), {})  # JSON keys are strings
        mark = row["spread"] > NOISY * row["median"]
        noisy = noisy or mark
        print(f"  {b} stream{'s' if b != 1 else ' '} {row['median']:6.1f} t/s total   ({row['per_stream']:5.1f}/stream)"
              f"{change(row['median'], was.get('median'), max(row['spread'], was.get('spread', 0)))}{' *' if mark else ''}")
    if line := parallel_line(r["engine"], {"streams": r["best"], "streams_tps": r["best_tps"]}):
        print(line)
    print_footer(r, prev, noisy)


def cmd_bench(a):
    streams = getattr(a, "streams", None)
    if a.share and streams is not None:
        sys.exit("--streams is not part of --share (community matrix is single-stream); run ./harness bench --streams separately")
    if a.share:
        return cmd_share(a)
    p = common.active() or sys.exit("no active profile: run ./harness setup")
    if p["engine"] == common.CUSTOM:
        sys.exit("./harness bench measures the engines this harness starts")
    if not _hw.served_models(common.PROFILES["engines"][p["engine"]]["port"], p["engine"]):
        sys.exit(f"{common.ename(p['engine'])} is not answering: start it first (./start.sh)")
    if streams is not None:
        if a.runs < 1:
            sys.exit("--runs must be at least 1")
        if streams == "auto":
            counts, desc = None, "auto 1/2/4/8"
        else:
            try:
                counts = [int(x) for x in streams.split(",") if x.strip()]
                if not counts or any(b < 1 or b > 64 for b in counts):
                    raise ValueError
            except ValueError:
                sys.exit("--streams expects positive integers 1..64 like 1,2,4,8 (or omit value for auto)")
            desc = f"streams {','.join(map(str, counts))}"
        print(f"== streams-v1: {_hw.engine_title(p['engine'], p['model'])}, {a.runs} runs, {desc} (nothing else should be running) ==")
        r = bench_streams(p["engine"], p["model"], a.runs, counts)
        r["weights"] = weights_of(p["engine"], p["model"])
        return print_streams(r, remember(f"streams|{p['engine']}|{p['model']}|{r['when']}", r))
    depths = tuple(int(x) for x in a.depths.split(","))
    print(f"== {common.BENCH_ID}: {_hw.engine_title(p['engine'], p['model'])}, {a.runs} runs, depths {list(depths)} (minutes; nothing else should be running) ==")
    r = bench(p["engine"], p["model"], a.runs, depths)
    r["weights"] = weights_of(p["engine"], p["model"])
    print_bench(r, remember(f"{p['engine']}|{p['model']}|{r['when']}", r))


def monitor_cmd(eng, url=None, once=False):
    """argv of the live monitor for an engine, or None. Strata: its own `strata monitor` (Textual, optional: Strata's
    venv has it when its setup installed the monitor requirements; --once needs none), else our scripts/halogen-top.sh
    --strata. halogen: halogen-top.sh. Maya: halogen-top.sh --maya (its /metrics/prometheus uses llama-server names).
    Any other engine: probe its /metrics; vLLM-style gets halogen-top.sh --vllm (CIRU Inkling/Tess, osmos, vLLM),
    llama.cpp-style gets --llama (gufo, Kyojin, strix-llama.cpp, llama-server) and hrx-loom gets --loom (CIRU Qwen4).
    Not for --once: the per-reply tail below prints the last 10 and returns. Else none."""
    top = os.path.join(common.REPO, "scripts", "halogen-top.sh")
    if eng == "halogen":
        return ["bash", top, *([url] if url else [])]
    if eng == "maya":
        return ["bash", top, "--maya", *([url] if url else [])]
    if eng != "strata":
        url = (url or f"http://127.0.0.1:{common.PROFILES['engines'].get(eng, {}).get('port', 8000)}").rstrip("/")
        try:
            import urllib.request
            body = "" if once else urllib.request.urlopen(url + "/metrics", timeout=2).read().decode("utf-8", "ignore")
        except (OSError, ValueError):
            body = ""  # down, or no /metrics
        if "vllm:" in body:
            return ["bash", top, "--vllm", url]
        if "llamacpp:" in body or "gufo_" in body or "kyojin:" in body:
            return ["bash", top, "--llama", url]
        if "loom_serve_" in body:
            return ["bash", top, "--loom", url]
        return None
    d = common.launcher_out("server/start-strata.sh", "--print-dir")
    py = os.path.join(d, ".venv", "bin", "python")
    if d and os.path.isfile(os.path.join(d, "strata.py")) and os.access(py, os.X_OK) and (
            once or subprocess.run([py, "-c", "import textual"], capture_output=True).returncode == 0):
        return [py, os.path.join(d, "strata.py"), "monitor", "--url", url or f"http://127.0.0.1:{common.PROFILES['engines']['strata']['port']}", *(["--once"] if once else [])]
    return ["bash", top, "--strata", *([url] if url else [])]


def cmd_monitor(a):
    eng = a.engine or (common.active() or {}).get("engine") or next((x["engine"] for x in _hw.detect()["engines"]), "halogen")
    argv = monitor_cmd(eng, a.url, a.once)
    if not argv:
        return speed_tail(a.once, common.PROFILES["engines"].get(eng, {}).get("provider", eng))
    os.execvp(argv[0], argv)


def speed_row(r):
    """One reply as pi's footer shows it ('12:34:56  speed pf 1.2k/s (9.0k tok, 7.5s) · 41 t/s'), None when it has no rate
    (one burst, or too short): the footer skips those too. Keep in step with speedText in extensions/harness-status."""
    if not (r.get("pf_tps") or r.get("tps")):
        return None
    k = lambda n: f"{n / 1000:.1f}k" if n >= 1000 else str(int(n + 0.5))  # noqa: E731
    parts = ([f"pf {k(r['pf_tps'])}/s ({k(r['prompt'])} tok, {r['ttft']:.1f}s)"] if r.get("pf_tps") else []) + (
        [f"{k(r['tps'])} t/s"] if r.get("tps") else [])
    return f"{r['t'][11:19]}  speed {' · '.join(parts)}"


def _styled_speed_row(r):
    """TTY-styled reply row matching setup/monitor palette (cyan prefill, brand orange decode)."""
    if not (r.get("pf_tps") or r.get("tps")):
        return None
    k = lambda n: f"{n / 1000:.1f}k" if n >= 1000 else str(int(n + 0.5))  # noqa: E731
    parts = []
    if r.get("pf_tps"):
        pf_detail = f"({k(r['prompt'])} tok, {r['ttft']:.1f}s)"
        parts.append(f"{tui.paint('36', 'pf ' + k(r['pf_tps']) + '/s')} {tui.paint('2', pf_detail)}")
    if r.get("tps"):
        parts.append(tui.paint(tui.orange(), f"{k(r['tps'])} t/s"))
    return f"  {tui.paint('2', r['t'][11:19])}  " + tui.paint("2", " · ").join(parts)


def speed_tail(once=False, provider=None):
    """Engines without a metrics endpoint: per-reply speeds pi measured client-side for provider (None: all); the last 10,
    then follow."""
    tty = sys.stdout.isatty()
    if tty:
        w = shutil.get_terminal_size((80, 24)).columns
        log_short = common.SPEED_LOG.replace(os.path.expanduser("~"), "~", 1)
        mode = "snapshot" if once else "watching · Ctrl-C quits"
        print(f" {tui.paint('1', provider or 'every engine')}  {tui.paint('2', 'client-side speeds · ' + mode)}")
        print(" " + tui.paint("2", "─" * max(10, min(w - 2, 78))))
        print(" " + tui.paint("2", f"── recent replies  ({log_short})"))
    else:
        print(f"{provider or 'every'} reply speed timed by pi (prefill includes queueing, so it reads a little low): {common.SPEED_LOG}")
    if not os.path.exists(common.SPEED_LOG):
        if tty:
            print("  " + tui.paint("2", "no replies logged yet · start pi (./start.sh ~/your-project) and send a prompt"))
        else:
            print("no replies logged yet: start pi (./start.sh ~/your-project) and send a prompt")
        if once:
            return
        open(common.SPEED_LOG, "a").close()
    fmt = _styled_speed_row if tty else speed_row
    def row(line):
        try:
            r = json.loads(line)
            return fmt(r) if provider in (None, r.get("provider")) else None
        except (ValueError, KeyError, TypeError):
            return None  # a line cut mid-write or from an older format
    f = open(common.SPEED_LOG)
    every = f.readlines()
    lines, follow, seen = [x for x in every if row(x)][-10:], not once, every[-1] if every else None
    if tty and not lines and once:
        print("  " + tui.paint("2", "—"))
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
            elif os.path.exists(common.SPEED_LOG) and os.stat(common.SPEED_LOG).st_ino != os.fstat(f.fileno()).st_ino:
                # harness-status rotated the log (renamed a trimmed copy in): carry on after the last line read
                f.close()
                f = open(common.SPEED_LOG)
                every = f.readlines()
                lines = every[every.index(seen) + 1:] if seen in every else every
                seen = every[-1] if every else seen
            else:
                time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        f.close()


def live_reply(eng, model_id, timeout=120):
    """Ask the engine itself for a few tokens over HTTP (no agent needed) -> (ok, detail)."""
    import urllib.error
    ep = common.custom_endpoint() if eng == common.CUSTOM else None
    port = "" if ep else common.PROFILES["engines"][eng]["port"]
    base, key, where = (ep["url"], ep["key"], ep["url"]) if ep else (f"http://127.0.0.1:{port}", common.engine_key(eng), f":{port}")
    body = {"model": model_id, "stream": True, "max_tokens": 64, "temperature": 0,
            "messages": [{"role": "user", "content": "Reply with exactly: OK"}]}
    t0 = time.time()
    try:
        with common.http(f"{base}/v1/chat/completions", body, timeout=timeout, key=key) as r:
            for line in r:
                line = line.decode().strip()
                if not line.startswith("data:") or line.endswith("[DONE]"):
                    continue
                for c in json.loads(line[5:]).get("choices") or []:
                    d = c.get("delta") or {}
                    if d.get("content") or d.get("reasoning_content") or d.get("reasoning"):  # a thinking model may answer in reasoning first
                        return True, f"{common.ename(eng)} answered in {time.time() - t0:.1f}s"
    except urllib.error.HTTPError as e:
        return False, f"{common.ename(eng)} on {where} returned HTTP {e.code} for model {model_id}" + (" (wrong or missing key?)" if e.code in (401, 403) else "")
    except (OSError, ValueError) as e:
        return False, f"no reply from {common.ename(eng)} on {where} ({e})"
    return False, f"{common.ename(eng)} on {where} sent no text"


def budget(eng, mid):
    """-> (window, max output, compaction reserve) in tokens for any agent: what pi was set up with (models.json) when the server
    will not say, the output limit derived from the window as apply() does when pi was never wired. 0 = unknown."""
    prov = (common.active() or {}).get("provider") or common.PROFILES["engines"].get(eng, {}).get("provider")
    ent = next((x for x in ((((common.jget(os.path.join(common.AGENT, "models.json"), {}) or {}).get("providers") or {}).get(prov) or {}).get("models") or [])
                if x.get("id") == mid), {})
    ep = common.custom_endpoint() if eng == common.CUSTOM else None
    ctx = (_hw.server_ctx(0, ep["url"], ep["key"]) if ep else _hw.engine_ctx(eng) if eng in common.PROFILES["engines"] else 0) or ent.get("contextWindow") or 0
    out = ent.get("maxTokens") or (entries.default_max_tokens(eng, mid, ctx, common.PROFILES) if ctx else 0)
    return ctx, out, _hw.reserve_for(ctx) if ctx else 0


def speed_line(eng, mod, tuned, weights=None):
    """'59.5 t/s decode · 1564 t/s prefill (stock, measured 2026-11-27)' plus the other weights' last decode, for the ready
    screen and ./harness config. weights: the ones tuned is for (default your answer)."""
    w = weights if weights in common.WEIGHTS_LABELS else common.weights_pref()
    abl = common.has_abl(eng, common.catalog_id(mod))  # only these have a weights answer worth naming
    at = f" at {tuned['prefill_depth'] // 1024}K" if tuned.get("prefill_depth") else ""  # a probe fed by the community run: 16K
    best = tuned.get("best_decode_tps") or 0
    drop = f" (-{round(100 - 100 * tuned['decode_tps'] / best)}% vs best {best})" if tuned.get("decode_tps") and best and tuned["decode_tps"] < 0.95 * best else ""
    s = (f"{_hw.tps(tuned['decode_tps'])}{drop} decode · {tuned['prefill_tps']} t/s prefill{at} "
         f"({w + ', ' if abl else ''}measured {tuned.get('when', 'now')})") if tuned.get("decode_tps") else "not measured yet (./harness tune)"
    if abl:  # the other weights' last result beside this one
        s += "".join(f"; {x} {_hw.tps(v['decode_tps'])} ({v.get('when', '?')})" for x, v in _hw.speeds(eng, mod).items() if x not in ("?", w))
    return s
