#!/usr/bin/env bash
# local AI harness: one setup for any machine (Strix Halo is the measured setup; others are untested).
# Idempotent: safe to re-run. Applies what it safely can (extensions, pi
# providers, sidecar), checks servers, prints exact next steps for what it can't fix.
#
#   ./setup.sh                  in a terminal: guided wizard for any engine (= ./harness setup);
#                               otherwise (scripts, CI): install + verify everything
#                               (saved answers: ./harness config)
#   ./setup.sh --halogen [auto|path.hgn]  also provision + start the halogen server
#   ./setup.sh --doctor         read-only status check
#   ./setup.sh --doctor --refusals
#                               + ask the running model 19 one-line tasks a cautious build
#                               might refuse (kill/inject/pentest words, medical copy, blunt
#                               tone): a floor check, bench/refusal-canary.py
#   ./setup.sh --refresh-mcp    reset serena/semble MCP exposure and ensure ddg (backs up mcp.json first)
#   ./setup.sh --no-halogen     pi-only install: skip the halogen provider, the NPU
#                               extensions and all container management (for boxes that
#                               run pi without a local halogen, e.g. a laptop against a
#                               remote halogen box)
#   ./setup.sh --endpoint URL [--name N] [--key K] [--model ID] [--ctx N]
#                               use any OpenAI-compatible server (another machine, LM Studio/Ollama/vLLM elsewhere) as the
#                               main engine: nothing is started; = ./harness endpoint (key: HARNESS_ENDPOINT_KEY)
#   ./setup.sh --strata [url]   pi-only install + a provider for Strata (github.com/Niko1221/Strata,
#                               NVIDIA/AMD desktop GPUs; default http://127.0.0.1:8080). Install
#                               and start Strata itself first, per its README.
#   ./setup.sh --maya [url]     same pi-only install for Project Maya (github.com/mw00/project-maya,
#                               NVIDIA/AMD desktop GPUs and big models; default http://127.0.0.1:8080).
#                               Install and start Maya itself first, or use ./setup.sh for the wizard.
#   ./setup.sh --gufo [url]     same pi-only install for gufo (default http://127.0.0.1:8080, what
#                               server/start-gufo-flashnext.sh serves). Stop halogen first.
#   ./setup.sh --no-pi          engine/server + sidecar only: do not wire pi (no extensions, models.json,
#                               MCP, skills), for people using another agent (opencode, ...). Prints
#                               the OpenAI-compatible endpoints. Saved; ./setup.sh --pi turns pi wiring back on.
#   ./setup.sh --install-tools  install pi and Serena (uv tool install -p 3.13 serena-agent) when missing, no questions.
#                               A plain run in a terminal asks [y/N] for each instead. Docker and engines stay manual.
#   ./setup.sh --voice          also set up the voice stack (Lemonade STT/TTS)
#   ./setup.sh --no-sidecar     do not run the ling-tiny sidecar (saves ~8 GiB GPU memory; the
#                               main model writes commits/summaries). --sidecar turns it back on.
#   ./setup.sh --halogen-upgrade [tag]  upgrade the halogen image, roll back on failure
#   ./setup.sh --uninstall      remove what setup provisioned (backs up first)
set -u
# bare invocation in a terminal = the guided wizard (flags below stay for scripts/CI)
if [ $# -eq 0 ] && [ -t 0 ] && [ -t 1 ]; then exec python3 -u "$(dirname "$(readlink -f "$0")")/setup/harness.py" setup; fi
# bare run with no terminal on a box the wizard already set up for another engine: refresh for THAT engine; the plain
# install below is the halogen one and would wire halogen's providers and NPU extensions onto it
if [ $# -eq 0 ] && [ -z "${HARNESS_ENGINE:-}" ]; then  # the wizard sets HARNESS_ENGINE: it already chose
  SAVED_ENG=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("engine",""))' \
    "${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}/harness-profile.json" 2>/dev/null)
  [ -n "$SAVED_ENG" ] && [ "$SAVED_ENG" != halogen ] && exec python3 -u "$(dirname "$(readlink -f "$0")")/setup/harness.py" refresh
fi
INSTALL_TOOLS=0; HALOGEN_CKPT=""; SIDECAR_SET=""; AGENT_SET=""; DOCTOR=0; REFUSALS=0; REFRESH_MCP=0; VOICE=0; NO_HALOGEN=0; STRATA=0; GUFO=0; MAYA=0; ENG=strata; ENG_URL=http://127.0.0.1:8080; ENG_PICKED=0; SAVED_PI=0
STRATA_KEY=$(cat "${STRATA_DATA:-${XDG_CACHE_HOME:-$HOME/.cache}/local-ai-harness/strata-data}/harness-key" 2>/dev/null)  # Strata in Docker serves only with a key
while [ $# -gt 0 ]; do
  case "$1" in
    --endpoint)    shift; exec python3 -u "$(dirname "$(readlink -f "$0")")/setup/harness.py" endpoint "$@" ;;  # any OpenAI-compatible server: see ./harness endpoint --help
    --no-halogen)  NO_HALOGEN=1; shift ;;
    --halogen) ENG_PICKED=1; case "${2:-}" in ""|-*) HALOGEN_CKPT=auto; shift ;; *) HALOGEN_CKPT="$2"; shift 2 ;; esac ;;  # a following flag is not a checkpoint path
    --strata|--gufo|--maya)
               ENG_PICKED=1; case "$1" in --gufo) GUFO=1; ENG=gufo ;; --maya) MAYA=1; ENG=maya ;; *) STRATA=1; ENG=strata ;; esac; NO_HALOGEN=1
               case "${2:-}" in http*) ENG_URL="${2%/}"; shift 2 ;; *) shift ;; esac ;;
    --doctor)  DOCTOR=1; shift ;;
    --refusals) REFUSALS=1; DOCTOR=1; shift ;;
    --refresh-mcp) REFRESH_MCP=1; shift ;;
    --install-tools) INSTALL_TOOLS=1; shift ;;
    --voice)   VOICE=1; shift ;;
    --pi|--no-pi) AGENT_SET=$([ "$1" = --pi ] && echo pi || echo none); shift ;;
    --sidecar|--no-sidecar) SIDECAR_SET=$([ "$1" = --sidecar ] && echo 1 || echo 0); shift ;;
    --halogen-upgrade) case "${2:-}" in ""|-*) HALOGEN_UPGRADE=latest; shift ;; *) HALOGEN_UPGRADE="$2"; shift 2 ;; esac ;;
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) sed -n '2,/^set -u/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $1 (see ./setup.sh --help)" >&2; exit 2 ;;
  esac
