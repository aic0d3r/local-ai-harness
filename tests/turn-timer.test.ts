// run: bun test tests/   (turn-timer clears its interval on session switch and shutdown)
import { expect, test } from "bun:test";
import turnTimer from "../extensions/turn-timer.ts";

test("a question nobody answers notifies; an answered one, one outside a run, and HARNESS_NOTIFY_SECS=0 do not", async () => {
	const handlers: Record<string, any> = {};
	turnTimer({ on: (e: string, fn: any) => { handlers[e] = fn; } } as any);
	const origTimeout = globalThis.setTimeout, origClear = globalThis.clearTimeout, origWrite = process.stdout.write;
	let pending: (() => void) | undefined;
	const out: string[] = [];
	globalThis.setTimeout = ((fn: any) => { pending = fn; return { unref() {} }; }) as any;
	globalThis.clearTimeout = (() => { pending = undefined; }) as any;
	process.stdout.write = ((s: string) => { out.push(s); return true; }) as any;
	const env = process.env.HARNESS_NOTIFY_SECS;
	delete process.env.HARNESS_NOTIFY_SECS;
	try {
		const ctx = { mode: "tui" };
		handlers.ui_prompt_start({}, ctx); // idle: a menu the user opened
		expect(pending).toBeUndefined();
		await handlers.before_agent_start();
		handlers.ui_prompt_start({}, ctx);
		handlers.ui_prompt_end();
		expect(pending).toBeUndefined();
		handlers.ui_prompt_start({}, { mode: "rpc" }); // stdout is the protocol there
		pending!();
		expect(out).toEqual([]);
		handlers.ui_prompt_start({}, ctx);
		pending!();
		expect(out).toHaveLength(1);
		expect(out[0]).toContain("Waiting for your answer");
		process.env.HARNESS_NOTIFY_SECS = "0";
		handlers.ui_prompt_start({}, ctx);
		expect(pending).toBeUndefined();
	} finally {
		if (env === undefined) delete process.env.HARNESS_NOTIFY_SECS; else process.env.HARNESS_NOTIFY_SECS = env;
		globalThis.setTimeout = origTimeout;
		globalThis.clearTimeout = origClear;
		process.stdout.write = origWrite;
	}
});

test("turn-timer replaces previous interval on session_start and clears on session_shutdown", async () => {
	const handlers: Record<string, any> = {};
	turnTimer({ on: (e: string, fn: any) => { handlers[e] = fn; } } as any);

	const origSet = globalThis.setInterval;
	const origClear = globalThis.clearInterval;
	let nextId = 1;
	const active = new Set<number>();
	globalThis.setInterval = (() => {
		const id = nextId++;
		active.add(id);
		return { id, unref() {} } as any;
	}) as any;
	globalThis.clearInterval = ((h: any) => { active.delete(h?.id); }) as any;

	try {
		const ctx = { ui: { setStatus: () => {}, theme: { fg: (_c: string, t: string) => t } } };
		await handlers.session_start({}, ctx);
		expect(active.size).toBe(1);
		await handlers.session_start({}, ctx);
		await handlers.session_start({}, ctx);
		expect(active.size).toBe(1); // prior intervals cleared
		await handlers.session_shutdown({}, ctx);
		expect(active.size).toBe(0);
	} finally {
		globalThis.setInterval = origSet;
		globalThis.clearInterval = origClear;
	}
});
