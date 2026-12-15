<script lang="ts">
	interface Props {
		label?: string;
	}
	let { label = 'Cargando teselas vectoriales PMTiles del Perú…' }: Props = $props();
</script>

<div
	role="status"
	aria-live="polite"
	class="flex h-full min-h-[360px] w-full flex-col items-center justify-center rounded-xl border border-slate-200 bg-slate-100/90 p-6 text-center text-slate-600"
>
	<div class="h-10 w-10 animate-spin rounded-full border-4 border-slate-300 border-t-teal-900"></div>
	<p class="mt-3 text-sm font-medium text-slate-700">{label}</p>
	<p class="mt-1 text-xs text-slate-500">Protocolo MapLibre GL + HTTP Range PMTiles</p>
</div>
