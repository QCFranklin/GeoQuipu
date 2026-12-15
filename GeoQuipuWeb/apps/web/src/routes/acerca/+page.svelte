<script lang="ts">
	import { resolve } from '$app/paths';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let copiedKind = $state<'apa' | 'bibtex' | null>(null);

	const apaCitation = $derived(
		`GeoQuipu (${new Date().getFullYear()}). Plataforma abierta de estadística clásica, estadística espacial e IA sobre censos oficiales del INEI [Software y release de datos ${data.releaseId}]. Instituto Nacional de Estadística e Informática (INEI - Perú).`
	);

	const bibtexCitation = $derived(
		`@software{geoquipu_${data.releaseId.replace(/[^a-zA-Z0-9_]+/g, '_')},\n  title = {GeoQuipu: Plataforma de estadística clásica, espacial e IA sobre censos del INEI (Perú)},\n  year = {${new Date().getFullYear()}},\n  version = {${data.releaseId}},\n  note = {Fuentes oficiales INEI: Censos Nacionales 2017 y 2025 (${data.metricCount} métricas certificadas)}\n}`
	);

	async function copyText(kind: 'apa' | 'bibtex', text: string) {
		try {
			await navigator.clipboard.writeText(text);
			copiedKind = kind;
			setTimeout(() => {
				if (copiedKind === kind) copiedKind = null;
			}, 2500);
		} catch {
			copiedKind = null;
		}
	}

	function microdataBadge(status: string): string {
		if (status === 'pending_offline_bundle') {
			return 'Agregados oficiales + cartografía (microdato fila-por-fila pendiente de paquete offline)';
		}
		return 'Microdatos y agregados completos';
	}
</script>

<svelte:head>
	<title>Acerca de GeoQuipu · INEI Perú</title>
</svelte:head>

