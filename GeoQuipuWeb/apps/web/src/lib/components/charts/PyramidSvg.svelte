<script lang="ts">
	import { formatDecimal, formatIneiCount } from '$lib/format';

	export interface PyramidBarItem {
		label: string;
		valueA: number | null;
		valueB?: number | null;
		unit?: string;
	}

	interface Props {
		title: string;
		subtitle?: string;
		labelA?: string;
		labelB?: string;
		rows: ReadonlyArray<PyramidBarItem>;
		mode?: 'diverging' | 'paired';
	}

	let {
		title,
		subtitle = '',
		labelA = 'Censo 2025',
		labelB = 'Censo 2017',
		rows,
		mode = 'paired'
	}: Props = $props();

	let maxAbs = $derived.by(() => {
		let maxVal = 0;
		for (const r of rows) {
			if (r.valueA !== null && Number.isFinite(r.valueA)) {
				maxVal = Math.max(maxVal, Math.abs(r.valueA));
			}
			if (r.valueB !== null && r.valueB !== undefined && Number.isFinite(r.valueB)) {
				maxVal = Math.max(maxVal, Math.abs(r.valueB));
			}
		}
		return maxVal > 0 ? maxVal : 1;
	});

	function formatCell(val: number | null | undefined, unit?: string): string {
		if (val === null || val === undefined || !Number.isFinite(val)) return '—';
		if (unit === 'count') return formatIneiCount(val);
		if (unit === 'pct') return `${formatDecimal(val, 1)}%`;
		return formatDecimal(val, 2);
	}
</script>

<section class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
	<div class="mb-3 flex flex-wrap items-start justify-between gap-2">
		<div>
			<h3 class="text-sm font-semibold text-slate-900">{title}</h3>
			{#if subtitle}
				<p class="text-xs text-slate-500">{subtitle}</p>
			{/if}
		</div>
		<div class="flex items-center gap-3 text-[11px] font-medium text-slate-600">
			<span class="inline-flex items-center gap-1.5">
				<span class="h-2.5 w-2.5 rounded-xs bg-teal-700" aria-hidden="true"></span>
				{labelA}
			</span>
			{#if rows.some((r) => r.valueB !== undefined && r.valueB !== null)}
				<span class="inline-flex items-center gap-1.5">
					<span class="h-2.5 w-2.5 rounded-xs bg-amber-600" aria-hidden="true"></span>
					{labelB}
				</span>
			{/if}
		</div>
	</div>

	{#if rows.length === 0}
		<p class="py-4 text-xs text-slate-500">Sin series comparables disponibles para graficar.</p>
	{:else if mode === 'diverging'}
		{@const rowH = 26}
		{@const svgH = Math.max(90, rows.length * rowH + 28)}
		<svg
			viewBox={`0 0 640 ${svgH}`}
			class="h-auto w-full overflow-visible"
			role="img"
			aria-label={title}
		>
			<title>{title}</title>
			<line x1="340" y1="10" x2="340" y2={svgH - 12} stroke="#cbd5e1" stroke-width="1" />
			{#each rows as item, idx (item.label)}
				{@const y = 14 + idx * rowH}
				{@const wB = Math.max(2, ((item.valueB ?? 0) / maxAbs) * 165)}
				{@const wA = Math.max(2, ((item.valueA ?? 0) / maxAbs) * 165)}
				<text x="8" y={y + 13} fill="#334155" font-size="11" font-weight="600">
					{item.label}
				</text>
				{#if item.valueB !== null && item.valueB !== undefined}
					<rect x={340 - wB} y={y + 2} width={wB} height="15" rx="2" fill="#d97706" />
					<text
						x={Math.max(115, 336 - wB - 4)}
						y={y + 13}
						text-anchor="end"
						fill="#78350f"
						font-size="10"
					>
						{formatCell(item.valueB, item.unit)}
					</text>
				{/if}
				{#if item.valueA !== null}
					<rect x="342" y={y + 2} width={wA} height="15" rx="2" fill="#0f766e" />
					<text x={346 + wA} y={y + 13} fill="#134e4a" font-size="10">
						{formatCell(item.valueA, item.unit)}
					</text>
				{/if}
			{/each}
		</svg>
	{:else}
		{@const hasB = rows.some((r) => r.valueB !== undefined && r.valueB !== null)}
		{@const rowH = hasB ? 44 : 28}
		{@const svgH = Math.max(96, rows.length * rowH + 16)}
		<svg
			viewBox={`0 0 640 ${svgH}`}
			class="h-auto w-full overflow-visible"
			role="img"
			aria-label={title}
		>
			<title>{title}</title>
			{#each rows as item, idx (item.label)}
				{@const y = 10 + idx * rowH}
				{@const barLeft = 175}
				{@const maxW = 330}
				{@const wA =
					item.valueA !== null ? Math.max(2, (Math.abs(item.valueA) / maxAbs) * maxW) : 0}
				{@const wB =
					item.valueB !== null && item.valueB !== undefined
						? Math.max(2, (Math.abs(item.valueB) / maxAbs) * maxW)
						: 0}
				<text x="4" y={y + 13} fill="#1e293b" font-size="11.5" font-weight="600">
					{item.label}
				</text>
				<rect x={barLeft} y={y + 2} width={maxW} height="14" rx="2" fill="#f1f5f9" />
				{#if item.valueA !== null}
					<rect x={barLeft} y={y + 2} width={wA} height="14" rx="2" fill="#0f766e" />
					<text x={barLeft + wA + 6} y={y + 13} fill="#0f172a" font-size="11" font-weight="600">
						{formatCell(item.valueA, item.unit)}
					</text>
				{/if}
				{#if item.valueB !== null && item.valueB !== undefined}
					<rect x={barLeft} y={y + 20} width={maxW} height="13" rx="2" fill="#f8fafc" />
					<rect x={barLeft} y={y + 20} width={wB} height="13" rx="2" fill="#d97706" />
					<text x={barLeft + wB + 6} y={y + 30} fill="#475569" font-size="10.5">
						{formatCell(item.valueB, item.unit)}
					</text>
				{/if}
			{/each}
		</svg>
	{/if}

	<details class="mt-2">
		<summary class="cursor-pointer text-[11px] font-medium text-teal-800 hover:underline">
			Ver tabla accesible de cifras comparadas ({rows.length} indicadores)
		</summary>
		<div class="mt-2 overflow-x-auto">
			<table class="w-full border-collapse text-left text-xs">
				<thead class="border-b border-slate-200 bg-slate-50 text-slate-600">
					<tr>
						<th class="px-2 py-1 font-semibold">Indicador</th>
						<th class="px-2 py-1 text-right font-semibold">{labelA}</th>
						<th class="px-2 py-1 text-right font-semibold">{labelB}</th>
					</tr>
				</thead>
				<tbody>
					{#each rows as r (r.label)}
						<tr class="border-b border-slate-100">
							<td class="px-2 py-1 text-slate-800">{r.label}</td>
							<td class="px-2 py-1 text-right font-mono text-slate-900">
								{formatCell(r.valueA, r.unit)}
							</td>
							<td class="px-2 py-1 text-right font-mono text-slate-600">
								{formatCell(r.valueB, r.unit)}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	</details>
</section>
