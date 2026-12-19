#!/usr/bin/env bash
# halogen-top.sh — live dashboard for the halogen flash server.
#   ./scripts/halogen-top.sh [interval_s]      (default 1s; Space pauses, r resets watch, Esc/q/Ctrl-C quits)
#   ./scripts/halogen-top.sh --strata [url] [interval_s]   Strata (llama.cpp server, default
#       http://127.0.0.1:8080): same dashboard minus the halogen-only prompt-cache panel
#       (Strata's vLLM-style /metrics is mapped onto the same counters).
#   ./scripts/halogen-top.sh --vllm [url] [interval_s]   any vLLM-style /metrics (CIRU, osmos, vLLM; default
#       http://127.0.0.1:8000): same dashboard minus the halogen-only prompt-cache panel. Prefill t/s counts only
#       the tokens vLLM computed (prefix-cache hits excluded), timed per request, so it reads a little low.
#   ./scripts/halogen-top.sh --llama [url] [interval_s]   any llama.cpp-style /metrics (gufo, strix-llama.cpp,
#       llama-server, Kyojin; default http://127.0.0.1:8080): same dashboard minus the halogen-only prompt-cache
#       panel. Reads llamacpp:* counters and each server's own request counter (gufo:*, kyojin:*).
#   ./scripts/halogen-top.sh --loom [url] [interval_s]   CIRU Qwen4 on hrx-loom (default http://127.0.0.1:18753):
#       reads loom-serve's /metrics; prefill time is time-to-first-output and decode time the rest of the request.
#   ./scripts/halogen-top.sh --maya [url] [interval_s]   Project Maya (default http://127.0.0.1:8080): reads its
#       /metrics/prometheus (llama-server metric names, plus maya:requests_total and draft counters).
#       HALOGEN_URL overrides the url for any engine.
#   ./scripts/halogen-top.sh [--engine] --replay history.csv   feed a saved history through the same per-request
#       math and print the log lines (pass the engine flag the history was recorded with).
#
# halogen only bumps its token counters when a request *finishes*, so mid-request
# there is no live t/s to show. Instead we show what is running right now (busy
# time, in flight, queue, KV pool) and, per finished request, its own prefill and
# decode rates taken from our deltas between scrapes. Engines whose token counters move
# mid-request (loom, vLLM, any other we see do it) also get a LIVE wall-clock rate.
# A rate with no usable timer behind it shows as "—", never as 0 or a huge number.
# Every scrape is also appended
# to a history CSV that session-audit.sh --perf later diffs (column order is fixed).
# Not a TTY (piped/logged)? One line per finished request instead of the dashboard.
exec python3 - "$@" <<'PY'
import collections, datetime, json, os, re, select, shutil, signal, sys, time, urllib.request
try:
    import termios, tty
except ImportError:  # non-POSIX: no raw keys, Ctrl-C still exits
    termios = tty = None

_a = sys.argv[1:]
REPLAY = None
if "--replay" in _a:
    _i = _a.index("--replay")
    REPLAY = _a[_i + 1] if _i + 1 < len(_a) else ""
    del _a[_i:_i + 2]
    if not REPLAY:
        print("usage: halogen-top.sh [--engine] --replay history.csv", file=sys.stderr)
        sys.exit(2)
STRATA = "--strata" in _a
VLLM = "--vllm" in _a
MAYA = "--maya" in _a
LLAMA = "--llama" in _a
LOOM = "--loom" in _a
_a = [x for x in _a if x not in ("--strata", "--vllm", "--maya", "--llama", "--loom")]
STRATA = STRATA and not (VLLM or MAYA or LLAMA or LOOM)
VLLM = VLLM and not (MAYA or LLAMA or LOOM)
MAYA = MAYA and not (LLAMA or LOOM)
LLAMA = LLAMA and not LOOM
_url = next((x for x in _a if x.startswith("http")), None)
URL = (_url or os.environ.get("HALOGEN_URL") or
       ("http://127.0.0.1:8080" if (STRATA or MAYA or LLAMA) else "http://127.0.0.1:18753" if LOOM else
        "http://127.0.0.1:8000" if VLLM else "http://127.0.0.1:8731")).rstrip("/")


def _num(x):
    try:
        return float(x)
    except ValueError:
        return None


_nums = [x for x in _a if not x.startswith("http")]
if any(_num(x) is None for x in _nums):
    print("usage: halogen-top.sh [--strata|--vllm|--maya|--llama|--loom] [http://host:port] [interval_s]", file=sys.stderr)
    sys.exit(2)
INTERVAL = max(0.2, float(_nums[0]) if _nums else 1.0)
HIST = os.path.join(os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state")),
                    "halogen-top", "history.csv")
