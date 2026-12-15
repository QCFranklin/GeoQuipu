import { describe, expect, it } from 'vitest';
import {
	buildFilterPrefixForScope,
	buildRouteDrillPatch,
	isSubdistritalLevel,
	levelFromGeoId,
	resolveLevelTransition,
	TERRITORY_HIERARCHY
} from './hierarchy';

describe('Jerarquía territorial y transiciones de doble clic', () => {
	it('define exactamente 6 niveles ordenados desde País hasta Manzanas', () => {
		expect(TERRITORY_HIERARCHY.map((s) => s.id)).toEqual([
			'pais',
			'departamento',
			'provincia',
			'distrito',
			'centro_poblado',
			'manzana'
		]);
		expect(isSubdistritalLevel('centro_poblado')).toBe(true);
		expect(isSubdistritalLevel('manzana')).toBe(true);
		expect(isSubdistritalLevel('distrito')).toBe(false);
	});

	it('resuelve niveles y prefijos desde UBIGEOs e IDs armonizados', () => {
		expect(levelFromGeoId('pais:PER')).toBe('pais');
		expect(levelFromGeoId('dpto:08')).toBe('departamento');
		expect(levelFromGeoId('prov:0801')).toBe('provincia');
		expect(levelFromGeoId('dist:270122')).toBe('distrito');
		expect(levelFromGeoId('harm:2017_2025:150122')).toBe('distrito');
		expect(buildFilterPrefixForScope('dpto:08', 'provincia')).toBe('prov:08');
		expect(buildFilterPrefixForScope('prov:2111', 'distrito')).toBe('dist:2111');
	});

	it('calcula transición coherente al cambiar nivel desde ámbito scoped', () => {
		expect(resolveLevelTransition('pais', 'dist:211101')).toEqual({ level: 'pais', geo: null });
		expect(resolveLevelTransition('departamento', 'prov:0801')).toEqual({
			level: 'departamento',
			geo: null
		});
		expect(resolveLevelTransition('provincia', 'dist:211101')).toEqual({
			level: 'provincia',
			geo: 'dpto:21'
		});
		expect(resolveLevelTransition('distrito', 'prov:2111')).toEqual({
			level: 'distrito',
			geo: 'prov:2111'
		});
		expect(resolveLevelTransition('centro_poblado', 'dist:211101')).toEqual({
			level: 'centro_poblado',
			geo: 'dist:211101'
		});
	});

	it('profundiza departamento->provincia, provincia->distrito y abre ficha en distrito', () => {
		expect(buildRouteDrillPatch('dpto:08')).toEqual({
			action: 'drill',
			geo: 'dpto:08',
			level: 'provincia'
		});
		expect(buildRouteDrillPatch('prov:0801')).toEqual({
			action: 'drill',
			geo: 'prov:0801',
			level: 'distrito'
		});
		expect(buildRouteDrillPatch('dist:211101')).toEqual({
			action: 'modal',
			geo: 'dist:211101'
		});
	});
});
