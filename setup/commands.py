"""Standalone CLI commands split out of harness.py: ./harness serve, ./harness endpoint, and ./harness report."""
import contextlib, getpass, json, os, platform, re, shlex, shutil, sys, urllib.error
import apiproxy, benchmarks, common, entries, hw as _hw, tui, upkeep

_h = None  # bound by harness.py to itself (works under both __main__ and `import harness`)

BRIDGE_PORT = 8788  # ./harness serve's Anthropic/Responses bridge (setup/apiproxy.py)


def cmd_serve(a):
    """./harness serve [--export-env] [--port N]: the saved engine up and answering, then what other agents need: the engine's
    OpenAI-compatible URL (OpenCode, Aider, Continue), and in the foreground a bridge that speaks Anthropic Messages (Claude Code)
    and the Responses API (Codex CLI) on 127.0.0.1. Never installs; the engine keeps running after it exits."""
    p, eng = common.active() or {}, common.saved_engine()
    if not eng or not p.get("model"):
        sys.exit("not set up yet: run ./harness setup and pick no agent (or ./setup.sh --no-pi) to choose the engine and model. Nothing was started.")
    mid, ep = p["model"], common.custom_endpoint()
    # --export-env: stdout is for eval, progress goes to stderr. The scripts started below (update check, downloads) write to fd 1,
    # which redirect_stdout does not reach: fd 1 points at stderr too until the exports
    keep = os.dup(1) if a.export_env else None
    if keep is not None:
        sys.stdout.flush()
        os.dup2(2, 1)
    try:
        with contextlib.redirect_stdout(sys.stderr if a.export_env else sys.stdout):
            if not ep:
                running = {x["engine"]: x for x in _hw.detect()["engines"]}
                if eng not in running:
                    plan = _h.plan_start(eng, running, ask_start=False)
                    if plan is None or not _h.start_engine(eng, running, plan):
                        sys.exit(_h.not_answering(eng))
            ok, msg = benchmarks.live_reply(eng, mid)
            print(msg)
            if not ok:
                sys.exit(1)
    finally:
        if keep is not None:
            os.dup2(keep, 1)
            os.close(keep)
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
        ctx = int(ans) if ans.isdigit() else 32768 if not ans else 0
    if not ctx:
        print(f"  ! the context window is unknown; assuming 32768. Set it with --ctx N (or contextWindow for {mid} in models.json)")
        ctx = 32768
    inputs = mdl.get("architecture", {}).get("input_modalities") or ["text"]
    mj = os.path.join(common.AGENT, "models.json")
    sj = os.path.join(common.AGENT, "settings.json")
    # validate/read every file before the first write: a broken settings.json or profile must not leave models.json half-changed
    m = common.jget(mj, {})
    s = common.jget(sj, {})
    old_prof = common.active() or {}
    if os.path.exists(mj) and not os.path.exists(mj + ".pre-harness"):
        shutil.copy(mj, mj + ".pre-harness")
    if os.path.exists(sj) and not os.path.exists(sj + ".pre-harness"):
        shutil.copy(sj, sj + ".pre-harness")
    prov = entries.build_provider(url + "/v1", name, mid, ctx, inputs, common.PROFILES, name=f"{mid} ({name})")
    prov["apiKey"] = key or "dummy"  # pi sends this as the bearer token
    m.setdefault("providers", {})[name] = prov  # an explicit command replaces an earlier entry of the same name
    m["providers"].setdefault("llamacpp-tiny", entries.tiny_provider(common.PROFILES))
    common.jput(mj, m)
    if key:
        os.chmod(mj, 0o600)  # the key is a secret: owner only, like pi's auth.json
    s["defaultProvider"], s["defaultModel"] = name, mid
    comp = s.setdefault("compaction", {})
    comp.setdefault("enabled", True)  # the rule apply() and sync_ctx follow: off stays off, a /tune reserve that fits stays
    prof = {"engine": common.CUSTOM, "provider": name, "model": mid, "url": url, "npu": False,
            "npuUrl": "http://127.0.0.1:8731", "sidecarUrl": "http://127.0.0.1:8090"}
    # the reserve we wrote last is ours to move; the profile remembers it, so the next switch moves it again (apply() does the same)
    if _hw.reserve_is_ours(comp.get("reserveTokens"), ctx, old_prof.get("reserveTokens")):
        comp["reserveTokens"] = prof["reserveTokens"] = _hw.reserve_for(ctx)
    common.jput(sj, s)
    common.jput(os.path.join(common.AGENT, "harness-profile.json"), prof)
    print(f"  endpoint {url}/v1 -> pi provider '{name}', model {mid}, context {ctx}{', key saved in models.json' if key else ''}")
    if not _h.install_extensions(common.CUSTOM, verbose=False, show_ok=False, launch=False):
        print(f"! setup.sh reported problems (details: {common.SETUP_LOG})")
    ok, msg = benchmarks.live_reply(common.CUSTOM, mid, timeout=120)
    print(("  ✓ " if ok else "  ✗ ") + msg)
    if not ok:
        sys.exit(1)
    print("  ready: start pi in a project with ./start.sh (the sidecar and the NPU tools are not part of a custom endpoint)")