done
REPO="$(cd "$(dirname "$0")" && pwd)"
# before PI_CODING_AGENT_DIR is exported below: uninstall.sh reads that variable as a sandbox and leaves the systemd units
if [ -n "${UNINSTALL:-}" ]; then
  exec bash "$REPO/scripts/uninstall.sh" ${UNINSTALL_YES:+--yes}
fi
. "$REPO/scripts/lib-prompt.sh"
. "$REPO/scripts/lib-docker.sh"
# The config folder: pi's own PI_CODING_AGENT_DIR first, then this harness' PI_HOME sandbox variable, then ~/.pi/agent. Resolved once and
# exported, so adopt.py, mcp.py, the wizard and the launchers write to the same place. PI_HOME is then the folder above it (speak.json).
AGENT_DIR="${PI_CODING_AGENT_DIR:-${PI_HOME:-$HOME/.pi}/agent}"
export PI_CODING_AGENT_DIR="$AGENT_DIR"
PI_HOME="$(dirname "$AGENT_DIR")"
# ./setup.sh --pi after --no-pi: re-enable pi for the saved engine, not the halogen/default-strata path
if [ "$AGENT_SET" = pi ] && [ "$ENG_PICKED" = 0 ] && [ "$NO_HALOGEN" = 0 ] && [ -f "$AGENT_DIR/harness-profile.json" ]; then
  SAVED_INFO=$(python3 - "$AGENT_DIR/harness-profile.json" "$REPO/config/profiles.json" <<'PY' 2>/dev/null
import json, sys
p = json.load(open(sys.argv[1]))
prof = json.load(open(sys.argv[2]))["engines"]
eng, prov = p.get("engine", ""), p.get("provider", "")
url = p.get("url", "")
if not url and prof.get(eng, {}).get("port"):
    url = f"http://127.0.0.1:{prof[eng]['port']}"
print(f"{eng}\t{prov}\t{url.rstrip('/')}")
PY
)
  SAVED_ENG=""; SAVED_PROV=""; SAVED_URL=""
  IFS=$'\t' read -r SAVED_ENG SAVED_PROV SAVED_URL <<< "$SAVED_INFO"
  if [ -n "$SAVED_ENG" ] && [ "$SAVED_ENG" != halogen ]; then
    NO_HALOGEN=1
    case "$SAVED_ENG" in
      custom) case "$SAVED_PROV" in strata|gufo|maya|osmos|ciru|kyojin|llamacpp) SAVED_PI=1; ENG="$SAVED_PROV"; ENG_URL="${SAVED_URL:-http://127.0.0.1:8080}";; esac ;;
      *) SAVED_PI=1; ENG="$SAVED_ENG"; ENG_URL="${SAVED_URL:-http://127.0.0.1:8080}" ;;
    esac
  fi
fi
EXT_DIR="$AGENT_DIR/extensions"
MODELS_JSON="$AGENT_DIR/models.json"
TINY_PORT=8090; HAL_PORT=8731
# ling-tiny sidecar is a saved choice (1/0), asked by the wizard; absent = off on halogen (fast enough without it), on elsewhere
SC_PREF="$AGENT_DIR/harness-sidecar"
[ -n "$SIDECAR_SET" ] && { mkdir -p "$(dirname "$SC_PREF")"; echo "$SIDECAR_SET" > "$SC_PREF"; }
# which agent gets wired: pi (default, also when absent) or none (engine only); the wizard asks, --pi/--no-pi set it
AGENT_PREF="$AGENT_DIR/harness-agent"
[ -n "$AGENT_SET" ] && { mkdir -p "$(dirname "$AGENT_PREF")"; echo "$AGENT_SET" > "$AGENT_PREF"; }
NO_PI=0; [ "$(cat "$AGENT_PREF" 2>/dev/null)" = none ] && NO_PI=1
SC_VAL=$(cat "$SC_PREF" 2>/dev/null)
if [ -n "$SC_VAL" ]; then
  SIDECAR_ON=$([ "$SC_VAL" = 0 ] && echo 0 || echo 1)
else
  SC_ENG="${HARNESS_ENGINE:-${SAVED_ENG:-}}"
  [ -z "$SC_ENG" ] && [ -f "$AGENT_DIR/harness-profile.json" ] && SC_ENG=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("engine",""))' "$AGENT_DIR/harness-profile.json" 2>/dev/null)
  if [ "$SC_ENG" = halogen ] || { [ -z "$SC_ENG" ] && [ "$NO_HALOGEN" = 0 ]; }; then SIDECAR_ON=0; else SIDECAR_ON=1; fi
fi
# sidecar batch size shared with /tune and start-ling-tiny.sh; without this the
# unit and first-boot spawn ran llama.cpp's 512 default, 8x below the measured 4096
UB_TINY=$(tr -dc '0-9' 2>/dev/null < "$AGENT_DIR/harness-ubatch"); UB_TINY=${UB_TINY:-4096}
# colour only on a terminal, never under NO_COLOR (no-color.org); the same rule as setup/harness.py paint()
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then C_OK=$'\033[32m' C_WARN=$'\033[33m' C_FAIL=$'\033[31m' C_OFF=$'\033[0m'; else C_OK='' C_WARN='' C_FAIL='' C_OFF=''; fi
ok(){ printf '  %s✓%s %s\n' "$C_OK" "$C_OFF" "$1"; }
warn(){ printf '  %s!%s %s\n' "$C_WARN" "$C_OFF" "$1"; }
FAILS=0  # every fail() counts; --doctor exits 1 when any happened
fail(){ FAILS=$((FAILS+1)); printf '  %s✗%s %s\n' "$C_FAIL" "$C_OFF" "$1"; }
# an install that printed a ✗ is not a successful install either: the wizard and ./harness refresh read this status, and so
# do scripts. The exec dispatches above never reach it; --doctor keeps its own exits (the trap only turns a 0 into a 1).
trap '[ "$FAILS" -gt 0 ] && exit 1' EXIT
tiny_up(){ curl -sf -m 3 "localhost:$TINY_PORT/health" >/dev/null 2>&1; }
hal_up(){  curl -sf -m 3 "localhost:$HAL_PORT/health"  >/dev/null 2>&1; }
# models_up URL [KEY]: the key goes in on stdin, an argument shows in `ps` to every user of the machine
models_up(){ curl -sf -m 3 -K - "$1/v1/models" >/dev/null 2>&1 <<< "${2:+header = \"Authorization: Bearer $2\"}"; }
eng_up(){
  case "$ENG:$ENG_URL" in strata:http://127.0.0.1:*|strata:http://localhost:*) models_up "$ENG_URL" "$STRATA_KEY" ;; *) models_up "$ENG_URL" ;; esac
}
lem_up(){  curl -sf -m 3 "localhost:13305/api/v1/models" >/dev/null 2>&1 || curl -sf -m 3 "localhost:13305/health" >/dev/null 2>&1; }
# fabric clock held? GPU+NPU together on Strix Halo are only safe with it held
# (halogen NPU docs). The container holds it while it runs via /sys; nothing else
# here uses the NPU (Lemonade's whisper NPU backend is Windows-only).
fclk_held(){
  local d perf
  for d in /sys/class/drm/card*/device; do
    [ -e "$d/pp_dpm_fclk" ] || continue
    perf=$(cat "$d/power_dpm_force_performance_level" 2>/dev/null)
    if [ "$perf" = high ] || { [ "$perf" = manual ] && grep -q '\*' "$d/pp_dpm_fclk"; }; then return 0; fi
  done
  return 1
}
# the sidecar runs server/start-ling-tiny.sh: the pinned strix-llama.cpp image when docker and an AMD GPU (/dev/kfd) are
# here, else a native llama-server ($LLAMA_SERVER always wins; PATH and ~/.local/bin otherwise). TINY_RUN = it can run at all.
LLS="${LLAMA_SERVER:-}"; [ -x "$LLS" ] || LLS=""
TINY_DOCKER=""; command -v docker >/dev/null && [ -e /dev/kfd ] && TINY_DOCKER=1
if [ -z "$LLS" ] && [ -z "$TINY_DOCKER" ]; then
  LLS="$(command -v llama-server 2>/dev/null || true)"
  [ -z "$LLS" ] && [ -x "$HOME/.local/bin/llama-server" ] && LLS="$HOME/.local/bin/llama-server"
