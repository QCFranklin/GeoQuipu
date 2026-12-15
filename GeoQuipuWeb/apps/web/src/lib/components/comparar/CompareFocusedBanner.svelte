<script lang="ts">
	import type { ComparedItem } from '$lib/comparar/intercensal-helpers';
	import { formatDecimal } from '$lib/format';

	interface Props {
		focused: ComparedItem | undefined;
		labelA: string;
		labelB: string;
		isOfficialSeries: boolean;
		formatValue: (v: number | null) => string;
	}

	let { focused, labelA, labelB, isOfficialSeries, formatValue }: Props = $props();
</script>

{#if focused}
	<aside class="rounded-xl border border-teal-200 bg-teal-50/60 p-3 text-xs text-slate-800">
		<strong>{focused.nombre}</strong> ({focused.profileGeoId}):
		{labelA} = {formatValue(focused.valueA)} ·
		{labelB} = {formatValue(focused.valueB)} ·
		Cambio =
		<strong>
			{focused.deltaDisplay !== null
				? `${focused.deltaDisplay > 0 ? '+' : ''}${formatDecimal(focused.deltaDisplay, 1)}${isOfficialSeries ? '%' : ' p.p.'}`
				: '—'}
		</strong>
		{#if focused.cagrPct !== null}
			· TCMA = {focused.cagrPct > 0 ? '+' : ''}{formatDecimal(focused.cagrPct, 2)}%/año
		{/if}
	</aside>
{/if}
