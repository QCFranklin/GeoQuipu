<script lang="ts">
	import { resolve } from '$app/paths';
	import MathFormula from '$lib/components/ui/MathFormula.svelte';

	const FORMULAS = [
		{
			id: 'wilson_ci',
			title: 'Intervalo de Confianza de Wilson (95%)',
			route: '/laboratorio',
			routeLabel: 'Probar en Laboratorio →',
			latex:
				'\\text{IC}_{95\\%}(\\hat{p}) = \\frac{\\hat{p} + \\frac{z^{2}}{2n} \\pm z\\sqrt{\\frac{\\hat{p}(1-\\hat{p})}{n} + \\frac{z^{2}}{4n^{2}}}}{1 + \\frac{z^{2}}{n}}',
			caption:
				'Preferido sobre Wald porque evita límites fuera de [0, 1] cuando n es pequeño o p̂ se acerca a 0% o 100% (z ≈ 1.96 para α = 0.05).'
		},
		{
			id: 'empirical_bayes',
			title: 'Suavizamiento Bayes Empírico de Marshall',
			route: '/laboratorio',
			routeLabel: 'Probar en Laboratorio →',
			latex:
				'\\hat{\\theta}_{i}^{\\text{EB}} = w_{i} r_{i} + (1 - w_{i})\\mu, \\qquad w_{i} = \\frac{\\hat{\\sigma}^{2}}{\\hat{\\sigma}^{2} + \\frac{\\mu}{n_{i}}}',
			caption:
				'Estabiliza tasas en distritos poco poblados contrayendo la tasa observada r_i hacia el prior regional μ según la varianza entre áreas σ̂² y el denominador n_i.'
		},
		{
			id: 'moran_global',
			title: 'Autocorrelación Espacial Global (I de Moran)',
			route: '/laboratorio',
			routeLabel: 'Calcular en Laboratorio →',
			latex:
				'I = \\frac{N}{S_{0}} \\cdot \\frac{\\sum_{i=1}^{N}\\sum_{j=1}^{N} w_{ij}(x_{i} - \\bar{x})(x_{j} - \\bar{x})}{\\sum_{i=1}^{N}(x_{i} - \\bar{x})^{2}}, \\qquad E[I] = -\\frac{1}{N - 1}',
			caption:
				'Mide si territorios vecinos comparten valores similares (I > E[I]) usando pesos fila-estandarizados w_ij (Queen + knn1 o KNN métrico EPSG:32718).'
		},
		{
			id: 'lisa_fdr',
			title: 'LISA Local y Corrección FDR (Benjamini-Hochberg)',
			route: '/laboratorio',
			routeLabel: 'Ver clústeres LISA →',
			latex:
				'I_{i} = \\frac{x_{i} - \\bar{x}}{m_{2}} \\sum_{j=1}^{N} w_{ij}(x_{j} - \\bar{x}), \\qquad p_{(k)} \\le \\frac{k}{N}\\alpha_{\\text{FDR}}',
			caption:
				'Identifica clústeres locales significativos (HH, LL, HL, LH) controlando falsos positivos mediante permutaciones con semilla determinista 42 y ajuste FDR.'
		},
		{
			id: 'intercensal',
			title: 'Armonización Intercensal (Δ y TCMA)',
			route: '/comparar',
			routeLabel: 'Abrir Comparador →',
			latex:
				'\\Delta_{\\text{p.p.}} = 100\\left(\\frac{\\text{num}_{B}}{\\text{den}_{B}} - \\frac{\\text{num}_{A}}{\\text{den}_{A}}\\right), \\qquad \\text{TCMA} = \\left(\\frac{V_{B}}{V_{A}}\\right)^{\\frac{1}{\\Delta t}} - 1',
			caption:
				'Agrega numeradores y denominadores por separado bajo fronteras constantes (crosswalk 2017↔2025) y calcula la tasa de crecimiento media anual sobre Δt ≈ 7.90 años.'
		},
		{
			id: 'privacy_rules',
			title: 'Reglas de Secreto Estadístico y Confiabilidad',
			route: '/explorar',
			routeLabel: 'Explorar con resguardo →',
			latex:
				'n_{i} < 10 \\implies \\text{suprimido}, \\qquad 10 \\le n_{i} < 30 \\implies \\text{baja confiabilidad}',
			caption:
				'Celdas con menos de 10 observaciones se suprimen en la API (`suppressed`); denominadores entre 10 y 29 reciben bandera automática `low_reliability`.'
		}
	];
</script>

<section aria-label="Formularios estadísticos certificados" class="space-y-4">
	<div>
		<h2 class="text-lg font-bold text-slate-900">Formulación matemática de los motores estadísticos</h2>
		<p class="text-xs text-slate-600">
			Ecuaciones implementadas en <code class="font-mono">packages/stats-classic</code>,
			<code class="font-mono">packages/stats-spatial</code> y
			<code class="font-mono">packages/harmonization</code>, renderizadas desde fuente LaTeX.
		</p>
	</div>

	<div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
		{#each FORMULAS as item (item.id)}
			<article class="flex flex-col justify-between gap-2.5 rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
				<div class="flex items-center justify-between gap-2">
					<h3 class="text-sm font-bold text-slate-900">{item.title}</h3>
					<a href={resolve(item.route as '/laboratorio')} class="shrink-0 text-[11px] font-semibold text-teal-800 hover:underline">
						{item.routeLabel}
					</a>
				</div>
				<MathFormula latex={item.latex} caption={item.caption} />
			</article>
		{/each}
	</div>
</section>