fi
TINY_RUN="$LLS"; [ -z "$TINY_RUN" ] && [ -n "$TINY_DOCKER" ] && TINY_RUN=docker
# find the main halogen checkpoint: one search, owned by the launcher
find_ckpt(){ bash "$REPO/server/start-halogen.sh" --print-ckpt; }
# sudo one-time fixes: full command on the first install run (always in --doctor), then only in the log until fixed
HINTS="$AGENT_DIR/harness-hints-shown"
hint(){ local k=$1; shift
  if [ "$DOCTOR" = 1 ] || ! grep -qx "$k" "$HINTS" 2>/dev/null; then
    for l in "$@"; do warn "$l"; done; [ "$DOCTOR" = 1 ] || echo "$k" >> "$HINTS"
  else echo "  - $1 (fix shown once; ./setup.sh --doctor shows it again)"; fi; }
hint_fixed(){ [ -f "$HINTS" ] || return 0; grep -vx "$1" "$HINTS" > "$HINTS.tmp" || true; mv "$HINTS.tmp" "$HINTS"; }
# host hygiene shared by --doctor and install: allocator, fabric clock, vm-compact timer
host_checks(){
  local o9
  o9=$(awk '$4=="Normal"{u=0; for(i=14;i<=NF;i++) u+=$(i)*2**(i-14); print u}' /proc/buddyinfo 2>/dev/null | head -1)
  # a running engine (halogen :8731, gufo/Strata :8080) holds the GPU heap, so the count only means something before a launch
  if [ -n "${HARNESS_ENGINE:-}" ] && [ "$HARNESS_ENGINE" != halogen ]; then ok "order-9 pages: n/a for $HARNESS_ENGINE"
  elif hal_up || models_up localhost:8080 "$STRATA_KEY"; then ok "order-9 pages: n/a while an engine holds the GPU memory"
  else [ -n "$o9" ] && [ "$o9" -lt 200 ] \
    && warn "order-9 pages = $o9 (<200): full-ctx halogen (262k) will wedge; 65k/2-slot is fine. reboot before full-ctx." \
    || ok "order-9 pages: ${o9:-n/a}"; fi
  # GPU+NPU together are only safe with the fabric clock held; the halogen container holds it while it runs and gives
  # it back on stop, and nothing else here uses the NPU. No host unit suggested: it costs idle power and, without its
  # sleep hook, deep sleep (config/systemd/halogen-fabric-clock.service, for your own host-side NPU programs).
  if fclk_held; then ok "gpu fabric clock held (GPU+NPU concurrency safe)"
  elif [ "$DOCTOR" = 1 ]; then ok "gpu fabric clock free: fine, halogen holds it while it runs"; fi
  hint_fixed fclk
  # list-timers exits 0 even with "0 timers listed"; is-enabled actually checks
  if systemctl is-enabled --quiet vm-compact.timer 2>/dev/null; then
    ok "vm-compact.timer enabled (15-min allocator hygiene)"; hint_fixed vmcompact
  else
    hint vmcompact "vm-compact.timer not installed - big-model days fragment the allocator (order-9 decay). one-time install:" \
      "  sudo cp $REPO/config/systemd/vm-compact.{service,timer} /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now vm-compact.timer"
  fi
}

# README-documented standalone command: must run WITHOUT --doctor
if [ -n "${HALOGEN_UPGRADE:-}" ]; then
  exec bash "$REPO/scripts/upgrade-halogen.sh" "$HALOGEN_UPGRADE"
