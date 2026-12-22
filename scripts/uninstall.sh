#!/usr/bin/env bash
# uninstall.sh — remove everything setup.sh provisioned. Backs up first.
# Leaves alone: your own model entries, non-harness extensions, the halogen
# container/checkpoint, mcp.json, the sidecar GGUF
# (prints the rm command instead).
set -uo pipefail
umask 077  # the backup holds models.json, which can carry API keys: owner only
REPO="$(cd "$(dirname "$0")/.." && pwd)"
# decide BEFORE defaulting PI_HOME: an explicit PI_HOME or PI_CODING_AGENT_DIR means a sandbox install
SANDBOX=${PI_HOME:+1}${PI_CODING_AGENT_DIR:+1}
PI_HOME="${PI_HOME:-$HOME/.pi}"
AG="${PI_CODING_AGENT_DIR:-$PI_HOME/agent}"; export AG  # same rule as setup.sh and the wizard
TS=$(date +%Y%m%d-%H%M%S)
BACKUP="$HOME/pi-harness-uninstall-backup-$TS.tar.gz"
ASSUME_YES=0
[ "${1:-}" = "--yes" ] && ASSUME_YES=1

echo "this removes everything the harness installer provisioned:"
echo "  - extensions, templates, skills, theme under $AG"
echo "  - the providers setup wrote in models.json (halogen, llamacpp-tiny, and the engine you picked: strata, gufo, ...)"
echo "  - pi defaults if they still match what setup set, and the pi packages it installed"
echo "  - ling-tiny systemd unit"
echo "  - NOT touched: mcp.json, the sidecar GGUF, the halogen container,"
echo "    your checkpoint files, the vm-compact.timer (sudo; command printed)"
if [ "$ASSUME_YES" -ne 1 ]; then
  # a typed word, not y/n: same cancel rules as prompt_yn (Esc + Enter, Ctrl-C, Ctrl-D)
  trap 'echo; echo cancelled; exit 130' INT
  read -r -p "  type 'uninstall' to continue (Esc + Enter cancels): " A || { trap - INT; echo; echo cancelled; exit 130; }
  trap - INT
  case "$A" in *$'\033'*) echo cancelled; exit 130 ;; esac
  [ "$A" = "uninstall" ] || { echo "aborted"; exit 1; }
fi

echo "[1/8] backup -> $BACKUP"
# one tar call: a second `czf` would truncate the first archive (backup lost)
AGPARENT=$(dirname "$AG"); AGREL=$(basename "$AG")  # tar members are relative to the folder above the agent dir, wherever it is
TAR_ARGS=(-C "$AGPARENT")
LINKED=()  # configs that are symlinks (a dotfiles repo): step 5 writes through the link, so the backup needs the content
for p in extensions prompts skills themes progress settings.json models.json mcp.json; do
  [ -e "$AG/$p" ] || continue  # only what exists: a missing member makes tar fail
  if [ -L "$AG/$p" ]; then
    case "$p" in
      *.json) LINKED+=("$p"); continue ;;
      extensions|prompts|themes) continue ;;  # a linked folder: only what steps 3-4 delete through it, below
    esac
  fi
  TAR_ARGS+=("$AGREL/$p")
done
# tar reads through a linked folder on the way to a member, so name what gets deleted (not tar -h: it follows every link,
# fails on a dangling one and drags linked trees in)
OURS=()
if [ -L "$AG/extensions" ]; then
  for p in "$REPO"/extensions/*.ts "$REPO"/extensions/*/; do OURS+=("extensions/$(basename "$p")"); done
  OURS+=(extensions/optional extensions/pi-rtk-optimizer)
