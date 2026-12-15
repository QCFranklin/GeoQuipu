<script lang="ts">
	import type { HomeBottomSummary } from '$lib/home/home-records';
	import { formatIneiCount, formatMetricValue, formatPercent, formatPpDelta } from '$lib/format';

	interface Props {
		bottomSummary: HomeBottomSummary | null;
		activeQueryLabel: string | null;
		homeTopicTitle: string;
		botHeadline: string | null;
		heroTargetGeoId: string | null;
		collapsed: boolean;
		onToggleCollapse: () => void;
		onOpenHero: (geoId: string) => void;
		onReset: () => void;
	}

	let {
		bottomSummary,
		activeQueryLabel,
		homeTopicTitle,
		botHeadline,
		heroTargetGeoId,
		collapsed,
		onToggleCollapse,
		onOpenHero,
		onReset
	}: Props = $props();
</script>

<section
	aria-label="Resumen de datos de la consulta"
	class="pointer-events-auto w-full max-w-4xl rounded-2xl border border-slate-200 bg-white/96 px-4 py-3 shadow-xl backdrop-blur"
>
	<div class="flex items-center justify-between gap-2">
		<div class="flex flex-wrap items-center gap-2">
			<span class="text-[10px] font-bold tracking-wide text-[#0E4F5A] uppercase">
				{bottomSummary?.mode === 'single' ? bottomSummary.nombre : activeQueryLabel ?? homeTopicTitle}
			</span>
			{#if bottomSummary?.mode === 'single'}
				<span class="text-[11px] text-slate-500">· {bottomSummary.locationLabel}</span>
			{/if}
			<span class="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-600">
				{bottomSummary?.yearLabel ?? 'INEI'}
			</span>
		</div>
		<div class="flex items-center gap-1">
			{#if bottomSummary?.mode === 'single' && heroTargetGeoId}
				<button
					type="button"
					onclick={() => onOpenHero(heroTargetGeoId)}
					class="rounded border border-[#0E4F5A]/30 bg-teal-50 px-2 py-0.5 text-[10px] font-semibold text-[#0E4F5A] hover:bg-teal-100"
				>
					Ver ficha completa
				</button>
			{/if}
			<button
				type="button"
				onclick={onToggleCollapse}
				class="rounded border border-slate-200 px-2 py-0.5 text-[10px] font-medium text-slate-600 hover:bg-slate-100"
			>
				{collapsed ? 'Mostrar datos' : 'Ocultar'}
			</button>
			<button
				type="button"
				onclick={onReset}
				aria-label="Limpiar consulta"
				class="rounded border border-slate-200 px-1.5 py-0.5 text-[10px] font-medium text-slate-500 hover:bg-slate-100"
			>
				✕
			</button>
		</div>
	</div>

	{#if !collapsed}
		{#if bottomSummary?.mode === 'single'}
			<div class="mt-2.5 grid gap-2.5 sm:grid-cols-3">
				{#if bottomSummary.isOverview}
					<div class="rounded-xl bg-teal-50/70 px-3 py-2">
						<p class="text-[11px] font-medium text-slate-600">Población censada</p>
						<p class="text-lg font-extrabold text-[#0E4F5A] tabular-nums">
							{bottomSummary.counts?.pob_censada != null
								? formatIneiCount(bottomSummary.counts.pob_censada)
								: bottomSummary.rawValue != null
									? formatIneiCount(Math.round(bottomSummary.rawValue))
									: 'N/D'}
						</p>
					</div>
					<div class="rounded-xl bg-slate-50 px-3 py-2">
						<p class="text-[11px] font-medium text-slate-600">Hogares</p>
						<p class="text-lg font-bold text-slate-900 tabular-nums">
							{bottomSummary.counts?.hogares != null ? formatIneiCount(bottomSummary.counts.hogares) : 'N/D'}
						</p>
					</div>
					<div class="rounded-xl bg-slate-50 px-3 py-2">
						<p class="text-[11px] font-medium text-slate-600">Viviendas</p>
						<p class="text-lg font-bold text-slate-900 tabular-nums">
							{bottomSummary.counts?.viviendas_empadronadas != null
								? formatIneiCount(bottomSummary.counts.viviendas_empadronadas)
								: 'N/D'}
						</p>
					</div>
				{:else}
					<div class="rounded-xl bg-teal-50/70 px-3 py-2">
						<p class="text-[11px] font-medium text-slate-600">{homeTopicTitle}</p>
						<p class="text-xl font-extrabold text-[#0E4F5A] tabular-nums">
							{#if bottomSummary.unit === 'pp'}
								{formatPpDelta(bottomSummary.rawValue)}
							{:else}
								{formatMetricValue(bottomSummary.rawValue, bottomSummary.unit)}
							{/if}
						</p>
						{#if bottomSummary.unit === 'percent' && bottomSummary.rawValue != null}
							<div class="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
								<div
									class="h-full rounded-full bg-[#0E4F5A]"
									style={`width:${Math.max(4, Math.min(100, bottomSummary.rawValue))}%`}
								></div>
							</div>
						{/if}
					</div>
					<div class="rounded-xl bg-slate-50 px-3 py-2">
						{#if bottomSummary.valueFrom != null && bottomSummary.valueTo != null}
							<p class="text-[11px] font-medium text-slate-600">Evolución censal</p>
							<p class="mt-0.5 text-xs font-semibold text-slate-900 tabular-nums">
								2017: {formatPercent(bottomSummary.valueFrom * 100)} → 2025: {formatPercent(bottomSummary.valueTo * 100)}
							</p>
						{:else if bottomSummary.num != null && bottomSummary.den != null}
							<p class="text-[11px] font-medium text-slate-600">Desglose observado</p>
							<p class="mt-0.5 text-xs font-semibold text-slate-900 tabular-nums">
								{formatIneiCount(Math.round(bottomSummary.num))} con cobertura ·
								{bottomSummary.missing != null ? `${formatIneiCount(bottomSummary.missing)} sin cobertura` : ''}
							</p>
							<p class="text-[11px] text-slate-500 tabular-nums">
								De {formatIneiCount(Math.round(bottomSummary.den))} evaluadas
							</p>
						{:else if botHeadline}
							<p class="text-[11px] font-medium text-slate-600">Detalle oficial</p>
							<p class="mt-0.5 text-xs text-slate-800">{botHeadline}</p>
						{/if}
					</div>
					<div class="rounded-xl bg-slate-50 px-3 py-2">
						<p class="text-[11px] font-medium text-slate-600">Respuesta directa</p>
						<p class="mt-0.5 text-xs text-slate-800">
							{botHeadline ?? `${bottomSummary.nombre} · ${homeTopicTitle}`}
						</p>
					</div>
				{/if}
			</div>
		{:else if bottomSummary?.mode === 'multi'}
			<div class="mt-2.5 grid gap-2 sm:grid-cols-4">
				<div class="rounded-xl bg-slate-50 px-3 py-2">
					<p class="text-[11px] font-medium text-slate-500">Ámbito mostrado</p>
					<p class="text-sm font-bold text-slate-900 tabular-nums">
						{bottomSummary.count} ({bottomSummary.levelLabel})
					</p>
				</div>
				<div class="rounded-xl bg-teal-50/70 px-3 py-2">
					<p class="text-[11px] font-medium text-slate-600">Mayor valor</p>
					<p class="truncate text-xs font-bold text-[#0E4F5A] tabular-nums">
						{bottomSummary.highest.nombre}:
						{bottomSummary.unit === 'pp'
							? formatPpDelta(bottomSummary.highest.value)
							: formatMetricValue(bottomSummary.highest.value, bottomSummary.unit)}
					</p>
				</div>
				<div class="rounded-xl bg-slate-50 px-3 py-2">
					<p class="text-[11px] font-medium text-slate-600">Menor valor</p>
					<p class="truncate text-xs font-bold text-slate-900 tabular-nums">
						{bottomSummary.lowest.nombre}:
						{bottomSummary.unit === 'pp'
							? formatPpDelta(bottomSummary.lowest.value)
							: formatMetricValue(bottomSummary.lowest.value, bottomSummary.unit)}
					</p>
				</div>
				<div class="rounded-xl bg-slate-50 px-3 py-2">
					<p class="text-[11px] font-medium text-slate-600">Promedio simple</p>
					<p class="text-sm font-bold text-slate-900 tabular-nums">
						{bottomSummary.unit === 'pp'
							? formatPpDelta(bottomSummary.avg)
							: formatMetricValue(bottomSummary.avg, bottomSummary.unit)}
					</p>
				</div>
			</div>
		{/if}
	{/if}
</section>