# order is the CSV column order — halogen-perf.py reads it positionally/by name
KEYS = {
    "prompt_tokens": "llamacpp:prompt_tokens_total",
    "prompt_seconds": "llamacpp:prompt_seconds_total",
    "pred_tokens": "llamacpp:tokens_predicted_total",
    "pred_seconds": "llamacpp:tokens_predicted_seconds_total",
    "requests": "halogen:requests_total",
    "cache_hits": "halogen:cache_hits_total",
    "cache_misses": "halogen:cache_misses_total",
    "tokens_saved": "halogen:prompt_tokens_cached_total",
    "draft_acc": "halogen:draft_tokens_accepted_total",
    "draft_rounds": "halogen:draft_tokens_total",
    "kv": "llamacpp:kv_cache_usage_ratio",
    "proc": "llamacpp:requests_processing",
    "queued": "halogen:kv_pool_waiting_for_room",
}
TTY = sys.stdout.isatty() and not REPLAY
COLOR = TTY and not os.environ.get("NO_COLOR")
TTY_FD = None
if TTY and termios is not None:  # stdin carries the heredoc; keys come from the terminal itself
    try:
        TTY_FD = os.open("/dev/tty", os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        TTY_FD = None
RAW_KEYS = TTY_FD is not None


def c(code, s):
    return f"\033[{code}m{s}\033[0m" if COLOR else str(s)


ORG_CODE = "38;2;255;122;26" if os.environ.get("COLORTERM") in ("truecolor", "24bit") else "38;5;208"
B, DIM = (lambda s: c("1", s)), (lambda s: c("2", s))
GRN, YEL, RED, CYN, ORG = (lambda s: c("32", s)), (lambda s: c("33", s)), \
    (lambda s: c("31", s)), (lambda s: c("36", s)), (lambda s: c(ORG_CODE, s))
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _clip(text, width):
    """Truncate text to visible width with '…', keeping ANSI escapes intact and closed."""
    if width <= 1 or len(_ANSI.sub("", text)) <= width:
        return text
    out, vis, styled = [], 0, False
    for tok in re.split(r"(\x1b\[[0-9;]*m)", text):
        if tok.startswith("\x1b["):
            out.append(tok)
            styled = True
        else:
            take = tok[:max(0, width - 1 - vis)]
            out.append(take)
            vis += len(take)
            if vis >= width - 1:
                break
    out.append("…" + ("\033[0m" if styled else ""))
    return "".join(out)


def get(path, js=True):
    # Strata in Docker always serves with a key (server/start-strata.sh keeps it in its volume); other engines have none
    key_file = os.path.join(os.environ.get("STRATA_DATA") or os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"),
                                                                        "local-ai-harness", "strata-data"), "harness-key")
    try:
        key = open(key_file).read().strip()
    except OSError:
        key = ""
    req = urllib.request.Request(URL + path, headers={"Authorization": f"Bearer {key}"} if key and STRATA else {})
    raw = urllib.request.urlopen(req, timeout=3).read().decode()
    return json.loads(raw) if js else raw


# Strata (vLLM-style names, tokens reused instead of cache hit/miss counts) -> our KEYS names
STRATA_MAP = {
    "llamacpp:prompt_tokens_total": "vllm:prompt_tokens_total",
    "llamacpp:prompt_seconds_total": "strata:totals_prompt_seconds_total",
    "llamacpp:tokens_predicted_total": "vllm:generation_tokens_total",
    "llamacpp:tokens_predicted_seconds_total": "strata:totals_decode_seconds_total",
    "halogen:requests_total": "vllm:request_success_total",
    "halogen:prompt_tokens_cached_total": "vllm:prefix_cache_hits_total",
    "halogen:draft_tokens_accepted_total": "vllm:spec_decode_num_accepted_tokens_total",
    "halogen:draft_tokens_total": "vllm:spec_decode_num_draft_tokens_total",
    "llamacpp:kv_cache_usage_ratio": "vllm:kv_cache_usage_perc",
    "llamacpp:requests_processing": "vllm:num_requests_running",
    "halogen:kv_pool_waiting_for_room": "vllm:num_requests_waiting",
    "halogen:kv_pool_positions": "strata:engine_max_context",
}


# vLLM -> our KEYS names. Request-level sums move when a request finishes, like halogen's counters; prefill counts only
# the tokens computed (not prefix-cache hits), so prompt_seconds matches them
VLLM_MAP = {
    "llamacpp:prompt_tokens_total": "vllm:request_prefill_kv_computed_tokens_sum",
    "llamacpp:prompt_seconds_total": "vllm:request_prefill_time_seconds_sum",
    "llamacpp:tokens_predicted_total": "vllm:request_generation_tokens_sum",
    "llamacpp:tokens_predicted_seconds_total": "vllm:request_decode_time_seconds_sum",
    **{k: v for k, v in STRATA_MAP.items() if k in (
        "halogen:requests_total", "halogen:prompt_tokens_cached_total", "halogen:draft_tokens_accepted_total",
        "halogen:draft_tokens_total", "llamacpp:kv_cache_usage_ratio", "llamacpp:requests_processing",
        "halogen:kv_pool_waiting_for_room")},
}


MAYA_MAP = {
    "llamacpp:prompt_tokens_total": "llamacpp:prompt_tokens_total",
    "llamacpp:prompt_seconds_total": "llamacpp:prompt_seconds_total",
    "llamacpp:tokens_predicted_total": "llamacpp:tokens_predicted_total",
    "llamacpp:tokens_predicted_seconds_total": "llamacpp:tokens_predicted_seconds_total",
    "halogen:requests_total": "maya:requests_total",
    "halogen:prompt_tokens_cached_total": "llamacpp:prompt_tokens_cached_total",
    "halogen:draft_tokens_accepted_total": "maya:drafts_accepted_total",
    "halogen:draft_tokens_total": "maya:drafts_offered_total",
    "llamacpp:requests_processing": "llamacpp:requests_processing",
    "halogen:kv_pool_waiting_for_room": "llamacpp:requests_deferred",
}

# llama.cpp-style /metrics (gufo, strix-llama.cpp, llama-server, Kyojin) -> our KEYS names. The token counters
# already carry llamacpp:* names; only the draft/cache/queue/request aliases differ per server.
LLAMA_MAP = {
    "halogen:prompt_tokens_cached_total": "llamacpp:prompt_tokens_cached_total",
    "halogen:draft_tokens_accepted_total": "llamacpp:spec_decode_num_accepted_tokens_total",
    "halogen:draft_tokens_total": "llamacpp:spec_decode_num_draft_tokens_total",
    "halogen:kv_pool_waiting_for_room": "llamacpp:requests_deferred",
}
LLAMA_REQUESTS = ("llamacpp:requests_total", "gufo_request_success_total", "kyojin:requests_total")