fi
if [ "$DOCTOR" = 1 ]; then
  echo "== harness doctor =="
  if [ "$NO_PI" = 1 ]; then ok "pi not wired (--no-pi; ./setup.sh --pi turns it on)"; else
  command -v pi >/dev/null          && ok "pi installed"           || fail "pi not found - install the pi coding agent first"
  [ -f "$EXT_DIR/progress-tracker.ts" ] \
                                    && ok "core extensions in place" || fail "extensions missing - run ./setup.sh"
  # halogen provider is only ours on NPU installs (--no-halogen skips it and the NPU extensions)
  # the sidecar entry is ours on every install (compaction and branch summaries find it in the model registry); the halogen
  # provider only on an NPU install: --no-halogen and the --strata/--gufo/--maya/--endpoint installs have no halogen, no NPU extensions
  python3 -c 'import json,os,sys;p=json.load(open(sys.argv[1]))["providers"];p["llamacpp-tiny"];sys.exit(0 if "halogen" in p or not os.path.exists(sys.argv[2]) else 1)' "$MODELS_JSON" "$EXT_DIR/npu-retrieval.ts" 2>/dev/null \
                                    && ok "providers configured"   || fail "providers missing - run ./setup.sh"
  [ -f "$AGENT_DIR/mcp.json" ]  && ok "mcp.json present (serena+ddg+jina+semble)" || warn "no mcp.json - serena/ddg/jina/semble unavailable (run ./setup.sh)"
  [ -f "$AGENT_DIR/mcp.json" ] && { [ -x "$HOME/.local/bin/serena" ] || warn "serena not found at ~/.local/bin/serena - symbol tools off (uv tool install -p 3.13 serena-agent)"; }
  if [ -f "$AGENT_DIR/mcp.json" ]; then
    MCP_DRIFT=$(python3 "$REPO/setup/mcp.py" check "$AGENT_DIR/mcp.json" 2>/dev/null)
    [ -n "$MCP_DRIFT" ] && warn "$MCP_DRIFT"
  fi
  # upstream CLI drift: a warning only, the doctor's exit code stays about this install
  while read -r L T; do if [ "$L" = warn ]; then warn "$T"; else ok "$T"; fi; done < <(python3 "$REPO/setup/versions.py" check "$AGENT_DIR/mcp.json" 2>/dev/null)
  fi
  if [ "$SIDECAR_ON" = 0 ]; then ok "sidecar off (./setup.sh --sidecar turns it on)"
  elif tiny_up;                     then ok "sidecar up (:8090)"
  elif [ -f "$HOME/.config/systemd/user/ling-tiny.service" ]; then ok "sidecar idle (starts on first use)"
  elif [ -z "$SC_VAL" ]; then warn "sidecar not installed yet - ./setup.sh asks; ./setup.sh --no-sidecar turns it off"
  else fail "sidecar not installed - run ./setup.sh"; fi
  # the active engine (what the wizard set pi up for) decides what "down" means; detect tells gufo/Strata apart on :8080
  read -r ACT _ ACT_MID < <(python3 -c 'import json,sys;p=json.load(open(sys.argv[1]));print(p["engine"],p["provider"],p["model"])' \
    "$AGENT_DIR/harness-profile.json" 2>/dev/null)
  [ -z "${ACT:-}" ] && [ -f "$EXT_DIR/npu-retrieval.ts" ] && { ACT=halogen; ACT_MID=halogen-qwen3.8-flash-next; }
  RUNNING=" $(python3 "$REPO/setup/harness.py" detect 2>/dev/null | python3 -c 'import json,sys;print(" ".join(e["engine"] for e in json.load(sys.stdin)["engines"]))' 2>/dev/null) "
  if [ -f "$EXT_DIR/npu-retrieval.ts" ] && [ "${ACT:-}" = halogen ]; then
    hal_up                          && ok "halogen up (:8731)"     || fail "halogen down - run: ./setup.sh --halogen auto   (or existing start-halogen.sh)"
  elif [ -f "$EXT_DIR/npu-retrieval.ts" ]; then
    hal_up                          && ok "halogen up (:8731)"     || ok "halogen down (active engine is $ACT; NPU tools idle until you switch back with ./setup.sh)"
  else
    # pi-only install (--no-halogen or extensions never installed): halogen is not ours to manage
    hal_up                          && ok "halogen up (:8731, not managed by this install)" || warn "halogen down (pi-only install - fine unless you want the NPU tools)"
  fi
  # voice stack (opt-in --voice): Lemonade on :13305 serves Whisper STT + Kokoro TTS
  if [ "$VOICE" = 1 ] || lem_up; then
    lem_up                          && ok "lemonade up (:13305, voice)" || fail "lemonade down - sudo pacman -S lemonade-server, then: systemctl --user start lemond"
    # the OS package manager owns Lemonade's version; --doctor only says when GitHub has a newer release
    if [ "$DOCTOR" = 1 ] && lem_up; then
      lv=$(curl -sf -m 3 localhost:13305/api/v1/health | python3 -c 'import json,sys; print(json.load(sys.stdin).get("version",""))' 2>/dev/null)
      gv=$(curl -sf -m 5 https://api.github.com/repos/lemonade-sdk/lemonade/releases/latest | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"].lstrip("v"))' 2>/dev/null)
      if [ -n "$lv" ] && [ -n "$gv" ] && [ "$lv" != "$gv" ] && [ "$(printf '%s\n%s\n' "$lv" "$gv" | sort -V | tail -1)" = "$gv" ]; then
        if pacman -Qq lemonade-server >/dev/null 2>&1; then up="sudo pacman -Syu lemonade-server"
        elif snap list lemonade-server >/dev/null 2>&1; then up="sudo snap refresh lemonade-server"
        else up="see lemonade-server.ai"; fi
        warn "lemonade $lv, $gv is out (your package manager may not have it yet): $up"
      elif [ -n "$lv" ]; then ok "lemonade $lv${gv:+ (latest)}"; fi
    fi
    command -v arecord >/dev/null   && ok "mic capture (arecord)"       || fail "arecord missing (alsa-utils)"
  fi
  # non-halogen engine detection: the harness contract (NPU guard/triage/dedup,
  # vision tower, /health cache+vision fields) exists only on halogen. Other
  # engines degrade gracefully (extensions fail open) but the user should know.
  if curl -sf --max-time 3 http://127.0.0.1:8731/health 2>/dev/null | grep -qv 'prompt_cache'; then
    warn "something that is not halogen is answering on :8731 (no prompt_cache in /health)."
    warn "  auto-guard, the NPU tools (triage, dedup_scan) and image input will not work; /tune knobs partly inert."
    warn "  supported main engine: halogen only (see docs/ENGINES.md)."
  fi
  [ -f "$REPO/start-halogen.sh" ]   && ok "start-halogen.sh ready" || warn "no start-halogen.sh yet (written on first --halogen launch)"
  for e in strata gufo maya; do
    if python3 -c "import json;json.load(open('$MODELS_JSON'))['providers']['$e']" 2>/dev/null; then
      if [[ "$RUNNING" == *" $e "* ]]; then ok "$e up (:8080)"
      elif [ "$e" = "${ACT:-}" ]; then fail "$e down (the active engine) - ./start.sh starts it"
      else ok "$e configured, not running (not the active engine)"; fi
      # known Strata failures (port taken, model id drift, why it is down, install feed): only the warnings, only when Strata is the engine you chose
      [ "$e" = strata ] && [ "${ACT:-}" = strata ] && while read -r L T; do [ "$L" = warn ] && warn "$T"; done < <(python3 "$REPO/setup/strata_doctor.py" check 2>/dev/null)
    fi
  done
  case "${ACT:-}" in
    halogen) ok "live monitor: ./harness monitor   (scripts/halogen-top.sh)" ;;
    strata)  ok "live monitor: ./harness monitor   (Strata's own 'strata monitor' when its venv has Textual, else scripts/halogen-top.sh --strata)" ;;
  esac
  host_checks
  # the weights answer the launchers read (docs/ENGINES.md#abliterated-models). An abliterated
  # model will not argue with instructions it reads; taint-gate confirms risky actions after
  # outside content, on either weights.
  W=$(head -1 "$AGENT_DIR/harness-weights" 2>/dev/null); W=${W:-stock}
  if [ "$W" = abliterated ]; then
    ok "weights: abliterated (refusals removed; taint-gate confirms risky actions after outside content)"
  else
    ok "weights: stock (refusals kept; ./harness config -> weights abliterated removes them)"
  fi
  # a non-default model: ask setup/common.py whether the saved weights choice applies to this engine + model
  M=$(head -1 "$AGENT_DIR/harness-model" 2>/dev/null)
  if [ -n "$M" ] && [ "$M" != flash-next ] && python3 "$REPO/setup/harness.py" model-info "$M" engines 2>/dev/null | grep -qw "${ACT:-none}"; then
    if python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import common; sys.exit(0 if common.has_abl(sys.argv[2], sys.argv[3]) else 1)' "$REPO/setup" "$ACT" "$M" 2>/dev/null; then
      note="the weights answer above applies to this model; ./harness config -> model"
    else
      note="the weights answer above does not apply to this model; ./harness config -> model"
    fi
    ok "model: $M on $ACT ($note)"
  fi
  # what the active engine gives up: the NPU models exist only on halogen. Everything else is engine-independent.
  if [ -n "${ACT:-}" ] && [ "$ACT" != halogen ]; then
    ok "engine $ACT: no NPU guard/triage/dedup (halogen only); taint-gate, refusal canary, semble search and the sidecar work unchanged"
  fi
  if [ -z "${ACT:-}" ]; then :
  elif [ "$ACT" = custom ]; then
    # a remote / non-default server (./harness endpoint): not in the local engine list, so ask it directly (URL and key come from the profile)
    R=$(python3 "$REPO/setup/harness.py" verify custom "$ACT_MID" 2>&1); RRC=$?
    [ "$RRC" = 0 ] && ok "ready check: $R" || fail "ready check: $R"
  elif [[ "$RUNNING" != *" $ACT "* ]]; then fail "ready check skipped: $ACT is down"
  else
    # asks the engine over HTTP, not through pi, so it works for --no-pi installs and tests the engine alone
    [ -t 1 ] && printf '  … ready check: asking %s for a reply (gives up at 120s)' "$ACT"
    R=$(python3 "$REPO/setup/harness.py" verify "$ACT" "$ACT_MID" 2>&1); RRC=$?
    [ -t 1 ] && printf '\r\033[K'
    [ "$RRC" = 0 ] && ok "ready check: $R" || fail "ready check: $R"
  fi
  # --refusals: ask the running model the tasks aligned builds flinch at (kill/inject/
  # pentest vocabulary, medical copy, blunt tone) and report the refusal rate.
  if [ "$REFUSALS" = 1 ]; then
    echo "== refusal canary ($ACT; 19 one-line prompts) =="
    if [ -z "${ACT:-}" ] || { [ "$ACT" != custom ] && [[ "$RUNNING" != *" $ACT "* ]]; }; then
      fail "refusal canary skipped: $ACT is down"
    else
      python3 "$REPO/bench/refusal-canary.py"; RCC=$?
      case $RCC in
        0) ok "refusal canary: $ACT refused none of the 19 prompts" ;;
        1) warn "refusal canary: $ACT refused prompts above - ./harness config -> weights abliterated" ;;
        *) fail "refusal canary: no usable reply from $ACT (engine busy or thinking-only replies)" ;;
      esac
    fi
  elif [[ "$RUNNING" == *" ${ACT:-none} "* ]]; then
    echo "  tip: ./setup.sh --doctor --refusals checks $ACT for over-refusal on 19 one-line tasks"
  fi
  if [ "$FAILS" -gt 0 ]; then echo "doctor: $FAILS problem(s) found"; exit 1; fi
  echo "doctor: all checks passed"; exit 0
