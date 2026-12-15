import { env } from '$env/dynamic/private';
import type { Handle } from '@sveltejs/kit';

const HOP_BY_HOP_HEADERS = new Set([
	'connection',
	'keep-alive',
	'proxy-authenticate',
	'proxy-authorization',
	'te',
	'trailer',
	'transfer-encoding',
	'upgrade',
	'host',
	'content-length'
]);

/**
 * Proxy inverso transparente `/api/*` hacia FastAPI (`INTERNAL_API_BASE`).
 * Preserva HTTP `Range` (`206` para PMTiles), flujos binarios Arrow IPC y `text/event-stream` (SSE).
 */
export const handle: Handle = async ({ event, resolve }) => {
	if (!event.url.pathname.startsWith('/api/')) {
		return resolve(event);
	}

	const apiBase = (env.INTERNAL_API_BASE || 'http://127.0.0.1:8000').replace(/\/+$/, '');
	const targetUrl = `${apiBase}${event.url.pathname}${event.url.search}`;

	const forwardHeaders = new Headers();
	for (const [key, value] of event.request.headers.entries()) {
		if (!HOP_BY_HOP_HEADERS.has(key.toLowerCase())) {
			forwardHeaders.set(key, value);
		}
	}

	const hasBody = event.request.method !== 'GET' && event.request.method !== 'HEAD';
	const init: RequestInit & { duplex?: 'half' } = {
		method: event.request.method,
		headers: forwardHeaders
	};
	if (hasBody && event.request.body) {
		init.body = event.request.body;
		init.duplex = 'half';
	}

	try {
		const upstream = await fetch(targetUrl, init);
		const respHeaders = new Headers();
		for (const [key, value] of upstream.headers.entries()) {
			if (!HOP_BY_HOP_HEADERS.has(key.toLowerCase())) {
				respHeaders.set(key, value);
			}
		}
		return new Response(upstream.body, {
			status: upstream.status,
			statusText: upstream.statusText,
			headers: respHeaders
		});
	} catch {
		return new Response(
			JSON.stringify({
				type: 'about:blank',
				title: 'Servicio API no disponible',
				status: 502,
				detail: 'No se pudo conectar con el backend analítico de GeoQuipu (`INTERNAL_API_BASE`).',
				code: 'UPSTREAM_UNAVAILABLE'
			}),
			{
				status: 502,
				headers: {
					'Content-Type': 'application/problem+json; charset=utf-8'
				}
			}
		);
	}
};
