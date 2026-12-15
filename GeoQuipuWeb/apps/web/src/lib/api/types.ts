// Archivo autogenerado por `just gen-client` desde `/api/v1/openapi.json`.

export interface AnalysisProvenance {
	release_id: string;
	catalog_version: string;
	dataset_id: string;
	comparison_dataset_id?: string | null;
	metric_id: string;
	metric_version: number;
	geo_level: string;
	territory_scope: string;
	source_table: string;
	n_units: number;
	n_units_suppressed: number;
	n_observations_valid: number;
	n_excluded_or_missing: number;
	harmonization?: HarmonizationProvenance | null;
	statistical_methods?: string[];
	spatial_weights?: SpatialWeightsProvenance | null;
	random_seed?: number | null;
	warnings?: string[];
	citation: string;
	execution_ms: number;
}

export interface BenchmarkReference {
	geo_level: string;
	geo_id: string;
	nombre: string;
	display_value?: number | null;
	ci_low?: number | null;
	ci_high?: number | null;
	delta_vs_ref?: number | null;
	comparison_status?: "above_reference" | "below_reference" | "indistinguishable" | "unavailable";
}

export interface ChatHistoryMessage {
	role: "user" | "assistant";
	content: string;
}

export interface ChatStreamRequest {
	message: string;
	session_id?: string | null;
	history?: ChatHistoryMessage[];
	dataset_id?: string;
	active_geo_id?: string | null;
	response_mode?: "concise" | "visual";
	audience_mode?: "simple" | "technical";
	user_profile?: "general" | "gestion_publica" | "emprendedor" | "periodista" | "investigador";
}

export interface ClassicStatsRequest {
	operation: "wilson_ci" | "empirical_bayes";
	params?: Record<string, unknown>;
	rows?: Record<string, unknown>[] | null;
	dataset_id?: string | null;
	metric_id?: string | null;
	agg_ratio?: "hogares_sobre_pob" | "viviendas_sobre_pob" | null;
	geo_level?: GeoLevel;
	parent_geo_id?: string | null;
}

export type ComparabilityLevel = "exacta" | "homologada" | "no_comparable";

export interface DatasetInfo {
	dataset_id: string;
	version: string;
	nombre: string;
	nombre_corto: string;
	fecha_referencia: string;
	anio: number;
	operativo: string;
	dataset_kind?: "censo" | "encuesta";
	fuente_institucion: string;
	universo: string;
	microdata_status: string;
	niveles_geograficos: GeoLevel[];
	citacion: string;
}

export interface DecisionBriefMetricEntry {
	dataset_id: string;
	metric_id: string;
	metric_name: string;
	unit: string;
	geo_level: string;
	geo_id: string;
	territory_name: string;
	display_value?: number | null;
	ci_low?: number | null;
	ci_high?: number | null;
	national_value?: number | null;
	delta_pp_2017_2025?: number | null;
	comparability?: string | null;
	plain_explanation?: string | null;
	trust: DecisionTrustInfo;
	citation: string;
}

export interface DecisionBriefRequest {
	focus_geo_id: string;
	dataset_id?: string;
	compare_dataset_id?: string | null;
	metric_ids?: string[];
}

export interface DecisionBriefResponse {
	focus_geo_id: string;
	focus_nombre: string;
	focus_level: string;
	department_geo_id?: string | null;
	department_nombre?: string | null;
	dataset_id: string;
	compare_dataset_id?: string | null;
	census_indicators?: DecisionBriefMetricEntry[];
	plain_caveats?: string[];
	suggested_followups?: string[];
	provenances?: AnalysisProvenance[];
}

export interface DecisionTrustInfo {
	trust_level: "alta" | "media" | "precaucion";
	badge_label: string;
	plain_warnings?: string[];
}

export type ErrorCode = "DATASET_NOT_FOUND" | "METRIC_NOT_FOUND" | "METRIC_NOT_AVAILABLE" | "TERRITORY_AMBIGUOUS" | "METRIC_NOT_COMPARABLE" | "CROSSWALK_NOT_AVAILABLE" | "ANALYSIS_PRECONDITION_FAILED" | "ANALYSIS_TOO_LARGE" | "RATE_LIMITED";

export type GeoLevel = "pais" | "departamento" | "provincia" | "distrito" | "centro_poblado" | "zona" | "manzana" | "h3_r6" | "h3_r7" | "h3_r8" | "h3_r9" | "armonizada";

export type HarmonizationMode = "fronteras_constantes" | "reasignacion_espacial";

export interface HarmonizationProvenance {
	crosswalk_id: string;
	mode: HarmonizationMode;
	comparability: ComparabilityLevel;
}

export interface HarmonizedComparisonRow {
	geo_id: string;
	num_from?: number | null;
	den_from?: number | null;
	value_from?: number | null;
	num_to?: number | null;
	den_to?: number | null;
	value_to?: number | null;
	delta_abs?: number | null;
	delta_pp?: number | null;
	cagr?: number | null;
	suppressed?: boolean;
	quality_flags?: QualityFlag[];
}

