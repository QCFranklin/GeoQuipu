<script lang="ts">
	import { parseLatexToAst } from '$lib/math/latex-to-mathml';
	import MathNode from './MathNode.svelte';

	interface Props {
		latex: string;
		label?: string;
		caption?: string;
		display?: boolean;
	}

	let { latex, label = undefined, caption = undefined, display = true }: Props = $props();

	let ast = $derived(parseLatexToAst(latex));
	let copied = $state(false);

	async function copyLatex(): Promise<void> {
		if (typeof navigator === 'undefined' || !navigator.clipboard) return;
		await navigator.clipboard.writeText(latex);
		copied = true;
		setTimeout(() => {
			copied = false;
		}, 1600);
	}
</script>

<div class="rounded-lg border border-slate-200 bg-slate-50/75 px-3.5 py-2.5">
	<div class="flex items-center justify-between gap-2">
		{#if label}
			<span class="text-[11px] font-semibold tracking-wide text-slate-600 uppercase">{label}</span>
		{:else}
			<span></span>
		{/if}
		<button
			type="button"
			onclick={copyLatex}
			class="rounded border border-slate-300 bg-white px-2 py-0.5 text-[10px] font-medium text-slate-600 hover:bg-slate-100"
			title="Copiar código fuente LaTeX"
		>
			{copied ? 'LaTeX copiado' : 'Copiar LaTeX'}
		</button>
	</div>

	<div class="mt-1.5 overflow-x-auto py-1 text-center text-slate-950">
		<math
			xmlns="http://www.w3.org/1998/Math/MathML"
			display={display ? 'block' : 'inline'}
			class="text-[15px] leading-relaxed sm:text-base"
			style="font-family: 'STIX Two Math', 'Cambria Math', 'Latin Modern Math', Georgia, serif;"
		>
			<MathNode node={ast} />
		</math>
	</div>

	{#if caption}
		<p class="mt-1.5 text-[11px] leading-snug text-slate-600">{caption}</p>
	{/if}
</div>
