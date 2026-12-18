#!/usr/bin/env python3
"""halogen-top.sh --replay: per-request rates never show an impossible number.

Fixture: 23 real scrapes of loom-serve under 3-4 concurrent requests (2026-12-19). Its token counters move
every epoch but request time only at completion, so the old math printed 24900.01k and 0.0 decode t/s here.
"""
import os, re, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV = """epoch,prompt_tokens,prompt_seconds,pred_tokens,pred_seconds,requests,cache_hits,cache_misses,tokens_saved,draft_acc,draft_rounds,kv,proc,queued
1797612925.875,2522259.0,2532.1708,654205.0,9093.6895,1167.0,0.0,0.0,0.0,391947.0,480227.0,0.907,4.0,0.0
1797612926.880,2523625.0,2533.348,654338.0,9093.13,1168.0,0.0,0.0,0.0,392022.0,480325.0,0.9124,4.0,0.0
1797612927.885,2523784.0,2533.4781,654563.0,9105.0361,1169.0,0.0,0.0,0.0,392150.0,480482.0,0.9153,4.0,0.0
1797612928.889,2523784.0,2533.4781,654803.0,9117.1546,1170.0,0.0,0.0,0.0,392289.0,480652.0,0.7925,3.0,0.0
1797612929.893,2523844.0,2533.6213,655040.0,9117.0114,1170.0,0.0,0.0,0.0,392426.0,480814.0,0.9177,4.0,0.0
1797612930.897,2523844.0,2533.6213,655309.0,9117.0114,1170.0,0.0,0.0,0.0,392591.0,480997.0,0.9177,4.0,0.0
1797612931.902,2523844.0,2533.6213,655574.0,9121.869,1171.0,0.0,0.0,0.0,392753.0,481180.0,0.7937,3.0,0.0
1797612932.906,2524292.0,2534.0329,655769.0,9127.6953,1172.0,0.0,0.0,0.0,392864.0,481316.0,0.9221,4.0,0.0
1797612933.912,2524292.0,2534.0329,656038.0,9132.2785,1173.0,0.0,0.0,0.0,393029.0,481499.0,0.7981,3.0,0.0
1797612934.918,2524479.0,2534.2182,656242.0,9132.0932,1173.0,0.0,0.0,0.0,393147.0,481641.0,0.9238,4.0,0.0
1797612935.923,2524479.0,2534.2182,656501.0,9132.0932,1173.0,0.0,0.0,0.0,393302.0,481817.0,0.9238,4.0,0.0
1797612936.926,2525256.0,2534.5659,656680.0,9139.4965,1175.0,0.0,0.0,0.0,393407.0,481942.0,0.9285,4.0,0.0
1797612937.931,2525280.0,2536.4434,656929.0,9139.4965,1177.0,0.0,0.0,0.0,393550.0,482114.0,0.804,3.0,0.0
1797612938.935,2525455.0,2536.624,657162.0,9139.3159,1177.0,0.0,0.0,0.0,393687.0,482276.0,0.9297,4.0,0.0
1797612939.940,2525455.0,2536.624,657397.0,9140.9293,1178.0,0.0,0.0,0.0,393827.0,482444.0,0.8049,3.0,0.0
1797612940.945,2525532.0,2536.624,657624.0,9151.6998,1180.0,0.0,0.0,0.0,393974.0,482603.0,0.6824,2.0,0.0
1797612941.950,2526238.0,2537.6215,657771.0,9151.3412,1181.0,0.0,0.0,0.0,394065.0,482720.0,0.8103,3.0,0.0
1797612942.954,2526345.0,2537.7917,657959.0,9151.171,1181.0,0.0,0.0,0.0,394161.0,482862.0,0.9358,4.0,0.0
1797612943.958,2527930.0,2540.1242,658090.0,9150.5738,1182.0,0.0,0.0,0.0,394242.0,482950.0,0.9421,4.0,0.0
1797612944.963,2528002.0,2540.2729,658319.0,9152.3626,1183.0,0.0,0.0,0.0,394376.0,483105.0,0.9426,4.0,0.0
1797612945.968,2528002.0,2540.2729,658550.0,9152.3626,1183.0,0.0,0.0,0.0,394503.0,483266.0,0.9426,4.0,0.0
1797612946.972,2528002.0,2540.2729,658770.0,9155.9449,1184.0,0.0,0.0,0.0,394629.0,483418.0,0.9475,4.0,0.0
1797612947.977,2529086.0,2540.7479,658958.0,9155.4699,1184.0,0.0,0.0,0.0,394725.0,483556.0,0.9475,4.0,0.0
"""


# strix llama.cpp: prompt tokens are booked per batch while decode lands at finish, and there is no request counter.
# Three prefill batches then one finish must print one row, not one per batch.
HDR = CSV.splitlines()[0]
STRIX = HDR + "\n" + "\n".join(f"{t},{p},{p/1000},{g},{g/100},0,0,0,0,0,0,0,1,0" for t, p, g in (
    (100, 0, 0), (101, 300, 0), (102, 600, 0), (103, 900, 200))) + "\n"


def run(*flags, csv=CSV):
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
        f.write(csv)
    try:
        out = subprocess.run(["bash", os.path.join(ROOT, "scripts/halogen-top.sh"), *flags, "--replay", f.name],
                             capture_output=True, text=True, timeout=30)
    finally:
        os.unlink(f.name)
    assert out.returncode == 0, out.stderr
    lines = [ln.split("  |  ")[0] for ln in out.stdout.splitlines()]  # drop the since-start tail
    assert lines, "replay printed no finished requests"
    return lines


def rates(line, phase):
    """the t/s value after 'prefill'/'decode', None for '—'/'cached'"""
    m = re.search(phase + r" +[\d,]+ tok +(?:~|\s)*([\d.]+) t/s", line)
    return float(m.group(1)) if m else None


# generic counter math: every printed rate is plausible, and the out-of-step windows show "—" instead of 0 or 24900k
generic = run()
for ln in generic:
    for phase, cap in (("prefill", 200_000), ("decode", 5_000)):
        v = rates(ln, phase)
        assert v is None or 0 < v <= cap, ln
assert any("—" in ln.split("decode")[1] for ln in generic), "expected an untimed decode window to read —"
assert any(rates(ln, "decode") for ln in generic), "expected some timed decode rates"
assert any("~" in ln for ln in generic), "concurrent rows should carry the ~ mark"

# loom: tokens and time are never in step per request, so no per-request rate is printed at all
loom = run("--loom")
for ln in loom:
    assert rates(ln, "prefill") is None and rates(ln, "decode") is None, ln

strix = run("--llama", csv=STRIX)
assert len(strix) == 1 and "900 tok" in strix[0] and rates(strix[0], "prefill") == 1000.0 \
    and rates(strix[0], "decode") == 100.0, strix

print(f"ok: {len(generic)} generic rows, {len(loom)} loom rows, no impossible rates")
sys.exit(0)
