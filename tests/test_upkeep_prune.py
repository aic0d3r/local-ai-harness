"""Regression tests for setup/upkeep.py pruning: osmos symlink targets, halogen dirs, Strata models, CIRU DFlash2, Flash-Next sidecars."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

AGENT = tempfile.mkdtemp()
os.environ["PI_CODING_AGENT_DIR"] = AGENT
os.environ.pop("NO_COLOR", None)  # the colour grading below is what is under test
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "setup"))

import common  # noqa: E402
import hw as _hw  # noqa: E402
import upkeep  # noqa: E402

W = tempfile.mkdtemp()
real_env = {k: os.environ.get(k) for k in ("STRATA_DATA", "OSMOS_MODELS", "HALOGEN_MODELS")}
real_attrs = {
    "common": {n: getattr(common, n) for n in ("tool", "launcher_out", "halogen_ckpt", "halogen_models_dir", "saved_engine", "engine_model", "weights_pref", "sidecar_on")},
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
        ("lmodels/engram/ds-1214-5of5.gguf", 6000),
        ("lmodels/engram/stale-6of6.gguf", 2500),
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
        ("osmos-evo-1214-s", {"engram.gguf": "../engram/ds-1214-5of5.gguf"}),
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
        ("lmodels/halogen-qwen3.8-flash-next/npu/x.bin", 2000),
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
    cur_weights = {"ciru": "stock"}
    maya_dir = os.path.join(W, "maya")

    def fake_launcher(script, *args, **env):
        if "start-halogen.sh" in script:
            return os.path.join(hroot, "halogen-qwen4-35b-a3b-ht4/qwen4-35b-a3b-drafter-v2.hgn")
        if "start-ciru.sh" in script:
            fam = env.get("CIRU_FAMILY") or cur_model["ciru"]
            if fam == "tess-4.5":
                return os.path.join(oroot, "Tess-4.5-26B-A3B-CIRU-Halo-Agent-gfx1151/model.safetensors")
            if fam == "qwen4-q4":
                return os.path.join(oroot, "Qwen4-35B-A3B-Ciru-MASTERCLASS/model.json")
            if fam == "inkling2-mini":  # start-ciru.sh: abliterated serves the -abliterated copy, and still checks the stock folder
                abl = (env.get("CIRU_WEIGHTS") or cur_weights["ciru"]) == "abliterated"
                return os.path.join(oroot, f"Inkling-2-Mini-CIRU-Halo-Agent-gfx1151{'-abliterated' * abl}/model-00001-of-00001.safetensors")
            return ""
        if "start-gufo-flashnext.sh" in script:
            fam = env.get("GUFO_FAMILY", "flash-next")
            if fam == "flash-next":
                return os.path.join(oroot, f"qwen38-flash-next/{env.get('GUFO_QUANT', 'UD-Q4_K_XL')}/a.gguf")
            return ""
        if "start-osmos.sh" in script:
            return cur_pack["osmos"]
        if "start-maya.sh" in script and os.path.isdir(maya_dir):
            return maya_dir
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
    # mid-upgrade the pin is still the old tag: its NPU copy (and the half-copied .part) is the rollback, not an old backup
    cur = re.search(r"^DEFAULT_TAG=([0-9.a-z]+)", open(os.path.join(common.REPO, "server", "start-halogen.sh")).read(), re.M).group(1)
    staged = [os.path.join(oroot, f"halogen-qwen3.8-flash-next/npu-{cur}-{s}") for s in ("backup", "backup.part")]
    for d in staged:
        os.makedirs(d)
    assert upkeep.prune_plan("halogen")[1] == h_dirs, upkeep.prune_plan("halogen")[1]
    for d in staged:
        os.rmdir(d)

    # Case B: osmos active on osmos-evo-1017 -> osmos-evo must NOT count/delete shared derived or ds-repo targets!
    osmos_plan = {l: b for _, l, _, b, _ in upkeep.weight_plan(["osmos"], live={"osmos"})}
    assert "pack osmos-evo-1017" not in osmos_plan
    assert osmos_plan["pack osmos-evo"] < 4000  # only pack dir/symlinks, NOT the 4000+8000 shared targets
    assert "orphaned .hf/orphan-repo" in osmos_plan
    assert "orphaned engram/stale-6of6.gguf" in osmos_plan
    assert osmos_plan["pack osmos-evo-1214-s"] >= 6000  # counts its engram/ copy target

    # Case C: CIRU active on qwen4-q4 -> Tess 4.5 and Inkling-2-Mini-DFlash2 are prunable; on tess-4.5 -> DFlash2 is kept
    ciru_q4 = {l for _, l, *_ in upkeep.weight_plan(["ciru"], live={"ciru"})}
    assert ciru_q4 == {"Tess 4.5 26B-A3B", "Inkling 2 Mini DFlash2 draft"}, ciru_q4
    cur_model["ciru"] = "tess-4.5"
    ciru_tess = {l for _, l, *_ in upkeep.weight_plan(["ciru"], live={"ciru"})}
    assert ciru_tess == {"Qwen4-35B-A3B Ciru MASTERCLASS"}, ciru_tess
    # abliterated Inkling: the stock folder it was patched from stays (start-ciru.sh checks it), with the draft
    ink = [os.path.join(oroot, f"Inkling-2-Mini-CIRU-Halo-Agent-gfx1151{s}") for s in ("", "-abliterated")]
    for d in ink:
        os.makedirs(d)
        open(os.path.join(d, "model-00001-of-00001.safetensors"), "wb").write(b"x" * 300)
    cur_model["ciru"], cur_weights["ciru"] = "inkling2-mini", "abliterated"
    ciru_abl = {l for _, l, *_ in upkeep.weight_plan(["ciru"], live={"ciru"})}
    assert ciru_abl == {"Tess 4.5 26B-A3B", "Qwen4-35B-A3B Ciru MASTERCLASS"}, ciru_abl
    for d in ink:
        shutil.rmtree(d)
    cur_model["ciru"], cur_weights["ciru"] = "qwen4-q4", "stock"

    # a Maya models dir that is a shared models folder (MAYA_MODELS_DIR=~/models): none of its folders become Maya's to delete
    os.makedirs(maya_dir)
    open(os.path.join(maya_dir, "maya.py"), "w").write("")
    json.dump({"installer": {"models_dir": oroot}, "args": []}, open(os.path.join(maya_dir, "maya-x.json"), "w"))
    assert upkeep.maya_model_dirs() == ([], []), upkeep.maya_model_dirs()
    shutil.rmtree(maya_dir)

    # Case D: halogen (weights + NPU separate), gufo sidecars, strata models/, osmos packs + targets all appear when CIRU is live
    full_plan = {(e, l): b for e, l, _, b, _ in upkeep.weight_plan(upkeep.PRUNE_ENGINES, live={"ciru"})}
    assert ("halogen", "Qwen4-35B-A3B ht4") in full_plan
    assert ("halogen", "Flash-Next weights") in full_plan
    assert ("halogen", "Flash-Next NPU") in full_plan
    assert full_plan[("halogen", "Flash-Next NPU")] >= 2000
    assert full_plan[("halogen", "Flash-Next weights")] < 10000  # excludes Flash-Next NPU (2000B)
    assert ("gufo", "Flash-Next MTP") in full_plan
    assert ("gufo", "Flash-Next mmproj") in full_plan
    assert ("strata", "model qwen4-35b-a3b") in full_plan
    # qwen4-q4 osmos pack includes its 5000B .hf/qwen4-repo/shard1.gguf target
    assert full_plan[("osmos", "pack qwen4-q4")] >= 5000
    # hy4-flash never counts external-drive target (9000B)
    assert full_plan[("osmos", "pack hy4-flash")] < 9000
    # Shared DeepSeek targets (4000 + 8000 = 12000) counted once across osmos-evo and osmos-evo-1017
    ds_sum = full_plan[("osmos", "pack osmos-evo")] + full_plan[("osmos", "pack osmos-evo-1017")]
    assert 14000 <= ds_sum < 20000, ds_sum

    # Case E: Deleting only osmos-evo interactively preserves shared targets needed by osmos-evo-1017;
    # also verify menu is sorted largest-first and color-grades size tags by 4-tier heat scale on a TTY.
    import types
    upkeep.prune_plans = lambda engs: ({}, 0)
    real_stdin, real_stdout, real_pick = sys.stdin, sys.stdout, upkeep.tui.pick_rows
    seen_menu = []
    def fake_pick(q, menu, **_):
        seen_menu.extend(menu)
        return [m for m in menu if "pack osmos-evo " in m]
    sys.stdin = types.SimpleNamespace(isatty=lambda: True)
    upkeep.tui.pick_rows = fake_pick
    asked, real_yn = [], upkeep.tui.ask_yn
    upkeep.tui.ask_yn = lambda q, default=False, notes=(): (asked.append((q, default, notes)), True)[1]
    try:
        upkeep.prune(["osmos"])
    finally:
        sys.stdin, upkeep.tui.pick_rows, upkeep.tui.ask_yn = real_stdin, real_pick, real_yn
    assert len(asked) == 1 and asked[0][0].startswith("Delete 1 item, ") and asked[0][1] is False and "free" in asked[0][2][0], asked
    assert not os.path.exists(os.path.join(oroot, "osmos-evo"))
    assert os.path.exists(os.path.join(oroot, "osmos-evo-1017"))
    assert os.path.exists(os.path.join(oroot, ".hf/ds-repo/engram.gguf"))
    assert os.path.exists(os.path.join(oroot, "derived/ds-A-00001.gguf"))
    # Verify largest-first ordering + 4-tier color grading (red >=100G, yellow 20-100G, normal 5-20G, dim <5G)
    real_wp = upkeep.weight_plan
    graded = []
    upkeep.weight_plan = lambda engs, live=None: [
        ("gufo", "tiny", "/tmp/t", 2 * 10**9, ("gufo",)),
        ("osmos", "huge", "/tmp/h", 150 * 10**9, ("osmos",)),
        ("ciru", "mid", "/tmp/m", 10 * 10**9, ("ciru",)),
        ("halogen", "big", "/tmp/b", 40 * 10**9, ("halogen",)),
    ]
    sys.stdin = types.SimpleNamespace(isatty=lambda: True)
    sys.stdout = types.SimpleNamespace(isatty=lambda: True, write=lambda s: None, flush=lambda: None)
    upkeep.tui.pick_rows = lambda q, menu, **_: (graded.extend(menu), [])[1]
    try:
        upkeep.prune(["gufo", "osmos", "ciru", "halogen"])
    finally:
        sys.stdin, sys.stdout, upkeep.tui.pick_rows, upkeep.weight_plan = real_stdin, real_stdout, real_pick, real_wp
    assert graded[0].startswith("everything \033[1;31m(202.0 GB)\033[0m"), graded
    assert graded[1] == "osmos: huge \033[1;31m(150.0 GB)\033[0m", graded[1]
    assert graded[2] == "halogen: big \033[33m(40.0 GB)\033[0m", graded[2]
    assert graded[3] == "CIRU: mid (10.0 GB)", graded[3]
    assert graded[4] == "gufo: tiny \033[2m(2.0 GB)\033[0m", graded[4]

    # Case F: Deleting the remaining osmos packs removes all shared/exclusive targets + orphan, leaving external drive untouched
    upkeep.prune(["osmos"], yes=True)
    assert not os.path.exists(os.path.join(oroot, ".hf/qwen4-repo"))
    assert not os.path.exists(os.path.join(oroot, ".hf/ds-repo"))
    assert not os.path.exists(os.path.join(oroot, ".hf/orphan-repo"))
    assert not os.path.exists(os.path.join(oroot, "derived/ds-A-00001.gguf"))
    assert not os.path.exists(os.path.join(oroot, "engram/ds-1214-5of5.gguf"))
    assert not os.path.exists(os.path.join(oroot, "engram/stale-6of6.gguf"))
    assert os.path.exists(os.path.join(ext_root, "hy4/part.gguf"))

    # Case G: _docker_rm_strata rejects paths outside strata_data_dir() and deletes inside ones via docker run
    docker_calls = []
    real_tool = common.tool
    def fake_tool(*args, **kw):
        docker_calls.append(args)
        if args[:3] == ("docker", "images", "-q"):
            return types.SimpleNamespace(stdout="abc123\n", stderr="", returncode=0)
        if args[:2] == ("docker", "run"):
            shutil.rmtree(os.path.join(sroot, "Strata-data/models/qwen4-35b-a3b"), ignore_errors=True)
            return types.SimpleNamespace(stdout="", stderr="", returncode=0)
        return real_tool(*args, **kw)
    common.tool = fake_tool
    try:
        assert upkeep._docker_rm_strata(W) is False and not docker_calls
        assert upkeep._docker_rm_strata(sroot) is False and not docker_calls
        target = os.path.join(sroot, "Strata-data/models/qwen4-35b-a3b")
        assert upkeep._docker_rm_strata(target) is True
        assert not os.path.exists(target)
        assert any(c[:6] == ("docker", "run", "--rm", "--user", "0:0", "--entrypoint") and c[-1] == "/target/qwen4-35b-a3b" for c in docker_calls), docker_calls
    finally:
        common.tool = real_tool

    # (Case G leaves Case A's docker stub calling itself; from here: no docker, everything else real)
    common.tool = lambda name, *a, **k: subprocess.CompletedProcess((name, *a), 0, "", "") if name == "docker" else real_attrs["common"]["tool"](name, *a, **k)

    # Case H: HALOGEN_MODELS=/big/models/ (trailing slash): the launcher answers with '//'; weights in use are still in use
    hs = os.path.join(W, "slash")
    ht4 = os.path.join(hs, "halogen-qwen4-35b-a3b-ht4")
    os.makedirs(ht4)
    open(os.path.join(ht4, "m.hgn"), "wb").write(b"x")
    common.halogen_models_dir = lambda: hs + "/"
    common.halogen_ckpt = lambda: f"{hs}//halogen-qwen4-35b-a3b-ht4/m.hgn"
    common.launcher_out = lambda script, *a, **e: common.halogen_ckpt() if "start-halogen" in script else fake_launcher(script, *a, **e)
    offered = lambda engine: [x[2] for x in upkeep.weight_plan(["halogen"], live={engine})]
    assert ht4 not in offered("halogen"), offered("halogen")
    assert ht4 in offered("ciru"), offered("ciru")
    common.halogen_models_dir, common.halogen_ckpt = lambda: hroot, lambda: ""

    # Case I: your own HF cache snapshot is links into blobs/ that other tools read: never a weight set
    snap = os.path.join(W, "hub/models--org--name/snapshots/abc123")
    os.makedirs(snap)
    open(os.path.join(W, "blob"), "wb").write(b"x")
    os.symlink(os.path.join(W, "blob"), os.path.join(snap, "q.gguf"))
    common.launcher_out = lambda script, *a, **e: os.path.join(snap, "q.gguf") if "start-qwen36" in script else fake_launcher(script, *a, **e)
    found = [x[2] for x in upkeep.weight_sets() if "snapshots" in x[2]]
    assert not found, found
    common.launcher_out = fake_launcher

    # Case J: a models folder of your own with no osmos pack has no osmos orphans; with packs, derived/ (a name anyone uses)
    # counts only where libosmos left its stamp (<file>.sha256, the bare hash), engram/ only its <name>-NofM.gguf copies
    own = os.path.join(W, "own-models")
    stamp = "a" * 64 + "\n"
    for rel, text in (("derived/my-finetune/model.safetensors", "w"), ("derived/my-finetune/model.safetensors.sha256", "a" * 64 + "  model.safetensors\n"),
                      ("derived/notes.gguf", "w"), ("engram/mine.gguf", "w"), ("derived/old.gguf", "w"), ("derived/old.gguf.sha256", stamp),
                      ("derived/set/a.gguf", "w"), ("derived/set/a.gguf.sha256", stamp), ("p/osmos.json", "{}")):
        fp = os.path.join(own, rel)
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        open(fp, "w").write(text)
    assert upkeep._osmos_orphans(own, []) == [], upkeep._osmos_orphans(own, [])
    got = [os.path.relpath(x, own) for _, x in upkeep._osmos_orphans(own, [os.path.join(own, "p")])]
    assert got == ["derived/old.gguf", "derived/set"], got

    # Case L: an unfinished osmos install is referenced by no osmos.json yet: its files are not orphans. A .part (fetch.py)
    # stopped half way, or a pack folder whose links landed but whose osmos.json (written last) has not
    done = os.path.join(own, "derived/old.gguf")
    part = os.path.join(own, ".hf/new-repo/shard2.gguf.part")
    os.makedirs(os.path.dirname(part))
    open(part, "w").write("w")
    assert upkeep._osmos_orphans(own, [os.path.join(own, "p")]) == []
    os.remove(part)
    os.makedirs(os.path.join(own, "half-laid"))
    os.symlink(done, os.path.join(own, "half-laid/a.gguf"))
    assert upkeep._osmos_orphans(own, [os.path.join(own, "p")]) == []
    open(os.path.join(own, "half-laid/osmos.json"), "w").write("{}")
    assert upkeep._osmos_orphans(own, [os.path.join(own, "p")])

    # Case M: two copies of one set read alike: ticking one row deletes that one only
    import types
    copies = [os.path.join(W, d, "halogen-qwen3.8-flash-next") for d in ("copy-a", "copy-b")]
    for c in copies:
        os.makedirs(c)
    upkeep.prune_plans = lambda engs: ({}, 0)
    real_wp, real_stdin, real_pick = upkeep.weight_plan, sys.stdin, upkeep.tui.pick_rows
    upkeep.weight_plan = lambda engs, live=None: [("halogen", "Flash-Next weights", c, 10**9, ("halogen",)) for c in copies]
    sys.stdin = types.SimpleNamespace(isatty=lambda: True)
    upkeep.tui.pick_rows = lambda q, menu, **_: [menu[1]]
    real_yn = upkeep.tui.ask_yn
    upkeep.tui.ask_yn = lambda *a, **k: True
    try:
        upkeep.prune(["halogen"])
    finally:
        upkeep.weight_plan, sys.stdin, upkeep.tui.pick_rows, upkeep.tui.ask_yn = real_wp, real_stdin, real_pick, real_yn
    assert [os.path.exists(c) for c in copies] == [False, True], copies

    # Case K: a custom endpoint saved under an engine's provider name keeps that engine's weights, even with its server down
    spack = os.path.join(sroot, "Strata-data/models/custom-served")
    os.makedirs(spack)
    open(os.path.join(spack, "w.bin"), "wb").write(b"x")
    common.saved_engine = lambda: "custom"
    common.jput(os.path.join(AGENT, "harness-profile.json"), {"engine": "custom", "provider": "strata", "url": "http://127.0.0.1:9"})
    assert upkeep.weight_plan(["strata"]) == [], upkeep.weight_plan(["strata"])
    upkeep.prune(["strata"], yes=True)
    assert os.path.exists(spack), "prune deleted the weights the custom endpoint serves"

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