def scrape():
    m = {}
    path = "/metrics/prometheus" if MAYA else "/metrics?format=prometheus" if STRATA else "/metrics"
    for line in get(path, js=False).splitlines():
        if line and not line.startswith("#"):
            name, _, val = line.rpartition(" ")
            if MAYA and "{" in name:
                continue  # labelled maya:decode_*_{answers=...} series are not the total counters we map
            if LLAMA and "{" in name:
                name = name.split("{")[0]  # ignore labels; our counters are unlabelled or one series
            if LOOM and "{" in name:
                base, _, labels = name.partition("{")
                field = labels.split('field="', 1)[1].split('"', 1)[0] if 'field="' in labels else None
                if field and base in ("loom_serve_model_observation", "loom_serve_model_observation_total"):
                    name = ("loom_obs_total_" if base.endswith("_total") else "loom_obs_") + field
                elif base == "loom_serve_model_request_duration_seconds_sum" and 'outcome="' in labels:
                    name = "loom_dur_sum_" + labels.split('outcome="', 1)[1].split('"', 1)[0]
                else:
                    name = base
            if VLLM:
                name = name.split("{")[0]  # sum the label variants (finished_reason, engine)
                try:
                    m[name] = m.get(name, 0.0) + float(val)
                except ValueError:
                    pass
                continue
            if STRATA and name.endswith("}") and "," not in name:
                name = name.split("{")[0]  # keep only label-free families (drops histograms/per-gpu)
            try:
                m[name] = float(val)
            except ValueError:
                pass
    if STRATA:
        m.update({k: m[v] for k, v in STRATA_MAP.items() if v in m})
        # Strata's prompt total includes tokens reused from its cache, but prompt_seconds only
        # covers tokens actually read: subtract them or prefill t/s is wildly inflated.
        if "llamacpp:prompt_tokens_total" in m:
            m["llamacpp:prompt_tokens_total"] -= m.get("vllm:prefix_cache_hits_total", 0.0)
    if VLLM:
        m.update({k: m[v] for k, v in VLLM_MAP.items() if v in m})
        if "vllm:prompt_tokens_cached_total" in m:  # vLLM v1 and osmos; osmos has no prefix_cache_hits
            m["halogen:prompt_tokens_cached_total"] = m["vllm:prompt_tokens_cached_total"]
    if MAYA:
        m.update({k: m[v] for k, v in MAYA_MAP.items() if v in m})
    if LLAMA:
        m.update({k: m[v] for k, v in LLAMA_MAP.items() if v in m})
        if "halogen:requests_total" not in m:
            for req in LLAMA_REQUESTS:
                if req in m:
                    m["halogen:requests_total"] = m[req]
                    break
    if LOOM:
        # hrx-loom has no split prefill/decode timers: time to first output is the prompt phase, the rest of the
        # completed request duration is decode. Observation fields carry the token counts and draft stats.
        m["llamacpp:prompt_tokens_total"] = m.get("loom_obs_total_prefill_tokens", m.get("loom_serve_model_input_tokens_total", 0.0))
        m["llamacpp:tokens_predicted_total"] = m.get("loom_serve_model_output_tokens_total", 0.0)
        m["halogen:requests_total"] = m.get("loom_serve_model_completed_total", 0.0)
        first = m.get("loom_serve_model_first_output_seconds_sum", 0.0)
        m["llamacpp:prompt_seconds_total"] = first
        # keep the raw difference: first_output can include cancelled requests, so clamping the cumulative value at 0
        # would hide decode forever; per-request deltas are non-negative on a completed window
        m["llamacpp:tokens_predicted_seconds_total"] = m.get("loom_dur_sum_completed", 0.0) - first
        m["halogen:draft_tokens_accepted_total"] = m.get("loom_obs_total_draft_accepted_inputs", 0.0)
        m["halogen:draft_tokens_total"] = m.get("loom_obs_total_draft_proposed_tokens", 0.0)
        m["llamacpp:requests_processing"] = m.get("loom_serve_model_active_requests", 0.0)
        m["halogen:kv_pool_waiting_for_room"] = m.get("loom_serve_model_queued_requests", 0.0)
        m["halogen:busy_for_seconds"] = m.get("loom_serve_model_oldest_active_age_seconds", 0.0)
        cap = m.get("loom_obs_pool_capacity", 0.0)
        if cap > 0:
            m["llamacpp:kv_cache_usage_ratio"] = (m.get("loom_obs_pool_resident", 0.0) + m.get("loom_obs_pool_reserved", 0.0)) / cap
            m["halogen:kv_pool_positions"] = cap
    h, cache = {}, {}
    try:
        h = get("/v1/models" if (VLLM or LLAMA or LOOM) else "/health")
        if VLLM or LLAMA or LOOM:
            h = {"model": h["data"][0]["id"]}
        elif MAYA:
            v = h.get("version") or ""
            mh = {"model": h.get("model_label") or h.get("model") or "maya", "version": {"api": str(v)}}
            try:
                props = get("/props")
                if props.get("total_slots"):
                    mh["slots"] = props["total_slots"]
            except Exception:
                pass
            h = mh
    except Exception:
        pass
    if LLAMA or LOOM:
        slots = m.get("loom_obs_session_capacity") if LOOM else (m.get("kyojin:sessions") or m.get("gufo_sessions"))
        try:
            if not slots and not LOOM:
                slots = get("/props").get("total_slots")
        except Exception:
            pass
        if slots:
            h["slots"] = int(slots)
        if LOOM:
            h["longest_wait_s"] = m.get("loom_serve_model_oldest_queued_age_seconds", 0.0)
    # counters for the LIVE line: these must move every step, not at request end (loom epochs, vLLM iterations)
    if LOOM:
        live = (m.get("loom_obs_total_decode_tokens"), m.get("loom_obs_total_prefill_tokens"), m.get("loom_obs_decode_rows"))
    elif VLLM:
        pt = m.get("vllm:prompt_tokens_total")
        # vLLM v1 counts the whole prompt in the same step as prompt_tokens_cached: subtract it to get computed tokens
        live = (m.get("vllm:generation_tokens_total"), None if pt is None else pt - m.get("vllm:prompt_tokens_cached_total", 0.0),
                m.get("vllm:num_requests_running"))
    else:
        live = (m.get(KEYS["pred_tokens"]), m.get(KEYS["prompt_tokens"]), m.get("llamacpp:requests_processing"))
    for k, v in zip(("live:gen", "live:prompt", "live:streams"), live):
        if v is not None:
            m[k] = v
    if not (LLAMA or LOOM):
        try:
            cache = get("/cache")
        except Exception:
            pass
    return m, h, cache


