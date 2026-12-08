import { DurableObject } from "cloudflare:workers";
import { Hono } from "hono";

const PORT = 8080;
const INACTIVITY_TIMEOUT_MS = 2 * 60 * 1000;

export class MyContainer extends DurableObject<Env> {
	private starting: Promise<void> | undefined;
	private monitoring: Promise<void> | undefined;

	constructor(ctx: DurableObjectState, env: Env) {
		super(ctx, env);
		const container = ctx.container;
		if (container?.running) {
			// Restore the timeout and exit monitoring after a DO restart.
			void ctx.blockConcurrencyWhile(() =>
				container.setInactivityTimeout(INACTIVITY_TIMEOUT_MS),
			);
			this.observeExit();
		}
	}

	async fetch(request: Request): Promise<Response> {
		// Share startup across concurrent requests, including after a failed attempt.
		this.starting ??= this.startAndWaitForPort().finally(() => {
			this.starting = undefined;
		});
		await this.starting;

		const publicUrl = new URL(request.url);
		const url = new URL(publicUrl);
		url.protocol = "http:";
		url.host = "container";
		url.port = "";
		const forwarded = new Request(url, request);
		forwarded.headers.delete("host");
		forwarded.headers.set("x-forwarded-host", publicUrl.host);
		forwarded.headers.set("x-handly-forwarded-proto", publicUrl.protocol.slice(0, -1));
		return this.ctx.container!.getTcpPort(PORT).fetch(
			new Request(forwarded, { redirect: "manual" }),
		);
	}

	private async startAndWaitForPort(): Promise<void> {
		const container = this.ctx.container!;
		if (!container.running) {
			const { DATABASE_URL, SECRET_KEY, DJANGO_ALLOWED_HOSTS } = this.env;
			if (!DATABASE_URL || !SECRET_KEY || !DJANGO_ALLOWED_HOSTS.trim()) {
				throw new Error("Set DATABASE_URL, SECRET_KEY, and DJANGO_ALLOWED_HOSTS for Handly.");
			}
			container.start({
				image: container.images.base,
				instance: "lite",
				enableInternet: true,
				env: {
					DATABASE_URL,
					SECRET_KEY,
					DJANGO_ALLOWED_HOSTS: `${DJANGO_ALLOWED_HOSTS},container`,
				},
			});
		}
		this.observeExit();
		await container.setInactivityTimeout(INACTIVITY_TIMEOUT_MS);

		// running means startup was requested, not that the HTTP server is ready.
		const port = container.getTcpPort(PORT);
		for (let attempt = 0; attempt < 100; attempt++) {
			try {
				const response = await port.fetch("http://container/health", {
					signal: AbortSignal.timeout(1000),
				});
				await response.body?.cancel();
				if (response.ok) return;
			} catch {
				// The port may not be listening yet. Retry the readiness probe only.
			}
			await scheduler.wait(200);
		}
		throw new Error("Container did not become ready on port 8080");
	}

	private observeExit(): void {
		if (this.monitoring) return;
		this.monitoring = this.ctx
			.container!.monitor()
			.then(() => console.log("Container exited successfully"))
			.catch((error: unknown) => console.error("Container failed:", error))
			.finally(() => {
				this.monitoring = undefined;
			});
		this.ctx.waitUntil(this.monitoring);
	}
}

const app = new Hono<{ Bindings: Env }>();

app.all("*", (c) =>
	c.env.MY_CONTAINER.getByName("handly").fetch(c.req.raw),
);

app.onError((error, c) => {
	console.error("Container request failed:", error);
	return c.text(
		"Handly is temporarily unavailable. Please try again shortly.",
		502,
	);
});

export default app;
