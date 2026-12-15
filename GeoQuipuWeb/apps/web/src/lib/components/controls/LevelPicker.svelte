<script lang="ts">
	import type { GeoLevel } from '$lib/api/types';
	import { formatGeoLevelLabel } from '$lib/format';

	interface Props {
		value: GeoLevel;
		levels?: ReadonlyArray<GeoLevel>;
		onchange: (level: GeoLevel) => void;
	}

	let {
		value,
		levels = ['pais', 'departamento', 'provincia', 'distrito'],
		onchange
	}: Props = $props();
</script>

<div class="flex flex-col gap-1 text-xs">
	<span class="font-semibold text-slate-700">Nivel territorial</span>
	<div role="group" aria-label="Selector de nivel territorial" class="inline-flex flex-wrap gap-1">
		{#each levels as lvl (lvl)}
			{@const active = value === lvl}
			<button
				type="button"
				onclick={() => onchange(lvl)}
				aria-pressed={active}
				class={`rounded-md border px-2.5 py-1.5 text-xs font-semibold transition-colors ${
					active
						? 'border-teal-900 bg-teal-900 text-white'
						: 'border-slate-300 bg-white text-slate-700 hover:bg-slate-100'
				}`}
			>
				{formatGeoLevelLabel(lvl)}
			</button>
		{/each}
	</div>
</div>