def redact(s):
    """A report is pasted into a public issue: the home folder becomes ~ and the user name goes."""
    home = os.path.expanduser("~")
    s = s.replace(home, "~") if len(home) > 1 else s
    user = os.environ.get("USER") or os.path.basename(home)
    return re.sub(rf"\b{re.escape(user)}\b", "<user>", s) if len(user) > 2 else s


def report_text(doctor=True):
    """What a bug report needs, as plain lines: versions, hardware, engine, model, context, measured speed, the doctor's failures.
    No prompts, no keys, no paths; the home folder and user name are redacted."""
    p = common.active() or {}
    eng = p.get("engine")
    hw, cap = _hw.hardware(), _hw.capacity()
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
         f"harness:  {common.run_out('git', '-C', common.REPO, 'describe', '--tags', '--always', '--dirty') or 'unknown (not a git checkout)'}",
         f"OS:       {platform.platform()} / python {platform.python_version()}",
         f"CPU:      {cpu or 'unknown'} ({hw['cpus']} threads)",
         f"RAM:      {hw['ram_gb']} GB",
         f"GPU:      {cap['gpu_name'] or hw['gpu']}, {cap['vram_gb']:g} GB VRAM, {cap['fast_gb']:g} GB GPU-addressable",
         f"NPU:      {'yes' if hw['npu'] else 'no'}    disk free: {cap['disk_free_gb']} GB",
         f"engine:   {eng or 'not set up'}{' ' + have if have else ''} ({where}); local engines answering: {', '.join(up) or 'none'}",
         f"model:    {p.get('model', '-')}    context: {ctx or 'unknown'}    weights: {common.weights_pref() if eng in common.WEIGHTS_ENGINES else '-'}",
         f"speed:    {tuned.get('prefill_tps', '?')} t/s prefill, {tuned.get('decode_tps', '?')} t/s decode on short code (./harness tune, a quick probe; ./harness bench for comparable numbers, {tuned.get('when', 'not measured')})",
         f"pi:       {common.run_out('pi', '--version') or 'not found'}"]
    if doctor:
        passed, bad = _h.run_doctor()
        L += [f"doctor:   {'all checks passed' if passed else str(len(bad) or 1) + ' problem(s)'}", *[f"            {b}" for b in bad]]
    s = "\n".join(L)
    return redact(s.replace(ep["url"], "<endpoint>") if ep else s)  # the doctor's ready check names the URL (a host, maybe a password)


def cmd_report(a):
    """Print a report to paste into a GitHub issue (.github/ISSUE_TEMPLATE/bug_report.yml asks for it)."""
    print(report_text(not a.no_doctor))
