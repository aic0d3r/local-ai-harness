// harness-status: /usage runs scripts/usage-stats.py inside pi; a footer status shows halogen load.
//   /usage [--all] [--top N]     (HARNESS_REPO overrides the repo path)
// Footer: "halogen kv 14% · 1 run · 0 wait · 62 t/s" polled from :8731/metrics every 5s; hidden when unreachable.
// Any other provider: "speed pf 1.2k/s · 41 t/s" timed client-side per reply (the monitor dashboard reads /metrics
// where the engine has one), each reply appended to <agent dir>/harness-speed.jsonl for `./harness monitor`.
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { type ExtensionAPI, FooterComponent, getAgentDir } from "@earendil-works/pi-coding-agent";
import { truncateToWidth, visibleWidth } from "@earendil-works/pi-tui";
import { profile, sidecarOn, weights, ev } from "../harness-profile/index.ts";
import { fmtTurn, renderCustomFooter } from "./footer.ts";
import { otherOwner } from "./session-lock.ts";

const BASE = process.env.HALOGEN_URL || "http://127.0.0.1:8731";
// setup.sh writes the repo path to <agent dir>/harness-repo
const recorded = (() => { try { return fs.readFileSync(path.join(getAgentDir(), "harness-repo"), "utf8").trim(); } catch { return ""; } })();
const REPO = process.env.HARNESS_REPO || recorded || path.join(os.homedir(), "coding", "local-ai-harness");
const metric = (txt: string, k: string) => { const m = txt.match(new RegExp(`^${k.replace(":", ":")}\\s+([0-9.eE+-]+)`, "m")); return m ? Number(m[1]) : undefined; };

// Local inference providers vs cloud providers (cloud models hide server-side thinking before first delta or batch
// multi-step ACP usage, making client-side t/s and prefill rates misleading).
const LOCAL_PROVIDERS = new Set(["halogen", "strata", "gufo", "llamacpp", "llamacpp-tiny", "llama-server", "vllm", "ollama", "osmos", "ciru", "kyojin", "lmstudio"]);
const LOCAL_HOST = /^https?:\/\/(localhost|127(?:\.\d{1,3}){3}|\[::1\]|0\.0\.0\.0)(?::\d+)?(?:\/|$)/i;
export const isLocalModel = (m?: { provider?: string; baseUrl?: string } | null): boolean =>
	!!m && (LOCAL_PROVIDERS.has(m.provider ?? "") || (typeof m.baseUrl === "string" && LOCAL_HOST.test(m.baseUrl)));

// Sum branch usage while deduplicating antigravity ACP's intermediate running estimates (cacheRead === 0) within a turn,
// which are superseded by the turn-end exact usage (cacheRead > 0) and otherwise inflate input/output and drag cache% down.
export const sumBranchUsage = (entries: any[]) => {
	let input = 0, output = 0, cacheRead = 0, cacheWrite = 0, cost = 0;
	let pending: { input: number; output: number; cacheWrite: number; cost: number } | undefined;
	const flush = () => {
		if (!pending) return;
		input += pending.input; output += pending.output; cacheWrite += pending.cacheWrite; cost += pending.cost;
		pending = undefined;
	};
	for (const e of entries) {
		if (e?.type !== "message") continue;
		const m = e.message;
		if (m?.role === "user") { flush(); continue; }
		if (m?.role !== "assistant" || !m.usage) continue;
		const u = m.usage;
		const inp = u.input ?? 0, out = u.output ?? 0, cr = u.cacheRead ?? 0, cw = u.cacheWrite ?? 0, c = u.cost?.total ?? 0;
		if (m.provider === "antigravity" && cr === 0) {
			if (inp || out) {
				if (pending && inp === pending.input && out >= pending.output) pending = { input: inp, output: out, cacheWrite: cw, cost: c };
				else { flush(); pending = { input: inp, output: out, cacheWrite: cw, cost: c }; }
			}
		} else {
			if (m.provider === "antigravity" && cr > 0) pending = undefined;
			else flush();
			input += inp; output += out; cacheRead += cr; cacheWrite += cw; cost += c;
		}
	}
	flush();
	const cacheDenom = cacheRead + input + cacheWrite;
	return { input, output, cacheRead, cacheWrite, cost, cacheHitPercent: cacheRead > 0 && cacheDenom > 0 ? (cacheRead / cacheDenom) * 100 : undefined };
};