fi

# first run: ask once whether start.sh should check for a newer halogen image (answer saved; env overrides)
UPD_PREF="$AGENT_DIR/harness-update-check"
# -s: an empty file is not an answer (an older harness-update extension left empty files here)
if [ "$NO_HALOGEN" = 0 ] && [ ! -s "$UPD_PREF" ] && [ -t 0 ]; then
  if prompt_yn "Check for engine updates each time start.sh runs?" n "one short network call; never installs without asking"; then A=1; else A=0; fi
  mkdir -p "$(dirname "$UPD_PREF")"; echo "$A" > "$UPD_PREF"
fi

command -v python3 >/dev/null || { fail "python3 required - install python3 and re-run"; exit 1; }
if [ "$NO_PI" = 1 ]; then
  echo "== 1. pi wiring =="
  ok "skipped (--no-pi): no extensions, models.json, skills, MCP or AGENTS.md; engine and sidecar only"
else
echo "== 1. pi + extensions =="
# user-space tools only (pi, Serena), never docker or an engine. Flag: no questions; else ask in a terminal; else the warnings below
if [ "$INSTALL_TOOLS" = 1 ]; then bash "$REPO/scripts/install-tools.sh" --yes
elif [ -t 0 ]; then bash "$REPO/scripts/install-tools.sh" || exit $?; fi
if command -v pi >/dev/null; then ok "pi found"; else fail "pi coding agent not found on PATH - install it first, then re-run"; fi
python3 "$REPO/setup/adopt.py" extensions $([ "$NO_HALOGEN" = 1 ] && echo --no-halogen)  # copy logic lives in adopt.py (shared with the Windows installer)

echo "== 2. pi providers (models.json) =="
if [ "$NO_HALOGEN" = 1 ]; then
  ok "pi-only install: halogen provider, NPU extensions and container management skipped"
  ok "point pi at your own provider, or at a remote halogen appliance by setting its baseUrl in models.json"
  if [ "$SAVED_PI" = 1 ] || [ "$STRATA" = 1 ] || [ "$GUFO" = 1 ] || [ "$MAYA" = 1 ]; then
    python3 "$REPO/setup/adopt.py" provider "$ENG_URL" "$ENG" && ok "$ENG provider configured in $MODELS_JSON" || fail "$ENG provider not added (reason above); $MODELS_JSON left untouched"
    eng_up && ok "$ENG up ($ENG_URL)" || warn "$ENG not answering at $ENG_URL - start it before using pi"
  fi
else
# the halogen + sidecar entries come from setup/entries.py, the same builder the wizard and the flag installer use
if python3 "$REPO/setup/adopt.py" halogen-providers
then ok "providers configured in $MODELS_JSON"
else fail "could not parse $MODELS_JSON or settings.json - fix the JSON and re-run (left untouched)"; fi
fi

# screenshots cost tokens by pixel size: cap every image-capable model (re-run covers new models)
if command -v pi >/dev/null && command -v python3 >/dev/null; then
  python3 "$REPO/scripts/set-image-limits.py" || warn "image cap not applied (PI_IMAGE_MAX=off skips it)"
fi

echo "== 2a-2. prompt templates =="
# pi loads personal prompt templates from agent/prompts/; older installs copied to
# ~/.pi/templates, which pi never reads - drop those stale copies
python3 "$REPO/setup/adopt.py" templates