EVENTS = os.path.join(os.environ.get("PI_CODING_AGENT_DIR") or os.path.join(os.environ.get("PI_HOME") or os.path.expanduser("~/.pi"), "agent"), "harness-events.jsonl")
NPU_STATE = "/sys/class/accel/accel0/device/power_state"


def npu_line():
    """NPU: host power state (D0 = running something, D3hot = asleep), plus this harness's own
    NPU calls (guard/triage/dedup) since the dashboard started, from harness-events.jsonl."""
    try:
        st = open(NPU_STATE).read().strip()
    except OSError:
        return None  # no NPU on this host
    out = GRN("● active") if st == "D0" else DIM(f"◦ asleep ({st})")
    agg = {}
    try:
        with open(EVENTS, "rb") as f:
            f.seek(0, 2); f.seek(max(0, f.tell() - 400_000))
            for ln in f.read().decode("utf-8", "ignore").splitlines()[1:]:
                try:
                    e = json.loads(ln)
                except ValueError:
                    continue
                if e.get("c") not in ("guard", "triage", "dedup_scan", "embed"):
                    continue
                ts = e.get("t", "")
                try:
                    if datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() < t0:
                        continue
                except ValueError:
                    continue
                a = agg.setdefault(e["c"], [0, 0, 0.0, 0])  # n, failed, ms, flagged
                a[0] += 1; a[1] += 0 if e.get("ok", True) else 1
                a[2] += e.get("ms", 0); a[3] += 1 if e.get("flagged") else 0
    except OSError:
        pass
    for k, (n, bad, ms, fl) in agg.items():
        out += f" · {k} {n}" + (f" ({fl} flagged)" if fl else "") + f" {ms/n:.0f}ms avg" + (RED(f" {bad} failed") if bad else "")
    if not agg:
        out += DIM(" · no harness NPU calls this session")
    return out


def human(n):
    n = float(n)
    for unit, div in (("G", 1e9), ("M", 1e6), ("k", 1e3)):
        if abs(n) >= div:
            return f"{n/div:.1f}{unit}"
    return f"{n:.0f}"


def dur(s):
    s = int(s)
    return f"{s//3600}h{s%3600//60:02d}m" if s >= 3600 else f"{s//60}m{s%60:02d}s" if s >= 60 else f"{s}s"


def bar(frac, width=24):
    frac = min(max(frac, 0.0), 1.0)
    fill = int(round(frac * width))
    col = RED if frac > 0.95 else YEL if frac > 0.8 else GRN
    return col("█" * fill) + DIM("░" * (width - fill))


SPARK = "▁▂▃▄▅▆▇█"


def spark(vals):
    vals = [v for v in vals if v > 0]
    if not vals:
        return ""
    lo, hi = min(vals), max(vals)
    return "".join(SPARK[int((v - lo) / (hi - lo) * 7) if hi > lo else 3] for v in vals)


def rate(tok, sec):
    return tok / sec if sec > 0 else 0.0


# row labels padded to one width so values start at col 17; IND aligns sub-rows under them
LBL = 13
IND = " " * (LBL + 4)


def section(title, right=""):
    head = f"── {title}"
    if right:
        return f" {DIM(f'{head:<14}')}  {right}"
    return f" {DIM(head)}"


def row(label, text="", col=DIM):
    # pad before colouring: escape sequences count toward str formatting and would shift columns
    return f"  {col(f'{label:<{LBL}}')}  {text}"


def pad(s, w):
    s = str(s)
    return " " * (w - len(s)) + s


def rrate(v):
    """rate with a thousands separator: prefill runs in the thousands, decode does not"""
    return f"{v/1000:.2f}k" if v >= 10000 else f"{v:,.1f}"


def rcell(v, w, col, unit="", shared=False):
    """None = no honest rate for that window; "~" = it shared the GPU with other requests"""
    if v is None:
        return DIM(pad("—", w)) + " " * len(unit)
    return col(pad(("~" if shared else "") + rrate(v), w) + unit)


def secs(sec, v, w):
    """seconds behind a rate; meaningless when the rate itself is"""
    return pad(format(sec, ".2f"), w) + "s" if v is not None and sec > 0 else DIM(pad("—", w + 1))


def prefmt(r, w, unit=False):
    """a fully prompt-cached request reads 0 new tokens: "0.0 t/s" would read as a stall"""
    if r["ptok"] <= 0 and not LOOM:
        return DIM(pad("cached", w)) + ("    " if unit else "")
    return rcell(r["pre"], w, CYN, " t/s" if unit else "", r["shared"])


# ── history CSV ──────────────────────────────────────────────────────────────
rows = 0
try:
    if not REPLAY:
        os.makedirs(os.path.dirname(HIST), exist_ok=True)
        if os.path.exists(HIST):
            with open(HIST) as f:
                rows = max(0, sum(1 for _ in f) - 1)
        else:
            with open(HIST, "w") as f:  # header: session-audit.sh --perf reads columns by name
                f.write("epoch," + ",".join(KEYS) + "\n")
except OSError:
    pass


def record(m):
    global rows
    try:
        with open(HIST, "a") as f:
            f.write(f"{time.time():.3f}," + ",".join(str(round(m.get(v, 0.0), 4))
                                                     for v in KEYS.values()) + "\n")
        rows += 1
    except OSError:
        pass


