<script lang="ts">
	import { triggerBrowserDownload } from '$lib/arrow/decoder';
	import { formatDecimal, formatIneiCount } from '$lib/format';

	interface Props {
		rows: ReadonlyArray<Record<string, unknown>>;
		title?: string;
	}

	let { rows, title = 'Workbench Multidimensional' }: Props = $props();

	let groupByCol = $state<string>('cluster_label');
	let searchFilter = $state<string>('');

	let availableGroupColumns = $derived.by(() => {
		const sample = rows[0];
		if (!sample) return [];
		return Object.keys(sample).filter((k) => {
			const v = sample[k];
			return (
				typeof v === 'string' ||
				typeof v === 'boolean' ||
				k === 'cluster_label' ||
				k === 'low_reliability'
			);
		});
	});

	let effectiveGroupCol = $derived.by(() => {
		if (availableGroupColumns.length === 0) return 'geo_id';
		if (availableGroupColumns.includes(groupByCol)) return groupByCol;
		if (availableGroupColumns.includes('cluster_label')) return 'cluster_label';
		return availableGroupColumns[0] ?? 'geo_id';
	});

	let groupedSummary = $derived.by(() => {
		const q = searchFilter.trim().toLowerCase();
		const buckets: Record<
			string,
			{ group: string; count: number; sumVal: number; nNumeric: number; minVal: number; maxVal: number }
		> = {};
		for (const row of rows) {
			if (q) {
				const haystack = `${String(row.nombre ?? '')} ${String(row.geo_id ?? '')} ${String(row[effectiveGroupCol] ?? '')}`.toLowerCase();
				if (!haystack.includes(q)) continue;
			}
			const rawKey = row[effectiveGroupCol];
			const key =
				rawKey === null || rawKey === undefined || rawKey === '' ? '(Sin etiqueta)' : String(rawKey);
			const numCandidate =
				typeof row.eb_rate === 'number'
					? row.eb_rate
					: typeof row.estimate === 'number'
						? row.estimate
						: typeof row.value === 'number'
							? row.value
							: null;
			const bucket = buckets[key] ?? {
				group: key,
				count: 0,
				sumVal: 0,
				nNumeric: 0,
				minVal: Number.POSITIVE_INFINITY,
				maxVal: Number.NEGATIVE_INFINITY
			};
			bucket.count += 1;
			if (numCandidate !== null && Number.isFinite(numCandidate)) {
				bucket.sumVal += numCandidate;
				bucket.nNumeric += 1;
				bucket.minVal = Math.min(bucket.minVal, numCandidate);
				bucket.maxVal = Math.max(bucket.maxVal, numCandidate);
			}
			buckets[key] = bucket;
		}
		return Object.values(buckets).sort((a, b) => b.count - a.count);
	});

	function exportGroupedCsv(): void {
		const header = ['grupo', 'unidades_n', 'promedio', 'minimo', 'maximo'].join(',');
		const lines = groupedSummary.map((b) =>
			[
				JSON.stringify(b.group),
				String(b.count),
				b.nNumeric > 0 ? String(b.sumVal / b.nNumeric) : '',
				b.nNumeric > 0 ? String(b.minVal) : '',
				b.nNumeric > 0 ? String(b.maxVal) : ''
			].join(',')
		);
		triggerBrowserDownload(`${header}\n${lines.join('\n')}`, `geoquipu_workbench_${effectiveGroupCol}.csv`, 'text/csv;charset=utf-8');
	}
</script>

<section class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
	<div class="mb-3 flex flex-wrap items-center justify-between gap-3">
		<div>
			<h3 class="text-sm font-bold text-slate-900">{title}</h3>
			<p class="text-xs text-slate-500">
				Resumen multidimensional y tabla dinámica en navegador ({formatIneiCount(rows.length)} filas cargadas).
			</p>
		</div>
		<div class="flex flex-wrap items-center gap-2 text-xs">
			<input
				type="search"
				bind:value={searchFilter}
				placeholder="Filtrar nombre, UBIGEO o grupo…"
				aria-label="Filtrar filas del workbench"
				class="w-48 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs"
			/>
			{#if availableGroupColumns.length > 0}
				<label class="flex items-center gap-1.5">
					<span class="font-semibold text-slate-700">Agrupar por:</span>
					<select
						bind:value={groupByCol}
						class="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs"
					>
						{#each availableGroupColumns as col (col)}
							<option value={col}>{col}</option>
						{/each}
					</select>
				</label>
			{/if}
			<button
				type="button"
				onclick={exportGroupedCsv}
				disabled={groupedSummary.length === 0}
				class="rounded-md border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
			>
				Exportar pivote CSV
			</button>
		</div>
	</div>

	<div class="max-h-80 overflow-auto rounded-lg border border-slate-200">
		<table class="w-full border-collapse text-left text-xs tabular-nums">
			<thead class="sticky top-0 border-b border-slate-200 bg-slate-50 text-slate-700">
				<tr>
					<th class="px-3 py-2 font-semibold">{effectiveGroupCol}</th>
					<th class="px-3 py-2 text-right font-semibold">Unidades (n)</th>
					<th class="px-3 py-2 text-right font-semibold">Promedio</th>
					<th class="px-3 py-2 text-right font-semibold">Mínimo</th>
					<th class="px-3 py-2 text-right font-semibold">Máximo</th>
				</tr>
			</thead>
			<tbody class="divide-y divide-slate-100">
				{#each groupedSummary as bucket (bucket.group)}
					<tr class="hover:bg-slate-50">
						<td class="px-3 py-1.5 font-medium text-slate-900">{bucket.group}</td>
						<td class="px-3 py-1.5 text-right">{formatIneiCount(bucket.count)}</td>
						<td class="px-3 py-1.5 text-right">
							{bucket.nNumeric > 0 ? formatDecimal(bucket.sumVal / bucket.nNumeric, 3) : '—'}
						</td>
						<td class="px-3 py-1.5 text-right">
							{bucket.nNumeric > 0 ? formatDecimal(bucket.minVal, 3) : '—'}
						</td>
						<td class="px-3 py-1.5 text-right">
							{bucket.nNumeric > 0 ? formatDecimal(bucket.maxVal, 3) : '—'}
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
</section>
