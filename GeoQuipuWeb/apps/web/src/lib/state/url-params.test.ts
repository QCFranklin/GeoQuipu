import { describe, expect, it } from 'vitest';
import {
	buildModeHref,
	buildTerritoryHref,
	DEFAULT_DATASET_ID,
	DEFAULT_LEVEL,
	DEFAULT_METRIC_ID,
	fromTerritorySlug,
	parseUrlParams,
	toTerritorySlug
} from './url-params';

describe('url-params', () => {
	it('parses defaults and sanitizes unknown datasets or levels', () => {
		const parsed = parseUrlParams('?dataset=desconocido&level=manzana_invalida&metric=custom_x');
		expect(parsed.dataset).toBe(DEFAULT_DATASET_ID);
		expect(parsed.level).toBe(DEFAULT_LEVEL);
		expect(parsed.metric).toBe('custom_x');
		expect(parsed.geo).toBeNull();
		expect(parsed.compare).toBeNull();

		const empty = parseUrlParams('');
		expect(empty.metric).toBe(DEFAULT_METRIC_ID);
	});

	it('parses /comparar pathname mode and explicit compare dataset parameter', () => {
		const withoutCompare = parseUrlParams('?dataset=censo_2017&level=provincia', '/comparar');
		expect(withoutCompare.mode).toBe('comparar');
		expect(withoutCompare.compare).toBeNull();
		expect(withoutCompare.level).toBe('provincia');

		const withCompare = parseUrlParams(
			'?dataset=censo_2017&compare=censo_2025&level=provincia',
			'/comparar'
		);
		expect(withCompare.mode).toBe('comparar');
		expect(withCompare.compare).toBe('censo_2025');
	});

	it('builds shareable mode URLs applying patches and clearing null keys', () => {
		const href = buildModeHref(
			'/explorar',
			{ metric: 'agua_red_publica', geo: 'departamento:21' },
			'?dataset=censo_2017&level=distrito&geo=departamento:08'
		);
		const url = new URL(href, 'https://geoquipu.local');
		expect(url.pathname).toBe('/explorar');
		expect(url.searchParams.get('dataset')).toBe('censo_2017');
		expect(url.searchParams.get('level')).toBe('distrito');
		expect(url.searchParams.get('metric')).toBe('agua_red_publica');
		expect(url.searchParams.get('geo')).toBe('departamento:21');

		const cleared = buildModeHref('/explorar', { geo: null, compare: null }, url.search);
		const clearedUrl = new URL(cleared, 'https://geoquipu.local');
		expect(clearedUrl.searchParams.has('geo')).toBe(false);
		expect(clearedUrl.searchParams.has('compare')).toBe(false);

		const defaultExplorar = parseUrlParams('?dataset=censo_2025&level=provincia', '/explorar');
		expect(defaultExplorar.metric).toBe('agg_pob_censada');
		const censoExplorar = parseUrlParams(
			'?dataset=censo_2017&level=departamento&metric=viv_agua_red_publica',
			'/explorar'
		);
		expect(censoExplorar.dataset).toBe('censo_2017');
		expect(censoExplorar.metric).toBe('viv_agua_red_publica');
		const preservedHref = buildModeHref('/explorar', { dataset: 'censo_2025' }, '');
		expect(preservedHref).toContain('metric=agg_pob_censada');
	});

	it('round-trips canonical geo_id slugs safely without colons for SSG builds', () => {
		for (const gid of ['pais:PER', 'dpto:08', 'dist:040101', 'harm:2017_2025:210101']) {
			const slug = toTerritorySlug(gid);
			expect(slug).not.toContain(':');
			expect(fromTerritorySlug(slug)).toBe(gid);
			expect(fromTerritorySlug(encodeURIComponent(gid))).toBe(gid);
			expect(buildTerritoryHref(gid)).toBe(`/territorio/${slug}`);
		}
	});
});