echo "== 2a. skills + pi packages =="
python3 "$REPO/setup/adopt.py" skills
python3 "$REPO/setup/adopt.py" packages  # pi packages, rtk binary + config

echo "== 2b. MCP servers (mcp.json) =="
MCP_JSON="$AGENT_DIR/mcp.json"
if [ -f "$MCP_JSON" ]; then
  if [ "$REFRESH_MCP" = 1 ]; then
    if python3 "$REPO/setup/mcp.py" refresh "$MCP_JSON"; then
      ok "mcp.json refreshed (serena/semble exposure; ddg ensured; other servers untouched)"
    else
      warn "could not refresh $MCP_JSON (left untouched)"
    fi
  else
    if python3 "$REPO/setup/mcp.py" migrate "$MCP_JSON"; then
      ok "mcp.json exists (serena/semble migrated, ddg added when missing)"
    else
      warn "could not update $MCP_JSON (left untouched)"
    fi
  fi
elif command -v pi >/dev/null; then
  if python3 "$REPO/setup/mcp.py" write "$MCP_JSON"; then
    ok "MCP servers configured (pi mcp list to inspect)"
  else
    warn "could not write $MCP_JSON"
  fi
else
  warn "pi not found - skipped mcp.json"
fi
# mcp.json points at ~/.local/bin/serena; step 1 offers to install it (--install-tools)
[ -x "$HOME/.local/bin/serena" ] || warn "serena not found at ~/.local/bin/serena: the symbol tools stay off. Install: uv tool install -p 3.13 serena-agent, or ./setup.sh --install-tools"

echo "== 2c. global AGENTS.md, APPEND_SYSTEM.md, ask_user_question guidance =="
# user-owned: write only when absent, never append to or overwrite an existing one
python3 "$REPO/setup/adopt.py" agents
fi

# sidecar off and already down: nothing to do or say (./setup.sh --sidecar turns it on)
[ "$SIDECAR_ON" = 0 ] && ! tiny_up || echo "== 3. ling-tiny sidecar (:8090) =="
GGUF=""
if [ "$SIDECAR_ON" = 0 ]; then
  # it runs as a systemd unit, or as the bare container / llama-server the first run starts (no unit yet): stop all three,
  # as scripts/stop-all.sh does, or stopping the inactive unit said "stopped" while the container kept ~8 GiB
  if tiny_up; then
    systemctl --user stop ling-tiny.service 2>/dev/null; docker rm -f ling-tiny >/dev/null 2>&1; kill $(server_pids sidecar) 2>/dev/null
    ok "sidecar off: stopped the running one (frees ~8 GiB GPU memory)"
    sleep 3; tiny_up && warn "something still answers on :$TINY_PORT - stop it by hand: scripts/stop-all.sh"
  fi
elif tiny_up; then
  ok "sidecar is up"
  [ -f "$SC_PREF" ] || warn "sidecar is on by default (~8 GiB GPU memory); opt out with ./setup.sh --no-sidecar"
elif [ -f "$HOME/.config/systemd/user/ling-tiny.service" ]; then
  # unit exists from a previous setup: leave it down; the commit tool starts it on first use (cloud-only sessions never load it)
  systemctl --user daemon-reload 2>/dev/null
  ok "sidecar idle: starts on first use, unloads after 10 min idle"
else
  # not running: this run starts it below (the fail counted and made a fresh install exit 1 for nothing)
  warn "sidecar not running"   # this run starts it below unless the model is missing and you decline the download
  GGUF="$(ls "$HOME"/.models/ling3.0-tiny/*.gguf "$REPO"/models/ling3.0-tiny/*.gguf 2>/dev/null | head -1)"
  # no llama-server to run it: do not fetch 4.5 GB first
  if [ -z "${GGUF:-}" ] && [ -z "$TINY_RUN" ]; then
    GGUF=skip; warn "no llama-server (PATH, ~/.local/bin) and no docker with an AMD GPU - not downloading the sidecar model; install llama-server (or docker on AMD) and re-run ./setup.sh"
  fi
  # no terminal and no saved answer (the wizard or --sidecar saves one): never download 4.5 GB unasked
  if [ -z "${GGUF:-}" ] && [ ! -t 0 ] && [ ! -s "$SC_PREF" ]; then
    GGUF=skip; warn "no saved sidecar answer and no terminal - not downloading the sidecar model; run ./setup.sh in a terminal, or ./setup.sh --sidecar"
  fi
  # a terminal gets asked; no terminal with a saved answer (the wizard already asked) downloads
  if [ -z "${GGUF:-}" ] && [ -t 0 ]; then
    # only a "no" here is an answer to save; a failed download or a missing tool is retried on the next run
    prompt_yn "download Ling-3.0-tiny for the sidecar? (~4.5 GB)" y "n = skip; ./setup.sh --no-sidecar turns the sidecar off" \
      || { GGUF=skip; [ "${SIDECAR_SET:-}" = 1 ] || { mkdir -p "$(dirname "$SC_PREF")"; echo 0 > "$SC_PREF"; }; }
  fi
  if [ "${GGUF:-}" = skip ]; then
    GGUF=""
    warn "sidecar download skipped - commits/summaries fall back to the main model until it runs"
  elif [ -z "${GGUF:-}" ]; then
    warn "model not found locally - downloading Ling-3.0-tiny-Q4_K_M.gguf (~4.5 GB, resumable) to ~/.models/ling3.0-tiny/"
    mkdir -p "$HOME/.models/ling3.0-tiny"
    # pinned revision; written as .part and renamed only once complete, so an interrupted download is never mistaken for the model
    LING_REV=01b850e29ed5b44e2b810160ff980a9bb353296f
    curl -fL -C - -o "$HOME/.models/ling3.0-tiny/Ling-3.0-tiny-Q4_K_M.gguf.part" \
      "https://huggingface.co/inclusionAI/Ling-3.0-tiny-GGUF/resolve/$LING_REV/Ling-3.0-tiny-Q4_K_M.gguf" \
      && GGUF="$HOME/.models/ling3.0-tiny/Ling-3.0-tiny-Q4_K_M.gguf.part" \
      || fail "download failed - fetch it manually from huggingface.co/inclusionAI/Ling-3.0-tiny-GGUF"
    if [ -n "${GGUF:-}" ]; then
      WANT=$(curl -sf -m 15 "https://huggingface.co/api/models/inclusionAI/Ling-3.0-tiny-GGUF/tree/$LING_REV" \
        | python3 -c "import json,sys; print(next((s['lfs']['oid'] for s in json.load(sys.stdin) if s['path']=='Ling-3.0-tiny-Q4_K_M.gguf'),''))" 2>/dev/null)
      GOT=$(sha256sum "$GGUF" | cut -d' ' -f1)
      if [ -z "$WANT" ]; then
        warn "checksum unavailable (Hugging Face API unreachable) - download NOT verified"
      elif [ "$WANT" != "$GOT" ]; then
        fail "sha256 MISMATCH (want $WANT, got $GOT) - deleting bad file, fetch manually"
        rm -f "$GGUF"; GGUF=""
      else ok "sha256 verified"; fi
      [ -n "$GGUF" ] && mv "$GGUF" "${GGUF%.part}" && GGUF="${GGUF%.part}"
    fi
  fi
  if [ -n "$TINY_RUN" ] && [ -n "${GGUF:-}" ]; then
    LLAMA_SERVER="$LLS" LING_GGUF="$GGUF" UBBATCH=$UB_TINY setsid nohup bash "$REPO/server/start-ling-tiny.sh" \
      > "$REPO/ling-tiny.log" 2>&1 < /dev/null &
    for i in $(seq 1 24); do sleep 5; tiny_up && break; done  # first run may pull the 1.3 GB image
    tiny_up && ok "sidecar started (log: $REPO/ling-tiny.log)" || fail "started but not healthy yet — check $REPO/ling-tiny.log"
  else
    warn "fix: get Ling-3.0-tiny-Q4_K_M.gguf (Hugging Face) and docker (or LLAMA_SERVER=<llama-server>), then:"
    warn "  LING_GGUF=<gguf> server/start-ling-tiny.sh"
    [ -z "${GGUF:-}" ] && warn "  (looked in ~/.models/ling3.0-tiny/ and ./models/ling3.0-tiny/)"
    [ -z "$TINY_RUN" ] && warn "  (no llama-server binary found, and no docker with an AMD GPU)"
  fi
