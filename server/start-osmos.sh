#!/usr/bin/env bash
# osmos (libosmos) serving the osmos-evo pack (DeepSeek-V4.1-Flash) on osmos-api :8091, or the pack the saved model names
# in config/profiles.json (catalog "osmos": osmos-evo-1214-s, osmos-evo-1214, inkling-2-mini, inkling-2-mini-liberated, inkling-2-mini-liberated-s, osmos-evo-inkling, hy4-flash, qwen38-ud-iq3_xxs, qwen4-35b-a3b-q4). Weights (DeepSeek-1017 only): stock, or
# abliterated = huihui-ai's UD-IQ1_M patch as an overlay (0.6 GB, the pack's own files untouched; docs/ENGINES.md#abliterated-models).
# osmos holds ~91 GiB of the GPU heap: one big engine at a time, stop halogen/gufo first (the wizard does).
# The pack is laid out by libosmos's own installer, which is also what fetches, verifies and (un)sets the overlay, so
# this launcher calls it rather than repeating that logic: `osmos_install.py <pack> --serve` builds nothing that is
# already built, downloads only what is missing, and execs osmos-api.
set -u
OSMOS_DIR=${OSMOS_DIR:-$([ -d "$HOME/LLMBench/engines/libosmos" ] && echo "$HOME/LLMBench/engines/libosmos" || echo "$HOME/coding/libosmos")}
OSMOS_MODELS=${OSMOS_MODELS:-$([ -d "$HOME/LLMBench/models" ] && echo "$HOME/LLMBench/models" || echo "$HOME/models")}
AGENT_DIR=${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}
# the release's default pack since 0.7.6 (osmos-evo-a, its base, still answers under its old id); the saved model picks Inkling
DEF_PACK=$(python3 "$(dirname "$0")/../setup/harness.py" model-info "$(cat "$AGENT_DIR/harness-model" 2>/dev/null)" osmos 2>/dev/null) || DEF_PACK=osmos-evo
PACK=${OSMOS_PACK:-$DEF_PACK}
PORT=${OSMOS_PORT:-8091}
CFG=$OSMOS_MODELS/$PACK/osmos.json
# the wizard's saved answer (stock|abliterated); OSMOS_WEIGHTS overrides it. --print-weights only reports.
WEIGHTS="${OSMOS_WEIGHTS:-$(cat "$AGENT_DIR/harness-weights" 2>/dev/null)}"
WEIGHTS=${WEIGHTS:-stock}
case "$PACK" in *inkling*|qwen38*|qwen4*|hy4*|*-1214*) WEIGHTS=stock ;; esac  # the weights answer is DeepSeek-1017's (other packs ignore it)

# the file the engine will load in place of the model's own tensors, or "stock"
print_weights() {
  if [ -f "$CFG" ] && python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); sys.exit(0 if c.get("overlay") else 1)' "$CFG" 2>/dev/null; then
    python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("overlay",""))' "$CFG"
  else
    echo stock
  fi
}
# the files osmos.json names that are not on disk (every shard of a -00001-of-N model, dangling links included), one a line
missing_files() {
  python3 - "$CFG" <<'PY'
import json, os, re, sys
c = json.load(open(sys.argv[1]))
paths = [c[k] for k in ("model", "picks", "drafter", "overlay", "engram") if c.get(k) and c[k] != "inline"]  # Qwen4's MTP drafter is in the model itself
m = re.search(r"-00001-of-(\d{5})\.gguf$", c.get("model") or "")
if m:
    last = int(m.group(1)) - bool(c.get("engram"))  # an external Engram table (Qwen4) stands in for the last shard, the table's slot
    paths += [c["model"][:m.start()] + f"-{i:05d}-of-{m.group(1)}.gguf" for i in range(2, last + 1)]
missing = [p for p in paths if not os.path.exists(p)]
print("\n".join(missing))
sys.exit(1 if missing else 0)
PY
}
# serve when every file is there; otherwise say which are not and return (the installer below fetches them again)
serve_if_complete() {
  local miss; miss=$(missing_files) && serve
  echo "osmos: missing from the pack, the installer fetches it again: $(echo "$miss" | tr '\n' ' ')" >&2
}
[ "${1:-}" = --print-weights ] && { print_weights; exit 0; }
[ "${1:-}" = --print-dir ] && { echo "$OSMOS_DIR"; exit 0; }  # the checkout: the update check reads its tag, upgrade-osmos.sh rebuilds it
[ "${1:-}" = --print-pack ] && { echo "$PACK"; exit 0; }
# --install: lay the pack out (fetch, verify; the engine is built already) without serving it - the wizard's download step
[ "${1:-}" = --install ] && { cd "$OSMOS_DIR" && exec python3 tools/install/osmos_install.py "$PACK" --models "$OSMOS_MODELS" --no-build; }
if [ "${1:-}" = --check ]; then  # upgrade-osmos.sh's preflight: the pack complete, before anything is stopped
  [ -f "$CFG" ] || { echo "$CFG"; exit 1; }
  missing_files; exit
