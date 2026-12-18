#!/usr/bin/env bash
# Shared by the Docker launchers (server/start-*.sh) and the upgraders (scripts/upgrade-*.sh).
# container_ids PORT NAME -> ids of containers that publish PORT and run an image whose name contains NAME.
# Matching by port alone would stop whatever else a user runs on :8080; `docker ps` shows a digest-pinned image as a
# bare id, so the name comes from inspect.
container_ids() {
  local i
  for i in $(docker ps -q --filter "publish=$1" 2>/dev/null); do
    docker inspect -f '{{.Config.Image}}' "$i" 2>/dev/null | grep -qi -- "$2" && echo "$i"
  done
}
# refuse_if_other_engine SELF: exit 1 when one of the harness's other engines answers on its own port (setup/hw.py running_engines,
# which tells the :8080 ones apart; docker or native). Each holds GPU memory: a new version started beside one fails to load, and
# so does the rollback. Every upgrader runs it before stopping anything. HARNESS_SKIP_ENGINE_CHECK=1 skips it (the fake-engine tests).
refuse_if_other_engine() {
  [ "${HARNESS_SKIP_ENGINE_CHECK:-}" = 1 ] && return 0
  local o
  o=$(cd "$(dirname "${BASH_SOURCE[0]}")/../setup" && python3 -c 'import sys, hw
print(" ".join(e["engine"] for e in hw.running_engines() if e["engine"] != sys.argv[1] and hw.common.PROFILES["engines"][e["engine"]].get("script")))' "$1" 2>/dev/null)
  [ -z "$o" ] || { echo "FAIL: another engine holds the GPU ($o) - stop it first (./harness config)"; exit 1; }
}
# contig_units: free memory in contiguous 2 MiB units (order-9 x1, order-10 x2, ...; order-9 alone false-positives when free
# memory coalesces upward). Under MIN_UNITS a large context wedges the GPU allocator (halogen, gufo).
MIN_UNITS=1000
contig_units() { awk '$4=="Normal"{u=0; for(i=14;i<=NF;i++) u+=$(i)*2**(i-14); print u}' /proc/buddyinfo 2>/dev/null | head -1; }
# compact_memory: drop caches and compact, when sudo needs no password (otherwise nothing)
compact_memory() { sudo -n sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches; echo 1 > /proc/sys/vm/compact_memory' 2>/dev/null || true; }
