<script lang="ts">
	import type { MathAstNode } from '$lib/math/latex-to-mathml';
	import MathNode from './MathNode.svelte';

	let { node }: { node: MathAstNode } = $props();
</script>

{#if node.kind === 'row'}
	<mrow>
		{#each node.children as child, idx (idx)}
			<MathNode node={child} />
		{/each}
	</mrow>
{:else if node.kind === 'mi'}
	<mi mathvariant={node.variant === 'bold' ? 'bold' : node.variant === 'normal' ? 'normal' : undefined}>
		{node.text}
	</mi>
{:else if node.kind === 'mn'}
	<mn>{node.text}</mn>
{:else if node.kind === 'mo'}
	<mo>{node.text}</mo>
{:else if node.kind === 'mtext'}
	<mtext>{node.text}</mtext>
{:else if node.kind === 'frac'}
	<mfrac>
		<MathNode node={node.num} />
		<MathNode node={node.den} />
	</mfrac>
{:else if node.kind === 'sqrt'}
	<msqrt>
		<MathNode node={node.inner} />
	</msqrt>
{:else if node.kind === 'sub'}
	<msub>
		<MathNode node={node.base} />
		<MathNode node={node.sub} />
	</msub>
{:else if node.kind === 'sup'}
	<msup>
		<MathNode node={node.base} />
		<MathNode node={node.sup} />
	</msup>
{:else if node.kind === 'msubsup'}
	<msubsup>
		<MathNode node={node.base} />
		<MathNode node={node.sub} />
		<MathNode node={node.sup} />
	</msubsup>
{:else if node.kind === 'over'}
	<mover accent="true">
		<MathNode node={node.base} />
		<mo>{node.accent}</mo>
	</mover>
{:else if node.kind === 'under'}
	<munder>
		<MathNode node={node.base} />
		<MathNode node={node.under} />
	</munder>
{:else if node.kind === 'underover'}
	<munderover>
		<MathNode node={node.base} />
		<MathNode node={node.under} />
		<MathNode node={node.over} />
	</munderover>
{/if}
