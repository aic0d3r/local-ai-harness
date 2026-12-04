#!/usr/bin/env bash
# server/start-strata.sh --print-image: the ready-made image it picks per card, against a fake nvidia-smi / docker and a
# fake KFD topology (KFD_NODES). No GPU, no network.
#   tests/strata-flavor.test.sh
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
fails=0
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
export HOME="$T/home" PI_CODING_AGENT_DIR="$T/agent" STRATA_DIR=""
mkdir -p "$HOME" "$PI_CODING_AGENT_DIR" "$T/bin" "$T/nv"
printf '#!/bin/sh\nexit 1\n' > "$T/bin/docker"  # only `command -v docker` matters (nothing is pulled yet)
chmod +x "$T/bin/docker"
# nvidia-smi answers "<driver>, <compute cap>" from $NV
printf '#!/bin/sh\n[ -n "$NV" ] || exit 1\necho "$NV"\n' > "$T/nv/nvidia-smi"; chmod +x "$T/nv/nvidia-smi"

# node DIR gfx local_mem
node() { mkdir -p "$T/kfd/$1"; printf 'gfx_target_version %s\nlocal_mem_size %s\n' "$2" "$3" > "$T/kfd/$1/properties"; }
want() {  # label expected-flavor (empty = no image)
  local got; got=$(PATH="$T/bin:${NVPATH:-}:/usr/bin:/bin" KFD_NODES="$T/kfd" bash "$REPO/server/start-strata.sh" --print-image)
  got=${got##*:latest-}
  if [ "$got" = "$2" ]; then echo "  ok   $1"; else echo "  FAIL $1: got '$got', want '$2'"; fails=$((fails+1)); fi
}
amd() { rm -rf "$T/kfd"; node 0 0 0; local i=1; for g in "$@"; do node $i ${g%:*} ${g#*:}; i=$((i+1)); done; }

NVPATH=$T/nv
NV="580.65.06, 8.9" want "RTX 40, driver 580" cuda13
NV="575.51.02, 8.6" want "RTX 30, driver 575" cuda12
NV="580.65.06, 6.1" want "GTX 10, driver 580" cuda12
NV="570.10.01, 8.9" want "driver below 575" ""
NVPATH=""
amd 110501:0;             want "Strix Halo" rocm-gfx1151
amd 120001:17163091968;   want "RX 9070" rocm-gfx120x
amd 110000:25753026560;   want "RX 7900" rocm-gfx110x
amd 110002:8573157376;    want "RX 7600" rocm-gfx110x
amd 110500:0;             want "890M iGPU" ""
amd 110003:0;             want "780M iGPU" ""
amd 100306:0 110000:25753026560; want "iGPU listed before the RX 7900" rocm-gfx110x
amd 100300:17163091968;   want "RX 6800" ""
rm -rf "$T/kfd";          want "no GPU (Intel)" ""
STRATA_IMAGE=x:1-sycl want "override wins" "x:1-sycl"
[ "$fails" = 0 ] && echo "all passed" || { echo "$fails failed"; exit 1; }
