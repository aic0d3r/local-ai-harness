"""Regression tests for setup/upkeep.py pruning: osmos symlink targets, halogen dirs, Strata models, CIRU DFlash2, Flash-Next sidecars."""
import os
import shutil
import subprocess
import sys
import tempfile

AGENT = tempfile.mkdtemp()
os.environ["PI_CODING_AGENT_DIR"] = AGENT
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "setup"))

import common  # noqa: E402
import hw as _hw  # noqa: E402
import upkeep  # noqa: E402

W = tempfile.mkdtemp()
real_env = {k: os.environ.get(k) for k in ("STRATA_DATA", "OSMOS_MODELS", "HALOGEN_MODELS")}
real_attrs = {
    "common": {n: getattr(common, n) for n in ("launcher_out", "halogen_ckpt", "halogen_models_dir", "saved_engine", "engine_model", "weights_pref", "sidecar_on")},
    "upkeep": {n: getattr(upkeep, n) for n in ("osmos_models_dir", "sidecar_ggufs", "prune_plans")},
    "hw": {n: getattr(_hw, n) for n in ("running_engines", "sidecar_up")},
}

try:
    hroot = os.path.join(W, "hmodels")
    oroot = os.path.join(W, "lmodels")
    ext_root = os.path.join(W, "external-drive")
    sroot = os.path.join(W, "strata")
    os.environ.update(STRATA_DATA=sroot, OSMOS_MODELS=oroot, HALOGEN_MODELS=hroot)

    # 1. osmos packs + shared/exclusive/external-drive symlink targets + orphan
    for rel, size in (
        ("lmodels/.hf/qwen4-repo/shard1.gguf", 5000),
        ("lmodels/.hf/ds-repo/engram.gguf", 8000),
        ("lmodels/.hf/ds-abl/patch.gguf", 2000),
        ("lmodels/.hf/orphan-repo/stale.bin", 3000),
        ("lmodels/derived/ds-A-00001.gguf", 4000),
        ("external-drive/hy4/part.gguf", 9000),
    ):
        fp = os.path.join(W, rel)
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        open(fp, "wb").write(b"x" * size)

    os.symlink(os.path.join(oroot, "derived/ds-A-00001.gguf"), os.path.join(oroot, "derived/ds-A2-00001.gguf"))
    os.symlink(os.path.join(ext_root, "hy4"), os.path.join(oroot, ".hf/hy4-ext"))

    for pack, links in (
        ("qwen4-q4", {"q.gguf": "../.hf/qwen4-repo/shard1.gguf"}),
        ("osmos-evo", {"a1.gguf": "../derived/ds-A2-00001.gguf", "engram.gguf": "../.hf/ds-repo/engram.gguf"}),
        ("osmos-evo-1017", {"a1.gguf": "../derived/ds-A2-00001.gguf", "engram.gguf": "../.hf/ds-repo/engram.gguf", "patch.gguf": "../.hf/ds-abl/patch.gguf"}),
        ("hy4-flash", {"h.gguf": "../.hf/hy4-ext/part.gguf"}),
    ):
        pdir = os.path.join(oroot, pack)
        os.makedirs(pdir, exist_ok=True)
        open(os.path.join(pdir, "osmos.json"), "w").write("{}")
        for name, target in links.items():
            os.symlink(target, os.path.join(pdir, name))

    # 2. halogen Qwen4 in hroot + Flash-Next & failed NPU dir in oroot + Flash-Next orphaned sidecars
    for rel, size in (
        ("hmodels/halogen-qwen4-35b-a3b-ht4/qwen4-35b-a3b-drafter-v2.hgn", 1000),
        ("lmodels/halogen-qwen3.8-flash-next/qwen38-flash-next-v2.hgn", 6000),
        ("lmodels/halogen-qwen3.8-flash-next/npu-0.22.2-failed/x.bin", 1500),
        ("lmodels/qwen38-flash-next/mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf", 1200),
        ("lmodels/qwen38-flash-next/mmproj-BF16.gguf", 700),
    ):
        fp = os.path.join(W, rel)
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        open(fp, "wb").write(b"x" * size)

    # 3. Strata models/ + CIRU Tess-4.5 + DFlash2 + MASTERCLASS
    for rel, size in (
        ("strata/Strata-data/models/qwen4-35b-a3b/w.bin", 2500),
        ("lmodels/Qwen4-35B-A3B-Ciru-MASTERCLASS/model.json", 100),
        ("lmodels/Tess-4.5-26B-A3B-CIRU-Halo-Agent-gfx1151/m.bin", 1800),
        ("lmodels/Inkling-2-Mini-DFlash2/d.bin", 400),
    ):
        fp = os.path.join(W, rel)
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        open(fp, "wb").write(b"x" * size)

    # Stubs
    cur_model = {"ciru": "qwen4-q4", "gufo": "qwen4-q4", "halogen": "qwen4-q4"}
    cur_pack = {"osmos": "osmos-evo-1017"}

    def fake_launcher(script, *args, **env):
        if "start-halogen.sh" in script:
            return os.path.join(hroot, "halogen-qwen4-35b-a3b-ht4/qwen4-35b-a3b-drafter-v2.hgn")
        if "start-ciru.sh" in script:
            fam = env.get("CIRU_FAMILY") or cur_model["ciru"]
            if fam == "tess-4.5":
                return os.path.join(oroot, "Tess-4.5-26B-A3B-CIRU-Halo-Agent-gfx1151/model.safetensors")
            if fam == "qwen4-q4":
                return os.path.join(oroot, "Qwen4-35B-A3B-Ciru-MASTERCLASS/model.json")
            return ""
        if "start-gufo-flashnext.sh" in script:
            fam = env.get("GUFO_FAMILY", "flash-next")
            if fam == "flash-next":
                return os.path.join(oroot, f"qwen38-flash-next/{env.get('GUFO_QUANT', 'UD-Q4_K_XL')}/a.gguf")
            return ""
        if "start-osmos.sh" in script:
            return cur_pack["osmos"]
        return ""

    common.launcher_out = fake_launcher
    common.halogen_ckpt = lambda: os.path.join(hroot, "halogen-qwen4-35b-a3b-ht4/qwen4-35b-a3b-drafter-v2.hgn")
    common.halogen_models_dir = lambda: hroot
    common.saved_engine = lambda: "ciru"
    common.engine_model = lambda e, pref=None: cur_model.get(e, "qwen4-q4")
    common.weights_pref = lambda: "stock"
    common.sidecar_on = lambda eng=None: False
    upkeep.osmos_models_dir = lambda: oroot
    upkeep.sidecar_ggufs = lambda: []
    _hw.running_engines = lambda: []
    _hw.sidecar_up = lambda: False

    # Case A: halogen NPU failed backup is detected even though halogen_ckpt points to Qwen4 drafter-v2
    real_tool = common.tool
    def fake_tool(name, *a, **k):
        if name == "docker":
            return subprocess.CompletedProcess((name, *a), 0, "id-now" if a[:2] == ("image", "inspect") else "", "")
        return real_tool(name, *a, **k)
    common.tool = fake_tool
    _, h_dirs = upkeep.prune_plan("halogen")
    assert h_dirs == [os.path.join(oroot, "halogen-qwen3.8-flash-next/npu-0.22.2-failed")], h_dirs

    # Case B: osmos active on osmos-evo-1017 -> osmos-evo must NOT count/delete shared derived or ds-repo targets!
    osmos_plan = {l: b for _, l, _, b, _ in upkeep.weight_plan(["osmos"], live={"osmos"})}
    assert "pack osmos-evo-1017" not in osmos_plan
    assert osmos_plan["pack osmos-evo"] < 4000  # only pack dir/symlinks, NOT the 4000+8000 shared targets
    assert "orphaned .hf/orphan-repo" in osmos_plan

    # Case C: CIRU active on qwen4-q4 -> Tess 4.5 and Inkling-2-Mini-DFlash2 are prunable; on tess-4.5 -> DFlash2 is kept
    ciru_q4 = {l for _, l, *_ in upkeep.weight_plan(["ciru"], live={"ciru"})}
    assert ciru_q4 == {"Tess 4.5 26B-A3B", "Inkling 2 Mini DFlash2 draft"}, ciru_q4
    cur_model["ciru"] = "tess-4.5"
    ciru_tess = {l for _, l, *_ in upkeep.weight_plan(["ciru"], live={"ciru"})}
    assert ciru_tess == {"Qwen4-35B-A3B Ciru MASTERCLASS"}, ciru_tess
    cur_model["ciru"] = "qwen4-q4"

    # Case D: halogen, gufo sidecars, strata models/, osmos packs + targets all appear when CIRU is live
    full_plan = {(e, l): b for e, l, _, b, _ in upkeep.weight_plan(upkeep.PRUNE_ENGINES, live={"ciru"})}
    assert ("halogen", "Qwen4-35B-A3B ht4 folder") in full_plan
    assert ("halogen", "Flash-Next folder (checkpoint, tokenizer, npu/)") in full_plan
    assert ("gufo", "Flash-Next mtp-Qwen3.8-Flash-Next-shared-Q8_0.gguf") in full_plan
    assert ("gufo", "Flash-Next mmproj-BF16.gguf") in full_plan
    assert ("strata", "model qwen4-35b-a3b") in full_plan
    # qwen4-q4 osmos pack includes its 5000B .hf/qwen4-repo/shard1.gguf target
    assert full_plan[("osmos", "pack qwen4-q4")] >= 5000
    # hy4-flash never counts external-drive target (9000B)
    assert full_plan[("osmos", "pack hy4-flash")] < 9000
    # Shared DeepSeek targets (4000 + 8000 = 12000) counted once across osmos-evo and osmos-evo-1017
    ds_sum = full_plan[("osmos", "pack osmos-evo")] + full_plan[("osmos", "pack osmos-evo-1017")]
    assert 14000 <= ds_sum < 20000, ds_sum

    # Case E: Deleting only osmos-evo interactively preserves shared targets needed by osmos-evo-1017
    import builtins, types
    upkeep.prune_plans = lambda engs: ({}, 0)
    real_stdin, real_fits, real_input = sys.stdin, upkeep.tui.fits, builtins.input
    sys.stdin, upkeep.tui.fits = types.SimpleNamespace(isatty=lambda: True), (lambda o: False)
    evo_idx = next(i + 1 for i, (_, l, *_) in enumerate(upkeep.weight_plan(["osmos"], live={"ciru"})) if l == "pack osmos-evo")
    answers = iter([str(evo_idx)])
    builtins.input = lambda prompt="": next(answers)
    try:
        upkeep.prune(["osmos"])
    finally:
        sys.stdin, upkeep.tui.fits, builtins.input = real_stdin, real_fits, real_input
    assert not os.path.exists(os.path.join(oroot, "osmos-evo"))
    assert os.path.exists(os.path.join(oroot, "osmos-evo-1017"))
    assert os.path.exists(os.path.join(oroot, ".hf/ds-repo/engram.gguf"))
    assert os.path.exists(os.path.join(oroot, "derived/ds-A-00001.gguf"))

    # Case F: Deleting the remaining osmos packs removes all shared/exclusive targets + orphan, leaving external drive untouched
    upkeep.prune(["osmos"], yes=True)
    assert not os.path.exists(os.path.join(oroot, ".hf/qwen4-repo"))
    assert not os.path.exists(os.path.join(oroot, ".hf/ds-repo"))
    assert not os.path.exists(os.path.join(oroot, ".hf/orphan-repo"))
    assert not os.path.exists(os.path.join(oroot, "derived/ds-A-00001.gguf"))
    assert os.path.exists(os.path.join(ext_root, "hy4/part.gguf"))

    print("ok: test_upkeep_prune passed!")
finally:
    for n, f in real_attrs["common"].items():
        setattr(common, n, f)
    for n, f in real_attrs["upkeep"].items():
        setattr(upkeep, n, f)
    for n, f in real_attrs["hw"].items():
        setattr(_hw, n, f)
    for k, v in real_env.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    shutil.rmtree(W, ignore_errors=True)
    shutil.rmtree(AGENT, ignore_errors=True)