# ── state ────────────────────────────────────────────────────────────────────
t0 = time.time()
first = None          # metrics at start, for "this session" averages
prev = None
loom_base = None      # loom: snapshot at the last completion
recent = collections.deque(maxlen=12)   # finished requests (ours, from deltas)
dec_hist = collections.deque(maxlen=40)  # decode t/s per finished request, for the sparkline
pre_hist = collections.deque(maxlen=40)  # prefill t/s per finished request, for the sparkline
last_ok, last_err, tick, paused = None, "", 0, False
CACHE_KEYS = ("cache_hits", "cache_misses", "tokens_saved")
# cache counters move at request start, and strix llama.cpp books prompt tokens per batch: carry them to the finish
PENDING_KEYS = CACHE_KEYS + ("prompt_tokens", "prompt_seconds")
pending = dict.fromkeys(PENDING_KEYS, 0.0)
live_n = 0  # windows where tokens moved but no request finished: proof the counters are live
live_win = collections.deque(maxlen=max(2, round(5 / INTERVAL) + 1))  # (t, gen, prompt) over ~5 s
# below MIN_SEC or above a cap, tokens and seconds were sampled out of step (e.g. 249 tok / 0.00001 s)
MIN_SEC, PRE_CAP, DEC_CAP = 0.05, 200_000.0, 5_000.0


def honest(tok, sec, cap):
    """tok/sec, or None when no real timer stands behind the tokens"""
    if tok <= 0 or sec < MIN_SEC:
        return None
    v = tok / sec
    return v if v <= cap else None


def is_live(m):
    # shortcut: other engines qualify after 3 tokens-without-a-finish windows, which assumes their request counter
    # counts finishes; upgrade to a per-engine list if one counts starts and shows a bogus LIVE line
    # (osmos speaks vLLM but has no per-step generation counter, hence the key check)
    return "strata:live_tok_s" in m or "live:gen" in m and (LOOM or VLLM or live_n >= 3)


def live_rates(m):
    """(decode, prefill all streams, prefill per stream, seconds) over the last few scrapes, wall clock; None until
    two clean samples. Strata's counters only move at finish, but it measures its own live rates (seconds = None):
    decode for the engine, prefill for the request being read."""
    if "strata:live_tok_s" in m:
        return m["strata:live_tok_s"], None, m.get("strata:live_prefill_tok_s_mean") or None, None
    if len(live_win) < 2:
        return None
    (ta, ga, pa), (tb, gb, pb) = live_win[0], live_win[-1]
    if tb <= ta or gb < ga or pb < pa:  # restart inside the window
        return None
    # prefill per stream is not derivable here: prefill comes in bursts, so tokens over the window / rows reads low
    return (gb - ga) / (tb - ta), (pb - pa) / (tb - ta), None, tb - ta


def finished(d, now, busy=0.0):
    """A window in which prompt/pred counters moved = one or more requests finished."""
    if d["prompt_tokens"] <= 0 and d["pred_tokens"] <= 0:
        return None
    n = int(max(1, d["requests"]))
    hits, miss = d["cache_hits"], d["cache_misses"]
    timed = not LOOM  # loom adds request time at completion but tokens every epoch: no per-request rate exists
    r = dict(t=now, n=n, ptok=d["prompt_tokens"], psec=d["prompt_seconds"],
             gtok=d["pred_tokens"], gsec=d["pred_seconds"],
             pre=honest(d["prompt_tokens"], d["prompt_seconds"], PRE_CAP) if timed else None,
             dec=honest(d["pred_tokens"], d["pred_seconds"], DEC_CAP) if timed else None,
             shared=n > 1 or busy > 0,
             saved=d["tokens_saved"],
             mtp=rate(d["draft_acc"], d["draft_rounds"]),
             cache="hit" if hits and not miss else "miss" if miss and not hits
             else f"{hits:.0f}/{hits+miss:.0f}" if hits + miss else "—")
    return r


def log_line(r, m):
    ts = time.strftime("%H:%M:%S", time.localtime(r["t"]))
    # aggregate since server start: the only rates that mean anything during a quiet stretch,
    # when the between-scrape deltas are flat
    agg = (f"  |  since start  prefill {rrate(rate(m.get(KEYS['prompt_tokens'], 0), m.get(KEYS['prompt_seconds'], 0)))} t/s"
           f"  decode {rrate(rate(m.get(KEYS['pred_tokens'], 0), m.get(KEYS['pred_seconds'], 0)))} t/s")
    def lr(v, w):
        return pad("—", w + 1) + "    " if v is None else ("~" if r["shared"] else " ") + format(v, f"{w}.1f") + " t/s"
    pre = "cached" if r["ptok"] <= 0 and not LOOM else lr(r["pre"], 7)
    return (f"{ts}  x{r['n']}  prefill {r['ptok']:>7,.0f} tok {pre}"
            f"  decode {r['gtok']:>6,.0f} tok {lr(r['dec'], 6)}"
            f"  mtp {r['mtp']:4.0%}  cache {r['cache']}  saved {human(r['saved'])}" + agg)


