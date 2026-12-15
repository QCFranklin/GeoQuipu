<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import createScatterplot from 'regl-scatterplot';
	import { SvelteMap } from 'svelte/reactivity';
	import { formatIneiCount } from '$lib/format';
	import {
		computeScatterAxes,
		DEFAULT_VIEW_TRANSFORM,
		formatTooltipCoords,
		ndcToPlotPercent,
		type ScatterDatum,
		type ScatterViewTransform
	} from './scatter-axes';

	interface Props {
		title: string;
		xLabel: string;
		yLabel: string;
		points: ReadonlyArray<ScatterDatum>;
		paletteColors?: string[];
		selectedGeoIds?: ReadonlyArray<string>;
		heightPx?: number;
		showQuadrantAxes?: boolean;
		xIsLog10?: boolean;
		xUnit?: string;
		yUnit?: string;
		onSelectGeoIds?: (geoIds: string[]) => void;
		onHoverGeoId?: (geoId: string | null) => void;
	}

	let {
		title,
		xLabel,
		yLabel,
		points,
		paletteColors = ['#0f4c5c', '#c81e1e', '#1d4ed8', '#ea580c', '#0891b2', '#64748b'],
		selectedGeoIds = [],
		heightPx = 260,
		showQuadrantAxes = false,
		xIsLog10 = false,
		xUnit = 'number',
		yUnit = 'number',
		onSelectGeoIds,
		onHoverGeoId
	}: Props = $props();

	let wrapperEl = $state<HTMLDivElement | null>(null);
	let canvasEl = $state<HTMLCanvasElement | null>(null);
	let hoveredDatum = $state<ScatterDatum | null>(null);
	let webglError = $state<string | null>(null);
	let viewTransform = $state<ScatterViewTransform>({ ...DEFAULT_VIEW_TRANSFORM });

	let scatterplot: ReturnType<typeof createScatterplot> | null = null;
	let resizeObserver: ResizeObserver | null = null;
	let syncingExternalSelection = false;

	let axesData = $derived(computeScatterAxes(points, { showQuadrantAxes, xIsLog10, xUnit, yUnit }));

	let isZoomed = $derived(
		Math.abs(viewTransform.sx - 1) > 0.03 ||
			Math.abs(viewTransform.sy - 1) > 0.03 ||
			Math.abs(viewTransform.tx) > 0.02 ||
			Math.abs(viewTransform.ty) > 0.02
	);

	let categoryLegend = $derived.by(() => {
		const map = new SvelteMap<number, string>();
		for (const p of points) {
			if (p.category !== undefined && p.categoryLabel && !map.has(p.category)) {
				map.set(p.category, p.categoryLabel);
			}
		}
		return Array.from(map.entries()).map(([category, label]) => ({
			category,
			label,
			color: paletteColors[category] ?? paletteColors[0]
		}));
	});

	let activeDatum = $derived.by(() => {
		if (hoveredDatum) return hoveredDatum;
		if (selectedGeoIds.length === 1) {
			return points.find((p) => p.geo_id === selectedGeoIds[0]) ?? null;
		}
		return null;
	});

	function drawData(): void {
		if (!scatterplot) return;
		if (axesData.coords.length === 0) {
			scatterplot.clear();
			return;
		}
		viewTransform = { ...DEFAULT_VIEW_TRANSFORM };
		void scatterplot.draw(axesData.coords, { preventFilterReset: false });
	}

	function handleResetView(): void {
		scatterplot?.reset();
		viewTransform = { ...DEFAULT_VIEW_TRANSFORM };
	}

	onMount(() => {
		if (!canvasEl || !wrapperEl) return;
		const width = Math.max(240, wrapperEl.clientWidth || 320);
		try {
			const plot = createScatterplot({
				canvas: canvasEl,
				width,
				height: heightPx,
				backgroundColor: '#f8fafc',
				pointColor: paletteColors,
				colorBy: 'category',
				pointColorActive: '#f59e0b',
				pointColorHover: '#0f172a',
				pointSize: points.length > 500 ? 5 : 7,
				pointSizeSelected: 9,
				deselectOnDblClick: true,
				deselectOnEscape: true,
				showReticle: true
			});

			plot.subscribe('pointOver', (idx: number) => {
				const datum = points[idx] ?? null;
				hoveredDatum = datum;
				onHoverGeoId?.(datum?.geo_id ?? null);
			});

			plot.subscribe('pointOut', () => {
				hoveredDatum = null;
				onHoverGeoId?.(null);
			});

			plot.subscribe('select', ({ points: selectedIdxs }: { points: number[] }) => {
				if (syncingExternalSelection) return;
				const gids = selectedIdxs
					.map((idx) => points[idx]?.geo_id)
					.filter((id): id is string => Boolean(id));
				onSelectGeoIds?.(gids);
			});

			plot.subscribe('deselect', () => {
				if (syncingExternalSelection) return;
				onSelectGeoIds?.([]);
			});

			plot.subscribe('view', ({ view }: { view: Float32Array }) => {
				if (!view || view.length < 14) return;
				viewTransform = {
					sx: view[0] || 1,
					sy: view[5] || 1,
					tx: view[12] || 0,
					ty: view[13] || 0
				};
			});

			scatterplot = plot;
			drawData();

			if (typeof ResizeObserver !== 'undefined') {
				resizeObserver = new ResizeObserver((entries) => {
					const w = Math.floor(entries[0]?.contentRect.width || 0);
					if (scatterplot && w > 120) {
						scatterplot.set({ width: w, height: heightPx });
					}
				});
				resizeObserver.observe(wrapperEl);
			}
		} catch (err) {
			webglError = err instanceof Error ? err.message : 'WebGL no disponible en este dispositivo.';
		}
	});

	$effect(() => {
		void paletteColors;
		if (scatterplot) {
			scatterplot.set({ pointColor: paletteColors });
		}
	});

	$effect(() => {
		void axesData;
		if (scatterplot) drawData();
	});

	$effect(() => {
		if (!scatterplot || points.length === 0) return;
		const selectedSet = new Set(selectedGeoIds);
		const indices: number[] = [];
		points.forEach((p, idx) => {
			if (selectedSet.has(p.geo_id)) indices.push(idx);
		});
		syncingExternalSelection = true;
		if (indices.length > 0) {
			scatterplot.select(indices, { preventEvent: true });
		} else {
			scatterplot.deselect({ preventEvent: true });
		}
		syncingExternalSelection = false;
	});

	onDestroy(() => {
		resizeObserver?.disconnect();
		scatterplot?.destroy();
		scatterplot = null;
	});
