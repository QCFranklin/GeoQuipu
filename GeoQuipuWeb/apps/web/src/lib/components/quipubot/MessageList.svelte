<script lang="ts">
	import { resolve } from '$app/paths';
	import type { AnalysisProvenance, TerritoryMatch } from '$lib/api/types';
	import { formatGeoLevelLabel, formatIneiCount } from '$lib/format';
	import {
		parseSafeMarkdown,
		type InlineToken,
		type MarkdownBlock
	} from '$lib/sse/safe-markdown';
	import type {
		DecisionCardData,
		DecisionTrustLevel,
		DisambiguationPrompt,
		SseErrorData,
		UiActionType
	} from '$lib/sse/quipubot-stream';
	import {
		buildTerritoryHref,
		type InternalResolveTarget,
		type QuipuBotChartPayload
	} from '$lib/state/url-state.svelte';
	import ProvenanceCard from './ProvenanceCard.svelte';
	import ToolProgress, { type ToolExecutionStep } from './ToolProgress.svelte';

	export interface QuipuBotMessage {
		id: string;
		role: 'user' | 'assistant';
		content: string;
		streaming?: boolean;
		tools?: ToolExecutionStep[];
		decisionCards?: DecisionCardData[];
		provenances?: AnalysisProvenance[];
		disambiguation?: DisambiguationPrompt | null;
		uiActions?: Array<{ type: UiActionType; summary: string; href?: string | null }>;
		chartPreview?: QuipuBotChartPayload | null;
		error?: SseErrorData | null;
	}

	interface Props {
		messages: QuipuBotMessage[];
		simpleMode?: boolean;
		onSelectCandidate: (candidate: TerritoryMatch, prompt: DisambiguationPrompt) => void;
		onSelectFollowup?: (prompt: string) => void;
	}

	let { messages, simpleMode = false, onSelectCandidate, onSelectFollowup }: Props = $props();
	let copiedCardId = $state<string | null>(null);

	function trustBadgeStyle(level: DecisionTrustLevel): string {
		if (level === 'alta') {
			return 'border-emerald-300 bg-emerald-50 text-emerald-950';
		}
		if (level === 'precaucion') {
			return 'border-rose-300 bg-rose-50 text-rose-950';
		}
		return 'border-amber-300 bg-amber-50 text-amber-950';
	}

	async function copyDecisionBrief(card: DecisionCardData, cardKey: string): Promise<void> {
		if (typeof navigator === 'undefined' || !navigator.clipboard) return;
		const lines = [
			card.headline,
			card.meaning_plain ? `Significado: ${card.meaning_plain}` : '',
			`Confianza: ${card.badge_label}`,
			...(card.caveats.length > 0 ? ['Cautelas:', ...card.caveats.map((c) => `- ${c}`)] : []),
			'Fuente: INEI · GeoQuipu'
		].filter(Boolean);
		await navigator.clipboard.writeText(lines.join('\n'));
		copiedCardId = cardKey;
		setTimeout(() => {
			if (copiedCardId === cardKey) copiedCardId = null;
		}, 2000);
	}

	function normalizeTerritoryHierarchy(candidate: TerritoryMatch): string {
		return [
			candidate.nombre_dpto,
			candidate.nombre_prov,
			formatGeoLevelLabel(candidate.geo_level)
		]
			.filter(Boolean)
			.join(' · ');
	}

	function maxChartVal(rows: QuipuBotChartPayload['rows']): number {
		return rows.reduce((max, r) => Math.max(max, Math.abs(r.value)), 0) || 1;
	}
</script>

