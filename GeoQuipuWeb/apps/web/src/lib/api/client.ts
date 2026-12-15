// Cliente HTTP tipado autogenerado para GeoQuipu API (`/api/v1`).

import type {
	ClassicStatsRequest,
	DatasetInfo,
	DecisionBriefRequest,
	DecisionBriefResponse,
	HealthResponse,
	IndicatorQueryRequest,
	IndicatorQueryResponse,
	IntercensalQueryRequest,
	IntercensalQueryResponse,
	JobQueuedResponse,
	JobStatusResponse,
	MethodologyNoteResponse,
	MetricDetail,
	MetricSummaryItem,
	ProblemDetail,
	SpatialStatsRequest,
	TerritoryBenchmarkRequest,
	TerritoryBenchmarkResponse,
	TerritoryProfile,
	TerritoryRankRequest,
	TerritoryRankResponse,
	TerritoryResolveResponse,
} from './types';

export class GeoQuipuHttpError extends Error {
	readonly status: number;
	readonly problem: ProblemDetail | null;

	constructor(status: number, message: string, problem: ProblemDetail | null = null) {
		super(message);
		this.name = 'GeoQuipuHttpError';
		this.status = status;
		this.problem = problem;
	}
}

export type ArrowStreamOrJobResult =
	| { kind: 'arrow'; buffer: ArrayBuffer }
	| { kind: 'job'; job: JobQueuedResponse };

export class GeoQuipuApiClient {
	private readonly baseUrl: string;
	private readonly fetchFn: typeof fetch;

	constructor(baseUrl = 'http://127.0.0.1:8000', fetchFn: typeof fetch = fetch) {
		this.baseUrl = baseUrl.replace(/\/+$/, '');
		this.fetchFn = fetchFn;
	}

	private async buildHttpError(resp: Response, path: string): Promise<GeoQuipuHttpError> {
		let problem: ProblemDetail | null = null;
		try {
			problem = (await resp.json()) as ProblemDetail;
		} catch {
			problem = null;
		}
		return new GeoQuipuHttpError(
			resp.status,
			problem?.detail ?? `Error HTTP ${resp.status} en ${path}`,
			problem,
		);
	}

