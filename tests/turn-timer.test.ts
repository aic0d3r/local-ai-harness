// run: bun test tests/   (turn-timer clears its interval on session switch and shutdown)
import { expect, test } from "bun:test";
import turnTimer from "../extensions/turn-timer.ts";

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