fi

case "${1:-$WEIGHTS}" in
  stock|abliterated) W=${1:-$WEIGHTS} ;;
  *) echo "usage: $0 [stock|abliterated] [--print-weights]" >&2; exit 2 ;;
esac

[ -x "$OSMOS_DIR/tools/install/osmos_install.py" ] || { echo "libosmos not found at $OSMOS_DIR (set OSMOS_DIR)" >&2; exit 1; }
[ -f "$CFG" ] || { echo "pack not installed: $CFG (run the installer once: tools/install/osmos_install.py $PACK --models $OSMOS_MODELS --serve)" >&2; exit 1; }

# the remembered GPU budget (server/osmos-budget.py): sizing is ~200 s of a ~207 s start, a known budget builds once.
# A watcher saves what a sizing start finds; it follows this pid, which exec keeps.
BUDGET="$(dirname "$0")/osmos-budget.py"
watch_budget() {
  local room; room=$(python3 "$BUDGET" room "$CFG" 2>/dev/null) || return 0
  setsid python3 "$BUDGET" watch $$ "$CFG" "$OSMOS_DIR" "$room" >/dev/null 2>&1 </dev/null &
}
serve() {
  local run; run=$(python3 "$BUDGET" pick "$CFG" "$OSMOS_DIR") || run=$CFG  # a broken helper must not stop a start
  watch_budget
  exec "$OSMOS_DIR/bin/osmos-api" --config "$run" --port "$PORT"
}

# already on the requested weights, and already laid out: nothing to rewrite
want_overlay=$([ "$W" = abliterated ] && echo yes || echo no)
have_overlay=$([ "$(print_weights)" != stock ] && echo yes || echo no)
if [ "$want_overlay" = "$have_overlay" ]; then
  serve_if_complete
# a switch with the patch already on disk: set or drop osmos.json's "overlay" (and link the patch where the installer
# would) instead of the installer, whose derived-shard check hashes the whole pack (~147 GB, minutes) and ignores
# --trust-size (libosmos 0.7.6 layout._derive). The patch itself is still checked against its pinned size and SHA-256.
# shortcut: repeats layout.lay's overlay step; drop this once libosmos honors --trust-size for derived shards.
elif python3 - "$CFG" "$OSMOS_DIR/tools/install/packs.json" "$OSMOS_MODELS" "$PACK" "$W" <<'PY'
import hashlib, json, os, sys
cfg_path, manifest, models, pack, w = sys.argv[1:]
cfg = json.load(open(cfg_path))
if w == "abliterated":
    m = json.load(open(manifest))
    e = m["files"][m["packs"][pack]["overlay"]]
    dst = os.path.join(os.path.dirname(cfg_path), os.path.basename(e["path"]))
    # where the pack links it, else where the installer's fetcher keeps it (<models>/.hf/<org>--<repo>/<path>)
    src = next((p for p in (dst, os.path.join(models, ".hf", e["repo"].replace("/", "--"), e["path"]))
                if os.path.isfile(p) and os.path.getsize(p) == e["bytes"]), None)
    if not src:
        sys.exit(1)
    h = hashlib.sha256()
    with open(src, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 24), b""):
            h.update(chunk)
    if h.hexdigest() != e["sha256"]:
        sys.exit(1)
    if os.path.realpath(src) != os.path.realpath(dst):
        if os.path.lexists(dst):
            os.remove(dst)
        os.symlink(os.path.realpath(src), dst)
    cfg["overlay"] = dst
else:
    cfg.pop("overlay", None)
tmp = cfg_path + ".new"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(cfg, f, indent=2)
    f.write("\n")
os.replace(tmp, cfg_path)
PY
then
  echo "osmos: switched to the $W weights (patch already on disk)" >&2
  serve_if_complete
fi

echo "osmos: switching to the $W weights (the installer fetches the 0.6 GB patch the first time)" >&2
cd "$OSMOS_DIR" || exit 1
flags=(--models "$OSMOS_MODELS" --serve --port "$PORT")  # without --port the installer takes the first free one from 8091
[ "$W" = abliterated ] && flags+=(--abliterated)
# --have the models tree so the disk preflight counts what is already on disk instead of the whole pack
watch_budget  # the installer execs osmos-api in this pid at budget auto: its sizing is remembered too
exec python3 tools/install/osmos_install.py "$PACK" "${flags[@]}" --trust-size --have "$OSMOS_MODELS"