	private async requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
		const headers = new Headers(init.headers);
		headers.set('Accept', 'application/json');
		if (init.body && !headers.has('Content-Type')) {
			headers.set('Content-Type', 'application/json');
		}
		const resp = await this.fetchFn(`${this.baseUrl}${path}`, { ...init, headers });
		if (!resp.ok) {
			throw await this.buildHttpError(resp, path);
		}
		return (await resp.json()) as T;
	}

	async requestArrowBuffer(path: string, body: unknown): Promise<ArrayBuffer> {
		const resp = await this.fetchFn(`${this.baseUrl}${path}`, {
			method: 'POST',
			headers: {
				Accept: 'application/vnd.apache.arrow.stream',
				'Content-Type': 'application/json',
			},
			body: JSON.stringify(body),
		});
		if (!resp.ok) {
			throw await this.buildHttpError(resp, path);
		}
		return await resp.arrayBuffer();
	}

	async requestArrowOrJob(path: string, body: unknown): Promise<ArrowStreamOrJobResult> {
		const resp = await this.fetchFn(`${this.baseUrl}${path}`, {
			method: 'POST',
			headers: {
				Accept: 'application/vnd.apache.arrow.stream',
				'Content-Type': 'application/json',
			},
			body: JSON.stringify(body),
		});
		if (!resp.ok) {
			throw await this.buildHttpError(resp, path);
		}
		if (resp.status === 202 || resp.headers.get('content-type')?.includes('application/json')) {
			return { kind: 'job', job: (await resp.json()) as JobQueuedResponse };
		}
		return { kind: 'arrow', buffer: await resp.arrayBuffer() };
	}

	getHealth(): Promise<HealthResponse> {
		return this.requestJson<HealthResponse>('/api/v1/health');
	}

	getDatasets(): Promise<DatasetInfo[]> {
		return this.requestJson<DatasetInfo[]>('/api/v1/catalog/datasets');
	}

	getMetrics(params?: {
		dataset_id?: string;
		dominio?: string;
		comparable_con?: string;
	}): Promise<MetricSummaryItem[]> {
		const qs = new URLSearchParams();
		if (params?.dataset_id) qs.set('dataset_id', params.dataset_id);
		if (params?.dominio) qs.set('dominio', params.dominio);
		if (params?.comparable_con) qs.set('comparable_con', params.comparable_con);
		const suffix = qs.toString() ? `?${qs.toString()}` : '';
		return this.requestJson<MetricSummaryItem[]>(`/api/v1/catalog/metrics${suffix}`);
	}

	getMetricDetail(metricId: string): Promise<MetricDetail> {
		return this.requestJson<MetricDetail>(
			`/api/v1/catalog/metrics/${encodeURIComponent(metricId)}`,
		);
	}

	getMethodology(params?: {
		metric_id?: string;
		nota_id?: string;
	}): Promise<MethodologyNoteResponse> {
		const qs = new URLSearchParams();
		if (params?.metric_id) qs.set('metric_id', params.metric_id);
		if (params?.nota_id) qs.set('nota_id', params.nota_id);
		const suffix = qs.toString() ? `?${qs.toString()}` : '';
		return this.requestJson<MethodologyNoteResponse>(`/api/v1/catalog/methodology${suffix}`);
	}

	resolveTerritory(params: {
		q: string;
		dataset_id?: string;
		geo_level?: string;
		limit?: number;
	}): Promise<TerritoryResolveResponse> {
		const qs = new URLSearchParams({ q: params.q });
		if (params.dataset_id) qs.set('dataset_id', params.dataset_id);
		if (params.geo_level) qs.set('geo_level', params.geo_level);
		if (params.limit !== undefined) qs.set('limit', String(params.limit));
		return this.requestJson<TerritoryResolveResponse>(`/api/v1/territory/resolve?${qs.toString()}`);
	}

	getTerritoryProfile(geoId: string, datasetId = 'censo_2017'): Promise<TerritoryProfile> {
		const qs = new URLSearchParams({ dataset_id: datasetId });
		return this.requestJson<TerritoryProfile>(
			`/api/v1/territory/${encodeURIComponent(geoId)}?${qs.toString()}`,
		);
	}

	queryIndicator(payload: IndicatorQueryRequest): Promise<IndicatorQueryResponse> {
		return this.requestJson<IndicatorQueryResponse>('/api/v1/query/indicator', {
			method: 'POST',
			body: JSON.stringify(payload),
		});
	}

	queryIndicatorArrow(payload: IndicatorQueryRequest): Promise<ArrayBuffer> {
		return this.requestArrowBuffer('/api/v1/query/indicator', payload);
	}

	queryIntercensal(payload: IntercensalQueryRequest): Promise<IntercensalQueryResponse> {
		return this.requestJson<IntercensalQueryResponse>('/api/v1/query/intercensal', {
			method: 'POST',
			body: JSON.stringify(payload),
		});
	}

	queryIntercensalArrow(payload: IntercensalQueryRequest): Promise<ArrayBuffer> {
		return this.requestArrowBuffer('/api/v1/query/intercensal', payload);
	}

	rankTerritories(payload: TerritoryRankRequest): Promise<TerritoryRankResponse> {
		return this.requestJson<TerritoryRankResponse>('/api/v1/decision/rank', {
			method: 'POST',
			body: JSON.stringify(payload),
		});
	}

	benchmarkTerritory(payload: TerritoryBenchmarkRequest): Promise<TerritoryBenchmarkResponse> {
		return this.requestJson<TerritoryBenchmarkResponse>('/api/v1/decision/benchmark', {
			method: 'POST',
			body: JSON.stringify(payload),
		});
	}

	buildDecisionBrief(payload: DecisionBriefRequest): Promise<DecisionBriefResponse> {
		return this.requestJson<DecisionBriefResponse>('/api/v1/decision/brief', {
			method: 'POST',
			body: JSON.stringify(payload),
		});
	}

	runClassicStats(
		payload: ClassicStatsRequest,
	): Promise<Record<string, unknown> | JobQueuedResponse> {
		return this.requestJson<Record<string, unknown> | JobQueuedResponse>('/api/v1/stats/classic', {
			method: 'POST',
			body: JSON.stringify(payload),
		});
	}

	runClassicStatsArrow(payload: ClassicStatsRequest): Promise<ArrowStreamOrJobResult> {
		return this.requestArrowOrJob('/api/v1/stats/classic', payload);
	}

	runSpatialStats(
		payload: SpatialStatsRequest,
	): Promise<Record<string, unknown> | JobQueuedResponse> {
		return this.requestJson<Record<string, unknown> | JobQueuedResponse>('/api/v1/stats/spatial', {
			method: 'POST',
			body: JSON.stringify(payload),
		});
	}

	runSpatialStatsArrow(payload: SpatialStatsRequest): Promise<ArrowStreamOrJobResult> {
		return this.requestArrowOrJob('/api/v1/stats/spatial', payload);
	}

	getJobStatus(jobId: string): Promise<JobStatusResponse> {
		return this.requestJson<JobStatusResponse>(`/api/v1/jobs/${encodeURIComponent(jobId)}`);
	}
}
