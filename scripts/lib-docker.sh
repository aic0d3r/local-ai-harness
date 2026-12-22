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
# wait_engine NAME SECONDS PID: 0 once the caller's up() answers, asked every $POLL s. 1 after SECONDS, or as soon as PID (the launcher,
# which the server replaces) is gone, so a version that crashes at start is rolled back at once; WHY then says which.
wait_engine() {
  local t
  WHY="not answering after $2s"
  for ((t = POLL; t <= $2; t += POLL)); do
    sleep "$POLL"; [ -t 1 ] && printf '\r      waiting for %s to load ... %ss (gives up at %ss)' "$1" "$t" "$2"
    up && break
    kill -0 "$3" 2>/dev/null || { WHY="$1 exited while starting"; break; }
  done
  [ -t 1 ] && printf '\r\033[K'; up
}
# checkout_pids DIR SCRIPT...: pids of the python / sh processes running one of DIR's SCRIPTs (a --no-start setup aside: it
# serves nothing). Maya and Strata open their port only once the model is loaded, so the port misses one still loading.
checkout_pids() {
  python3 - "$@" <<'PY'
import os, re, sys
ours = {os.path.realpath(os.path.join(sys.argv[1], f)) for f in sys.argv[2:]}
for pid in filter(str.isdigit, os.listdir("/proc")):
    try:
        argv = os.fsdecode(open(f"/proc/{pid}/cmdline", "rb").read()).split("\0")
        script = next((a for a in argv[1:] if a and not a.startswith("-")), "")
        if re.fullmatch(r"python[\d.]*|(ba|da)?sh", os.path.basename(argv[0])) and "--no-start" not in argv \
                and os.path.realpath(os.path.join(os.readlink(f"/proc/{pid}/cwd"), script)) in ours:
            print(pid)
    except OSError:
        pass
PY
}
# server_pids KIND [ARG]: pids of ours whose own program is that server: strata, maya, osmos [its DIR], ciru [loom-serve's
# --listen=...], sidecar. Read from argv: `pkill -f` also kills a process that only mentions one, such as a pi subagent's task.
server_pids() {
  python3 - "$@" <<'PY'
import os, re, subprocess, sys
kind, arg = sys.argv[1], (sys.argv[2:] or [""])[0]
def procs():
    if os.path.isdir("/proc/self"):
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                yield int(pid), os.fsdecode(open(f"/proc/{pid}/cmdline", "rb").read()).rstrip("\0").split("\0")
            except OSError:
                pass
    else:  # macOS has no /proc (Strata and Maya run there too)
        for line in subprocess.check_output(["ps", "-axo", "pid=,command="], text=True, errors="replace").splitlines():
            pid, *argv = line.split()
            yield int(pid), argv
for pid, argv in procs():
    prog, rest = (argv or [""])[0], argv[1:]
    if re.fullmatch(r"(?i)python[\d.]*t?|(ba|da)?sh", os.path.basename(prog)):  # the script it runs; none for -c / -m
        i = next((i for i, a in enumerate(rest) if not a.startswith("-")), None)
        prog = "" if i is None or any(re.fullmatch(r"-[A-Za-z]*[cm]", a) for a in rest[:i]) else rest[i]
    name, pairs = os.path.basename(prog), list(zip(argv, argv[1:]))
    server = re.search(r"(^|/)serve/server\.py$", prog)
    try:
        if kind == "strata":
            hit = server and ("--engine", "strata") in pairs
        elif kind == "maya":
            hit = server and ("--engine", "maya") in pairs or name == "maya.py" and any(a.split("=")[0] == "--config" for a in argv)
        elif kind == "osmos":
            hit = re.search(r"(^|/)bin/osmos-(api|serve)$", prog) and (not arg or os.path.realpath(
                os.path.join(os.readlink(f"/proc/{pid}/cwd"), prog)).startswith(os.path.realpath(arg) + os.sep))
        elif kind == "ciru":  # vLLM is any python process: only its served name says it is CIRU
            hit = name == "loom-serve" and (not arg or arg in argv) or any(a == "--served-model-name" and b.startswith("ciru-") for a, b in pairs)
        else:
            hit = ("-a", "ling3.0-tiny") in pairs
        if hit:
            os.kill(pid, 0)  # not ours to signal (a root container's server): leave it out
            print(pid)
    except OSError:
        pass
PY
}
# refuse_second_copy NAME DIR SCRIPT...: exit 1 while a NAME from DIR runs. The 5 s: one just stopped may still be exiting.
refuse_second_copy() {
  local name=$1 p _; shift
  for _ in 1 2 3 4 5; do p=$(checkout_pids "$@" | tr '\n' ' '); [ -n "$p" ] || return 0; sleep 1; done
  echo "$name from $1 is already loading or running (pid ${p% }): wait for it, or stop it with scripts/stop-all.sh" >&2; exit 1
}
# contig_units: free memory in contiguous 2 MiB units (order-9 x1, order-10 x2, ...; order-9 alone false-positives when free
# memory coalesces upward). Under MIN_UNITS a large context wedges the GPU allocator (halogen, gufo).
MIN_UNITS=1000
contig_units() { awk '$4=="Normal"{u=0; for(i=14;i<=NF;i++) u+=$(i)*2**(i-14); print u}' /proc/buddyinfo 2>/dev/null | head -1; }
# compact_memory: drop caches and compact, when sudo needs no password (otherwise nothing)
compact_memory() { sudo -n sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches; echo 1 > /proc/sys/vm/compact_memory' 2>/dev/null || true; }
