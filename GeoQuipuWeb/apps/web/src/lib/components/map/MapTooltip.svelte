<script lang="ts">
	import { formatDecimal, formatIneiCount, formatMetricValue } from '$lib/format';
	import type { MapTooltipInfo } from './map-labels';

	interface Props {
		tooltip: MapTooltipInfo;
		containerWidth: number;
		containerHeight: number;
		cleanStyle: boolean;
		unit: string;
		valueLabel: string;
		hasDoubleClickHandler: boolean;
		doubleClickHint?: string;
	}

	let {
		tooltip,
		containerWidth,
		containerHeight,
		cleanStyle,
		unit,
		valueLabel,
		hasDoubleClickHandler,
		doubleClickHint = 'Doble clic para ver ficha del territorio'
	}: Props = $props();

	let maxTooltipX = $derived(Math.max(24, containerWidth - 270));
	let maxTooltipY = $derived(Math.max(24, containerHeight - 180));
</script>

{#if cleanStyle}
	<div
		role="tooltip"
		class="pointer-events-none absolute z-30 w-64 rounded-xl border border-slate-200 border-l-4 border-l-[#0E4F5A] bg-white/98 px-3.5 py-3 text-slate-900 shadow-xl tabular-nums"
		style={`left: ${Math.min(tooltip.x + 16, maxTooltipX)}px; top: ${Math.min(Math.max(tooltip.y - 16, 12), maxTooltipY)}px;`}
	>
		<p class="text-sm font-bold text-slate-900">{tooltip.nombre}</p>
		{#if tooltip.datum?.subtitle || valueLabel}
			<p class="mt-0.5 text-[11px] font-medium text-slate-500">
				{tooltip.datum?.subtitle || valueLabel}
			</p>
		{/if}
		{#if tooltip.datum && tooltip.datum.value !== null}
			<p class="mt-1.5 text-xl font-bold tracking-tight text-[#0E4F5A]">
				{formatMetricValue(
					tooltip.datum.value,
					unit,
					tooltip.datum.suppressed ? 'suppressed' : null
				)}
			</p>
			{#if (tooltip.datum.sharePct !== null && tooltip.datum.sharePct !== undefined) || (tooltip.datum.changePct !== null && tooltip.datum.changePct !== undefined)}
				<p class="mt-1 text-[11px] font-medium text-slate-600">
					{#if tooltip.datum.sharePct !== null && tooltip.datum.sharePct !== undefined}
						<span>{formatDecimal(tooltip.datum.sharePct, 1)}% del país</span>
					{/if}
					{#if tooltip.datum.sharePct !== null && tooltip.datum.sharePct !== undefined && tooltip.datum.changePct !== null && tooltip.datum.changePct !== undefined}
						<span> · </span>
					{/if}
					{#if tooltip.datum.changePct !== null && tooltip.datum.changePct !== undefined}
						<span>
							{tooltip.datum.changePct >= 0 ? '+' : ''}{formatDecimal(tooltip.datum.changePct, 1)}% desde 2017
						</span>
					{/if}
				</p>
			{/if}
			{#if tooltip.datum.detailLines && tooltip.datum.detailLines.length > 0}
				<dl class="mt-2 space-y-1 border-t border-slate-100 pt-2 text-[11px]">
					{#each tooltip.datum.detailLines as item (`${item.label}-${item.value}`)}
						<div class="flex items-center justify-between gap-2">
							<dt class="text-slate-500">{item.label}</dt>
							<dd class="font-semibold text-slate-800">{item.value}</dd>
						</div>
					{/each}
				</dl>
			{/if}
		{:else if !tooltip.datum}
			<p class="mt-1.5 text-[11px] text-slate-500">Pregunta abajo para consultar datos.</p>
		{/if}
		{#if hasDoubleClickHandler}
			<p class="mt-2 border-t border-slate-100 pt-1.5 text-[10px] font-medium text-[#0E4F5A]">
				{doubleClickHint}
			</p>
		{/if}
	</div>
{:else}
	<div
		role="tooltip"
		class="pointer-events-none absolute z-30 max-w-xs rounded-lg border border-slate-300 bg-slate-900/95 px-3 py-2 text-xs text-white shadow-lg tabular-nums"
		style={`left: ${Math.min(tooltip.x + 14, maxTooltipX)}px; top: ${Math.min(Math.max(tooltip.y - 14, 12), maxTooltipY)}px;`}
	>
		<p class="font-semibold text-white">{tooltip.nombre}</p>
		<p class="font-mono text-[10px] text-slate-300">ID: {tooltip.geoId}</p>
		{#if tooltip.datum}
			<p class="mt-1 text-amber-300">
				{valueLabel}:
				<strong>
					{formatMetricValue(
						tooltip.datum.value,
						unit,
						tooltip.datum.suppressed ? 'suppressed' : null
					)}
				</strong>
			</p>
			{#if tooltip.datum.ci_low !== null && tooltip.datum.ci_low !== undefined && tooltip.datum.ci_high !== null && tooltip.datum.ci_high !== undefined}
				{@const ciDigits = unit === 'ratio' ? 3 : 1}
				<p class="text-[11px] text-slate-200">
					IC 95%: [{formatDecimal(tooltip.datum.ci_low, ciDigits)} ;
					{formatDecimal(tooltip.datum.ci_high, ciDigits)}]
				</p>
			{/if}
			{#if tooltip.datum.n !== null && tooltip.datum.n !== undefined}
				<p class="text-[11px] text-slate-300">Denominador n = {formatIneiCount(tooltip.datum.n)}</p>
			{/if}
			{#if tooltip.datum.lowReliability}
				<p class="mt-0.5 text-[11px] text-amber-200">Advertencia: baja confiabilidad (n &lt; 30)</p>
			{/if}
			{#if tooltip.datum.lisa_cluster}
				<p class="mt-0.5 text-[11px] text-teal-200">LISA: {tooltip.datum.lisa_cluster}</p>
			{/if}
		{:else}
			<p class="mt-1 text-[11px] text-slate-300">Sin observación activa en esta capa.</p>
		{/if}
		{#if hasDoubleClickHandler}
			<p class="mt-1.5 border-t border-slate-700 pt-1 text-[10px] text-teal-200">
				{doubleClickHint}
			</p>
		{/if}
	</div>
{/if}
