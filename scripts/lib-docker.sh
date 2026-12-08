#!/usr/bin/env bash
# Shared by the Docker launchers (server/start-*.sh).
# container_ids PORT NAME -> ids of containers that publish PORT and run an image whose name contains NAME.
# Matching by port alone would stop whatever else a user runs on :8080; `docker ps` shows a digest-pinned image as a
# bare id, so the name comes from inspect.
container_ids() {
  local i
  for i in $(docker ps -q --filter "publish=$1" 2>/dev/null); do
    docker inspect -f '{{.Config.Image}}' "$i" 2>/dev/null | grep -qi -- "$2" && echo "$i"
  done
}
# contig_units: free memory in contiguous 2 MiB units (order-9 x1, order-10 x2, ...; order-9 alone false-positives when free
# memory coalesces upward). Under MIN_UNITS a large context wedges the GPU allocator (halogen, gufo).
MIN_UNITS=1000
contig_units() { awk '$4=="Normal"{u=0; for(i=14;i<=NF;i++) u+=$(i)*2**(i-14); print u}' /proc/buddyinfo 2>/dev/null | head -1; }
# compact_memory: drop caches and compact, when sudo needs no password (otherwise nothing)
compact_memory() { sudo -n sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches; echo 1 > /proc/sys/vm/compact_memory' 2>/dev/null || true; }