<div class="mx-auto max-w-4xl space-y-6 px-4 py-6 sm:px-6">
	<header class="rounded-2xl border border-slate-200 bg-white p-6 shadow-2xs">
		<p class="text-xs font-semibold tracking-wider text-teal-800 uppercase">
			Plataforma cívico-científica abierta · Release {data.releaseId}
		</p>
		<h1 class="mt-1 text-2xl font-bold text-slate-900 sm:text-3xl">Acerca de GeoQuipu</h1>
		<p class="mt-2 text-sm leading-relaxed text-slate-700">
			GeoQuipu integra los Censos Nacionales del Perú del <strong>INEI</strong> en un entorno de
			exploración territorial, estadística clásica, estadística espacial y consulta conversacional
			verificable (<code class="font-mono text-xs">QuipuBot</code>).
		</p>
	</header>

	<section class="grid grid-cols-1 gap-4 md:grid-cols-2">
		<article class="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
			<h2 class="text-base font-bold text-slate-900">Garantías metodológicas y de privacidad</h2>
			<ul class="mt-3 list-disc space-y-2 pl-4 text-xs leading-relaxed text-slate-700">
				<li>
					<strong>UBIGEO oficial INEI:</strong> todos los identificadores territoriales se manejan
					estrictamente como cadenas de texto (<code class="font-mono">pais:</code>,
					<code class="font-mono">dpto:</code>, <code class="font-mono">prov:</code>,
					<code class="font-mono">dist:</code>, <code class="font-mono">harm:</code>).
				</li>
				<li>
					<strong>Secreto estadístico:</strong> las celdas con denominador menor al umbral
					configurado (<code class="font-mono">GEOQUIPU_MIN_CELL</code>) se suprimen y nunca se
					exponen registros individuales.
				</li>
				<li>
					<strong>Rigor inferencial:</strong> proporciones con intervalo de confianza de Wilson,
					bandera de baja confiabilidad para <code class="font-mono">n &lt; 30</code>, suavizamiento
					Bayes Empírico de Marshall, I de Moran global y LISA con corrección FDR de
					Benjamini-Hochberg y política explícita de islas espaciales (<code class="font-mono">knn1</code>).
				</li>
				<li>
					<strong>Fronteras constantes:</strong> las comparaciones entre 2017 y 2025 aplican
					tablas de correspondencia con conservación de masa exacta y bloquean indicadores no
					comparables.
				</li>
			</ul>
		</article>

		<article class="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
			<h2 class="text-base font-bold text-slate-900">Arquitectura y procedencia trazable</h2>
			<ul class="mt-3 list-disc space-y-2 pl-4 text-xs leading-relaxed text-slate-700">
				<li>
					<strong>Catálogo certificado:</strong> {data.metricCount} métricas versionadas en YAML y
					compiladas a SQL vía AST (<code class="font-mono">SQLGlot</code>) hacia ClickHouse OLAP.
				</li>
				<li>
					<strong>Transferencia columnar:</strong> cartografía vectorial <code class="font-mono">PMTiles</code>
					y series analíticas en Apache Arrow IPC + Web-Parquet local con DuckDB-Wasm.
				</li>
				<li>
					<strong>Asistente QuipuBot sin alucinaciones numéricas:</strong> solo responde con cifras
					emitidas en el mismo turno por herramientas verificadas y adjunta
					<code class="font-mono">AnalysisProvenance</code>.
				</li>
				<li>
					<strong>Navegación libre:</strong>
					<a href={resolve('/metodologia')} class="font-semibold text-teal-800 hover:underline">
						revisar el catálogo metodológico
					</a>
					o pasar al
					<a href={resolve('/explorar')} class="font-semibold text-teal-800 hover:underline">
						explorador territorial
					</a>.
				</li>
			</ul>
		</article>
	</section>

	<section class="grid grid-cols-1 gap-4 md:grid-cols-2">
		<article class="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
			<h2 class="text-base font-bold text-slate-900">Licencias de código abierto</h2>
			<p class="mt-2 text-xs leading-relaxed text-slate-700">
				El código de GeoQuipu se distribuye bajo licencia permisiva abierta (<strong
					>MIT</strong
				>) y emplea bibliotecas con licencias compatibles (<strong>MIT</strong>,
				<strong>Apache-2.0</strong>, <strong>BSD-3-Clause</strong> e <strong>ISC</strong>), sin
				dependencias copyleft GPL/AGPL en producción: Polars, SedonaDB, ClickHouse, PySAL
				(<code class="font-mono">libpysal</code>, <code class="font-mono">esda</code>,
				<code class="font-mono">spreg</code>), MapLibre GL JS, deck.gl, SvelteKit, Mosaic /
				DuckDB-Wasm y SQLGlot.
			</p>
		</article>

		<article class="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
			<h2 class="text-base font-bold text-slate-900">Términos de uso de datos INEI</h2>
			<p class="mt-2 text-xs leading-relaxed text-slate-700">
				Los censos nacionales, tablas oficiales y límites censales pertenecen al
				<strong>Instituto Nacional de Estadística e Informática (INEI — Perú)</strong> y se publican
				como datos públicos de acceso libre. Su reutilización requiere citar expresamente al INEI
				como fuente primaria y no autoriza intentar reidentificar personas, hogares o viviendas.
			</p>
		</article>
	</section>

	<section class="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
		<h2 class="text-base font-bold text-slate-900">Cómo citar</h2>
		<p class="mt-1 text-xs text-slate-600">
			Al usar gráficos, indicadores o análisis generados en GeoQuipu, cita tanto la fuente oficial
			del INEI como el identificador exacto del release utilizado.
		</p>
		<div class="mt-3 space-y-3">
			<div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
				<div class="flex items-center justify-between gap-2">
					<span class="text-xs font-semibold text-slate-800">Formato APA</span>
					<button
						type="button"
						onclick={() => copyText('apa', apaCitation)}
						class="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-800 hover:bg-slate-100"
					>
						{copiedKind === 'apa' ? 'Copiado' : 'Copiar APA'}
					</button>
				</div>
				<p class="mt-1.5 text-xs leading-relaxed text-slate-700">{apaCitation}</p>
			</div>

			<div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
				<div class="flex items-center justify-between gap-2">
					<span class="text-xs font-semibold text-slate-800">BibTeX</span>
					<button
						type="button"
						onclick={() => copyText('bibtex', bibtexCitation)}
						class="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-800 hover:bg-slate-100"
					>
						{copiedKind === 'bibtex' ? 'Copiado' : 'Copiar BibTeX'}
					</button>
				</div>
				<pre class="mt-1.5 overflow-x-auto font-mono text-[11px] leading-relaxed text-slate-800">{bibtexCitation}</pre>
			</div>
		</div>
	</section>

	<section class="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
		<h2 class="text-base font-bold text-slate-900">Fuentes oficiales cargadas</h2>
		<div class="mt-3 space-y-2">
			{#each data.datasets as ds (ds.dataset_id)}
				<div class="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
					<div class="flex flex-wrap items-center justify-between gap-2">
						<p class="font-semibold text-slate-900">{ds.nombre}</p>
						<span class="rounded-full bg-teal-100 px-2.5 py-0.5 text-[11px] font-medium text-teal-900">
							v{ds.version} · {ds.fecha_referencia}
						</span>
					</div>
					<p class="mt-1 text-slate-700">
						<strong>Estado:</strong>
						{microdataBadge(ds.microdata_status)}
					</p>
					<p class="mt-0.5 text-slate-600">{ds.universo}</p>
					<p class="mt-0.5 text-slate-600">{ds.citacion}</p>
				</div>
			{/each}
		</div>
	</section>

	<section class="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
		<h2 class="text-base font-bold text-slate-900">Registro de cambios de releases de datos</h2>
		<div class="mt-3 space-y-2 text-xs text-slate-700">
			<div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
				<div class="flex flex-wrap items-center justify-between gap-2">
					<span class="font-mono font-semibold text-slate-900">{data.releaseId}</span>
					<span class="text-[11px] text-slate-600">API mínima compatible: 0.1.0</span>
				</div>
				<ul class="mt-1.5 list-disc space-y-1 pl-4">
					<li>
						<strong>Censo 2017 (<code class="font-mono">censo_2017</code>):</strong> agregados
						oficiales, diccionario geográfico, matrices <code class="font-mono">.gal</code> y
						teselas vectoriales <code class="font-mono">PMTiles</code> en 25 departamentos, 196
						provincias y 1,874 distritos.
					</li>
					<li>
						<strong>Censo 2025 (<code class="font-mono">censo_2025</code>):</strong> agregados
						oficiales, cartografía, pesos espaciales y teselas en 26 circunscripciones
						departamentales, 196 provincias y 1,893 distritos.
					</li>
					<li>
						<strong>Armonización intercensal (<code class="font-mono">2017_2025</code>):</strong>
						tabla de correspondencia con conservación de masa exacta, <code class="font-mono">harm_2017_2025.pmtiles</code>
						y crosswalk de {data.metricCount} indicadores certificados.
					</li>
					<li>
						<strong>Estado de microdatos:</strong> <code class="font-mono">censo_2017</code>
						se encuentra en estado <code class="font-mono">complete</code> (microdatos
						materializados e integrados en ClickHouse con 30 métricas certificadas);
						<code class="font-mono">censo_2025</code> cuenta con las 30 métricas agregadas
						oficiales desde <code class="font-mono">CPV2025DI</code> (<code class="font-mono">pais</code>
						a <code class="font-mono">distrito</code>, <code class="font-mono">official_cuadros</code>)
						y permanece en <code class="font-mono">pending_offline_bundle</code> para
						microdatos fila-por-fila y niveles subdistritales.
					</li>
				</ul>
			</div>
		</div>
	</section>
</div>
