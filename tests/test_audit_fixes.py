"""Regression tests for audit fixes and previously untested risky scripts:
uninstall.sh sandbox isolation, ciru-abliterate.py binary patching, config_menu.py CIRU presets,
multi-model halogen prune, bench --share mtp, --no-pi npu, and adopt.py apiKey refresh."""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import types

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENT = tempfile.mkdtemp()
os.environ["PI_CODING_AGENT_DIR"] = AGENT
sys.path.insert(0, os.path.join(REPO, "setup"))

import adopt  # noqa: E402
import benchmarks  # noqa: E402
import common  # noqa: E402
import config_menu  # noqa: E402
import harness as _h  # noqa: E402
import hw as _hw  # noqa: E402
import tui  # noqa: E402
import upkeep  # noqa: E402

TMP = tempfile.mkdtemp()

try:
    # 1. uninstall.sh: PI_CODING_AGENT_DIR sandbox leaves real HOME systemd units & templates untouched,
    #    and cleans all repo templates/*.md + harness-star state inside the sandbox.
    fake_home = os.path.join(TMP, "home")
    sandbox_ag = os.path.join(TMP, "sandbox-agent")
    os.makedirs(os.path.join(fake_home, ".config", "systemd", "user"), exist_ok=True)
    os.makedirs(os.path.join(fake_home, ".pi", "templates"), exist_ok=True)
    os.makedirs(os.path.join(sandbox_ag, "prompts"), exist_ok=True)
    real_unit = os.path.join(fake_home, ".config", "systemd", "user", "ling-tiny.service")
    real_tpl = os.path.join(fake_home, ".pi", "templates", "gauntlet.md")
    open(real_unit, "w").write("[Unit]\nDescription=keep\n")
    open(real_tpl, "w").write("keep me\n")
    for name in ("gauntlet.md", "speedtest.md", "grill-me.md", "plan.md"):
        open(os.path.join(sandbox_ag, "prompts", name), "w").write("x\n")
    for st in ("harness-star", "harness-star-sessions"):
        open(os.path.join(sandbox_ag, st), "w").write("1\n")
    open(os.path.join(sandbox_ag, "settings.json"), "w").write("{}\n")
    open(os.path.join(sandbox_ag, "models.json"), "w").write("{}\n")

    env = {k: v for k, v in os.environ.items() if k not in ("PI_HOME", "PI_CODING_AGENT_DIR")}
    env.update(HOME=fake_home, PI_CODING_AGENT_DIR=sandbox_ag)
    p = subprocess.run(["bash", os.path.join(REPO, "scripts", "uninstall.sh"), "--yes"], env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert os.path.exists(real_unit), "PI_CODING_AGENT_DIR sandbox deleted host systemd unit"
    assert os.path.exists(real_tpl), "PI_CODING_AGENT_DIR sandbox deleted host ~/.pi/templates file"
    for name in ("gauntlet.md", "speedtest.md", "grill-me.md", "plan.md"):
        assert not os.path.exists(os.path.join(sandbox_ag, "prompts", name)), f"left template {name}"
    for st in ("harness-star", "harness-star-sessions"):
        assert not os.path.exists(os.path.join(sandbox_ag, st)), f"left state {st}"

    # 1b. the documented ./setup.sh --uninstall on a normal install: the real unit goes (setup.sh used to export PI_CODING_AGENT_DIR
    #     first, which uninstall.sh reads as the sandbox above), and every saved answer with it
    norm_home, norm_bin = os.path.join(TMP, "norm"), os.path.join(TMP, "norm-bin")
    norm_ag, unit_dir = os.path.join(norm_home, ".pi", "agent"), os.path.join(norm_home, ".config", "systemd", "user")
    for d in (norm_ag, unit_dir, norm_bin):
        os.makedirs(d)
    open(os.path.join(norm_bin, "systemctl"), "w").write("#!/bin/sh\nexit 0\n")
    os.chmod(os.path.join(norm_bin, "systemctl"), 0o755)
    open(os.path.join(unit_dir, "ling-tiny.service"), "w").write("[Unit]\n")
    open(os.path.join(norm_ag, "harness-maya-size"), "w").write("m\n")
    env = {k: v for k, v in os.environ.items() if k not in ("PI_HOME", "PI_CODING_AGENT_DIR")}
    env.update(HOME=norm_home, UNINSTALL_YES="1", PATH=norm_bin + ":" + os.environ["PATH"])
    p = subprocess.run(["bash", os.path.join(REPO, "setup.sh"), "--uninstall"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert p.returncode == 0, p.stdout + p.stderr
    assert not os.listdir(unit_dir), "setup.sh --uninstall left ling-tiny.service"
    assert not os.path.exists(os.path.join(norm_ag, "harness-maya-size"))

    # 1c. configs linked from a dotfiles repo: uninstall writes and deletes through the links, so the backup holds the content and the
    #     printed restore command brings it back. A dangling link elsewhere does not block it; your own linked files stay out of it
    link_home, link_ag, dot = (os.path.join(TMP, n) for n in ("link-home", "link-agent", "dotfiles"))
    theme = open(os.path.join(REPO, "config", "themes", "opencode.json")).read()
    files = {"settings.json": '{"defaultThinkingLevel": "medium", "mine": 1}\n', "models.json": '{"providers": {"halogen": {}}}\n',
             "mcp.json": '{"mcpServers": {}}\n', "extensions/taint-gate.ts": "// edited\n", "extensions/subagent/index.ts": "// sub\n",
             "extensions/optional/x.ts": "// opt\n", "extensions/mine.ts": "// my own\n", "prompts/plan.md": "my plan\n",
             "themes/opencode.json": theme}
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(dot, rel)), exist_ok=True)
        open(os.path.join(dot, rel), "w").write(text)
    os.makedirs(os.path.join(link_ag, "skills"))
    os.makedirs(link_home)
    os.symlink("/nowhere/at/all", os.path.join(link_ag, "skills", "gone"))
    linked = ("settings.json", "models.json", "mcp.json", "extensions", "prompts", "themes")
    for n in linked:
        os.symlink(os.path.join(dot, n), os.path.join(link_ag, n))
    env = {k: v for k, v in os.environ.items() if k not in ("PI_HOME", "PI_CODING_AGENT_DIR")}
    env.update(HOME=link_home, PI_CODING_AGENT_DIR=link_ag)
    p = subprocess.run(["bash", os.path.join(REPO, "scripts", "uninstall.sh"), "--yes"], env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "defaultThinkingLevel" not in open(os.path.join(dot, "settings.json")).read()  # written through the link
    assert not os.path.exists(os.path.join(dot, "extensions", "taint-gate.ts"))  # deleted through the link
    [backup] = [os.path.join(link_home, f) for f in os.listdir(link_home) if f.endswith(".tar.gz")]
    members = subprocess.run(["tar", "tzf", backup], capture_output=True, text=True).stdout.split()
    assert not any("mine.ts" in m for m in members), members
    flags, into = re.search(r"restore: tar xzf it with (.*?)-C (\S+?)\)", p.stdout).groups()
    subprocess.run(["tar", "xzf", backup, *flags.split(), "-C", into], check=True)
    for rel, text in files.items():
        assert os.path.isfile(os.path.join(dot, rel)) and open(os.path.join(dot, rel)).read() == text, f"not restored: {rel}"
    assert all(os.path.islink(os.path.join(link_ag, n)) for n in linked)

    # 2. ciru-abliterate.py: rejects bad stock/tensor hashes and patches synthetic safetensors atomically
    spec = importlib.util.spec_from_file_location("ciru_abliterate", os.path.join(REPO, "scripts", "ciru-abliterate.py"))
    ca = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ca)

    stock_dir = os.path.join(TMP, "ciru-stock")
    dst_dir = os.path.join(TMP, "ciru-abl")
    os.makedirs(stock_dir)
    orig_bytes = b"\x00\x01\x02\x03\x04\x05\x06\x07"
    new_bytes = b"\x10\x11\x12\x13\x14\x15\x16\x17"
    header = json.dumps({"model.llm.layers.4.attn.wo_ud.weight": {"dtype": "BF16", "shape": [2304, 3072], "data_offsets": [0, len(orig_bytes)]}}).encode()
    stock_raw = struct.pack("<Q", len(header)) + header + orig_bytes
    patched_raw = struct.pack("<Q", len(header)) + header + new_bytes
    stock_path = os.path.join(stock_dir, ca.ST)
    open(stock_path, "wb").write(stock_raw)
    open(os.path.join(stock_dir, "config.json"), "w").write('{"ok": true}\n')
    open(os.path.join(stock_dir, "WEIGHTS.sha256"), "w").write(f"{hashlib.sha256(stock_raw).hexdigest()}  {ca.ST}\n")

    ca.NBYTES = len(orig_bytes)
    ca.STOCK_SHA = "0" * 64
    ca.OUT_SHA = hashlib.sha256(patched_raw).hexdigest()
    ca.PINS = {4: (0, hashlib.sha256(new_bytes).hexdigest())}
    ca.fetch = lambda off, n: new_bytes
    try:
        ca.main(stock_dir, dst_dir)
        assert False, "should reject mismatched stock sha256"
    except SystemExit as e:
        assert e.code == 1 and not os.path.exists(dst_dir)

    ca.STOCK_SHA = hashlib.sha256(stock_raw).hexdigest()
    ca.fetch = lambda off, n: b"\xff" * len(new_bytes)
    try:
        ca.main(stock_dir, dst_dir)
        assert False, "should reject mismatched tensor sha256"
    except SystemExit as e:
        assert e.code == 1 and not os.path.exists(dst_dir)

    ca.fetch = lambda off, n: new_bytes
    ca.main(stock_dir, dst_dir)
    assert open(os.path.join(dst_dir, ca.ST), "rb").read() == patched_raw
    assert open(os.path.join(dst_dir, "config.json")).read() == '{"ok": true}\n'
    assert hashlib.sha256(patched_raw).hexdigest() in open(os.path.join(dst_dir, "WEIGHTS.sha256")).read()
    assert json.load(open(os.path.join(dst_dir, "ABLITERATED.json")))["sha256"] == ca.OUT_SHA

    # 3. config_menu.py: long-1m appears on a 124 GB BIOS-carve-out APU (ram_gb=30, mem_gb=124) and stays hidden on 64 GB
    common.jput(os.path.join(AGENT, "harness-profile.json"), {"engine": "ciru", "provider": "ciru", "model": "Qwen4-35B-A3B-Ciru-MASTERCLASS"})
    open(common.MODEL_FILE, "w").write("qwen4-q4\n")
    real_hw, real_choose, real_detect = _hw.hardware, tui.choose, _hw.detect
    try:
        _hw.detect = lambda: {"hardware": _hw.hardware(), "engines": [], "docker": True, "pi": True}
        for mem, want_1m in ((124, True), (64, False)):
            _hw.hardware = lambda m=mem: {"cpus": 16, "ram_gb": 30 if m == 124 else m, "mem_gb": m, "gpu": "amd", "npu": False}
            seen_opts = []
            step = [0]

            def fake_choose(title, opts, *a, **kw):
                step[0] += 1
                if step[0] == 1:
                    return next(o for o in opts if o.lstrip().startswith("preset"))
                if step[0] == 2:
                    seen_opts.extend(opts)
                    return tui.BACK
                return "done"

            tui.choose = fake_choose
            config_menu._config_menu()
            has_1m = any(o.startswith("long-1m") for o in seen_opts)
            assert has_1m is want_1m, (mem, seen_opts)
    finally:
        _hw.hardware, tui.choose, _hw.detect = real_hw, real_choose, real_detect

    # 4. upkeep.prune_plan("halogen"): keeps both Flash-Next & Qwen4 active images and both digest rollbacks
    real_em, real_hasw, real_lo, real_tool, real_rb = common.engine_model, _hw.has_weights, common.launcher_out, common.tool, upkeep.rollback_pins
    try:
        common.engine_model = lambda eng, pref=None: "qwen38-flash-next"
        _hw.has_weights = lambda eng, m: eng == "halogen" and m in ("qwen38-flash-next", "qwen4-q4")
        fn_img = "ghcr.io/peonist-ai/halogen-flash-server:0.21.0@sha256:fn_now"
        q4_img = "ghcr.io/peonist-ai/halogen-flash-server:0.22.4@sha256:q4_now"
        common.launcher_out = lambda lf, *a, **env: q4_img if env.get("HALOGEN_FAMILY") == "qwen4-q4" else fn_img
        upkeep.rollback_pins = lambda eng: {
            "HALOGEN_IMAGE_DIGEST": ("sha256:fn_now", "sha256:fn_prev", ""),
            "HALOGEN_QWEN4_DIGEST": ("sha256:q4_now", "sha256:q4_prev", ""),
        }
        id_map = {
            fn_img: "id_fn_now",
            q4_img: "id_q4_now",
            "ghcr.io/peonist-ai/halogen-flash-server@sha256:fn_prev": "id_fn_prev",
            "ghcr.io/peonist-ai/halogen-flash-server@sha256:q4_prev": "id_q4_prev",
        }

        def fake_docker(name, *a, **k):
            if a[:3] == ("image", "inspect", "-f") and a[3] == "{{.Id}}":
                return types.SimpleNamespace(returncode=0, stdout=id_map.get(a[4], ""))
            if a[:3] == ("images", "--no-trunc", "-q"):
                return types.SimpleNamespace(returncode=0, stdout="\n".join(["id_fn_now", "id_q4_now", "id_fn_prev", "id_q4_prev", "id_stale"]))
            return types.SimpleNamespace(returncode=0, stdout="0.17.0|1000")

        common.tool = fake_docker
        imgs, _ = upkeep.prune_plan("halogen")
        assert [i[0] for i in imgs] == ["id_stale"], imgs
    finally:
        common.engine_model, _hw.has_weights, common.launcher_out, common.tool, upkeep.rollback_pins = real_em, real_hasw, real_lo, real_tool, real_rb

    # 5. benchmarks.cmd_share includes mtp for Qwen4 (matching share_measure)
    common.jput(os.path.join(AGENT, "harness-profile.json"), {"engine": "gufo", "provider": "gufo", "model": "qwen4-35b"})
    real_sm, real_sb, real_mtp, real_fp, real_ask, real_b = _hw.served_models, benchmarks.share_bench, _hw.mtp_head, benchmarks.fingerprint, benchmarks.ask_post, benchmarks.budget
    try:
        _hw.served_models = lambda port, eng=None, **kw: ["qwen4-35b"]
        benchmarks.budget = lambda eng, mid: (262144, 16384)
        benchmarks.share_bench = lambda base, key, mid, ctx: {
            "when": "2026-12-14", "protocol": "share-v1", "quant": "UD-Q4_K_XL", "shared": False, "prompt_tokens": 2000, "depth": 2048,
            "decode": 80.0, "decode_at_depth": 78.0, "decode_prose": 75.0, "prefill": 1200.0, "ttft_ms": 1500.0,
            "runs": {"decode": [80.0], "prefill": [1200.0]}, "status": "ok",
        }
        _hw.mtp_head = lambda eng, mid: "12-07"
        benchmarks.fingerprint = lambda: {"gpu": "Strix Halo", "memory": "128 GB unified", "cpu": "Ryzen AI Max", "ram": "128 GB", "os": "Linux", "power": "120W"}
        captured = {}
        benchmarks.ask_post = lambda payload, row: captured.update(payload=payload) or False
        benchmarks.cmd_share(types.SimpleNamespace(url=None, key=None, model=None))
        assert captured["payload"].get("mtp") == "12-07", captured["payload"]
    finally:
        _hw.served_models, benchmarks.share_bench, _hw.mtp_head, benchmarks.fingerprint, benchmarks.ask_post, benchmarks.budget = real_sm, real_sb, real_mtp, real_fp, real_ask, real_b

    # 6. harness.finish() with --no-pi sets npu=False for halogen Qwen4
    real_nopi, real_ver = common.no_pi, _h.verified
    try:
        common.no_pi = lambda: True
        _h.verified = lambda eng: True
        open(common.MODEL_FILE, "w").write("qwen4-q4\n")
        _h.finish("halogen", "halogen-qwen4", True, launch=False)
        prof = common.jget(os.path.join(AGENT, "harness-profile.json"), {})
        assert prof.get("npu") is False, prof
    finally:
        common.no_pi, _h.verified = real_nopi, real_ver

    # 7. adopt.provider refreshes apiKey on existing strata provider when key is non-empty
    import io, urllib.request
    real_open, real_skey = urllib.request.urlopen, common.strata_key
    try:
        urllib.request.urlopen = lambda req, timeout=3: io.BytesIO(b'{"data":[{"id":"m1","context_length":65536}]}')
        common.jput(os.path.join(AGENT, "models.json"), {"providers": {"strata": {"baseUrl": "http://127.0.0.1:8080/v1", "apiKey": "old-key", "models": [{"id": "m1"}]}}})
        common.strata_key = lambda: "new-key"
        assert adopt.provider("http://127.0.0.1:8080", "strata") is True
        assert common.jget(os.path.join(AGENT, "models.json"))["providers"]["strata"]["apiKey"] == "new-key"
    finally:
        urllib.request.urlopen, common.strata_key = real_open, real_skey

    # 8. free_gb resolves a single-component relative path that does not exist yet
    assert common.free_gb("relative-models-dir-not-there") > 0

    # 9. Qwen4 abliterated plans run the stock install before the abliterated download
    calls = []
    real_run = _h.subprocess.run
    try:
        _h.subprocess.run = lambda cmd, *a, **k: calls.append(cmd) or types.SimpleNamespace(returncode=0)
        plan = {"stop": [], "download": False, "weights": "gufo", "weights_gb": 25, "halogen_flint": True}
        assert _h.prepare_start(plan, {}) is True
    finally:
        _h.subprocess.run = real_run
    stock_i = next(i for i, c in enumerate(calls) if "start-halogen.sh" in str(c))
    abl_i = next(i for i, c in enumerate(calls) if "download-abliterated.sh" in str(c))
    assert stock_i < abl_i, calls

    # 9b. has_weights honors OSMOS_MODELS for osmos packs on another disk
    old_om = os.environ.get("OSMOS_MODELS")
    try:
        od = os.path.join(TMP, "osmos-custom")
        os.makedirs(os.path.join(od, "osmos-evo-1214-s"))
        open(os.path.join(od, "osmos-evo-1214-s", "osmos.json"), "w").write("{}")
        os.environ["OSMOS_MODELS"] = od
        assert _hw.has_weights("osmos", "deepseek-1214-s")
    finally:
        if old_om is None: os.environ.pop("OSMOS_MODELS", None)
        else: os.environ["OSMOS_MODELS"] = old_om

    # 10. model-info prints maya_opts (list of dicts) instead of crashing
    r = subprocess.run([sys.executable, os.path.join(REPO, "setup", "harness.py"), "model-info", "glm-5.3-flash", "maya_opts"],
                       capture_output=True, text=True, env={**os.environ, "PI_CODING_AGENT_DIR": AGENT})
    assert r.returncode == 0 and json.loads(r.stdout)[0]["id"] == "glm-maya-xs", (r.returncode, r.stdout, r.stderr)

    # 11. harness-events tolerates a truncated last session line and an empty session file
    sfile, efile = os.path.join(TMP, "s.jsonl"), os.path.join(TMP, "e.jsonl")
    open(sfile, "w").write('{"timestamp":"2026-01-01T00:00:00Z","cwd":"/r","id":"x"}\n{"timestamp":"2026-01')
    open(efile, "w").close()
    p = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "harness-events.py"), sfile, efile], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    open(sfile, "w").close()
    p = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "harness-events.py"), sfile, efile], capture_output=True, text=True)
    assert p.returncode == 1 and "Traceback" not in p.stderr, p.stderr

    print("ok: test_audit_fixes passed!")
finally:
    shutil.rmtree(AGENT, ignore_errors=True)
    shutil.rmtree(TMP, ignore_errors=True)