// pi's footer prints model.id on the right and offers no hook for it: wrap its render once and swap "(provider) id" for the label.
// The label lives on globalThis so a /reload updates it without wrapping twice.
const FOOTER_LABEL = Symbol.for("harness-status.footer-label");
export const swapModel = (line: string, provider: string, id: string, text: string, width: number) => {
	for (const old of [`(${provider}) ${id}`, id]) {
		const i = line.lastIndexOf(old);
		if (i < 0) continue;
		// eat the padding in front so the right edge stays put; truncate when it is not enough
		const pad = line.slice(0, i).match(/ *$/)![0].length, eat = Math.max(0, Math.min(text.length - old.length, pad - 2));
		return truncateToWidth(line.slice(0, i - eat) + text + line.slice(i + old.length), width, "");
	}
	return line;
};
// the engine's model_label + weights stand in for the primary model they name (halogen's Flash-Next, osmos's DeepSeek);
// secondary models and packs (halogen-flint, osmos-qwen38-ud-iq3_xxs, inkling-2-mini) keep the name /model lists them under.
export const footerLabel = (m: { id: string; name: string }, e: { model_label: string }, weights: string) =>
	m.id === "halogen-qwen3.8-flash-next" || m.id === "osmos-osmos-evo" ? `${e.model_label} · ${weights}` : m.name;
// engine update hint: setup/harness.py saves its last answer here; it reads `strata v0.2.22 → v0.2.23 · notes: …` or ''
const ENGINE_UPDATE = path.join(getAgentDir(), "harness-engine-update.json");
export const updateHint = (saved: { engine?: string; line?: string } | undefined, engine: string) =>
	saved?.line && saved.engine === engine ? `↑ ${saved.line.split(" · ")[0]}` : undefined;
// a reply cut off by its output cap ends the turn with no error and no retry: say why and what to change
export const lengthHint = (m: { model?: string; usage?: { output?: number }; content?: any[] }) => {
	const thinking = !(m.content ?? []).some((c) => c.type === "toolCall" || (c.type === "text" && c.text?.trim()));
	return `Reply cut off at the ${m.usage?.output ?? "?"}-token output cap${thinking ? " while still thinking" : ""}. ` +
		(m.model === "halogen-qwen3.8-flash-next" ? "halogen Flash-Next caps output at 8192: lower the thinking level" : "Raise it with /tune maxTokens <n> or lower the thinking level") + ', then say "continue".';
};
// Compact footer: token/cache counters and the housekeeping statuses are hidden until /footer; the rest is ordered by use
// and packed into whole items per line instead of one alphabetical run that truncates mid-item.
const FOOTER_FULL = Symbol.for("harness-status.footer-full");
const HIDDEN = new Set(["prompt-lint", "sidecar"]);
const ORDER = ["pi-usage", "speed", "halogen", "turn-timer", "engine-update"];
const SEP = "\x1b[2m \u2502 \x1b[22m";
export const packStatuses = (items: string[], width: number) => {
	const lines: string[] = [];
	let cur = "";
	for (const it of items) {
		const next = cur ? cur + SEP + it : it;
		if (cur && visibleWidth(next) > width) { lines.push(cur); cur = it; } else cur = next;
	}
	if (cur) lines.push(cur);
	return lines.map((l) => truncateToWidth(l, width, "..."));
};
export const orderStatuses = (st: Map<string, string>, full: boolean) => {
	const rank = (k: string) => { const i = ORDER.indexOf(k); return i < 0 ? ORDER.length : i; };
	const all = [...st].filter(([, t]) => t).sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b));
	const shown = all.filter(([k]) => full || !HIDDEN.has(k)).map(([, t]) => t.replace(/[\r\n\t]/g, " ").replace(/ +/g, " ").trim());
	return { shown, hidden: all.length - shown.length };
};
const proto: any = FooterComponent.prototype;
if (!proto[FOOTER_LABEL]) {
	proto[FOOTER_LABEL] = true;
	const render = proto.render;
	proto.render = function (this: any, width: number) {
		const full = !!(globalThis as any)[FOOTER_FULL], stats = this.getSessionStats;
		// zeroed token counters make pi's own render skip the ↑ ↓ R W CH parts; cost and context stay
		if (!full && stats) this.getSessionStats = function (this: any) { const s = stats.call(this); return { ...s, usageTotals: { ...s.usageTotals, input: 0, output: 0, cacheRead: 0, cacheWrite: 0 } }; };
		let lines: string[];
		try { lines = render.call(this, width); } finally { delete this.getSessionStats; }
		const l = (globalThis as any)[FOOTER_LABEL], m = this.session?.state?.model;
		if (l && m?.provider === l.provider && lines[1]) lines[1] = swapModel(lines[1], m.provider, m.id, l.text, width);
		const st = this.footerData?.getExtensionStatuses?.();
		if (st?.size && lines.length > 2) {
			const { shown, hidden } = orderStatuses(st, full);
			if (hidden) shown.push(`\x1b[2m+${hidden} hidden (/footer)\x1b[22m`);
			lines = [...lines.slice(0, 2), ...packStatuses(shown, width)];
		}
		return lines;
	};
}

