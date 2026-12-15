<script lang="ts">
	import { parseMethodologyNote } from '$lib/metodologia/note-formatter';

	interface Props {
		notes: Record<string, string>;
		title?: string;
	}

	let { notes, title = 'Notas metodológicas del release' }: Props = $props();
</script>

<section aria-label="Notas metodológicas técnicas" class="space-y-3">
	<h2 class="text-lg font-bold text-slate-900">{title}</h2>
	<div class="grid grid-cols-1 gap-4 md:grid-cols-2">
		{#each Object.entries(notes) as [noteId, markdown] (noteId)}
			{@const blocks = parseMethodologyNote(markdown)}
			<article class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
				<p class="font-mono text-[11px] font-semibold text-teal-800">{noteId}</p>
				<div class="mt-2 space-y-2 text-xs leading-relaxed text-slate-700">
					{#each blocks as block, bIdx (bIdx)}
						{#if block.kind === 'heading'}
							<h3 class={block.level === 1 ? 'text-sm font-bold text-slate-900' : 'text-xs font-bold text-slate-800'}>
								{#each block.runs as run, rIdx (rIdx)}
									{#if run.kind === 'bold'}<strong>{run.text}</strong>
									{:else if run.kind === 'code'}<code class="rounded bg-slate-100 px-1 py-0.5 font-mono text-[11px]">{run.text}</code>
									{:else}{run.text}{/if}
								{/each}
							</h3>
						{:else if block.kind === 'list'}
							<ul class="list-disc space-y-1 pl-4">
								{#each block.items as itemRuns, iIdx (iIdx)}
									<li>
										{#each itemRuns as run, rIdx (rIdx)}
											{#if run.kind === 'bold'}<strong>{run.text}</strong>
											{:else if run.kind === 'code'}<code class="rounded bg-slate-100 px-1 py-0.5 font-mono text-[11px]">{run.text}</code>
											{:else}{run.text}{/if}
										{/each}
									</li>
								{/each}
							</ul>
						{:else}
							<p>
								{#each block.runs as run, rIdx (rIdx)}
									{#if run.kind === 'bold'}<strong>{run.text}</strong>
									{:else if run.kind === 'code'}<code class="rounded bg-slate-100 px-1 py-0.5 font-mono text-[11px]">{run.text}</code>
									{:else}{run.text}{/if}
								{/each}
							</p>
						{/if}
					{/each}
				</div>
			</article>
		{/each}
	</div>
</section>
