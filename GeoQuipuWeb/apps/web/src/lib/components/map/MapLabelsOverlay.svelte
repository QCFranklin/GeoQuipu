<script lang="ts">
	import type { ProjectedMapLabel } from './map-labels';

	interface Props {
		labels: ReadonlyArray<ProjectedMapLabel>;
	}

	let { labels }: Props = $props();
</script>

<div class="pointer-events-none absolute inset-0 z-10 overflow-hidden" aria-hidden="true">
	{#each labels as lbl (`${lbl.geoId}-${lbl.isSingle ? 's' : 'm'}`)}
		{#if lbl.isSingle}
			<div
				class="absolute -translate-x-1/2 -translate-y-1/2 rounded-xl border border-[#0E4F5A]/30 bg-white/95 px-3.5 py-2 text-center shadow-lg backdrop-blur-sm"
				style={`left: ${lbl.x}px; top: ${lbl.y}px;`}
			>
				<p class="text-xs font-bold tracking-tight text-slate-900">{lbl.nombre}</p>
				{#if lbl.valueText}
					<p class="text-base font-extrabold text-[#0E4F5A] tabular-nums">{lbl.valueText}</p>
				{/if}
				{#if lbl.subText}
					<p class="mt-0.5 text-[10px] font-medium text-slate-600 tabular-nums">{lbl.subText}</p>
				{/if}
			</div>
		{:else}
			<div
				class="absolute -translate-x-1/2 -translate-y-1/2 whitespace-nowrap rounded-full border border-slate-300/90 bg-white/92 px-2 py-0.5 text-[10px] leading-tight shadow-xs backdrop-blur-xs"
				style={`left: ${lbl.x}px; top: ${lbl.y}px;`}
			>
				<span class="font-semibold text-slate-800">{lbl.nombre}</span>
				{#if lbl.valueText}
					<span class="ml-1 font-bold text-[#0E4F5A] tabular-nums">{lbl.valueText}</span>
				{/if}
			</div>
		{/if}
	{/each}
</div>