export interface HealthResponse {
	status: "ok" | "degraded";
	release_id: string;
	catalog_version: string;
	clickhouse_ok: boolean;
	valkey_ok: boolean;
}

export interface IndicatorQueryRequest {
	dataset_id: string;
	metric_id: string;
	geo_level?: GeoLevel;
	parent_geo_id?: string | null;
	methods?: Array<("wilson_ci" | "empirical_bayes")>;
	mode?: "auto" | "microdata" | "aggregated";
}

export interface IndicatorQueryResponse {
	dataset_id: string;
	metric_id: string;
	geo_level: GeoLevel;
	unit: string;
	display_multiplier: number;
	rows: IndicatorRow[];
	summary: IndicatorSummaryStats;
	provenance: AnalysisProvenance;
	query_hash: string;
}

export interface IndicatorRow {
	geo_id: string;
	parent_geo_id?: string | null;
	nombre?: string | null;
	num?: number | null;
	den?: number | null;
	value?: number | null;
	display_value?: number | null;
	ci_low?: number | null;
	ci_high?: number | null;
	eb_value?: number | null;
	suppressed?: boolean;
	quality_flags?: QualityFlag[];
}

export interface IndicatorSummaryStats {
	n_units: number;
	n_valid: number;
	n_suppressed: number;
	min_value?: number | null;
	q25_value?: number | null;
	median_value?: number | null;
	q75_value?: number | null;
	max_value?: number | null;
	top_5?: Record<string, unknown>[];
	bottom_5?: Record<string, unknown>[];
}

export interface IntercensalQueryRequest {
	metric_canonical_id: string;
	dataset_a?: string;
	dataset_b?: string;
	geo_level?: GeoLevel;
	parent_geo_id?: string | null;
	mode?: HarmonizationMode;
	weight_col?: "peso_poblacional" | "peso_area";
}

export interface IntercensalQueryResponse {
	crosswalk_id: string;
	metric_id: string;
	dataset_a: string;
	dataset_b: string;
	mode: HarmonizationMode;
	comparability: ComparabilityLevel;
	years_elapsed: number;
	rows: HarmonizedComparisonRow[];
	summary: IntercensalSummaryStats;
	provenance: AnalysisProvenance;
}

export interface IntercensalSummaryStats {
	n_units: number;
	n_valid: number;
	n_suppressed: number;
	median_delta_pp?: number | null;
	min_delta_pp?: number | null;
	max_delta_pp?: number | null;
	median_cagr?: number | null;
	top_gains?: Record<string, unknown>[];
	top_declines?: Record<string, unknown>[];
}

export interface JobQueuedResponse {
	job_id: string;
	status?: "queued" | "running" | "done" | "failed";
	operation: string;
	cost_estimate: OperationCostEstimate;
}

export interface JobStatusResponse {
	job_id: string;
	status: "queued" | "running" | "done" | "failed";
	progress: number;
	operation: string;
	result?: Record<string, unknown> | null;
	error?: string | null;
	created_at: string;
	updated_at: string;
}

export interface MethodologyNoteResponse {
	metric_id?: string | null;
	nota_id?: string | null;
	markdown: string;
	nota_ids?: string[];
	comparability?: ComparabilityLevel | null;
}

export interface MetricDatasetDetail {
	dataset_id: string;
	disponible: boolean;
	universo_descripcion?: string | null;
	motivo_no_disponible?: string | null;
	niveles_habilitados?: GeoLevel[] | null;
	vars_required?: string[];
	universe_sql?: string | null;
	numerator_sql?: string | null;
	denominator_sql?: string | null;
}

export interface MetricDetail {
	metric_id: string;
	version: number;
	nombre: string;
	nombre_corto: string;
	descripcion: string;
	domain: string;
	entity: string;
	type: string;
	unit: string;
	display_multiplier: number;
	polarity: string;
	nota_ids: string[];
	notas_markdown: Record<string, string>;
	sinonimos?: string[];
	plain_explanation?: string | null;
	decision_use_cases?: string[];
	interpretation_warnings?: string[];
	datasets: MetricDatasetDetail[];
	comparabilidad?: ComparabilityLevel | null;
	crosswalk_motivo?: string | null;
	advertencia_comparabilidad?: string | null;
}

export interface MetricSummaryItem {
	metric_id: string;
	version: number;
	nombre: string;
	nombre_corto: string;
	descripcion: string;
	domain: string;
	entity: string;
	type: string;
	unit: string;
	display_multiplier: number;
	polarity: string;
	datasets_disponibles: string[];
	sinonimos?: string[];
	plain_explanation?: string | null;
	comparabilidad?: ComparabilityLevel | null;
	crosswalk_motivo?: string | null;
	score?: number | null;
}

