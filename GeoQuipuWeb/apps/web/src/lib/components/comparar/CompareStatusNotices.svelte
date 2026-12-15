<script lang="ts">
	import { formatApiErrorMessage } from '$lib/api/query-client';

	interface Props {
		metricId: string;
		isBlockedNoComparable: boolean;
		isHomologada: boolean;
		isMicrodataPending: boolean;
		crosswalkMotivo?: string | null;
		queryError: unknown;
		onSwitchOfficialPop: () => void;
	}

	let {
		metricId,
		isBlockedNoComparable,
		isHomologada,
		isMicrodataPending,
		crosswalkMotivo = null,
		queryError,
		onSwitchOfficialPop
	}: Props = $props();
</script>

{#if isBlockedNoComparable}
	<div role="alert" class="rounded-xl border border-red-300 bg-red-50 p-4 text-sm text-red-950 shadow-2xs">
		<p class="font-bold">Comparación intercensal bloqueada por incompatibilidad metodológica</p>
		<p class="mt-1 text-xs leading-relaxed">
			El indicador <code class="font-mono">{metricId}</code> está marcado como
			<strong>no_comparable</strong> entre 2017 y 2025:
			{crosswalkMotivo ??
				'las definiciones censales o universos no son equivalentes entre operativos.'}
		</p>
		<div class="mt-3 flex flex-wrap gap-2">
			<button
				type="button"
				onclick={onSwitchOfficialPop}
				class="rounded-lg bg-red-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-950"
			>
				Cambiar a Población censada oficial (2017 ↔ 2025)
			</button>
		</div>
	</div>
{:else if isHomologada}
	<div role="status" class="rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs text-amber-950">
		<strong>Criterio homologado (interpretar con cautela):</strong>
		{crosswalkMotivo ??
			'Existen ajustes en fraseo de pregunta o categorías censales entre 2017 y 2025; revisar nota metodológica.'}
	</div>
{/if}

{#if isMicrodataPending}
	<div class="rounded-xl border border-amber-300 bg-amber-50 p-4 text-xs text-amber-950">
		<p class="font-semibold">Microdatos fila-por-fila aún no cargados en este entorno (`pending_offline_bundle`)</p>
		<p class="mt-1">
			El compilador intercensal y crosswalk están operativos, pero esta métrica requiere los paquetes offline de microdatos INEI. Puedes explorar de inmediato la variación oficial de población, hogares o viviendas:
		</p>
		<button
			type="button"
			onclick={onSwitchOfficialPop}
			class="mt-2 rounded-lg bg-amber-900 px-3 py-1.5 font-semibold text-white hover:bg-amber-950"
		>
			Ver comparación oficial de población 2017 ↔ 2025
		</button>
	</div>
{/if}

{#if queryError}
	<div role="alert" class="rounded-xl border border-red-300 bg-red-50 p-3 text-xs text-red-900">
		{formatApiErrorMessage(queryError)}
	</div>
{/if}