def render(m, h, cache, offline):
    W, H = shutil.get_terminal_size((100, 30))
    L = []
    up = time.time() - t0
    hal = not (STRATA or VLLM or MAYA or LLAMA or LOOM)  # halogen-only: hit/miss cache panel
    # show only what this engine reports: a column of "0%" or "—" on every row is noise
    has_mtp = KEYS["draft_rounds"] in m
    has_reuse = KEYS["tokens_saved"] in m
    model = h.get("model", "strata" if STRATA else "maya" if MAYA else "vllm" if VLLM else "llamacpp" if LLAMA else "loom" if LOOM else "halogen")
    ver = (h.get("version") or {}).get("api", "")
    status = RED("● offline") if offline else GRN("● online")
    if paused:
        status += "  " + YEL("⏸ paused")
    L.append(f" {B(model)}" + (f" {DIM('v' + ver)}" if ver else "") + f"  {DIM(URL)}  {status}  {DIM('· ' + dur(up))}")
    L.append(" " + DIM("─" * max(10, min(W - 2, 98))))
    if offline:
        L.append(f"  {RED('✗ cannot reach server')}: {last_err}")
        if last_ok:
            L.append("  " + DIM(f"last good scrape {dur(time.time() - last_ok)} ago · retrying every {INTERVAL:g}s"))
        L.append("")
    if m:
        inflight = int(h.get("in_flight", m.get("llamacpp:requests_processing", 0)))
        queued = int(h.get("queued", 0)) + int(m.get("halogen:kv_pool_waiting_for_room", 0))
        busy_s = float(h.get("busy_for_s", m.get("halogen:busy_for_seconds", 0)))
        slots = h.get("slots", "?")  # vLLM has no fixed slot count
        if "in_flight" not in h and "llamacpp:requests_processing" not in m:
            now = DIM("this engine does not report running requests")  # gufo
        elif inflight:
            spin = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[tick % 10]
            now = YEL(f"{spin} working") + (f"  {B(inflight)} running" if VLLM else f"  {B(inflight)}/{slots} slots busy · busy {B(dur(busy_s))}")
        else:
            now = GRN("◦ idle") + ("" if VLLM else f"  0/{slots} slots")
        if queued:
            lw = float(h.get("longest_wait_s", 0) or 0)  # halogen 0.18.3+
            now += " · " + RED(f"{queued} queued" + (f" (oldest {dur(lw)})" if lw >= 1 else ""))
        L.append(section("status"))
        L.append(row("now", now))
        kv = m.get("llamacpp:kv_cache_usage_ratio", 0.0)
        pool = cache.get("pool", {})
        pos = pool.get("positions") or m.get("halogen:kv_pool_positions", 0)
        used = pool.get("used") or kv * pos
        bar_w = max(10, min(24, W - 46))
        # gufo exports no requests_processing and a kv ratio hard-coded to 0: hide a bar that never moves
        if "llamacpp:kv_cache_usage_ratio" in m and ("llamacpp:requests_processing" in m or not LLAMA):
            L.append(row("kv pool", f"{bar(kv, bar_w)} {kv*100:5.1f}%  {DIM(f'{human(used)} / {human(pos)} positions') if pos else ''}"))
        lv = live_rates(m) if is_live(m) else None
        if lv:
            L.append("")
            # same columns as per request below: total throughput sits right above the per-request averages
            gen_r, pre_all, pre_each, win = lv
            streams = int(m.get("live:streams", 0))
            note = "engine's own rate" if win is None else f"wall clock, last {dur(win)}"
            L.append(section("live", f"{DIM(pad('all streams', 12))}  {DIM(pad('per stream', 11))}   {DIM(note)}"))
            L.append(row("prefill", f"{rcell(pre_all, 12, CYN)}  {rcell(pre_each, 11, CYN)}", CYN))
            L.append(row("decode", f"{rcell(gen_r, 12, ORG)}  {rcell(gen_r / streams if streams else None, 11, ORG)}"
                         f"   {DIM(f'{streams} ' + ('decoding' if LOOM else 'running'))}", ORG))
        elif inflight:
            L.append(f"{IND}{DIM('t/s updates when a request finishes; see last finished')}")
        L.append("")

        # last finished request
        if recent:
            r = recent[-1]
            pre, dec, mtp = r["pre"], r["dec"], r["mtp"]
            ago = dur(time.time() - r["t"])
            many = f"({r['n']} requests) · " if r["n"] > 1 else ""
            L.append(f" {DIM('── last finished')}  {DIM(many + ago + ' ago')}")
            pre_cell = (DIM(pad("all prompt tokens from cache", 24)) if r["ptok"] <= 0 and not LOOM else
                        f"{pad(format(r['ptok'], ',.0f'), 9)} tok  {secs(r['psec'], pre, 6)}  {prefmt(r, 7, True)}")
            reuse = ('cache ' + r['cache'] + ', ' if hal else '') + (human(r['saved']) + ' tok reused' if has_reuse else '')
            L.append(row("prefill", pre_cell + (f"   {DIM(reuse)}" if reuse else ""), CYN))
            L.append(row("decode", f"{pad(format(r['gtok'], ',.0f'), 9)} tok  {secs(r['gsec'], dec, 6)}  "
                         f"{rcell(dec, 7, ORG, ' t/s', r['shared'])}" + (f"   {DIM(f'mtp {mtp:.0%}')}" if has_mtp else ""), ORG))
        else:
            L.append(f" {DIM('── last finished')}  {DIM('none yet — waiting for a request to finish')}")
        L.append("")

        # aggregate throughput: lifetime = since the server started, watch = since this dashboard did
        def g(k, src=m):
            return src.get(k, 0.0)
        lp = honest(g(KEYS["prompt_tokens"]), g(KEYS["prompt_seconds"]), PRE_CAP)
        ld = honest(g(KEYS["pred_tokens"]), g(KEYS["pred_seconds"]), DEC_CAP)
        sp = honest(g(KEYS["prompt_tokens"]) - g(KEYS["prompt_tokens"], first),
                    g(KEYS["prompt_seconds"]) - g(KEYS["prompt_seconds"], first), PRE_CAP)
        sd = honest(g(KEYS["pred_tokens"]) - g(KEYS["pred_tokens"], first),
                    g(KEYS["pred_seconds"]) - g(KEYS["pred_seconds"], first), DEC_CAP)
        L.append(section("per request", f"{DIM(pad('since start', 12))}  {DIM(pad('this watch', 11))}   {DIM('newest right')}"))
        # a watch with only cache hits reads 0 new prompt tokens: "0.0" would read as a stall
        wt = g(KEYS["prompt_tokens"]) - g(KEYS["prompt_tokens"], first)
        swatch = DIM(pad("cached" if wt <= 0 and g(KEYS["tokens_saved"]) - g(KEYS["tokens_saved"], first) > 0 else "—", 11))
        L.append(row("prefill", f"{rcell(lp, 12, CYN)}  {(swatch if sp is None else CYN(pad(rrate(sp), 11)))}   {CYN(spark(pre_hist))}", CYN))
        L.append(row("decode", f"{rcell(ld, 12, ORG)}  {rcell(sd, 11, ORG)}   {ORG(spark(dec_hist))}", ORG))
        L.append("")

        # cache + mtp + totals
        L.append(section("details"))
        if hal:
            hr = cache.get("hit_rate")
            thr = cache.get("token_hit_rate")
            if hr is None:
                hits, miss = g("halogen:cache_hits_total"), g("halogen:cache_misses_total")
                hr = hits / (hits + miss) if hits + miss else 0.0
            ent = cache.get("entries", int(g("halogen:cache_entries")))
            maxe = cache.get("max_entries", "?")
            cb = cache.get("bytes", g("halogen:cache_bytes"))
            L.append(row("prompt cache", f"hit {GRN(f'{hr:.1%}')} of requests"
                     + (f", {GRN(f'{thr:.1%}')} of tokens" if thr is not None else "")
                     + f" · {human(g('halogen:prompt_tokens_cached_total'))} tok saved"))
            ev = int(cache.get("evicted", g("halogen:cache_evicted_total")))
            rest = cache.get("restore_ms_total", 0) / max(1, cache.get("hits", 1))
            L.append(f"{IND}{DIM(f'{ent}/{maxe} entries  {cb/1e9:.2f} GB · {ev} evicted · restore {rest:.0f} ms avg')}")
        if has_mtp:
            acc = rate(g("halogen:draft_tokens_accepted_total"), g("halogen:draft_tokens_total"))
            L.append(row("mtp draft", f"accept {GRN(f'{acc:.1%}')}  "
                         f"{DIM(human(g('halogen:draft_tokens_accepted_total')) + ' / ' + human(g('halogen:draft_tokens_total')) + ' drafted')}"))
        L.append(row("totals",
                     (f"{g('halogen:requests_total'):,.0f} requests · " if "halogen:requests_total" in m else "") +
                     f"{human(g(KEYS['prompt_tokens']))} prompt tok · {human(g(KEYS['pred_tokens']))} generated"))
        if not (STRATA or VLLM or MAYA or LLAMA or LOOM):
            nl = npu_line()
            if nl:
                L.append(row("npu", nl))
        qw = g("halogen:queue_waited_total")  # halogen 0.18.3+; absent on older/Strata
        if qw:
            L.append(row("queue", f"{qw:.0f} waited >30s · {dur(g('halogen:queue_wait_seconds_total'))} total"
                         f" · {g('halogen:queue_gave_up_total'):.0f} gave up"))
        L.append("")

        # recent requests — full-width 2-space indent so all columns fit cleanly on 80-col terminals
        # header built from the same pads as the rows so the columns cannot drift apart
        hdr = f"{'time':<8}  {pad('n', 2)}  {pad('prompt tok', 11)}  {pad('prefill t/s', 11)}  {pad('gen tok', 9)}  {pad('decode t/s', 10)}"
        hdr += ("  " + pad("mtp", 5) if has_mtp else "") + ("  cache" if hal else "  " + pad("reused", 6) if has_reuse else "")
        L.append(section("recent"))
        L.append(f"  {DIM(hdr)}")
        if not recent:
            L.append(f"  {DIM('—')}")
        for r in reversed(recent):
            ts = time.strftime("%H:%M:%S", time.localtime(r["t"]))
            line = (f"  {DIM(ts)}  {pad(r['n'], 2)}  {pad(format(r['ptok'], ',.0f'), 11)}  {prefmt(r, 11)}"
                    f"  {pad(format(r['gtok'], ',.0f'), 9)}  {rcell(r['dec'], 10, ORG, '', r['shared'])}")
            if has_mtp:
                line += f"  {pad(format(r['mtp'], '.0%'), 5)}"
            if hal:
                line += f"  {GRN(r['cache']) if r['cache'] == 'hit' else DIM(r['cache'])}"
            elif has_reuse:
                line += f"  {pad(human(r['saved']), 6)}"
            L.append(line)
        # legend only for marks that are on screen
        if any(r["shared"] and (r["pre"] or r["dec"]) for r in recent):
            L.append(f"  {DIM('~ ran alongside other requests: per-stream average, not one request at full speed')}")
        if LOOM and recent:
            L.append(f"  {DIM('— loom times a request only as a whole, so no per-request t/s; see live')}")
        elif any(r["dec"] is None and r["gtok"] > 0 or r["pre"] is None and r["ptok"] > 0 for r in recent):
            L.append(f"  {DIM('— tokens moved without a usable timer that window (counters sampled out of step)')}")
    hist_short = HIST.replace(os.path.expanduser("~"), "~", 1)
    keys_hint = f"Space {'resume' if paused else 'pause'} · r reset · Esc / q quits" if RAW_KEYS else "Ctrl-C quits"
    footer = DIM(f"  {keys_hint} · every {INTERVAL:g}s · {rows} rows · {hist_short}")
    body = [_clip(line, W) for line in L[:max(0, H - 3)]]
    lines = body + ([""] if body and body[-1] != "" else []) + [_clip(footer, W)]
    out = "\033[H" + "\n".join(line + "\033[K" for line in lines[:max(1, H - 1)]) + "\033[J"
    sys.stdout.write(out)
    sys.stdout.flush()