export default function harnessStatus(pi: ExtensionAPI) {
	let timer: ReturnType<typeof setInterval> | undefined;
	let prev: { tok: number; sec: number } | undefined;
	let rate: number | undefined;
	let activeTui: { requestRender(): void } | undefined;
	let turnStart: number | undefined;
	let lastTurn: string | undefined;
	let liveTps: number | undefined;
	let livePfTps: number | undefined;
	let halogenKv: number | undefined;
	let halogenRun: number | undefined;
	let halogenWait: number | undefined;
	const redraw = () => activeTui?.requestRender();

	pi.registerCommand("footer", {
		description: "toggle the full footer (token counters, cache hit, lint and sidecar statuses)",
		handler: async (_args: string, ctx: any) => {
			const g: any = globalThis;
			g[FOOTER_FULL] = !g[FOOTER_FULL];
			redraw();
			ctx.ui.notify(`footer: ${g[FOOTER_FULL] ? "full" : "compact"}`, "info");
		},
	});

	pi.registerCommand("usage", {
		description: "MCP / skill / extension usage report (scripts/usage-stats.py); pass --all for lifetime",
		handler: async (args: string, ctx: any) => {
			ev({ c: "harness-status", k: "usage" });
			const r = await pi.exec("python3", [path.join(REPO, "scripts/usage-stats.py"), ...(args ?? "").split(/\s+/).filter(Boolean)], { cwd: REPO, timeout: 30_000 });
			ctx.ui.notify((r.stdout || r.stderr || "no output").trim(), r.code === 0 ? "info" : "error");
		},
	});

	const poll = async (ctx: any) => {
		try {
			const txt = await (await fetch(`${BASE}/metrics`, { signal: AbortSignal.timeout(2000) })).text();
			const kv = metric(txt, "llamacpp:kv_cache_usage_ratio"), run = metric(txt, "llamacpp:requests_processing"), wait = metric(txt, "halogen:kv_pool_waiting_for_room");
			const ptok = metric(txt, "llamacpp:prompt_tokens_total"), psec = metric(txt, "llamacpp:prompt_seconds_total");
			const tok = metric(txt, "llamacpp:tokens_predicted_total"), sec = metric(txt, "llamacpp:tokens_predicted_seconds_total");
			if (tok !== undefined && sec !== undefined) {
				if (prev && sec > prev.sec) rate = (tok - prev.tok) / (sec - prev.sec); // last decode rate, kept while idle
				prev = { tok, sec };
			}
			// prefill is bursty, so a poll delta is useless: show the since-start average, the number ubatch/batch tuning moves
			const pf = ptok && psec ? ptok / psec : undefined;
			const k = (n: number) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(Math.round(n)));
			halogenKv = kv !== undefined ? kv * 100 : undefined;
			halogenRun = run || undefined;
			halogenWait = wait || undefined;
			liveTps = rate;
			livePfTps = pf;
			const parts = [kv !== undefined ? `kv ${Math.round(kv * 100)}%` : "", run ? `${run} run` : "", wait ? `${wait} wait` : "", pf ? `pf ${k(pf)}/s` : "", rate ? `${k(rate)} t/s` : ""].filter(Boolean);
			ctx.ui.setStatus("halogen", parts.length ? `halogen ${parts.join(" · ")}` : undefined);
			redraw();
		} catch {
			halogenKv = halogenRun = halogenWait = undefined;
			ctx.ui.setStatus("halogen", undefined); // server down or not halogen: show nothing rather than stale numbers
			redraw();
		}
	};

	// footer + polling only while a halogen model is selected; other providers get nothing
	const stop = (ctx: any) => {
		clearInterval(timer); timer = undefined;
		prev = rate = liveTps = livePfTps = halogenKv = halogenRun = halogenWait = undefined;
		ctx.ui.setStatus("halogen", undefined); ctx.ui.setStatus("speed", undefined);
	};
	// pi's footer shows the served id (osmos: osmos-osmos-evo); the engine's profiles.json model_label reads better (footerLabel)
	const label = (m: any) => {
		let text: string | undefined;
		try {
			const e = JSON.parse(fs.readFileSync(path.join(REPO, "config/profiles.json"), "utf8")).engines?.[profile().engine];
			if (m?.provider === profile().provider && e?.model_label) text = footerLabel(m, e, weights());
		} catch {}
		(globalThis as any)[FOOTER_LABEL] = text && { provider: m.provider, text };
	};
	const sync = (m: any, ctx: any) => {
		stop(ctx);
		label(m);
		if (m?.provider !== "halogen") {
			if (isLocalModel(m)) {
				const last = lastSpeedRec(m?.provider, m?.id);
				liveTps = last?.tps;
				livePfTps = last?.pf_tps;
				ctx.ui.setStatus("speed", last?.text);
			}
			return void redraw();
		}
		void poll(ctx);
		timer = setInterval(() => void poll(ctx), 5000);
		timer.unref?.();
	};
	// sidecar badge, any provider: llama-server sleeps (model unloaded) after 10 min idle, wakes on the next request
	let scTimer: ReturnType<typeof setInterval> | undefined;
	const scPoll = async (ctx: any) => {
		let s = "off";
		try {
			const p: any = await (await fetch(`${profile().sidecarUrl}/props`, { signal: AbortSignal.timeout(2000) })).json();
			s = p.is_sleeping ? "asleep" : "on";
		} catch {}
		ctx.ui.setStatus("sidecar", ctx.ui.theme.fg("muted", `sidecar ${s}`));
	};
	const scStop = (ctx: any) => { clearInterval(scTimer); scTimer = undefined; ctx.ui.setStatus("sidecar", undefined); };

	// client-side speed: prefill = uncached prompt tokens / time to first stream event; decode = output / the rest.
	// Time to first event includes queueing and network, so prefill reads a little low.
	let t0 = 0, t1 = 0, deltas = 0;
	const speedLog = path.join(getAgentDir(), "harness-speed.jsonl");
	const k = (n: number) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(Math.round(n)));
	// size and wait beside the rate: short agent-turn prefills read far below ./harness tune's 8K figure (osmos: a 562-token prompt still streams 12 GB of experts)
	const speedText = (pf: number | undefined, pt: number, ttft: number, tps: number | undefined) =>
		`speed ${[pf ? `pf ${k(pf)}/s (${k(pt)} tok, ${ttft.toFixed(1)}s)` : "", tps ? `${k(tps)} t/s` : ""].filter(Boolean).join(" · ")}`;
	// a model switch or restart clears the line: show this model's last measured reply again, with its age, instead of nothing
	const lastSpeedRec = (provider: string | undefined, model: string | undefined) => {
		let lines: string[] = [];
		try { lines = fs.readFileSync(speedLog, "utf8").trim().split("\n"); } catch {}
		for (let i = lines.length - 1; i >= 0; i--) {
			try {
				const r = JSON.parse(lines[i]);
				if (r.provider !== provider || r.model !== model || !(r.pf_tps || r.tps)) continue;
				const min = (Date.now() - Date.parse(r.t)) / 60_000;
				return {
					tps: r.tps as number | undefined,
					pf_tps: r.pf_tps as number | undefined,
					text: `${speedText(r.pf_tps, r.prompt, r.ttft, r.tps)} · ${min < 60 ? `${Math.round(min)}m` : min < 2880 ? `${Math.round(min / 60)}h` : `${Math.round(min / 1440)}d`} ago`,
				};
			} catch {} // a torn line from a crash mid-append
		}
		return undefined;
	};
	// pi skips before_provider_request for built-in cloud providers (anthropic): turn_start starts the clock for every model,
	// before_provider_request narrows it where it fires; a stale t0 from a side request once logged a 77 s "prefill"
	const start = async () => { t0 = Date.now(); t1 = 0; deltas = 0; };
	pi.on("turn_start", start);
	pi.on("before_provider_request", start);
	// only real tokens: osmos sends an empty role chunk at 0.01s, long before prefill ends
	pi.on("message_update", async (e: any) => {
		if (!t0 || !String(e.assistantMessageEvent?.type).endsWith("_delta")) return;
		deltas++;
		t1 ||= Date.now();
	});
	pi.on("message_end", async (e: any, ctx: any) => {
		if (e.message?.role === "assistant" && e.message.stopReason === "length") ctx.ui.notify(lengthHint(e.message), "warning");
	});
	pi.on("message_end", async (e: any, ctx: any) => {
		const m = e.message;
		if (m?.role !== "assistant" || !t0 || !t1 || m.provider === "halogen" || !isLocalModel(ctx.model ?? m) || m.stopReason === "error" || m.stopReason === "aborted") return;
		const u = m.usage ?? {}, t2 = Date.now(), pt = (u.input ?? 0) + (u.cacheWrite ?? 0);
		const ttft = (t1 - t0) / 1000, dec = (t2 - t1) / 1000;
		t0 = 0;
		// a reply that arrived in one burst (osmos sends a whole tool call in one chunk) hides where prefill ended: no rates
		const streamed = deltas >= 3 && dec >= 0.25;
		const pf = streamed && pt >= 256 && ttft > 0 ? pt / ttft : undefined; // tiny uncached tails make a meaningless rate
		const tps = streamed && u.output >= 16 ? u.output / dec : undefined;
		if (pf || tps) {
			liveTps = tps;
			livePfTps = pf;
			ctx.ui.setStatus("speed", speedText(pf, pt, ttft, tps));
			redraw();
		}
		try {
			// ~200 B per reply and lastSpeed reads it all: past 1 MiB keep the newest 2,500 lines, renamed in whole (./harness monitor reopens on a new inode)
			if ((fs.statSync(speedLog, { throwIfNoEntry: false })?.size ?? 0) > 1 << 20) {
				const tmp = `${speedLog}.${process.pid}.tmp`;
				fs.writeFileSync(tmp, fs.readFileSync(speedLog, "utf8").split("\n").slice(-2501).join("\n"));
				fs.renameSync(tmp, speedLog);
			}
			fs.appendFileSync(speedLog, JSON.stringify({ t: new Date(t2).toISOString(), provider: m.provider, model: m.model, prompt: pt, cached: u.cacheRead ?? 0,
				ttft: +ttft.toFixed(2), out: u.output ?? 0, decode_s: +dec.toFixed(2), deltas, pf_tps: pf && +pf.toFixed(0), tps: tps && +tps.toFixed(1) }) + "\n");
		} catch {}
	});

	// one session, two pi processes (Paseo's background agent plus `pi -c` in a terminal) both append to the same session
	// file and run the same work twice: warn the second one
	let lock: string | undefined;
	const lockFor = (f: string) => path.join(getAgentDir(), "session-locks", `${path.basename(f)}.pid`);
	// only with the update check on (./harness config); an answer older than an hour is asked again in the background
	const engineHint = async (ctx: any) => {
		const read = (f: string) => { try { return fs.readFileSync(f, "utf8"); } catch { return ""; } };
		if (read(path.join(getAgentDir(), "harness-update-check")).trim() !== "1") return ctx.ui.setStatus("engine-update", undefined);
		let age = Infinity;
		try { age = Date.now() - fs.statSync(ENGINE_UPDATE).mtimeMs; } catch { /* never checked, or an upgrade just cleared it */ }
		if (age > 3600_000) await pi.exec("python3", [path.join(REPO, "setup", "harness.py"), "update-check"], { timeout: 20_000 }).catch(() => {});
		let saved;
		try { saved = JSON.parse(read(ENGINE_UPDATE)); } catch { /* offline on the first check: no hint */ }
		const t = updateHint(saved, profile().engine);
		ctx.ui.setStatus("engine-update", t && ctx.ui.theme.fg("warning", t));
	};

	const installFooter = (ctx: any) => {
		if (!ctx.hasUI || typeof ctx.ui?.setFooter !== "function") return;
		ctx.ui.setFooter((tui: any, _theme: any, footerData: any) => {
			activeTui = tui;
			const unsub = footerData.onBranchChange?.(() => tui.requestRender());
			const clock = setInterval(() => { if (turnStart !== undefined) tui.requestRender(); }, 1000);
			clock.unref?.();
			return {
				dispose() {
					clearInterval(clock);
					unsub?.();
					if (activeTui === tui) activeTui = undefined;
				},
				invalidate() {},
				render(width: number): string[] {
					const m = ctx.model;
					const lbl = (globalThis as any)[FOOTER_LABEL];
					const modelLabel = (lbl && m?.provider === lbl.provider ? lbl.text : undefined) || m?.name || m?.id || "no-model";
					const usage = ctx.getContextUsage?.();
					const { input, output, cost, cacheHitPercent } = sumBranchUsage(ctx.sessionManager?.getBranch?.() ?? []);
					return renderCustomFooter({
						cwd: ctx.cwd || process.cwd(),
						branch: footerData.getGitBranch?.() || undefined,
						modelLabel,
						thinking: pi.getThinkingLevel?.(),
						contextTokens: usage?.tokens ?? null,
						contextWindow: usage?.contextWindow ?? m?.contextWindow,
						contextPercent: usage?.percent ?? null,
						cacheHitPercent,
						tps: liveTps,
						pfTps: livePfTps,
						halogenKv,
						halogenRun,
						halogenWait,
						turnSeconds: turnStart !== undefined ? Math.floor((Date.now() - turnStart) / 1000) : undefined,
						lastTurn,
						inputTokens: input,
						outputTokens: output,
						cost,
						statuses: footerData.getExtensionStatuses?.() ?? new Map(),
						full: !!(globalThis as any)[FOOTER_FULL],
					}, width);
				},
			};
		});
	};

	pi.on("before_agent_start", async () => { turnStart = Date.now(); redraw(); });
	pi.on("agent_settled", async (e: any) => {
		if (turnStart !== undefined) lastTurn = fmtTurn((Date.now() - turnStart) / 1000) + (e?.aborted ? " (aborted)" : "");
		turnStart = undefined;
		redraw();
	});
	pi.on("thinking_level_select", async () => redraw());

	pi.on("session_start", async (_e: any, ctx: any) => {
		turnStart = undefined;
		installFooter(ctx);
		void engineHint(ctx);
		const f = ctx.sessionManager?.getSessionFile?.();
		if (f) {
			lock = lockFor(f);
			const other = otherOwner(lock);
			if (other) ctx.ui.notify(`This session is also open in pi pid ${other} (Paseo or another terminal?). Both write the same session file and repeat the same work: close one (kill ${other}).`, "warning");
			try { fs.mkdirSync(path.dirname(lock), { recursive: true }); fs.writeFileSync(lock, String(process.pid)); } catch {}
		}
		sync(ctx.model, ctx);
		scStop(ctx);
		if (!sidecarOn()) return;
		void scPoll(ctx);
		scTimer = setInterval(() => void scPoll(ctx), 10_000);
		scTimer.unref?.();
	});
	pi.on("model_select", async (e: any, ctx: any) => sync(e.model, ctx));
	pi.on("session_shutdown", async (_e: any, ctx: any) => {
		stop(ctx); scStop(ctx);
		try { if (lock && fs.readFileSync(lock, "utf8").trim() === String(process.pid)) fs.unlinkSync(lock); } catch {}
		lock = undefined;
	});
}
