// run: bun test tests/   (turn-timer clears its interval on session switch and shutdown)
import { expect, test } from "bun:test";
import turnTimer from "../extensions/turn-timer.ts";

test("an unanswered question notifies and is closed on the answer; none when answered, idle, or HARNESS_NOTIFY_SECS=0", async () => {
	const handlers: Record<string, any> = {};
	let desktop = true;
	const ran: string[] = [];
	const exec = async (cmd: string, args: string[]) => { ran.push([cmd, ...args].join(" ")); return desktop ? { code: 0, stdout: "7\n" } : { code: 1, stdout: "" }; };
	turnTimer({ on: (e: string, fn: any) => { handlers[e] = fn; }, exec } as any);
	const origTimeout = globalThis.setTimeout, origClear = globalThis.clearTimeout, origWrite = process.stdout.write;
	const env = { ...process.env }, platform = process.platform;
	let pending: (() => void) | undefined;
	const out: string[] = [];
	const settle = async () => { for (let i = 0; i < 5; i++) await null; };
	globalThis.setTimeout = ((fn: any) => { pending = fn; return { unref() {} }; }) as any;
	globalThis.clearTimeout = (() => { pending = undefined; }) as any;
	process.stdout.write = ((s: string) => { out.push(s); return true; }) as any;
	delete process.env.HARNESS_NOTIFY_SECS;
	delete process.env.SSH_CONNECTION;
	Object.defineProperty(process, "platform", { value: "linux" });
	try {
		const ctx = { mode: "tui" };
		handlers.ui_prompt_start({}, ctx); // idle: a menu the user opened
		expect(pending).toBeUndefined();
		await handlers.before_agent_start();
		handlers.ui_prompt_start({}, ctx);
		await handlers.ui_prompt_end();
		expect(pending).toBeUndefined();
		expect(ran).toEqual([]);
		handlers.ui_prompt_start({}, { mode: "rpc" }); // Paseo notifies by itself
		expect(pending).toBeUndefined();
		// answered before notify-send returned: it is still closed
		handlers.ui_prompt_start({}, ctx);
		pending!();
		await handlers.ui_prompt_end();
		expect(ran[0]).toStartWith("notify-send -p -a pi -u critical -- pi Waiting for your answer");
		expect(ran[1]).toEndWith("CloseNotification 7");
		expect(ran).toHaveLength(2);
		desktop = false; // the terminal's own way
		handlers.ui_prompt_start({}, ctx);
		pending!();
		await settle();
		expect(out).toHaveLength(1);
		expect(out[0]).toContain("Waiting for your answer");
		// over ssh notify-send would reach the wrong machine
		process.env.SSH_CONNECTION = "x";
		const n = ran.length;
		handlers.ui_prompt_start({}, ctx);
		pending!();
		await settle();
		expect(ran).toHaveLength(n);
		expect(out).toHaveLength(2);
		process.env.HARNESS_NOTIFY_SECS = "0";
		handlers.ui_prompt_start({}, ctx);
		expect(pending).toBeUndefined();
	} finally {
		Object.defineProperty(process, "platform", { value: platform });
		for (const k of ["HARNESS_NOTIFY_SECS", "SSH_CONNECTION"]) if (env[k] === undefined) delete process.env[k]; else process.env[k] = env[k];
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
