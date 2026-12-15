<script lang="ts">
	import {
		LISA_CLUSTER_COLORS,
		LISA_CLUSTER_LABELS,
		PALETTE_LABELS,
		SUPPRESSED_FILL_COLOR,
		type ChoroplethScale,
		type LisaClusterCode,
		type PaletteId,
		type ScaleMethod
	} from '$lib/color/scales';
	import { formatMetricValue } from '$lib/format';

	interface Props {
		title: string;
		colorMode?: 'choropleth' | 'lisa';
		scale?: ChoroplethScale | null;
		unit?: string;
		method?: ScaleMethod;
		palette?: PaletteId;
		nClasses?: number;
		hasSuppressed?: boolean;
		hasLowReliability?: boolean;
		showControls?: boolean;
		activeLisaFilter?: LisaClusterCode | null;
		onMethodChange?: (method: ScaleMethod) => void;
		onPaletteChange?: (palette: PaletteId) => void;
		onClassesChange?: (n: number) => void;
		onLisaFilterChange?: (cluster: LisaClusterCode | null) => void;
	}

	let {
		title,
		colorMode = 'choropleth',
		scale = null,
		unit = 'percent',
		method = 'quantiles',
		palette = 'viridis',
		nClasses = 5,
		hasSuppressed = false,
		hasLowReliability = false,
		showControls = true,
		activeLisaFilter = null,
		onMethodChange,
		onPaletteChange,
		onClassesChange,
		onLisaFilterChange
	}: Props = $props();

	const lisaCodes: LisaClusterCode[] = ['HH', 'LL', 'HL', 'LH', 'NS'];
</script>

<section
	aria-label={`Leyenda cartográfica: ${title}`}
	class="rounded-xl border border-slate-200 bg-white p-3.5 text-xs shadow-2xs"
>
	<div class="flex flex-wrap items-center justify-between gap-2">
		<h3 class="font-semibold text-slate-900">{title}</h3>
		{#if colorMode === 'choropleth' && scale?.bins.length}
			<span class="text-[11px] text-slate-500">
				{method === 'jenks'
					? 'Fisher-Jenks'
					: method === 'equal_interval'
						? 'Intervalos iguales'
						: 'Cuantiles'} · {scale.bins.length} clases
			</span>
		{/if}
	</div>

	{#if colorMode === 'lisa'}
		<ul class="mt-2.5 grid gap-1.5 sm:grid-cols-2 lg:grid-cols-1">
			{#each lisaCodes as code (code)}
				{@const selected = activeLisaFilter === code}
				<li>
					<button
						type="button"
						onclick={() => onLisaFilterChange?.(selected ? null : code)}
						aria-pressed={selected}
						class={`flex w-full items-center gap-2 rounded px-1.5 py-1 text-left transition-colors ${
							selected ? 'bg-slate-900 text-white' : 'hover:bg-slate-100 text-slate-700'
						}`}
					>
						<span
							aria-hidden="true"
							class="h-3.5 w-3.5 shrink-0 rounded-xs border border-slate-400/60"
							style={`background-color:${LISA_CLUSTER_COLORS[code]}`}
						></span>
						<span class="truncate">{LISA_CLUSTER_LABELS[code]}</span>
					</button>
				</li>
			{/each}
		</ul>
	{:else if scale && scale.bins.length > 0}
		<ul class="mt-2.5 space-y-1.5 tabular-nums">
			{#each scale.bins as bin (bin.index)}
				<li class="flex items-center justify-between gap-2 text-slate-700">
					<span class="flex items-center gap-2">
						<span
							aria-hidden="true"
							class="h-3.5 w-5 shrink-0 rounded-xs border border-slate-400/50"
							style={`background-color:${bin.color}`}
						></span>
						<span>
							{formatMetricValue(bin.min, unit)} – {formatMetricValue(bin.max, unit)}
						</span>
					</span>
					<span class="text-[11px] text-slate-500">({bin.count})</span>
				</li>
			{/each}
		</ul>
	{:else}
		<p class="mt-2 text-slate-500">Sin observaciones numéricas en esta selección.</p>
	{/if}

	{#if hasSuppressed || hasLowReliability}
		<div class="mt-3 space-y-1 border-t border-slate-100 pt-2 text-[11px] text-slate-600">
			{#if hasSuppressed}
				<div class="flex items-center gap-2">
					<span
						aria-hidden="true"
						class="h-3.5 w-5 rounded-xs border border-slate-300"
						style={`background-color:${SUPPRESSED_FILL_COLOR}`}
					></span>
					<span>Suprimido (&lt; umbral de secreto estadístico)</span>
				</div>
			{/if}
			{#if hasLowReliability}
				<div class="flex items-center gap-2">
					<span
						aria-hidden="true"
						class="h-3.5 w-5 rounded-xs border-2 border-dashed border-amber-800 bg-white"
					></span>
					<span>Borde discontinuo: baja confiabilidad (n &lt; 30)</span>
				</div>
			{/if}
		</div>
	{/if}

	{#if showControls && colorMode === 'choropleth'}
		<div class="mt-3 grid grid-cols-1 gap-2 border-t border-slate-100 pt-2.5 sm:grid-cols-3 lg:grid-cols-1">
			<label class="flex flex-col gap-1">
				<span class="text-[11px] font-medium text-slate-600">Clasificación</span>
				<select
					value={method}
					onchange={(e) => onMethodChange?.((e.currentTarget as HTMLSelectElement).value as ScaleMethod)}
					class="rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800"
				>
					<option value="quantiles">Cuantiles</option>
					<option value="jenks">Fisher-Jenks (rupturas naturales)</option>
					<option value="equal_interval">Intervalos iguales</option>
				</select>
			</label>

			<label class="flex flex-col gap-1">
				<span class="text-[11px] font-medium text-slate-600">Paleta cromática</span>
				<select
					value={palette}
					onchange={(e) => onPaletteChange?.((e.currentTarget as HTMLSelectElement).value as PaletteId)}
					class="rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800"
				>
					{#each Object.entries(PALETTE_LABELS) as [id, label] (id)}
						<option value={id}>{label}</option>
					{/each}
				</select>
			</label>

			<label class="flex flex-col gap-1">
				<span class="text-[11px] font-medium text-slate-600">Clases</span>
				<select
					value={String(nClasses)}
					onchange={(e) => onClassesChange?.(Number((e.currentTarget as HTMLSelectElement).value))}
					class="rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800"
				>
					<option value="4">4 intervalos</option>
					<option value="5">5 intervalos</option>
					<option value="6">6 intervalos</option>
				</select>
			</label>
		</div>
	{/if}
</section>
