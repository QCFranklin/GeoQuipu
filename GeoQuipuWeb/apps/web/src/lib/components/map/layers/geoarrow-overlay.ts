import type { LayersList } from '@deck.gl/core';
import {
	GeoArrowH3HexagonLayer,
	GeoArrowPolygonLayer,
	GeoArrowScatterplotLayer
} from '@geoarrow/deck.gl-geoarrow';
import type * as arrow from 'apache-arrow';

export type GeoArrowOverlayKind = 'point' | 'polygon' | 'h3';

export interface GeoArrowOverlayOptions {
	idPrefix?: string;
	kind: GeoArrowOverlayKind;
	fillColor?: [number, number, number, number];
	lineColor?: [number, number, number, number];
	radiusMeters?: number;
	opacity?: number;
	onHoverFeature?: (index: number, batchIndex: number) => void;
	onClickFeature?: (index: number, batchIndex: number) => void;
}

/**
 * Construye capas GPU `@geoarrow/deck.gl-geoarrow` sobre `MapLibreOverlay`
 * para datos subdistritales masivos (manzanas, centros poblados o hexágonos H3) sin convertir a GeoJSON.
 */
export function buildGeoArrowOverlayLayers(
	table: arrow.Table | null | undefined,
	options: GeoArrowOverlayOptions
): LayersList {
	if (!table || table.numRows === 0) return [];

	const idPrefix = options.idPrefix ?? 'gq-geoarrow';
	const fillColor = options.fillColor ?? [15, 76, 92, 185];
	const lineColor = options.lineColor ?? [15, 23, 42, 220];
	const layers: LayersList = [];

	table.batches.forEach((batch, batchIndex) => {
		const id = `${idPrefix}-${options.kind}-${batchIndex}`;
		const pickable = Boolean(options.onHoverFeature || options.onClickFeature);

		if (options.kind === 'polygon') {
			layers.push(
				new GeoArrowPolygonLayer({
					id,
					data: batch,
					pickable,
					stroked: true,
					filled: true,
					opacity: options.opacity ?? 0.8,
					getFillColor: fillColor,
					getLineColor: lineColor,
					lineWidthMinPixels: 1,
					onHover: (info) => options.onHoverFeature?.(info.index, batchIndex),
					onClick: (info) => options.onClickFeature?.(info.index, batchIndex)
				})
			);
			return;
		}

		if (options.kind === 'h3') {
			const h3Vec = batch.getChild('h3_index') ?? batch.getChild('hex');
			if (h3Vec && h3Vec.data[0]) {
				layers.push(
					new GeoArrowH3HexagonLayer({
						id,
						data: batch,
						pickable,
						opacity: options.opacity ?? 0.78,
						getHexagon: h3Vec.data[0] as arrow.Data<arrow.Utf8 | arrow.Uint64>,
						getFillColor: fillColor,
						getLineColor: lineColor,
						lineWidthMinPixels: 1,
						onHover: (info) => options.onHoverFeature?.(info.index, batchIndex),
						onClick: (info) => options.onClickFeature?.(info.index, batchIndex)
					})
				);
			}
			return;
		}

		layers.push(
			new GeoArrowScatterplotLayer({
				id,
				data: batch,
				pickable,
				opacity: options.opacity ?? 0.85,
				radiusMinPixels: 3,
				radiusMaxPixels: 18,
				getRadius: options.radiusMeters ?? 250,
				getFillColor: fillColor,
				getLineColor: lineColor,
				onHover: (info) => options.onHoverFeature?.(info.index, batchIndex),
				onClick: (info) => options.onClickFeature?.(info.index, batchIndex)
			})
		);
	});

	return layers;
}
