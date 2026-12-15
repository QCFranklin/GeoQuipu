<script lang="ts">
	import { resolve } from '$app/paths';
	import { createQuery } from '@tanstack/svelte-query';
	import { createGeoQuipuClient } from '$lib/api/query-client';
	import { decodeArrowIpc } from '$lib/arrow/decoder';
	import { scaleConfidenceBound } from '$lib/explorador/explorer-helpers';
	import { formatDatasetLabel, formatDecimal, formatIneiCount, formatMetricValue } from '$lib/format';
	import { buildTerritoryHref, type InternalResolveTarget } from '$lib/state/url-state.svelte';

	interface Props {
		metricId: string;
		unit: string;
		availableDatasets: ReadonlyArray<string>;
	}

	let { metricId, unit, availableDatasets }: Props = $props();
	const api = createGeoQuipuClient();

	async function fetchPreview(datasetId: string) {
		const [paisBuf, dptoBuf] = await Promise.all([
			api.queryIndicatorArrow({
				dataset_id: datasetId,
				metric_id: metricId,
				geo_level: 'pais',
				methods: ['wilson_ci'],
				mode: 'auto'
			}),
			api.queryIndicatorArrow({
				dataset_id: datasetId,
				metric_id: metricId,
				geo_level: 'departamento',
				methods: ['wilson_ci'],
				mode: 'auto'
			})
		]);
		const paisDecoded = decodeArrowIpc(paisBuf);
		const dptoDecoded = decodeArrowIpc(dptoBuf);
		const paisRow = paisDecoded.rows[0] ?? null;
		const dptoRows = dptoDecoded.rows
			.filter((r) => !r.suppressed && typeof r.display_value === 'number')
			.sort((a, b) => Number(b.display_value) - Number(a.display_value));
		return {
			datasetId,
			isSurvey: false,
			paisRow,
			top3: dptoRows.slice(0, 3),
			bottom3: dptoRows.slice(-3).reverse(),
			nValidDptos: dptoRows.length
		};
	}

	const previewQuery = createQuery(() => ({
		queryKey: ['methodology-live-preview', metricId, availableDatasets.join(',')],
		enabled: availableDatasets.length > 0,
		queryFn: async () => Promise.all(availableDatasets.map((ds) => fetchPreview(ds))),
		staleTime: 300_000
	}));
</script>

<section aria-label="Vista previa con datos reales del release" class="space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
	<div class="flex flex-wrap items-center justify-between gap-2">
		<div>
			<h2 class="text-base font-bold text-slate-900">Evidencia real del indicador en GeoQuipu</h2>
			<p class="text-xs text-slate-600">
				Resultados nacionales y extremos departamentales calculados en vivo con IC de Wilson al 95%.
			</p>
		</div>
	</div>

	{#if previewQuery.isPending}
		<p class="text-xs text-slate-500">Consultando valores oficiales del indicador…</p>
	{:else if previewQuery.isError}
		<p class="text-xs text-amber-800">Vista previa en vivo no disponible en este momento.</p>
	{:else if previewQuery.data}
		<div class="grid grid-cols-1 gap-4 md:grid-cols-2">
			{#each previewQuery.data as dsRes (dsRes.datasetId)}
				{@const p = dsRes.paisRow}
				{@const val = p && typeof p.display_value === 'number' ? p.display_value : null}
				{@const lo = p ? scaleConfidenceBound(p.ci_low, unit) : null}
				{@const hi = p ? scaleConfidenceBound(p.ci_high, unit) : null}
				{@const den = p && typeof p.den === 'number' ? p.den : null}
				<div class="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 text-xs">
					<div class="flex items-center justify-between">
						<span class="font-mono font-bold text-slate-900">
							{formatDatasetLabel(dsRes.datasetId)}
						</span>
						<span class="text-[11px] text-slate-500">{dsRes.nValidDptos} departamentos</span>
					</div>

					{#if val !== null}
						<p class="mt-1.5 font-mono text-xl font-bold text-teal-900">
							{formatMetricValue(val, unit)}
							{#if lo !== null && hi !== null}
								<span class="ml-1 text-xs font-normal text-slate-600">
									IC 95% [{formatDecimal(lo, 1)} ; {formatDecimal(hi, 1)}]
								</span>
							{/if}
						</p>
						{#if den !== null}
							<p class="text-[11px] text-slate-500 tabular-nums">
								Denominador nacional: {formatIneiCount(den)}
							</p>
						{/if}
					{:else}
						<p class="mt-2 text-slate-500">Sin filas materializadas en este operativo.</p>
					{/if}

					{#if dsRes.top3.length > 0}
						<div class="mt-3 grid grid-cols-2 gap-3 border-t border-slate-200 pt-2.5">
							<div>
								<p class="text-[10px] font-semibold text-emerald-800 uppercase">Mayores valores</p>
								<ul class="mt-1 space-y-0.5 tabular-nums">
									{#each dsRes.top3 as row (String(row.geo_id))}
										<li class="flex items-center justify-between gap-1">
											<a
												href={resolve(buildTerritoryHref(String(row.geo_id)) as InternalResolveTarget)}
												class="truncate text-slate-800 hover:text-teal-800 hover:underline"
											>
												{String(row.nombre ?? row.geo_id)}
											</a>
											<span class="font-mono font-semibold">
												{formatMetricValue(Number(row.display_value), unit)}
											</span>
										</li>
									{/each}
								</ul>
							</div>
							<div>
								<p class="text-[10px] font-semibold text-rose-800 uppercase">Menores valores</p>
								<ul class="mt-1 space-y-0.5 tabular-nums">
									{#each dsRes.bottom3 as row (String(row.geo_id))}
										<li class="flex items-center justify-between gap-1">
											<a
												href={resolve(buildTerritoryHref(String(row.geo_id)) as InternalResolveTarget)}
												class="truncate text-slate-800 hover:text-teal-800 hover:underline"
											>
												{String(row.nombre ?? row.geo_id)}
											</a>
											<span class="font-mono font-semibold">
												{formatMetricValue(Number(row.display_value), unit)}
											</span>
										</li>
									{/each}
								</ul>
							</div>
						</div>
					{/if}
				</div>
			{/each}
		</div>
	{/if}
</section>
