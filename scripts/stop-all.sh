#!/usr/bin/env bash
# stop the engines the harness starts (halogen, gufo, Strata, Maya, osmos, CIRU, Kyojin, strix-llama.cpp) + the ling-tiny sidecar; leaves pi and
# servers it does not start (Ollama, vLLM, LM Studio, your own llama-server) alone.
#   scripts/stop-all.sh            stop both, desktop notification when done
#   scripts/stop-all.sh --install  add "Stop/Start LLM servers" to the app menu + ~/Desktop
HERE="$(cd "$(dirname "$0")" && pwd)"
if [ "${1:-}" = --install ]; then
  mk() { # file name comment script icon
    f="$HOME/.local/share/applications/$1.desktop"
    printf '[Desktop Entry]\nType=Application\nName=%s\nComment=%s\nExec=%s\nIcon=%s\nTerminal=false\nCategories=Utility;\n' "$2" "$3" "$4" "$5" > "$f"
    chmod +x "$f"; [ -d "$HOME/Desktop" ] && cp "$f" "$HOME/Desktop/" && chmod +x "$HOME/Desktop/$1.desktop"
    echo "installed: $f"
  }
  mk stop-llm-servers "Stop LLM servers" "Stop halogen, gufo, Strata, Maya, osmos, CIRU, Kyojin, strix-llama.cpp and the ling-tiny sidecar" "$HERE/stop-all.sh" process-stop
  mk start-llm-servers "Start LLM servers" "Start the engine you picked in setup and the ling-tiny sidecar (no pi)" "$HERE/start-servers.sh" media-playback-start
  exit 0
fi
out=""
# by published port AND image name, so an unrelated container on :8080 is left alone
. "$HERE/lib-docker.sh"
for e in halogen:8731 gufo:8080 strata:8080 kyojin:8092 strix-llama.cpp:8080; do
  ids=$(container_ids "${e#*:}" "${e%%:*}")
  name=${e%%:*}; [ "$name" = strata ] && name=Strata; [ "$name" = kyojin ] && name=Kyojin
  [ -n "$ids" ] && docker stop -t 30 $ids >/dev/null 2>&1 && out+="$name stopped. "
done
# a Strata source install runs as a plain process (serve/server.py)
if pkill -f 'serve/server.py --engine strata'; then
  for _ in $(seq 1 15); do pgrep -f 'serve/server.py --engine strata' >/dev/null || break; sleep 2; done
  out+="Strata stopped. "
fi
# Project Maya runs as maya.py (which ends its serve/server.py child when it stops)
if pkill -f 'maya\.py.*--config|serve/server\.py --engine maya'; then
  for _ in $(seq 1 15); do pgrep -f 'maya\.py.*--config|serve/server\.py --engine maya' >/dev/null || break; sleep 2; done
  out+="Maya stopped. "
fi
# osmos (libosmos): osmos-api + its osmos-serve child, which holds ~91 GiB of GPU memory
if pkill -f 'bin/osmos-(api|serve)'; then
  for _ in $(seq 1 15); do pgrep -f 'bin/osmos-(api|serve)' >/dev/null || break; sleep 2; done
  out+="osmos stopped. "
fi
# CIRU: a plain vLLM process (Inkling/Tess) or hrx-loom loom-serve on :18753 (Qwen4)
if pkill -f "served-model-name ciru-|loom-serve .*--listen=127\\.0\\.0\\.1:${CIRU_PORT:-18753}"; then
  for _ in $(seq 1 15); do pgrep -f "served-model-name ciru-|loom-serve .*--listen=127\\.0\\.0\\.1:${CIRU_PORT:-18753}" >/dev/null || break; sleep 2; done
  out+="CIRU stopped. "
fi
[ -z "$out" ] && out="no engine was running. "
if systemctl --user is-active --quiet ling-tiny.service 2>/dev/null; then systemctl --user stop ling-tiny.service && out+="ling-tiny stopped. "
elif docker rm -f ling-tiny 2>/dev/null | grep -q . || pkill -f -- '-a ling3.0-tiny'; then out+="ling-tiny stopped. "; else out+="ling-tiny was not running. "; fi
sleep 3
gtt=$(cat /sys/class/drm/card*/device/mem_info_gtt_used 2>/dev/null | sort -n | tail -1)
# >2 GiB still held with nothing running = a previous engine leaked it (halogen issue #79)
[ "${gtt:-0}" -gt 2147483648 ] && out+="GPU memory still held ($((gtt/1073741824)) GiB): reboot before the next engine start."
echo "$out"; notify-send -i process-stop "LLM servers" "$out" 2>/dev/null