fi
if [ -L "$AG/prompts" ]; then for p in "$REPO"/templates/*.md; do OURS+=("prompts/$(basename "$p")"); done; fi
[ -L "$AG/themes" ] && OURS+=(themes/opencode.json)
# the ${x[@]+...} form: bash < 4.4 (macOS) calls an empty array unbound under set -u
for p in ${OURS[@]+"${OURS[@]}"}; do [ -e "$AG/$p" ] && TAR_ARGS+=("$AGREL/$p"); done
[ -f "$HOME/.config/systemd/user/ling-tiny.service" ] && TAR_ARGS+=(-C "$HOME/.config/systemd/user" ling-tiny.service)
# every state file the harness writes into the agent dir (wizard answers, tuning, markers, logs); one list for backup and removal
STATE=(harness-profile.json harness-tuned.json harness-extras.json harness-sidecar harness-agent harness-update-check harness-update-stamp
       harness-hints-shown harness-repo harness-ubatch harness-events.jsonl harness-speed.jsonl setup.log
       harness-weights harness-model harness-quant harness-pick.json harness-pins harness-models-dir
       harness-bench.json harness-engine-update.json harness-update-offered harness-osmos-budget harness-share-pref harness-share.json
       harness-vision harness-pin-declined harness-star harness-star-sessions harness-maya-ablation harness-maya-size prompt-lint-seen.json prompt-lint-ignore.json
       harness-packages harness-config-cache.json)
for f in "${STATE[@]}"; do [ -f "$AG/$f" ] && TAR_ARGS+=(-C "$AGPARENT" "$AGREL/$f"); done
[ -f "$AG/rag-index.py" ] && TAR_ARGS+=(-C "$AGPARENT" "$AGREL/rag-index.py") # own -C: tar applies earlier -C to later members
[ -f "$AGPARENT/speak.json" ] && TAR_ARGS+=(-C "$AGPARENT" speak.json)  # setup leaves an existing one alone, so it may be yours; step 2 removes it
RESTORE=""  # extra tar flags for the restore hint
if [ "${#LINKED[@]}" -gt 0 ]; then
  STAGE=$(mktemp -d) || { echo "backup failed - nothing was removed"; exit 1; }  # owner only: models.json can hold keys
  trap 'rm -rf "$STAGE"' EXIT
  mkdir "$STAGE/$AGREL"; TAR_ARGS+=(-C "$STAGE")  # last: a -C applies to every member after it
  for p in "${LINKED[@]}"; do
    cp -p "$AG/$p" "$STAGE/$AGREL/$p" || { echo "backup failed - nothing was removed"; exit 1; }
    TAR_ARGS+=("$AGREL/$p")
  done
  RESTORE="--overwrite --dereference "  # writes through your links instead of replacing them
fi
tar czf "$BACKUP" "${TAR_ARGS[@]}" || { echo "backup failed - nothing was removed"; rm -f "$BACKUP"; exit 1; }
PROFILE_JSON=$(cat "$AG/harness-profile.json" 2>/dev/null); export PROFILE_JSON
HARNESS_PKGS=$(cat "$AG/harness-packages" 2>/dev/null); export HARNESS_PKGS  # the pi packages setup installed (adopt.py), read before step 3
echo "      $(du -h "$BACKUP" | cut -f1)"

echo "[2/8] systemd units"
if [ -n "$SANDBOX" ]; then
  echo "      skipped (PI_HOME sandbox - real systemd units untouched)"
else
  systemctl --user disable --now ling-tiny.service >/dev/null 2>&1 && echo "      ling-tiny stopped/disabled"
  rm -f "$HOME/.config/systemd/user/ling-tiny.service"
  # lemond.service ships with the package (current name); lemonade-server.service is what older installs wrote
  systemctl --user is-enabled --quiet lemond.service 2>/dev/null || systemctl --user is-active --quiet lemond.service 2>/dev/null \
    && systemctl --user disable --now lemond.service >/dev/null 2>&1 && echo "      lemond stopped/disabled (re-enable: systemctl --user enable --now lemond)"
  if [ -f "$HOME/.config/systemd/user/lemonade-server.service" ]; then
    systemctl --user disable --now lemonade-server.service >/dev/null 2>&1 && echo "      lemonade-server stopped/disabled"
    rm -f "$HOME/.config/systemd/user/lemonade-server.service"
    echo "      note: the lemonade-server package itself is left installed (remove: pacman -R lemonade-server)"
  fi
  if [ -f "$AG/../speak.json" ]; then
    rm -f "$AG/../speak.json" && echo "      speak.json removed (voice config)"
    echo "      privateer-speak package left installed (remove: pi remove npm:privateer-speak)"
  fi
  systemctl --user daemon-reload 2>/dev/null
fi

echo "[3/8] extensions provisioned by the harness"
# whatever setup.sh copies (every extensions/*.ts and extensions/*/), so new extensions are never missed
for p in "$REPO"/extensions/*.ts "$REPO"/extensions/*/; do
  b=$(basename "$p"); [ -e "$AG/extensions/$b" ] && rm -rf "${AG:?}/extensions/$b"
done
[ -d "$AG/progress" ] && rm -rf "${AG:?}/progress"  # progress-tracker checkpoints
[ -d "$AG/session-locks" ] && rm -rf "${AG:?}/session-locks"
[ -d "$AG/pi-out" ] && rm -rf "${AG:?}/pi-out"
[ -d "$AG/repomaps" ] && rm -rf "${AG:?}/repomaps"
[ -d "$AG/extensions/pi-rtk-optimizer" ] && rm -rf "${AG:?}/extensions/pi-rtk-optimizer"
for f in "${STATE[@]}"; do rm -f "${AG:?}/$f"; done  # wizard answers, tuning, markers, logs (all in the backup)
[ -d "$AG/extensions/optional" ] && rm -rf "$AG/extensions/optional"
[ -f "$AG/rag-index.py" ] && rm -f "$AG/rag-index.py" && echo "      rag-index.py removed (installed by setup)"
echo "      done (extensions you added yourself are left in place)"