</script>

<section class="rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs">
	<div class="flex flex-wrap items-start justify-between gap-2">
		<div class="min-w-0">
			<div class="flex flex-wrap items-center gap-2">
				<h3 class="text-sm font-semibold text-slate-900">{title}</h3>
				<span class="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-700 tabular-nums">
					{formatIneiCount(points.length)} pts
				</span>
			</div>
			<p class="text-[11px] text-slate-500">
				Eje Y: {yLabel} · Eje X: {xLabel} (Shift + arrastre para selección por lazo)
			</p>
		</div>
		<div class="flex items-center gap-1.5">
			{#if isZoomed}
				<button
					type="button"
					onclick={handleResetView}
					class="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
				>
					Restablecer vista
				</button>
			{/if}
		</div>
	</div>

	{#if webglError}
		<p class="mt-3 rounded border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
			Scatterplot WebGL en espera: {webglError}
		</p>
	{:else}
		<div class="mt-3 grid grid-cols-[3.6rem_minmax(0,1fr)] items-stretch gap-x-1.5">
			<!-- Eje Y numérico -->
			<div class="relative select-none" style={`height:${heightPx}px`} aria-hidden="true">
				{#each axesData.ticksY as tick (tick.value)}
					{@const topPct = ndcToPlotPercent(tick.ndc, viewTransform, 'y')}
					{#if topPct >= 3 && topPct <= 97}
						<div
							class="absolute right-1 flex -translate-y-1/2 items-center gap-1 text-[10px] font-medium text-slate-500 tabular-nums"
							style={`top:${topPct}%`}
						>
							<span>{tick.label}</span>
							<span class="inline-block h-px w-1.5 bg-slate-400"></span>
						</div>
					{/if}
				{/each}
			</div>

			<!-- Área WebGL + rejilla calibrada (siempre montada para que WebGL inicialice aunque points llegue async) -->
			<div
				bind:this={wrapperEl}
				class="relative w-full overflow-hidden rounded-tr-lg border-b border-l border-slate-300 bg-slate-50"
				style={`height:${heightPx}px`}
			>
				<canvas bind:this={canvasEl} class="block w-full" style={`height:${heightPx}px`}></canvas>

				{#if points.length === 0}
					<div class="absolute inset-0 z-10 flex items-center justify-center bg-slate-50/90 px-4 text-center text-xs text-slate-500">
						Sin pares válidos para graficar en el ámbito actual.
					</div>
				{:else}
					<!-- Rejilla de fondo / referencia calibrada (pointer-events-none) -->
					<svg
						aria-hidden="true"
						class="pointer-events-none absolute inset-0 h-full w-full"
						preserveAspectRatio="none"
					>
						{#each axesData.ticksY as tick (`gy-${tick.value}`)}
							{@const yPct = ndcToPlotPercent(tick.ndc, viewTransform, 'y')}
							{#if yPct > 1 && yPct < 99}
								<line
									x1="0%"
									x2="100%"
									y1={`${yPct}%`}
									y2={`${yPct}%`}
									stroke="#cbd5e1"
									stroke-width="1"
									stroke-dasharray="3 3"
									opacity="0.55"
								/>
							{/if}
						{/each}
						{#each axesData.ticksX as tick (`gx-${tick.value}`)}
							{@const xPct = ndcToPlotPercent(tick.ndc, viewTransform, 'x')}
							{#if xPct > 1 && xPct < 99}
								<line
									x1={`${xPct}%`}
									x2={`${xPct}%`}
									y1="0%"
									y2="100%"
									stroke="#cbd5e1"
									stroke-width="1"
									stroke-dasharray="3 3"
									opacity="0.55"
								/>
							{/if}
						{/each}
						{#if showQuadrantAxes && axesData.zeroNdcX !== null}
							{@const zx = ndcToPlotPercent(axesData.zeroNdcX, viewTransform, 'x')}
							<line
								x1={`${zx}%`}
								x2={`${zx}%`}
								y1="0%"
								y2="100%"
								stroke="#64748b"
								stroke-width="1.25"
								stroke-dasharray="4 3"
							/>
						{/if}
						{#if showQuadrantAxes && axesData.zeroNdcY !== null}
							{@const zy = ndcToPlotPercent(axesData.zeroNdcY, viewTransform, 'y')}
							<line
								x1="0%"
								x2="100%"
								y1={`${zy}%`}
								y2={`${zy}%`}
								stroke="#64748b"
								stroke-width="1.25"
								stroke-dasharray="4 3"
							/>
						{/if}
					</svg>

					{#if showQuadrantAxes}
						<span class="pointer-events-none absolute top-1.5 right-2 text-[9px] font-semibold text-red-700/80">
							Alto-Alto
						</span>
						<span class="pointer-events-none absolute top-1.5 left-2 text-[9px] font-semibold text-cyan-700/80">
							Bajo-Alto
						</span>
						<span class="pointer-events-none absolute bottom-1.5 left-2 text-[9px] font-semibold text-blue-700/80">
							Bajo-Bajo
						</span>
						<span class="pointer-events-none absolute bottom-1.5 right-2 text-[9px] font-semibold text-orange-700/80">
							Alto-Bajo
						</span>
					{/if}

					{#if activeDatum}
						<div
							class="pointer-events-none absolute top-2 left-2 z-10 max-w-[90%] rounded-md bg-slate-900/92 px-2.5 py-1 text-[11px] font-medium text-white shadow-sm tabular-nums"
						>
							<span class="font-semibold">{activeDatum.label}</span>
							<span class="text-slate-300"> · {formatTooltipCoords(activeDatum, { xIsLog10, xUnit, yUnit })}</span>
							{#if activeDatum.categoryLabel}
								<span class="text-amber-300"> · {activeDatum.categoryLabel}</span>
							{/if}
						</div>
					{/if}
				{/if}
			</div>

			<!-- Esquina inferior izquierda vacía -->
			<div></div>

			<!-- Eje X numérico -->
			<div class="relative h-6 select-none" aria-hidden="true">
				{#each axesData.ticksX as tick (tick.value)}
					{@const leftPct = ndcToPlotPercent(tick.ndc, viewTransform, 'x')}
					{#if leftPct >= 5 && leftPct <= 95}
						<div
							class="absolute top-0 flex -translate-x-1/2 flex-col items-center text-[10px] font-medium text-slate-500 tabular-nums"
							style={`left:${leftPct}%`}
						>
							<span class="inline-block h-1.5 w-px bg-slate-400"></span>
							<span>{tick.label}</span>
						</div>
					{/if}
				{/each}
			</div>
		</div>

		<div class="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-500">
			<div class="flex flex-wrap items-center gap-3">
				{#if categoryLegend.length > 0}
					{#each categoryLegend as item (item.category)}
						<span class="inline-flex items-center gap-1 font-medium text-slate-700">
							<span class="inline-block h-2 w-2 rounded-full" style={`background-color:${item.color}`}></span>
							{item.label}
						</span>
					{/each}
				{:else}
					<span class="inline-flex items-center gap-1">
						<span class="inline-block h-2 w-2 rounded-full" style={`background-color:${paletteColors[0]}`}></span>
						Territorio
					</span>
					{#if selectedGeoIds.length > 0}
						<span class="inline-flex items-center gap-1 font-medium text-amber-800">
							<span class="inline-block h-2 w-2 rounded-full bg-amber-500"></span>
							Seleccionados ({selectedGeoIds.length})
						</span>
					{/if}
				{/if}
			</div>
			<span>Rueda del mouse para zoom · Arrastra para mover</span>
		</div>
	{/if}
</section>