def reset_watch():
    """Reset 'this watch' baseline, sparklines, and recent rows without touching lifetime server counters or CSV."""
    global t0, first, loom_base, live_n
    t0 = time.time()
    first = loom_base = prev
    recent.clear()
    dec_hist.clear()
    pre_hist.clear()
    live_win.clear()
    pending.update(dict.fromkeys(PENDING_KEYS, 0.0))
    live_n = 0


def wait_key(seconds):
    """Sleep one interval; return 'quit', 'pause', 'reset', or None."""
    if not RAW_KEYS:
        time.sleep(seconds)
        return None
    end = time.time() + seconds
    while True:
        r, _, _ = select.select([TTY_FD], [], [], max(0.0, end - time.time()))
        if r:
            try:
                data = os.read(TTY_FD, 16)
            except BlockingIOError:
                data = b""
            except OSError:
                return "quit"
            if not data or b"\x03" in data or b"q" in data.lower() or (
                    b"\x1b" in data and not data.startswith((b"\x1b[", b"\x1bO"))):
                return "quit"
            if b" " in data:
                return "pause"
            if b"r" in data.lower():
                return "reset"
        if time.time() >= end:
            return None


def step(m, now):
    """Diff one scrape against the last; returns the finished-request row, if any."""
    global first, prev, loom_base, live_n
    r = None
    if first is None:
        first = loom_base = m
    if prev is not None:
        busy = m.get("llamacpp:requests_processing", 0.0)  # still running after this window
        if (m.get("live:gen", 0.0) > prev.get("live:gen", 0.0) and "halogen:requests_total" in m
                and m["halogen:requests_total"] == prev.get("halogen:requests_total")):
            live_n += 1
        if LOOM:
            # loom counts tokens per epoch during a request while time land at completion: diff from the last
            # completed snapshot once completed_total moves (or use per-epoch deltas and show 0 s rates)
            # shortcut: canceled/failed work is not in completed_total and rolls into the next completed row;
            # upgrade when loom exposes a per-outcome terminal counter we can baseline on
            req_now, req_prev = m.get("halogen:requests_total", 0.0), prev.get("halogen:requests_total", 0.0)
            if req_now < req_prev:  # server restarted: counters reset
                first = loom_base = m
            elif req_now > req_prev:
                base = loom_base if loom_base is not None else prev
                d = {k: m.get(v, base.get(v, 0.0)) - base.get(v, 0.0) for k, v in KEYS.items()}
                if d["pred_seconds"] < 0:  # a cancelled request moved first_output without a completion
                    d["pred_seconds"] = 0.0
                if any(d[k] < 0 for k in ("prompt_tokens", "pred_tokens")):
                    first = m
                else:
                    r = finished(d, now, busy)
                loom_base = m
        else:
            # shortcut: a scrape can omit a counter; treat it as no change that window
            d = {k: m.get(v, prev.get(v, 0.0)) - prev.get(v, 0.0) for k, v in KEYS.items()}
            if any(d[k] < 0 for k in ("prompt_tokens", "pred_tokens")):
                first = m  # server restarted: counters reset
                pending.update(dict.fromkeys(PENDING_KEYS, 0.0))
            else:
                for k in PENDING_KEYS:
                    pending[k] += d[k]
                    d[k] = pending[k]
                # a finish = the request count or decode tokens moved; prompt alone is a request still prefilling
                if d["requests"] > 0 or d["pred_tokens"] > 0:
                    r = finished(d, now, busy)
                    pending.update(dict.fromkeys(PENDING_KEYS, 0.0))
                    if r and KEYS["prompt_seconds"] not in m and KEYS["pred_seconds"] not in m:
                        # gufo exports no time counters, only the last request's own t/s gauges
                        r["pre"] = (m.get("llamacpp:prompt_tokens_seconds") or None) if r["ptok"] > 0 else None
                        r["dec"] = (m.get("llamacpp:predicted_tokens_seconds") or None) if r["gtok"] > 0 else None
    prev = m
    live_win.append((now, m.get("live:gen", 0.0), m.get("live:prompt", 0.0)))
    if r:
        recent.append(r)
        if r["dec"]:
            dec_hist.append(r["dec"])
        if r["pre"]:
            pre_hist.append(r["pre"])
    return r


