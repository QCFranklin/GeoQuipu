<script lang="ts">
	import { untrack } from 'svelte';
	import { resolve } from '$app/paths';
	import {
		createColumnHelper,
		createTable,
		getCoreRowModel,
		getFilteredRowModel,
		getSortedRowModel,
		type SortingState
	} from '@tanstack/table-core';
	import {
		defaultRangeExtractor,
		elementScroll,
		observeElementOffset,
		observeElementRect,
		Virtualizer
	} from '@tanstack/virtual-core';
	import type { AnalysisProvenance } from '$lib/api/types';
	import {
		buildCsvWithProvenance,
		triggerBrowserDownload,
		type CsvColumnDef
	} from '$lib/arrow/decoder';
	import { formatDecimal, formatIneiCount, formatMetricValue } from '$lib/format';
	import { buildTerritoryHref, type InternalResolveTarget } from '$lib/state/url-state.svelte';

	export interface GeoTableRow {
		geo_id: string;
		codigo: string;
		nombre: string;
		value: number | null;
		ci_low?: number | null;
		ci_high?: number | null;
		n?: number | null;
		suppressed?: boolean;
		lowReliability?: boolean;
		lisa_cluster?: string | null;
		subtitle?: string | null;
		profileGeoId?: string | null;
	}

	interface Props {
		rows: ReadonlyArray<GeoTableRow>;
		unit?: string;
		valueLabel?: string;
		selectedGeoIds?: ReadonlyArray<string>;
		hoveredGeoId?: string | null;
		provenance: AnalysisProvenance | null;
		rawArrowBuffer?: ArrayBuffer | null;
		exportPrefix?: string;
		onSelectRow?: (geoId: string, multi: boolean) => void;
		onHoverRow?: (geoId: string | null) => void;
	}

	let {
		rows,
		unit = 'percent',
		valueLabel = 'Valor',
		selectedGeoIds = [],
		hoveredGeoId = null,
		provenance,
		rawArrowBuffer = null,
		exportPrefix = 'geoquipu_datos',
		onSelectRow,
		onHoverRow
	}: Props = $props();

	let filterText = $state('');
	let sorting = $state<SortingState>([{ id: 'value', desc: true }]);
	let scrollContainerEl = $state<HTMLDivElement | null>(null);
	let virtualVersion = $state(0);

	const colHelper = createColumnHelper<GeoTableRow>();

	const columns = $derived([
		colHelper.accessor('nombre', {
			header: 'Territorio',
			cell: (info) => info.getValue()
		}),
		colHelper.accessor('codigo', {
			header: 'UBIGEO',
			cell: (info) => info.getValue()
		}),
		colHelper.accessor('value', {
			header: () => valueLabel,
			sortUndefined: 'last',
			cell: (info) => info.getValue()
		}),
		colHelper.accessor('n', {
			header: 'Denominador / n',
			sortUndefined: 'last',
			cell: (info) => info.getValue()
		})
	]);

	const baseTableState = {
		columnVisibility: {},
		columnOrder: [] as string[],
		columnPinning: { left: [] as string[], right: [] as string[] },
		rowPinning: { top: [] as string[], bottom: [] as string[] },
		columnFilters: [],
		columnSizing: {},
		columnSizingInfo: {
			startOffset: null,
			startSize: null,
			deltaOffset: null,
			deltaPercentage: null,
			isResizingColumn: false as const,
			columnSizingStart: []
		},
		rowSelection: {},
		grouping: [] as string[],
		expanded: {},
		pagination: { pageIndex: 0, pageSize: 10000 }
	};

	const table = $derived.by(() =>
		createTable<GeoTableRow>({
			data: [...rows],
			columns,
			state: {
				...baseTableState,
				sorting,
				globalFilter: filterText
			},
			globalFilterFn: (row, _colId, val) => {
				const q = String(val ?? '').trim().toLowerCase();
				if (!q) return true;
				return (
					row.original.nombre.toLowerCase().includes(q) ||
					row.original.codigo.toLowerCase().includes(q) ||
					row.original.geo_id.toLowerCase().includes(q)
				);
			},
			onSortingChange: (updater) => {
				sorting = typeof updater === 'function' ? updater(sorting) : updater;
			},
			onStateChange: () => {},
			getCoreRowModel: getCoreRowModel(),
			getFilteredRowModel: getFilteredRowModel(),
			getSortedRowModel: getSortedRowModel(),
			renderFallbackValue: ''
		})
	);

	const processedRows = $derived(table.getRowModel().rows);

	let virtualizer: Virtualizer<HTMLDivElement, HTMLDivElement> | null = null;
	let cleanupVirtualizer: (() => void) | null = null;

	function bumpVirtualVersion(): void {
		// untrack evita que el $effect se suscriba a `virtualVersion` al incrementarlo
		virtualVersion = untrack(() => virtualVersion) + 1;
	}

	$effect(() => {
		const count = processedRows.length;
		const el = scrollContainerEl;
		if (!el) return;

		if (!virtualizer) {
			virtualizer = new Virtualizer<HTMLDivElement, HTMLDivElement>({
				count,
				getScrollElement: () => scrollContainerEl,
				estimateSize: () => 40,
				overscan: 8,
				observeElementRect,
				observeElementOffset,
				scrollToFn: elementScroll,
				rangeExtractor: defaultRangeExtractor,
				onChange: () => {
					bumpVirtualVersion();
				}
			});
			cleanupVirtualizer = virtualizer._didMount();
		} else {
			virtualizer.setOptions({
				...virtualizer.options,
				count
			});
			virtualizer._willUpdate();
		}
		bumpVirtualVersion();
	});

	$effect(() => {
		return () => {
			cleanupVirtualizer?.();
			cleanupVirtualizer = null;
			virtualizer = null;
		};
	});

	const virtualItems = $derived.by(() => {
		void virtualVersion;
		return virtualizer ? virtualizer.getVirtualItems() : [];
	});

	const totalHeight = $derived.by(() => {
		void virtualVersion;
		return virtualizer ? virtualizer.getTotalSize() : processedRows.length * 40;
	});

	function exportCsv(): void {
		const cols: CsvColumnDef[] = [
			{ key: 'geo_id', label: 'geo_id' },
			{ key: 'codigo', label: 'UBIGEO' },
			{ key: 'nombre', label: 'Territorio' },
			{ key: 'value', label: valueLabel },
			{ key: 'ci_low', label: 'IC_95_inferior' },
			{ key: 'ci_high', label: 'IC_95_superior' },
			{ key: 'n', label: 'Denominador_n' },
			{ key: 'lisa_cluster', label: 'LISA_cluster' }
		];
		const plain = processedRows.map((r) => ({ ...r.original }));
		const csv = buildCsvWithProvenance(plain, cols, provenance);
		triggerBrowserDownload(csv, `${exportPrefix}.csv`, 'text/csv;charset=utf-8');
	}

	function exportJson(): void {
		const payload = {
			provenance,
			count: processedRows.length,
			rows: processedRows.map((r) => r.original)
		};
		triggerBrowserDownload(
			JSON.stringify(payload, null, 2),
			`${exportPrefix}.json`,
			'application/json;charset=utf-8'
		);
	}

	function exportArrow(): void {
		if (!rawArrowBuffer) return;
		triggerBrowserDownload(
			rawArrowBuffer,
			`${exportPrefix}.arrow`,
			'application/vnd.apache.arrow.stream'
		);
	}