echo "[4/8] templates + skills + theme"
for p in "$REPO"/templates/*.md; do
  [ -e "$p" ] || continue
  f=$(basename "$p")
  rm -f "$AG/prompts/$f"
  [ -z "$SANDBOX" ] && rm -f "$PI_HOME/templates/$f"
done
# skills are left alone: the harness ships none, and a skill dir with an old vendored name may be the user's own install
if [ -f "$AG/themes/opencode.json" ] && cmp -s "$AG/themes/opencode.json" "$REPO/config/themes/opencode.json" 2>/dev/null; then
  rm -f "$AG/themes/opencode.json"; echo "      theme removed (we installed it)"
fi

echo "[5/8] pi defaults + providers"
REPO="$REPO" python3 - <<'PY' || { echo "      step 5 failed (above): pi defaults and providers may be half removed; backup: $BACKUP"; exit 1; }
import json, os, sys
home = os.environ["AG"]
sys.path.insert(0, os.path.join(os.environ["REPO"], "setup")); import jsonio  # atomic writes
# what the wizard chose, saved before step 3 deletes the state files
try:
    prof = json.loads(os.environ.get("PROFILE_JSON") or "{}")
except ValueError:
    prof = {}
# every engine we ship a launcher for: the wizard adds a provider per engine used, `setup.sh --strata/--gufo` without a profile.
# Local ones only (the loop below).
engines = json.load(open(os.path.join(os.environ["REPO"], "config", "profiles.json")))["engines"].values()
ours_prov = {"halogen", "llamacpp-tiny"} | {e["provider"] for e in engines if e.get("script")} | ({prof["provider"]} if prof.get("provider") else set())
sp = os.path.join(home, "settings.json")
if os.path.exists(sp):
    s = json.load(open(sp))
    # defaults: remove only if they still match what setup set
    for k, ours in (("defaultProvider", prof.get("provider") or "halogen"), ("defaultModel", prof.get("model") or "halogen-qwen3.8-flash-next"), ("defaultThinkingLevel", "medium")):
        if s.get(k) == ours: s.pop(k, None)
    # the exact specs setup installs or pins (adopt.PACKAGES) and the ones it recorded installing: your own copy on another version stays
    import adopt
    ours_pkgs = {spec for _, spec, _ in adopt.PACKAGES} | set(os.environ.get("HARNESS_PKGS", "").split())
    s["packages"] = [p for p in s.get("packages", []) if (p if isinstance(p, str) else p.get("source", "")) not in ours_pkgs]
    if "-builtin:llama.cpp" in s.get("extensions", []):  # adopt.py switched pi's own llama.cpp discovery off: back on
        s["extensions"].remove("-builtin:llama.cpp")
        if not s["extensions"]:
            del s["extensions"]
    jsonio.put(sp, s, 2)
removed, kept = [], []  # what step 5 really took out; the message must not name a provider it kept
mp = os.path.join(home, "models.json")
if os.path.exists(mp):
    m = json.load(open(mp))
    for prov in ours_prov:  # a provider pointing somewhere else than this box is the user's own
        p = m.get("providers", {}).get(prov) or {}
        # a custom endpoint (./harness endpoint) is remote by design, but we wrote it (and the key stored with it): it goes too
        if not (prov in ("halogen", "llamacpp-tiny") or "127.0.0.1" in p.get("baseUrl", "") or (prof.get("engine") == "custom" and prov == prof.get("provider"))):
            continue
        # in an engine's provider, entries without samplingParams are the user's (setup/entries.py build_provider writes it on every
        # entry, and the wizard merges your models into its provider): they stay, with the provider
        mine = [x for x in p.get("models", []) if "samplingParams" not in x] if prov not in ("halogen", "llamacpp-tiny") else []
        if mine:
            p["models"] = mine
            kept.append(prov)
        elif m.get("providers", {}).pop(prov, None) is not None:
            removed.append(prov)
    jsonio.put(mp, m, 2)
print("      defaults removed where they matched ours; providers removed: " + (", ".join(sorted(removed)) or "none")
      + (f"; kept with only your own models: {', '.join(sorted(kept))}" if kept else ""))
PY

echo "[6/8] mcp.json"
if [ -f "$AG/mcp.json" ]; then
  echo "      left in place (contains serena/jina/playwright choices you may want elsewhere)"
fi

[ -f "$AG/AGENTS.md" ] && echo "      AGENTS.md left in place (user-owned)"
[ -f "$AG/APPEND_SYSTEM.md" ] && echo "      APPEND_SYSTEM.md left in place (user-owned; delete it if you never edited it)"

echo "[7/8] sidecar GGUF"
GG=$(find "$HOME/.models" "$HOME/Downloads" "$HOME/LLMBench/models" -maxdepth 3 -name "Ling-3.0-tiny-Q4_K_M.gguf" 2>/dev/null | head -1)
if [ -n "$GG" ]; then
  echo "      kept: $GG ($(du -h "$GG" | cut -f1)) - rm it manually to reclaim the space"
else
  echo "      not found (nothing to reclaim)"
fi

echo "[8/8] notes"
echo "      halogen container/checkpoint: untouched (docker stop <id> + rm the model dir if desired)"
echo "      vm-compact.timer (sudo): sudo rm /etc/systemd/system/vm-compact.{service,timer} && sudo systemctl daemon-reload"
echo "      backup: $BACKUP (restore: tar xzf it with $RESTORE-C $AGPARENT)"
echo "DONE - the harness is removed (restart any running pi session). pi itself, mcp.json and your own models.json entries are left as they were."
