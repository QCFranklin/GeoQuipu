import maplibregl from 'maplibre-gl';
import { Protocol } from 'pmtiles';
import type { StyleSpecification } from 'maplibre-gl';
import type { GeoLevel } from '$lib/api/types';

let pmtilesRegistered = false;
let sharedProtocol: Protocol | null = null;

/**
 * Registra el protocolo `pmtiles://` en MapLibre GL JS una sola vez por sesión de navegador.
 */
export function ensurePmtilesProtocol(): void {
	if (typeof window === 'undefined' || pmtilesRegistered) return;
	sharedProtocol = new Protocol();
	maplibregl.addProtocol('pmtiles', sharedProtocol.tile);
	pmtilesRegistered = true;
}

export function buildPmtilesSourceUrl(filename: string): string {
	const clean = filename.replace(/^\/+/, '');
	if (typeof window !== 'undefined' && window.location?.origin) {
		return `pmtiles://${window.location.origin}/api/v1/assets/tiles/${clean}`;
	}
	return `pmtiles:///api/v1/assets/tiles/${clean}`;
}

export function resolveSourceLayerForLevel(
	pmtilesFile: string,
	geoLevel: GeoLevel
): 'departamento' | 'provincia' | 'distrito' {
	if (pmtilesFile.includes('harm_')) {
		return 'distrito';
	}
	if (geoLevel === 'pais' || geoLevel === 'departamento') {
		return 'departamento';
	}
	if (geoLevel === 'provincia') {
		return 'provincia';
	}
	return 'distrito';
}

/**
 * Construye el estilo vectorial MapLibre offline-first (sin dependencias externas de teselas ni fuentes)
 * usando `promoteId: 'geo_id'` para coropletas O(1) con `setFeatureState`.
 */
export function buildVectorChoroplethStyle(
	pmtilesFile: string,
	sourceLayer: 'departamento' | 'provincia' | 'distrito',
	options: { cleanStyle?: boolean } = {}
): StyleSpecification {
	const clean = Boolean(options.cleanStyle);
	return {
		version: 8,
		name: `GeoQuipu · ${pmtilesFile}`,
		sources: {
			'inei-vector': {
				type: 'vector',
				url: buildPmtilesSourceUrl(pmtilesFile),
				promoteId: 'geo_id'
			}
		},
		layers: [
			{
				id: 'gq-canvas-bg',
				type: 'background',
				paint: {
					'background-color': clean ? '#f4f7f8' : '#e9eff5'
				}
			},
			{
				id: 'gq-choropleth-fill',
				type: 'fill',
				source: 'inei-vector',
				'source-layer': sourceLayer,
				paint: {
					'fill-color': clean
						? [
								'case',
								['boolean', ['feature-state', 'hovered'], false],
								'#0E4F5A',
								['coalesce', ['feature-state', 'fillColor'], '#dcebed']
							]
						: ['coalesce', ['feature-state', 'fillColor'], '#f1f5f9'],
					'fill-opacity': [
						'case',
						['boolean', ['feature-state', 'suppressed'], false],
						0.42,
						['boolean', ['feature-state', 'hovered'], false],
						0.96,
						clean ? 0.9 : 0.84
					]
				}
			},
			{
				id: 'gq-choropleth-outline',
				type: 'line',
				source: 'inei-vector',
				'source-layer': sourceLayer,
				paint: {
					'line-color': [
						'case',
						['boolean', ['feature-state', 'selected'], false],
						clean ? '#0E4F5A' : '#0f172a',
						['boolean', ['feature-state', 'hovered'], false],
						clean ? '#ffffff' : '#f59e0b',
						clean ? 'rgba(14, 79, 90, 0.36)' : '#64748b'
					],
					'line-width': [
						'case',
						['boolean', ['feature-state', 'selected'], false],
						clean ? 2.6 : 2.4,
						['boolean', ['feature-state', 'hovered'], false],
						clean ? 2.0 : 1.8,
						sourceLayer === 'distrito' ? 0.5 : 0.9
					],
					'line-opacity': 0.92
				}
			},
			{
				id: 'gq-low-reliability-outline',
				type: 'line',
				source: 'inei-vector',
				'source-layer': sourceLayer,
				paint: {
					'line-color': '#92400e',
					'line-width': ['case', ['boolean', ['feature-state', 'lowReliability'], false], 1.5, 0],
					'line-dasharray': [2, 2],
					'line-opacity': ['case', ['boolean', ['feature-state', 'lowReliability'], false], 0.95, 0]
				}
			}
		]
	};
}
