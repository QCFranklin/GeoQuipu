<script lang="ts">
	import '../app.css';
	import type { Snippet } from 'svelte';
	import { browser } from '$app/environment';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { QueryClientProvider } from '@tanstack/svelte-query';
	import { createBrowserQueryClient } from '$lib/api/query-client';
	import {
		appUiState,
		buildModeHref,
		type InternalResolveTarget
	} from '$lib/state/url-state.svelte';

	let { children }: { children: Snippet } = $props();

	const queryClient = createBrowserQueryClient();

	const navItems = [
		{ path: '/explorar', label: 'Explorar', hint: 'Mapa, gráficos y tabla sincronizados' },
		{ path: '/laboratorio', label: 'Laboratorio', hint: 'LISA, Moran, Wilson CI y Empirical Bayes' },
		{ path: '/comparar', label: 'Comparar', hint: 'Intercensal 2017 ↔ 2025 armonizado' },
		{ path: '/metodologia', label: 'Metodología', hint: 'Catálogo semántico y diccionario' },
		{ path: '/acerca', label: 'Acerca', hint: 'Arquitectura abierta y fuentes INEI' }
	] as const;

	let currentPath = $derived(page.url.pathname as string);
	let currentSearch = $derived(browser ? page.url.searchParams : undefined);

	function handleGlobalKeydown(event: KeyboardEvent): void {
		if (event.key === 'Escape' && appUiState.quipubotOpen) {
			appUiState.quipubotOpen = false;
		}
		if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
			event.preventDefault();
			appUiState.toggleQuipuBot();
		}
	}
</script>

<svelte:window onkeydown={handleGlobalKeydown} />

<QueryClientProvider client={queryClient}>
	<div class="flex min-h-screen flex-col bg-slate-50 text-slate-900">
		<a href="#contenido-principal" class="skip-link">Saltar al contenido principal</a>

		<header class="sticky top-0 z-40 border-b border-slate-200 bg-white/95 backdrop-blur print:hidden">
			<div class="mx-auto flex max-w-screen-2xl flex-wrap items-center justify-between gap-3 px-4 py-2.5 sm:px-6">
				<div class="flex items-center gap-3">
					<a
						href={resolve('/')}
						class="flex items-center gap-2 rounded-md px-1 py-0.5 text-slate-900 focus-visible:outline-2 focus-visible:outline-teal-800"
					>
						<span
							class="inline-flex h-8 w-8 items-center justify-center rounded-md bg-teal-900 text-sm font-bold tracking-tight text-white"
							aria-hidden="true"
						>
							GQ
						</span>
						<span class="flex flex-col leading-tight">
							<span class="text-base font-bold tracking-tight text-slate-900">GeoQuipu</span>
							<span class="text-[11px] font-medium text-slate-500">
								Geoestadística INEI · Perú
							</span>
						</span>
					</a>

					<nav aria-label="Modos de análisis" class="ml-2 flex flex-wrap items-center gap-1">
						{#each navItems as item (item.path)}
							{@const active =
								currentPath === item.path || currentPath.startsWith(`${item.path}/`)}
							<a
								href={resolve(buildModeHref(item.path, {}, currentSearch) as InternalResolveTarget)}
								title={item.hint}
								aria-current={active ? 'page' : undefined}
								class={`rounded-md px-2.5 py-1.5 text-xs font-semibold transition-colors sm:text-sm ${
									active
										? 'bg-teal-900 text-white shadow-xs'
										: 'text-slate-700 hover:bg-slate-100 hover:text-slate-950'
								}`}
							>
								{item.label}
							</a>
						{/each}
					</nav>
				</div>

				<div class="flex items-center gap-2">
					<button
						type="button"
						onclick={() => appUiState.toggleQuipuBot()}
						aria-expanded={appUiState.quipubotOpen}
						aria-controls="quipubot-drawer"
						class={`inline-flex items-center gap-2 rounded-md border px-3 py-1.5 text-xs font-semibold transition-colors sm:text-sm ${
							appUiState.quipubotOpen
								? 'border-amber-700 bg-amber-700 text-white'
								: 'border-slate-300 bg-white text-slate-800 hover:border-teal-800 hover:text-teal-950'
						}`}
					>
						<span aria-hidden="true" class="h-2 w-2 rounded-full bg-emerald-400"></span>
						<span>QuipuBot</span>
						<kbd class="hidden rounded border border-current/25 px-1 text-[10px] opacity-80 sm:inline">
							Ctrl+K
						</kbd>
					</button>
				</div>
			</div>
		</header>

		<div class="relative flex flex-1">
			<main id="contenido-principal" class="min-w-0 flex-1">
				{@render children()}
			</main>

			{#if appUiState.quipubotOpen}
				<aside
					id="quipubot-drawer"
					aria-label="Asistente conversacional QuipuBot"
					class="fixed inset-y-0 right-0 z-50 w-full max-w-md border-l border-slate-200 bg-white shadow-2xl lg:sticky lg:top-[57px] lg:z-30 lg:h-[calc(100vh-57px)] lg:w-[400px] lg:shrink-0 lg:shadow-none"
				>
					{#await import('$lib/components/quipubot/QuipuBotPanel.svelte')}
						<div class="p-4 text-xs text-slate-500">Cargando asistente QuipuBot…</div>
					{:then module}
						{@const QuipuBotPanel = module.default}
						<QuipuBotPanel />
					{/await}
				</aside>
			{/if}
		</div>

		<footer class="border-t border-slate-200 bg-white px-4 py-4 text-xs text-slate-600 sm:px-6 print:hidden">
			<div class="mx-auto flex max-w-screen-2xl flex-wrap items-center justify-between gap-2">
				<p>
					<strong>GeoQuipu</strong> — Datos oficiales INEI (Censos 2017 y 2025) con procedencia verificable.
					Códigos <code class="rounded bg-slate-100 px-1 py-0.5 font-mono">UBIGEO</code> tratados estrictamente como texto.
				</p>
				<div class="flex items-center gap-4">
					<a href={resolve('/metodologia' as InternalResolveTarget)} class="font-medium text-teal-900 hover:underline">
						Notas metodológicas
					</a>
					<a href={resolve('/acerca' as InternalResolveTarget)} class="font-medium text-teal-900 hover:underline">
						Licencias abiertas
					</a>
				</div>
			</div>
		</footer>
	</div>
</QueryClientProvider>
