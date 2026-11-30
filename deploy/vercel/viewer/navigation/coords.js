/**
 * Shared spatial coordinate conversion utilities for SYMBIONEX-R.
 * Keeps raw visual reconstruction space (model.obj / splat_frame.json), calibrated metric
 * navigation space (navmesh.bin / routes / POIs), and 2D indoor map grid/pixels aligned.
 */

export class SpatialCoords {
  constructor(scaleFactor = 1.0, mapProjection = null) {
    this.scaleFactor = Number.isFinite(scaleFactor) && scaleFactor > 0 ? scaleFactor : 1.0;
    this.mapProjection = mapProjection;
  }

  setScaleFactor(factor) {
    this.scaleFactor = Number.isFinite(factor) && factor > 0 ? factor : 1.0;
  }

  setMapProjection(proj) {
    this.mapProjection = proj || null;
  }

  /** Converts a visual/raw Three.js scene coordinate into calibrated metric world space. */
  toMetric(p) {
    const f = this.scaleFactor;
    if (Array.isArray(p)) return { x: p[0] * f, y: p[1] * f, z: p[2] * f };
    return { x: p.x * f, y: p.y * f, z: p.z * f };
  }

  /** Converts a calibrated metric coordinate back into raw visual Three.js scene space. */
  toVisual(p) {
    const inv = 1.0 / this.scaleFactor;
    if (Array.isArray(p)) return { x: p[0] * inv, y: p[1] * inv, z: p[2] * inv };
    return { x: p.x * inv, y: p.y * inv, z: p.z * inv };
  }

  toMetricArray(p) {
    const m = this.toMetric(p);
    return [m.x, m.y, m.z];
  }

  toVisualArray(p) {
    const v = this.toVisual(p);
    return [v.x, v.y, v.z];
  }

  /** Converts metric (x, z) to continuous 2D occupancy-grid cell (col, row). */
  metricToGrid(x, z) {
    if (!this.mapProjection) return null;
    const { origin_x, origin_z, resolution_m } = this.mapProjection;
    return {
      col: (x - origin_x) / resolution_m,
      row: (z - origin_z) / resolution_m,
    };
  }

  /** Converts 2D occupancy-grid cell (col, row) back to metric (x, z). */
  gridToMetric(col, row) {
    if (!this.mapProjection) return null;
    const { origin_x, origin_z, resolution_m } = this.mapProjection;
    return {
      x: origin_x + col * resolution_m,
      z: origin_z + row * resolution_m,
    };
  }
}