{#snippet renderTokens(tokens: InlineToken[])}
	{#each tokens as tok, tidx (tidx)}
		{#if tok.kind === 'bold'}
			<strong class="font-semibold text-slate-950">{tok.text}</strong>
		{:else if tok.kind === 'italic'}
			<em class="italic">{tok.text}</em>
		{:else if tok.kind === 'code'}
			<code class="rounded bg-slate-100 px-1 py-0.5 font-mono text-[11px] text-teal-950">
				{tok.text}
			</code>
		{:else}
			{tok.text}
		{/if}
	{/each}
{/snippet}

{#snippet renderBlock(block: MarkdownBlock)}
	{#if block.kind === 'heading'}
		{#if block.level === 1}
			<h3 class="mt-2 text-sm font-bold text-slate-950">{@render renderTokens(block.tokens)}</h3>
		{:else if block.level === 2}
			<h4 class="mt-2 text-xs font-bold text-slate-950">{@render renderTokens(block.tokens)}</h4>
		{:else}
			<h5 class="mt-1.5 text-xs font-semibold text-slate-900">
				{@render renderTokens(block.tokens)}
			</h5>
		{/if}
	{:else if block.kind === 'paragraph'}
		<p class="leading-relaxed text-slate-800">{@render renderTokens(block.tokens)}</p>
	{:else if block.kind === 'list'}
		{#if block.ordered}
			<ol class="list-decimal space-y-1 pl-4 text-slate-800">
				{#each block.items as item, iidx (iidx)}
					<li>{@render renderTokens(item)}</li>
				{/each}
			</ol>
		{:else}
			<ul class="list-disc space-y-1 pl-4 text-slate-800">
				{#each block.items as item, iidx (iidx)}
					<li>{@render renderTokens(item)}</li>
				{/each}
			</ul>
		{/if}
	{:else if block.kind === 'codeblock'}
		<pre class="overflow-x-auto rounded-md bg-slate-900 p-2 font-mono text-[11px] text-slate-100">
			<code>{block.code}</code>
		</pre>
	{:else if block.kind === 'table'}
		<div class="overflow-x-auto rounded-md border border-slate-200">
			<table class="w-full border-collapse text-left text-[11px]">
				<thead class="bg-slate-100 text-slate-700">
					<tr>
						{#each block.headers as head, hidx (hidx)}
							<th class="border-b border-slate-200 px-2 py-1 font-semibold">
								{@render renderTokens(head)}
							</th>
						{/each}
					</tr>
				</thead>
				<tbody>
					{#each block.rows as row, ridx (ridx)}
						<tr class="odd:bg-white even:bg-slate-50/70">
							{#each row as cell, cidx (cidx)}
								<td class="border-b border-slate-100 px-2 py-1 tabular-nums">
									{@render renderTokens(cell)}
								</td>
							{/each}
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
{/snippet}

<div class="space-y-4">
	{#each messages as msg (msg.id)}
		{#if msg.role === 'user'}
			<article aria-label="Consulta del usuario" class="flex justify-end">
				<div
					class="max-w-[88%] rounded-2xl rounded-br-sm bg-teal-900 px-3.5 py-2.5 text-xs leading-relaxed text-white shadow-xs sm:text-sm"
				>
					<p class="whitespace-pre-wrap">{msg.content}</p>
				</div>
			</article>
		{:else}
			{@const blocks = msg.content ? parseSafeMarkdown(msg.content) : []}
			<article
				aria-label="Respuesta de QuipuBot"
				class="space-y-2.5 rounded-xl border border-slate-200 bg-white p-3 text-xs shadow-2xs"
			>
				<div class="flex items-center justify-between gap-2 border-b border-slate-100 pb-1.5">
					<span class="font-bold text-teal-900">QuipuBot</span>
					{#if msg.streaming}
						<span class="inline-flex items-center gap-1 text-[10px] font-medium text-teal-800">
							<span class="h-1.5 w-1.5 animate-pulse rounded-full bg-teal-700"></span>
							Respondiendo…
						</span>
					{/if}
				</div>

				{#if msg.tools && msg.tools.length > 0 && (!simpleMode || msg.streaming)}
					{#if simpleMode}
						<p class="text-[11px] font-medium text-teal-800">
							Consultando datos oficiales del INEI…
						</p>
					{:else}
						<ToolProgress steps={msg.tools} />
					{/if}
				{/if}

				{#if !simpleMode && msg.uiActions && msg.uiActions.length > 0}
					<div class="flex flex-wrap gap-1.5" aria-label="Acciones aplicadas en la interfaz">
						{#each msg.uiActions as act, aidx (aidx)}
							{#if act.href}
								<a
									href={resolve(act.href as InternalResolveTarget)}
									class="inline-flex items-center gap-1 rounded-full border border-teal-200 bg-teal-50 px-2.5 py-0.5 text-[10px] font-semibold text-teal-900 hover:bg-teal-100"
								>
									{act.summary}
								</a>
							{:else}
								<span
									class="inline-flex items-center gap-1 rounded-full border border-teal-200 bg-teal-50 px-2.5 py-0.5 text-[10px] font-semibold text-teal-900"
								>
									{act.summary}
								</span>
							{/if}
						{/each}
					</div>
				{/if}

				{#if msg.decisionCards && msg.decisionCards.length > 0}
					<div class="space-y-2.5">
						{#each msg.decisionCards as card, cidx (`${msg.id}-card-${cidx}`)}
							{@const cardKey = `${msg.id}-card-${cidx}`}
							<section
								data-testid="decision-card"
								aria-label="Tarjeta de lectura ciudadana"
								class="space-y-2 rounded-lg border border-teal-200 bg-teal-50/40 p-2.5"
							>
								<div class="flex flex-wrap items-center justify-between gap-1.5">
									<span
										class={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-semibold ${trustBadgeStyle(card.trust_level)}`}
									>
										{card.badge_label}
									</span>
									<div class="flex items-center gap-1 print:hidden">
										<button
											type="button"
											onclick={() => void copyDecisionBrief(card, cardKey)}
											class="rounded border border-slate-300 bg-white px-2 py-0.5 text-[10px] font-medium text-slate-700 hover:bg-slate-100"
										>
											{copiedCardId === cardKey ? 'Ficha copiada' : 'Copiar ficha'}
										</button>
										<button
											type="button"
											onclick={() => typeof window !== 'undefined' && window.print()}
											class="rounded border border-slate-300 bg-white px-2 py-0.5 text-[10px] font-medium text-slate-700 hover:bg-slate-100"
										>
											Imprimir (1 pág.)
										</button>
									</div>
								</div>

								<p class="text-xs font-bold leading-snug text-slate-950">{card.headline}</p>

								{#if card.meaning_plain}
									<p class="text-[11px] leading-relaxed text-slate-700">
										<strong class="text-slate-900">¿Qué significa esto?</strong>
										{card.meaning_plain}
									</p>
								{/if}

								{#if card.caveats.length > 0}
									<ul
										aria-label="Cautelas importantes"
										class="space-y-1 rounded border border-amber-200 bg-amber-50/80 px-2 py-1.5 text-[10px] text-amber-950"
									>
										{#each card.caveats as caveat, widx (widx)}
											<li>• {caveat}</li>
										{/each}
									</ul>
								{/if}

								{#if card.followups.length > 0 && onSelectFollowup}
									<div class="flex flex-wrap gap-1 pt-0.5 print:hidden">
										{#each card.followups as fup (fup)}
											<button
												type="button"
												onclick={() => onSelectFollowup?.(fup)}
												class="rounded-full border border-teal-300 bg-white px-2.5 py-0.5 text-[10px] font-semibold text-teal-900 hover:bg-teal-100"
											>
												{fup}
											</button>
										{/each}
									</div>
								{/if}
							</section>
						{/each}
					</div>
				{/if}

				{#if blocks.length > 0}
					<div class="space-y-2">
						{#each blocks as blk, bidx (bidx)}
							{@render renderBlock(blk)}
						{/each}
					</div>
				{:else if msg.streaming && !msg.error}
					<p class="text-[11px] text-slate-500">Consultando herramientas oficiales INEI…</p>
				{/if}

				{#if msg.chartPreview && msg.chartPreview.rows.length > 0}
					{@const scaleMax = maxChartVal(msg.chartPreview.rows)}
					<div class="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
						<p class="text-[11px] font-bold text-slate-900">{msg.chartPreview.title}</p>
						<ul class="mt-2 space-y-1">
							{#each msg.chartPreview.rows.slice(0, 8) as item, idx (`${item.label}-${idx}`)}
								{@const pct = Math.min(100, Math.round((Math.abs(item.value) / scaleMax) * 100))}
								<li class="space-y-0.5">
									<div class="flex items-center justify-between gap-2 text-[10px] text-slate-700">
										<span class="truncate font-medium">{item.label}</span>
										<span class="font-mono font-semibold text-slate-900 tabular-nums">
											{formatIneiCount(item.value)}
										</span>
									</div>
									<div class="h-1.5 w-full overflow-hidden rounded bg-slate-200">
										<div class="h-full rounded bg-teal-800" style={`width:${pct}%`}></div>
									</div>
								</li>
							{/each}
						</ul>
					</div>
				{/if}

				{#if msg.disambiguation && msg.disambiguation.candidates.length > 0}
					{@const prompt = msg.disambiguation}
					<div
						role="group"
						aria-label={`Desambiguar territorio para ${prompt.query}`}
						class="space-y-2 rounded-lg border border-amber-300 bg-amber-50 p-2.5"
					>
						<p class="text-[11px] font-semibold text-amber-950">
							Se encontraron varios territorios para «{prompt.query}». Elige el exacto:
						</p>
						<ul class="space-y-1.5">
							{#each prompt.candidates as cand (cand.geo_id)}
								<li class="flex items-center justify-between gap-2 rounded-md border border-amber-200 bg-white p-2">
									<button
										type="button"
										onclick={() => onSelectCandidate(cand, prompt)}
										class="min-w-0 flex-1 text-left focus-visible:outline-2 focus-visible:outline-teal-800"
									>
										<span class="block text-xs font-bold text-slate-900 hover:text-teal-900">
											{cand.nombre}
										</span>
										<span class="block text-[10px] text-slate-600">
											{normalizeTerritoryHierarchy(cand)} ·
											<code class="font-mono">{cand.geo_id}</code>
										</span>
									</button>
									<a
										href={resolve(buildTerritoryHref(cand.geo_id) as InternalResolveTarget)}
										class="shrink-0 rounded border border-slate-300 px-2 py-1 text-[10px] font-semibold text-teal-900 hover:bg-teal-50"
									>
										Ficha
									</a>
								</li>
							{/each}
						</ul>
					</div>
				{/if}

				{#if msg.error}
					<div
						role="alert"
						class="rounded-lg border border-rose-300 bg-rose-50 px-2.5 py-2 text-[11px] text-rose-950"
					>
						<p class="font-semibold">Error ({msg.error.code})</p>
						<p class="mt-0.5">{msg.error.message}</p>
					</div>
				{/if}

				{#if msg.provenances && msg.provenances.length > 0}
					{#if simpleMode}
						<details class="pt-1 text-[11px] text-slate-600">
							<summary class="cursor-pointer select-none font-medium text-teal-900 hover:underline">
								Ver fuente oficial y respaldo técnico INEI
							</summary>
							<div class="mt-1.5 space-y-1.5">
								{#each msg.provenances as prov, pidx (`${prov.dataset_id}-${prov.metric_id}-${pidx}`)}
									<ProvenanceCard provenance={prov} {simpleMode} />
								{/each}
							</div>
						</details>
					{:else}
						<div class="space-y-1.5 pt-1">
							{#each msg.provenances as prov, pidx (`${prov.dataset_id}-${prov.metric_id}-${pidx}`)}
								<ProvenanceCard provenance={prov} {simpleMode} />
							{/each}
						</div>
					{/if}
				{/if}
			</article>
		{/if}
	{/each}
</div>