def replay(path):
    """history.csv -> the same log lines a live non-TTY run prints (regression check for the rate math)"""
    import csv
    with open(path) as f:
        for rec in csv.DictReader(f):
            try:
                m = {v: float(rec[k]) for k, v in KEYS.items()}
                t = float(rec["epoch"])
            except (KeyError, TypeError, ValueError):
                continue
            r = step(m, t)
            if r:
                print(log_line(r, m), flush=True)


def main():
    global last_ok, last_err, tick, paused
    m = h = cache = {}
    offline = False
    while True:
        if not paused:
            offline = False
            try:
                m, h, cache = scrape()
                last_ok = time.time()
            except Exception as e:
                offline, last_err = True, str(getattr(e, "reason", e))
            if not offline:
                r = step(m, time.time())
                if r and not TTY:
                    print(log_line(r, m), flush=True)
                record(m)
            elif not TTY:
                print(f"{time.strftime('%H:%M:%S')}  offline: {last_err}", flush=True)
            tick += 1
        if TTY:
            try:
                render(m if first is not None else {}, h, cache, offline)
            except Exception:  # e.g. /health or /cache replied with an unexpected shape
                sys.stdout.write("\033[H\033[J unexpected reply from the server\n")
                sys.stdout.flush()
        act = wait_key(INTERVAL)
        if act == "quit":
            break
        if act == "pause":
            paused = not paused
        elif act == "reset":
            reset_watch()


if REPLAY:
    try:
        replay(REPLAY)
    except OSError as e:
        print(f"halogen-top: {e}", file=sys.stderr)
        sys.exit(1)
    sys.exit(0)
if TTY:
    sys.stdout.write("\033[?1049h\033[?25l")  # alt screen, hide cursor
old_term = None
if RAW_KEYS:
    old_term = termios.tcgetattr(TTY_FD)
    tty.setcbreak(TTY_FD)  # keeps ISIG: Ctrl-C still raises KeyboardInterrupt
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # unwinds through the finally below
try:
    main()
except KeyboardInterrupt:
    pass
finally:
    if RAW_KEYS and old_term is not None:
        try:
            termios.tcsetattr(TTY_FD, termios.TCSADRAIN, old_term)
        except Exception:
            pass
    if TTY_FD is not None:
        try:
            os.close(TTY_FD)
        except OSError:
            pass
    if TTY:
        sys.stdout.write("\033[?25h\033[?1049l")
    print(f"halogen-top: watched {dur(time.time() - t0)}, {len(recent)} finished requests shown — history in {HIST}")
PY
