<script lang="ts">
	import 'uplot/dist/uPlot.min.css';
	import { onDestroy, onMount } from 'svelte';
	import uPlot from 'uplot';
	import { formatDecimal, formatIneiCount } from '$lib/format';

	export interface BarDatum {
		label: string;
		value: number;
		geoIds?: string[];
		color?: string;
	}

	interface Props {
		title: string;
		subtitle?: string;
		bars: ReadonlyArray<BarDatum>;
		unitLabel?: string;
		height?: number;
		onSelectBar?: (bar: BarDatum) => void;
	}

	let {
		title,
		subtitle = '',
		bars,
		unitLabel = '',
		height = 220,
		onSelectBar
	}: Props = $props();

	let containerEl = $state<HTMLDivElement | null>(null);
	let plotInstance: uPlot | null = null;
	let resizeObserver: ResizeObserver | null = null;
	let hoveredIndex = $state<number | null>(null);

	function buildOptions(width: number, barList: ReadonlyArray<BarDatum>): uPlot.Options {
		const barPathBuilder = uPlot.paths.bars?.({ size: [0.72, 120] });
		const maxLabels = Math.max(3, Math.floor((width - 48) / 86));
		const labelStep = Math.max(1, Math.ceil(barList.length / maxLabels));
		return {
			width: Math.max(240, width),
			height,
			padding: [10, 14, 8, 8],
			legend: { show: false },
			cursor: {
				drag: { x: false, y: false },
				points: { show: false }
			},
			scales: {
				x: {
					time: false,
					range: () => [-0.6, Math.max(0.6, barList.length - 0.4)]
				},
				y: {
					auto: true
				}
			},
			axes: [
				{
					stroke: '#475569',
					grid: { show: false },
					splits: () => barList.map((_, i) => i),
					values: (_u, splits) =>
						splits.map((idx) => {
							if (idx % labelStep !== 0) return '';
							const item = barList[idx];
							if (!item) return '';
							return item.label.length > 13 ? `${item.label.slice(0, 11)}…` : item.label;
						}),
					font: '10px system-ui, sans-serif'
				},
				{
					stroke: '#475569',
					grid: { stroke: '#e2e8f0', width: 1 },
					values: (_u, vals) => vals.map((v) => formatDecimal(v, 1)),
					font: '10px system-ui, sans-serif'
				}
			],
			series: [
				{},
				{
					label: title,
					stroke: '#0f4c5c',
					fill: 'rgba(15, 76, 92, 0.84)',
					width: 1,
					paths: barPathBuilder,
					points: { show: false }
				}
			],
			hooks: {
				setCursor: [
					(u) => {
						const idx = u.cursor.idx;
						hoveredIndex = typeof idx === 'number' ? idx : null;
					}
				]
			}
		};
	}

	function renderChart(): void {
		if (!containerEl) return;
		plotInstance?.destroy();
		plotInstance = null;
		if (bars.length === 0) return;

		const width = containerEl.clientWidth || 360;
		const xIdx = bars.map((_, i) => i);
		const yVals = bars.map((b) => (Number.isFinite(b.value) ? b.value : 0));
		const opts = buildOptions(width, bars);
		const plot = new uPlot(opts, [xIdx, yVals], containerEl);
		plot.over.onclick = () => {
			if (hoveredIndex !== null && bars[hoveredIndex] && onSelectBar) {
				onSelectBar(bars[hoveredIndex]);
			}
		};
		if (onSelectBar) {
			plot.over.style.cursor = 'pointer';
		}
		plotInstance = plot;
	}

	onMount(() => {
		renderChart();
		if (containerEl && typeof ResizeObserver !== 'undefined') {
			resizeObserver = new ResizeObserver((entries) => {
				const w = entries[0]?.contentRect.width;
				if (plotInstance && w && w > 120) {
					plotInstance.setSize({ width: Math.floor(w), height });
				}
			});
			resizeObserver.observe(containerEl);
		}
	});

	$effect(() => {
		void bars;
		void title;
		if (containerEl) {
			renderChart();
		}
	});

	onDestroy(() => {
		resizeObserver?.disconnect();
		plotInstance?.destroy();
		plotInstance = null;
	});
</script>

<section class="rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs">
	<div class="flex flex-wrap items-baseline justify-between gap-2">
		<div>
			<h3 class="text-sm font-semibold text-slate-900">{title}</h3>
			{#if subtitle}
				<p class="text-[11px] text-slate-500">{subtitle}</p>
			{/if}
		</div>
		{#if hoveredIndex !== null && bars[hoveredIndex]}
			{@const item = bars[hoveredIndex]}
			<span class="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-800 tabular-nums">
				{item.label}: {formatIneiCount(Math.round(item.value * 10) / 10)} {unitLabel}
			</span>
		{/if}
	</div>

	{#if bars.length === 0}
		<p class="py-8 text-center text-xs text-slate-500">Sin datos disponibles para graficar.</p>
	{:else}
		<div bind:this={containerEl} class="mt-2 w-full"></div>

		<details class="mt-2 text-[11px] text-slate-600">
			<summary class="cursor-pointer font-medium text-teal-900 hover:underline">
				Ver tabla accesible de {bars.length} barras ({title})
			</summary>
			<div class="mt-1.5 max-h-40 overflow-auto rounded border border-slate-200">
				<table class="w-full text-left text-[11px] tabular-nums">
					<thead class="bg-slate-100 text-slate-700">
						<tr>
							<th class="px-2 py-1">Categoría / Rango</th>
							<th class="px-2 py-1 text-right">Valor</th>
						</tr>
					</thead>
					<tbody>
						{#each bars as row, idx (idx)}
							<tr class="border-t border-slate-100">
								<td class="px-2 py-1">{row.label}</td>
								<td class="px-2 py-1 text-right font-medium">{formatDecimal(row.value, 2)}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		</details>
	{/if}
</section>