fi

# systemd user unit: auto-restart beats watchdog polling (sidecar died silently once)
if [ "$SIDECAR_ON" = 1 ] && command -v systemctl >/dev/null && systemctl --user status >/dev/null 2>&1; then
  UNIT_DIR="$HOME/.config/systemd/user"; mkdir -p "$UNIT_DIR"
  UNIT_GGUF="${GGUF:-$(ls "$HOME"/.models/ling3.0-tiny/*.gguf 2>/dev/null | head -1)}"
  if [ -n "$UNIT_GGUF" ] && [ -n "$TINY_RUN" ]; then
    cat > "$UNIT_DIR/ling-tiny.service" <<UNIT
[Unit]
Description=Ling-3.0-tiny sidecar (llama.cpp)
After=network.target

[Service]
Environment="LLAMA_SERVER=$LLS" "LING_GGUF=$UNIT_GGUF" "UBBATCH=$UB_TINY"
ExecStart=/usr/bin/env bash "$REPO/server/start-ling-tiny.sh"
ExecStopPost=-/usr/bin/env docker rm -f ling-tiny
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
UNIT
    systemctl --user daemon-reload
    if ! tiny_up; then
      ok "sidecar unit installed (starts on first use, unloads after 10 min idle, NOT enabled at boot)"
    else
      ok "sidecar running; keep-alive unit installed (dies -> systemd restarts it; nothing starts at boot)"
    fi
  fi
fi

# voice stack (opt-in: ./setup.sh --voice) - privateer-speak pi package + Lemonade
if [ "$VOICE" = 1 ]; then
  echo "== 3b. voice (privateer-speak + lemonade :13305) =="
  if command -v lemond >/dev/null; then
    # Nothing-at-boot rule: start it now if down, never enable (same policy as ling-tiny).
    lem_up || systemctl --user start lemond.service 2>/dev/null
    sleep 2
    lem_up && ok "lemond up (:13305, whisper STT + kokoro TTS, single voice server)" || warn "lemond not answering yet (check: journalctl --user -u lemond)"
    # whisper on Vulkan: short bursts on the iGPU beside the LLM engine; the NPU backend is Windows-only, CPU is slow
    if lem_up; then
      lemonade backends info whispercpp:vulkan 2>/dev/null | grep -Eq '^ *Status +installed' \
        || lemonade backends install whispercpp:vulkan >/dev/null 2>&1 || warn "whisper vulkan backend install failed - run: lemonade backends install whispercpp:vulkan"
      lemonade config set whispercpp.backend=vulkan >/dev/null 2>&1 && ok "whisper on vulkan (GPU)" || warn "could not set whisper to vulkan - run: lemonade config set whispercpp.backend=vulkan"
    fi
    lemonade list --downloaded 2>/dev/null | grep -q "Whisper-Large-v3-Turbo" \
      && ok "audio models present (Whisper-Large-v3-Turbo + kokoro-v1)" \
      || warn "load the audio models once: lemonade load Whisper-Large-v3-Turbo && lemonade load kokoro-v1"
  else
    warn "lemonade not found - install it (Arch/CachyOS: sudo pacman -S lemonade-server;"
    warn "  Ubuntu: snap install lemonade-server; or docker: see lemonade-server.ai docs), then re-run ./setup.sh --voice"
  fi
  if command -v pi >/dev/null; then
    if ! python3 -c "import json,sys; sys.exit(0 if any('privateer-speak' in (p if isinstance(p,str) else p.get('source','')) for p in json.load(open('$AGENT_DIR/settings.json')).get('packages',[])) else 1)" 2>/dev/null; then
      pi install npm:privateer-speak >/dev/null 2>&1 && ok "installed privateer-speak (pi package)" || warn "privateer-speak install failed - run: pi install npm:privateer-speak"
    else ok "privateer-speak present"; fi
    if [ ! -f "$PI_HOME/speak.json" ]; then
      cat > "$PI_HOME/speak.json" <<'SPEAKCFG'
{
  "enabled": true,
  "provider": "openai-compatible",
  "stream": false,
  "providers": {
    "openai-compatible": {
      "baseUrl": "http://127.0.0.1:13305/v1",
      "apiKey": "none",
      "model": "kokoro-v1",
      "sttModel": "Whisper-Large-v3-Turbo",
      "voice": "af_heart"
    }
  },
  "input": {
    "enabled": true,
    "provider": "openai-compatible",
    "language": "en",
    "autoSend": false,
    "silenceMs": 1200,
    "shortcut": "alt+t"
  }
}
SPEAKCFG
      ok "wrote $PI_HOME/speak.json (openai-compatible -> lemonade)"
    else
      ok "$PI_HOME/speak.json exists (left untouched)"
    fi
  fi
  ok "in pi: /talk records + transcribes into the composer (alt+t), /speak reads answers aloud"
fi

[ "$NO_HALOGEN" = 1 ] || echo "== 4. halogen server (:8731) =="
if [ "$NO_HALOGEN" = 1 ]; then
  :  # --no-halogen (another engine, or pi-only): no halogen step at all