</script>

<section aria-label="Tabla estadística territorial" class="rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs">
	<div class="flex flex-wrap items-center justify-between gap-2">
		<div class="flex flex-wrap items-center gap-2">
			<h3 class="text-sm font-semibold text-slate-900">
				Tabla territorial ({formatIneiCount(processedRows.length)} unidades)
			</h3>
			<input
				type="search"
				bind:value={filterText}
				placeholder="Filtrar nombre o UBIGEO…"
				aria-label="Filtrar filas de la tabla territorial"
				class="w-48 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-900 focus:border-teal-800 focus:outline-none"
			/>
		</div>

		<div class="flex flex-wrap items-center gap-1.5">
			<button
				type="button"
				onclick={exportCsv}
				disabled={processedRows.length === 0}
				class="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
			>
				Exportar CSV
			</button>
			<button
				type="button"
				onclick={exportJson}
				disabled={processedRows.length === 0}
				class="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
			>
				JSON + Procedencia
			</button>
			{#if rawArrowBuffer}
				<button
					type="button"
					onclick={exportArrow}
					class="rounded border border-teal-800 bg-teal-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-teal-800"
				>
					Arrow IPC
				</button>
			{/if}
		</div>
	</div>

	<div
		role="table"
		aria-label="Tabla estadística territorial"
		class="mt-3 overflow-hidden rounded-lg border border-slate-200"
	>
		<div role="rowgroup">
			<div
				role="row"
				class="grid grid-cols-[minmax(140px,1.3fr)_72px_minmax(175px,1.3fr)_100px_74px] bg-slate-100 px-3 py-2 text-[11px] font-semibold text-slate-700"
			>
				{#each table.getHeaderGroups() as headerGroup (headerGroup.id)}
					{#each headerGroup.headers as header (header.id)}
						<div role="columnheader">
							<button
								type="button"
								onclick={header.column.getToggleSortingHandler()}
								class="flex items-center gap-1 text-left hover:text-slate-950"
							>
								<span>
									{typeof header.column.columnDef.header === 'function'
										? header.column.columnDef.header(header.getContext())
										: header.column.columnDef.header}
								</span>
								{#if header.column.getIsSorted() === 'asc'}
									<span aria-hidden="true">▲</span>
								{:else if header.column.getIsSorted() === 'desc'}
									<span aria-hidden="true">▼</span>
								{/if}
							</button>
						</div>
					{/each}
				{/each}
				<span role="columnheader" class="text-right">Ficha</span>
			</div>
		</div>

		<div bind:this={scrollContainerEl} class="h-72 overflow-y-auto bg-white">
			{#if processedRows.length === 0}
				<p class="p-6 text-center text-xs text-slate-500">
					No hay filas territoriales que coincidan con el filtro actual.
				</p>
			{:else}
				<div role="rowgroup" class="relative w-full" style={`height: ${totalHeight}px;`}>
					{#each virtualItems as vItem (vItem.key)}
						{@const row = processedRows[vItem.index]}
						{#if row}
							{@const item = row.original}
							{@const isSelected = selectedGeoIds.includes(item.geo_id)}
							{@const isHovered = hoveredGeoId === item.geo_id}
							<div
								role="row"
								tabindex="0"
								onmouseenter={() => onHoverRow?.(item.geo_id)}
								onmouseleave={() => onHoverRow?.(null)}
								onclick={(e) => onSelectRow?.(item.geo_id, e.shiftKey || e.ctrlKey || e.metaKey)}
								onkeydown={(e) => {
									if (e.key === 'Enter' || e.key === ' ') {
										e.preventDefault();
										onSelectRow?.(item.geo_id, e.shiftKey);
									}
								}}
								style={`position:absolute; top:0; left:0; width:100%; height:${vItem.size}px; transform:translateY(${vItem.start}px);`}
								class={`grid cursor-pointer grid-cols-[minmax(140px,1.3fr)_72px_minmax(175px,1.3fr)_100px_74px] items-center border-b border-slate-100 px-3 text-xs tabular-nums transition-colors ${
									isSelected
										? 'bg-teal-50 font-semibold text-teal-950'
										: isHovered
											? 'bg-amber-50/70'
											: 'hover:bg-slate-50'
								}`}
							>
								<span role="cell" class="truncate pr-2 text-slate-900" title={item.nombre}>
									{item.nombre}
									{#if item.lisa_cluster}
										<span class="ml-1 rounded bg-slate-200 px-1 py-0.5 text-[10px]">
											{item.lisa_cluster}
										</span>
									{/if}
								</span>
								<span role="cell" class="font-mono text-[11px] text-slate-600">{item.codigo}</span>
								<span role="cell" class="font-medium text-slate-900">
									{formatMetricValue(item.value, unit, item.suppressed ? 'suppressed' : null)}
									{#if item.subtitle}
										<span class="block truncate text-[10px] font-normal text-slate-500" title={item.subtitle}>
											{item.subtitle}
										</span>
									{:else if item.ci_low !== null && item.ci_low !== undefined && item.ci_high !== null && item.ci_high !== undefined}
										{@const ciDigits = unit === 'ratio' ? 3 : 1}
										<span class="block text-[10px] text-slate-500">
											[{formatDecimal(item.ci_low, ciDigits)} ; {formatDecimal(item.ci_high, ciDigits)}]
										</span>
									{/if}
								</span>
								<span role="cell" class="text-slate-600">
									{item.n !== null && item.n !== undefined ? formatIneiCount(item.n) : 'N/D'}
								</span>
								<span role="cell" class="text-right">
									<a
										href={resolve(buildTerritoryHref(item.profileGeoId ?? item.geo_id) as InternalResolveTarget)}
										onclick={(e) => e.stopPropagation()}
										class="rounded border border-slate-300 px-2 py-0.5 text-[11px] font-medium text-teal-900 hover:bg-teal-50"
									>
										Perfil
									</a>
								</span>
							</div>
						{/if}
					{/each}
				</div>
			{/if}
		</div>
	</div>
</section>