export interface OperationCostEstimate {
	operation: string;
	n_units: number;
	mode: "sync" | "job";
	estimated_seconds: number;
	estimated_memory_mb: number;
	max_sync_units?: number | null;
	max_job_units?: number | null;
	reason?: string | null;
}

export interface ProblemDetail {
	type: string;
	title: string;
	status: number;
	detail: string;
	code: ErrorCode;
	instance?: string | null;
	extensions?: Record<string, unknown>;
}

export type QualityFlag = "low_reliability" | "suppressed" | "cv_referencial" | "cv_no_confiable" | "no_comparable" | "homologada";

export interface RankedTerritoryItem {
	rank: number;
	geo_id: string;
	nombre: string;
	display_value: number;
	ci_low?: number | null;
	ci_high?: number | null;
	gap_vs_reference?: number | null;
	quality_flags?: QualityFlag[];
	trust_level?: "alta" | "media" | "precaucion";
}

export interface SpatialStatsRequest {
	operation: "moran_global" | "lisa_local";
	params?: Record<string, unknown>;
	rows?: Record<string, unknown>[] | null;
	dataset_id?: string | null;
	metric_id?: string | null;
	agg_field?: "pob_censada" | "hogares" | "viviendas_empadronadas" | "hogares_sobre_pob" | "viviendas_sobre_pob" | null;
	geo_level?: GeoLevel;
	parent_geo_id?: string | null;
	force_job?: boolean;
}

export interface SpatialWeightsProvenance {
	type: string;
	islands_policy: string;
	n_islands?: number;
}

export interface TerritoryBenchmarkRequest {
	dataset_id?: string;
	metric_id: string;
	focus_geo_id: string;
}

export interface TerritoryBenchmarkResponse {
	dataset_id: string;
	dataset_kind: "censo" | "encuesta";
	metric_id: string;
	metric_name: string;
	unit: string;
	focus_geo_id: string;
	focus_nombre: string;
	requested_geo_level: GeoLevel;
	resolved_geo_level: GeoLevel;
	level_adjusted?: boolean;
	focus_value?: number | null;
	ci_low?: number | null;
	ci_high?: number | null;
	references: BenchmarkReference[];
	plain_summary: string;
	trust: DecisionTrustInfo;
	provenance: AnalysisProvenance;
}

export interface TerritoryEntry {
	dataset_id: string;
	geo_id: string;
	parent_geo_id?: string | null;
	geo_level: string;
	codigo: string;
	ubigeo?: string | null;
	cod_dpto?: string | null;
	cod_prov?: string | null;
	nombre: string;
	nombre_busqueda: string;
	nombre_dpto?: string | null;
	nombre_prov?: string | null;
	nombre_dist?: string | null;
	area?: string | null;
	region_natural?: string | null;
	lon?: number | null;
	lat?: number | null;
	bbox?: number[] | null;
	area_km2?: number | null;
}

export interface TerritoryMatch {
	geo_id: string;
	parent_geo_id?: string | null;
	geo_level: string;
	codigo: string;
	nombre: string;
	nombre_prov?: string | null;
	nombre_dpto?: string | null;
	score: number;
}

export interface TerritoryOfficialCounts {
	pob_censada?: number | null;
	hogares?: number | null;
	viviendas_empadronadas?: number | null;
	source_mode?: string | null;
}

export interface TerritoryProfile {
	dataset_id: string;
	territory: TerritoryEntry;
	ancestors: TerritoryEntry[];
	children_count: number;
	children_sample: TerritoryEntry[];
	official_counts: TerritoryOfficialCounts;
	provenance: AnalysisProvenance;
}

export interface TerritoryRankRequest {
	dataset_id?: string;
	metric_id: string;
	geo_level?: GeoLevel;
	parent_geo_id?: string | null;
	goal?: "highest_need" | "best_performing" | "highest" | "lowest";
	limit?: number;
	exclude_unreliable?: boolean;
}

export interface TerritoryRankResponse {
	dataset_id: string;
	dataset_kind: "censo" | "encuesta";
	metric_id: string;
	metric_name: string;
	unit: string;
	requested_geo_level: GeoLevel;
	resolved_geo_level: GeoLevel;
	level_adjusted?: boolean;
	goal: string;
	sort_direction: "desc" | "asc";
	reference_label: string;
	reference_value?: number | null;
	excluded_unreliable_count?: number;
	excluded_suppressed_count?: number;
	items: RankedTerritoryItem[];
	plain_summary: string;
	trust: DecisionTrustInfo;
	provenance: AnalysisProvenance;
}

export interface TerritoryResolveResponse {
	query: string;
	dataset_id: string;
	geo_level?: string | null;
	ambiguous: boolean;
	selected_geo_id?: string | null;
	candidates: TerritoryMatch[];
}