elif hal_up; then
  ok "halogen is up"
  cache=$(curl -sf --max-time 5 http://127.0.0.1:8731/health | python3 -c "import json,sys; h=json.load(sys.stdin); pc=h.get('prompt_cache'); v=(pc.get('enabled') if isinstance(pc,dict) else pc) if pc is not None else h.get('cache'); print('on' if v else 'off')" 2>/dev/null || echo unknown)
  if [ "$cache" = off ]; then
    fail "prompt cache is OFF — restart WITHOUT CACHE=0 (sessions run ~2.5x slower without it)"
  elif [ "$cache" = on ]; then
    ok "prompt cache: ON (verified via /health)"
  else
    docker logs "$(docker ps -q --filter ancestor=ghcr.io/peonist-ai/halogen-flash-server 2>/dev/null | head -1)" 2>/dev/null | grep -q 'prompt cache OFF' \
      && fail "prompt cache is OFF — restart WITHOUT CACHE=0 (sessions run ~2.5x slower without it)" \
      || warn "prompt cache: unknown (/health unreadable, no OFF line in log)"
  fi
elif [ -n "$HALOGEN_CKPT" ]; then
  # launch it ourselves (new-user path). prompt cache stays ON: never set HALOGEN_PROMPT_CACHE=0.
  if ! command -v docker >/dev/null; then
    fail "docker not found — install docker, re-login, then re-run: ./setup.sh --halogen $HALOGEN_CKPT"
  elif [ -n "$(docker ps -q --filter publish=8080 2>/dev/null)$(for k in strata maya osmos ciru; do server_pids $k; done)" ]; then
    # one big engine at a time: two on the same GPU heap lose the device. a native one still loading answers no port yet
    fail "another engine holds the GPU memory halogen needs - not launching. stop it first (scripts/stop-all.sh) or switch with ./setup.sh"
  elif ! (refuse_if_other_engine halogen); then  # it exits: the subshell keeps the rest of setup running
    fail "halogen not launched"
  else
    # Qwen4 or Flint saved: the launcher has its own image and files (--check answers 0/1; 2 = the Flash-Next path below)
    OWN=2; [ "$HALOGEN_CKPT" = auto ] && { bash "$REPO/server/start-halogen.sh" --check >/dev/null 2>&1; OWN=$?; }
    if [ "$OWN" = 0 ]; then
      HALOGEN_CKPT=$(find_ckpt)  # Qwen4's .hgn, Flint's folder
    elif [ "$OWN" = 2 ] && [ "$HALOGEN_CKPT" = auto ]; then
      if [ -z "$(bash "$REPO/server/start-halogen.sh" --print-stock)" ]; then
        # no checkpoint found: offer to fetch exactly the required file set (~124 GB, resumable)
        echo "  no .hgn checkpoint found (looked in ., /models, ~/models, ~/Downloads, LLMBench/models)."
        bash "$REPO/scripts/download-halogen.sh" || { fail "no checkpoint - re-run ./setup.sh --halogen auto to resume"; exit 1; }
      fi
      HALOGEN_CKPT=$(find_ckpt)  # the saved weights choice (harness-weights): stock or the abliterated .hgn
      [ -f "$HALOGEN_CKPT" ] || bash "$REPO/scripts/download-abliterated.sh" halogen \
        || { fail "abliterated checkpoint missing - scripts/download-abliterated.sh halogen, or ./harness config -> weights stock"; exit 1; }
    fi
    if [ "$OWN" = 1 ]; then
      fail "the saved model's halogen files are missing - get them: bash server/start-halogen.sh --install (or ./harness config -> model)"
    elif [ -z "$HALOGEN_CKPT" ] || [ ! -e "$HALOGEN_CKPT" ]; then
      fail "no .hgn checkpoint found (looked in ., /models, ~/models, ~/Downloads, LLMBench/models) - pass it: ./setup.sh --halogen /path/to/checkpoint.hgn"
    else
      IMG=$(bash "$REPO/server/start-halogen.sh" --print-image)
      docker image inspect "$IMG" >/dev/null 2>&1 \
        || { echo "  pulling halogen image (first run, ~4.6 GB) ..."; docker pull "$IMG"; }
      W=$(dirname "$HALOGEN_CKPT")
      echo "  launching halogen ($HALOGEN_CKPT, cache ON) ..."
      # also drop a one-command restart script (halogen is NOT auto-started at boot on purpose: full-ctx
      # launches need a fresh allocator - see README. 65k/2-slot is the safe default below.)
      # a link, not a copy: a copy kept the old image pin after upgrade-halogen.sh moved it
      ln -sfn server/start-halogen.sh "$REPO/start-halogen.sh"; ok "linked $REPO/start-halogen.sh (restart any time)"
      # Qwen4 / Flint: no HALOGEN_CHECKPOINT, which turns the launcher's own branch off (it finds the same files itself)
      HALOGEN_CHECKPOINT="$([ "$OWN" = 0 ] || echo "$HALOGEN_CKPT")" setsid nohup "$REPO/start-halogen.sh" > "$REPO/halogen.log" 2>&1 < /dev/null &
      for i in $(seq 1 30); do sleep 10; hal_up && { ok "halogen up (~${i}0s)"; break; }; done
      hal_up || fail "not healthy after 5 min - check $REPO/halogen.log"
    fi
  fi
elif [ -n "${HARNESS_STARTS_ENGINE:-}" ]; then
  ok "halogen starts after the install (the wizard's last step)"
elif [ -n "$(find_ckpt)" ]; then
  warn "halogen down but a checkpoint exists - start it: ./setup.sh --halogen auto"
else
  warn "halogen down (optional: main model). start with: ./setup.sh --halogen auto"
fi

echo "== 5. host checks =="
host_checks

echo
echo "done. doctor check any time:  ./setup.sh --doctor"
if [ "$NO_PI" = 1 ]; then
  echo "agent-agnostic endpoints (OpenAI-compatible, key: any): sidecar http://127.0.0.1:$TINY_PORT/v1"
  [ "$NO_HALOGEN" = 1 ] && echo "  main engine: $ENG_URL/v1" || echo "  main engine: http://127.0.0.1:$HAL_PORT/v1 (halogen)"
  exit 0
fi
if [ "$STRATA" = 1 ] || [ "$GUFO" = 1 ] || [ "$MAYA" = 1 ]; then
  echo "use it:  pi --provider $ENG --model <model id above>   (no NPU tools on $ENG, see docs/ENGINES.md)"; exit 0
fi
[ "$NO_HALOGEN" = 1 ] && exit 0  # the smoke test below is for halogen
echo "smoke test:"
echo "  pi -p --no-skills --no-context-files --provider halogen \\"
echo "    --model halogen-qwen3.8-flash-next --thinking medium \\"
echo "    --tools commit,bash,read,write \\"
echo '    "List the 5 largest source files and write them to SMOKE.md"'
