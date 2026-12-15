import { QueryClient } from '@tanstack/svelte-query';
import {
	GeoQuipuApiClient,
	GeoQuipuHttpError,
	type JobStatusResponse
} from '$lib/api';

/**
 * Crea cliente HTTP hacia `/api/v1/*` usando rutas relativas por defecto
 * (enrutadas transparentemente por Vite proxy en dev y `hooks.server.ts` en Node/Docker).
 */
export function createGeoQuipuClient(fetchFn: typeof fetch = fetch): GeoQuipuApiClient {
	return new GeoQuipuApiClient('', fetchFn);
}

export function createBrowserQueryClient(): QueryClient {
	return new QueryClient({
		defaultOptions: {
			queries: {
				staleTime: 60_000,
				gcTime: 300_000,
				retry: 1,
				refetchOnWindowFocus: false
			}
		}
	});
}

export function formatApiErrorMessage(error: unknown): string {
	if (error instanceof GeoQuipuHttpError) {
		const code = error.problem?.code ? `[${error.problem.code}] ` : '';
		const extSuggestion = error.problem?.extensions?.suggestion;
		const suggestion =
			typeof extSuggestion === 'string' && extSuggestion.length > 0
				? ` Sugerencia: ${extSuggestion}`
				: '';
		return `${code}${error.message}${suggestion}`;
	}
	if (error instanceof Error) {
		return error.message;
	}
	return 'Ocurrió un error inesperado al consultar la API analítica.';
}

export async function pollJobUntilDone(
	client: GeoQuipuApiClient,
	jobId: string,
	options: {
		intervalMs?: number;
		maxAttempts?: number;
		signal?: AbortSignal;
		onTick?: (status: JobStatusResponse) => void;
	} = {}
): Promise<JobStatusResponse> {
	const intervalMs = options.intervalMs ?? 500;
	const maxAttempts = options.maxAttempts ?? 120;

	for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
		if (options.signal?.aborted) {
			throw new Error('Operación cancelada por el usuario.');
		}
		const status = await client.getJobStatus(jobId);
		options.onTick?.(status);
		if (status.status === 'done') {
			return status;
		}
		if (status.status === 'failed') {
			throw new Error(status.error || `El cálculo en segundo plano (${jobId}) falló.`);
		}
		await new Promise((resolve) => setTimeout(resolve, intervalMs));
	}

	throw new Error(`Tiempo de espera agotado para el trabajo ${jobId}.`);
}
