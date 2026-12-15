<script lang="ts">
	import type { ChoroplethScale } from '$lib/color/scales';
	import MapLegend from '$lib/components/map/MapLegend.svelte';
	import type { VisualSchemaResult } from '$lib/sse/quipubot-actions';
	import { formatMetricValue, formatPpDelta } from '$lib/format';
	import { appUiState } from '$lib/state/url-state.svelte';

	interface Props {
		botSchema: VisualSchemaResult;
		activeQueryLabel: string | null;
		homeTopicTitle: string;
		botHeadline: string | null;
		homeUnit: string;
		homeMapScale: ChoroplethScale | null;
		recordsCount: number;
		collapsed: boolean;
		onToggleCollapse: () => void;
		onFocusGeo: (geoId: string) => void;
		onReset: () => void;
	}

	let {
		botSchema,
		activeQueryLabel,
		homeTopicTitle,
		botHeadline,
		homeUnit,
		homeMapScale,
		recordsCount,
		collapsed,
		onToggleCollapse,
		onFocusGeo,
		onReset
	}: Props = $props();

	let maxBotSchemaVal = $derived(
		botSchema.rows.reduce((max, item) => Math.max(max, Math.abs(item.value)), 0) || 1
	);
</script>

<aside
	aria-label="Gráfica y datos de la consulta"
	class="pointer-events-auto absolute top-14 right-3 z-20 w-72 rounded-xl border border-slate-200 bg-white/96 p-3.5 shadow-xl backdrop-blur sm:w-80"
>
	<div class="flex items-start justify-between gap-2">
		<div class="min-w-0">
			<p class="text-[10px] font-semibold tracking-wide text-[#0E4F5A] uppercase">
				Resultado de tu consulta
			</p>
			<h2 class="text-xs font-bold text-slate-900 sm:text-sm">
				{botSchema.title ?? activeQueryLabel ?? homeTopicTitle}
			</h2>
		</div>
		<div class="flex items-center gap-1">
			<button
				type="button"
				onclick={onToggleCollapse}
				class="rounded border border-slate-200 px-1.5 py-0.5 text-[10px] font-medium text-slate-600 hover:bg-slate-100"
			>
				{collapsed ? 'Ver' : 'Ocultar'}
			</button>
			<button
				type="button"
				onclick={onReset}
				aria-label="Limpiar consulta"
				class="rounded border border-slate-200 px-1.5 py-0.5 text-[10px] font-medium text-slate-500 hover:bg-slate-100"
			>
				✕
			</button>
		</div>
	</div>

	{#if !collapsed}
		{#if botHeadline}
			<p class="mt-2 border-l-2 border-[#0E4F5A] pl-2 text-xs text-slate-700">{botHeadline}</p>
		{/if}

		{#if botSchema.rows.length > 0}
			{@const chartUnit = botSchema.unit ?? homeUnit}
			<ul class="mt-3 space-y-1.5">
				{#each botSchema.rows.slice(0, 6) as item, idx (`${item.label}-${idx}`)}
					{@const pctWidth = Math.max(4, Math.min(100, Math.round((Math.abs(item.value) / maxBotSchemaVal) * 100)))}
					{@const isSelected = Boolean(item.geo_id && appUiState.selectedGeoIds.includes(item.geo_id))}
					<li>
						<button
							type="button"
							onmouseenter={() => {
								if (item.geo_id) appUiState.hoveredGeoId = item.geo_id;
							}}
							onmouseleave={() => (appUiState.hoveredGeoId = null)}
							onclick={() => {
								if (item.geo_id) {
									appUiState.setSelection([item.geo_id]);
									onFocusGeo(item.geo_id);
								}
							}}
							class={`block w-full rounded-md px-1.5 py-1 text-left transition-colors ${
								isSelected ? 'bg-teal-50 ring-1 ring-[#0E4F5A]' : 'hover:bg-slate-50'
							}`}
						>
							<div class="flex items-center justify-between gap-2 text-[11px]">
								<span class="truncate font-medium text-slate-800">{item.label}</span>
								<span class="shrink-0 font-bold text-[#0E4F5A] tabular-nums">
									{#if chartUnit === 'pp'}
										{formatPpDelta(item.value)}
									{:else}
										{formatMetricValue(item.value, chartUnit)}
									{/if}
								</span>
							</div>
							<div class="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
								<div class="h-full rounded-full bg-[#0E4F5A]" style={`width:${pctWidth}%`}></div>
							</div>
						</button>
					</li>
				{/each}
			</ul>
		{/if}

		{#if recordsCount > 1 && homeMapScale}
			<div class="mt-3 border-t border-slate-100 pt-2">
				<MapLegend title="Escala en mapa" scale={homeMapScale} unit={homeUnit} showControls={false} />
			</div>
		{/if}
	{/if}
</aside>
