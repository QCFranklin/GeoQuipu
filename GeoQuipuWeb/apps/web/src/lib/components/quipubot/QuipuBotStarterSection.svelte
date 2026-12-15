<script lang="ts">
	interface Props {
		simpleMode: boolean;
		prompts: ReadonlyArray<string>;
		onSelectPrompt: (prompt: string) => void;
	}

	let { simpleMode, prompts, onSelectPrompt }: Props = $props();
</script>

<section
	aria-label="Guía inicial de QuipuBot"
	class="space-y-3 rounded-xl border border-teal-200 bg-white p-3.5 text-xs text-slate-700 shadow-2xs"
>
	{#if simpleMode}
		<p class="font-semibold text-slate-900">
			Asistente ciudadano para decidir con datos del INEI
		</p>
		<p class="leading-relaxed text-slate-600">
			Consulta los Censos Nacionales 2017 y 2025 en español cotidiano,
			con semáforo de confianza y cautelas claras. Prueba una pregunta:
		</p>
	{:else}
		<p class="font-semibold text-slate-900">
			Asistente verificable sobre Censos INEI (2017 y 2025)
		</p>
		<p class="leading-relaxed text-slate-600">
			Cada cifra proviene de herramientas certificadas del catálogo semántico y adjunta
			procedencia metodológica. Prueba una consulta:
		</p>
	{/if}
	<div class="space-y-1.5" role="group" aria-label="Consultas sugeridas">
		{#each prompts as prompt (prompt)}
			<button
				type="button"
				onclick={() => onSelectPrompt(prompt)}
				class="block w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-left text-[11px] font-medium text-teal-950 transition-colors hover:border-teal-700 hover:bg-teal-50 focus-visible:outline-2 focus-visible:outline-teal-800"
			>
				{prompt}
			</button>
		{/each}
	</div>
</section>
