/**
 * Web Worker for off-main-thread Recast NavMesh generation when triggered interactively.
 */
import {
  Detour,
  exportNavMesh,
  generateSoloNavMesh,
  generateTiledNavMesh,
  init,
  initRecastWasm,
} from "/viewer/vendor/recast/recast-worker-bundle.mjs";

let initialized = false;

self.onmessage = async (event) => {
  const { id, positions, indices, config, useTiled, filterOptions } = event.data;
  try {
    if (!initialized) {
      await init(initRecastWasm);
      initialized = true;
    }

    const t0 = performance.now();
    const res = useTiled
      ? generateTiledNavMesh(positions, indices, config)
      : generateSoloNavMesh(positions, indices, config);

    if (!res.success || !res.navMesh) {
      self.postMessage({ id, success: false, error: res.error || "NavMesh build failed." });
      return;
    }

    const navMesh = res.navMesh;
    // Prune elevated non-floor islands if filterOptions provided
    if (filterOptions) {
      pruneNonFloorIslands(navMesh, filterOptions);
    }

    const navBytes = exportNavMesh(navMesh);
    navMesh.destroy();
    const elapsedMs = performance.now() - t0;

    self.postMessage(
      { id, success: true, navMeshBytes: navBytes, generationMs: elapsedMs },
      [navBytes.buffer]
    );
  } catch (err) {
    self.postMessage({ id, success: false, error: err?.message || String(err) });
  }
};

function pruneNonFloorIslands(navMesh, opts) {
  const { floorY = 0, ceilingY = null, minIslandAreaM2 = 0.35, maxFloorElevationDelta = 0.45 } = opts;
  const maxTiles = navMesh.getMaxTiles();
  const visited = new Set();
  const components = [];

  for (let tileIdx = 0; tileIdx < maxTiles; tileIdx++) {
    const tile = navMesh.getTile(tileIdx);
    const header = tile?.header();
    if (!header) continue;
    const base = navMesh.getPolyRefBase(tile);
    const count = header.polyCount();

    for (let i = 0; i < count; i++) {
      const startRef = (base | i) >>> 0;
      if (visited.has(startRef)) continue;
      const { poly: startPoly } = navMesh.getTileAndPolyByRefUnsafe(startRef);
      if (startPoly.getType() === 1) {
        visited.add(startRef);
        continue;
      }

      const queue = [startRef];
      const refs = [];
      visited.add(startRef);
      const ys = [];
      let totalArea = 0;
      let minY = Infinity;
      let maxY = -Infinity;

      while (queue.length > 0) {
        const ref = queue.pop();
        const { poly, tile: pTile } = navMesh.getTileAndPolyByRefUnsafe(ref);
        if (poly.getType() === 1) continue;
        refs.push(ref);
        const vc = poly.vertCount();
        const pts = [];
        for (let vi = 0; vi < vc; vi++) {
          const vb = poly.verts(vi) * 3;
          const x = pTile.verts(vb);
          const y = pTile.verts(vb + 1);
          const z = pTile.verts(vb + 2);
          pts.push({ x, z });
          ys.push(y);
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
        }
        let area = 0;
        for (let k = 0; k < pts.length; k++) {
          const a = pts[k];
          const b = pts[(k + 1) % pts.length];
          area += a.x * b.z - b.x * a.z;
        }
        totalArea += Math.abs(area) * 0.5;
        for (let link = poly.firstLink(); link !== Detour.DT_NULL_LINK; link = pTile.links(link).next()) {
          const neiRef = pTile.links(link).ref();
          if (neiRef && !visited.has(neiRef)) {
            visited.add(neiRef);
            queue.push(neiRef);
          }
        }
      }

      if (!refs.length) continue;
      ys.sort((a, b) => a - b);
      components.push({
        refs,
        areaM2: totalArea,
        medianY: ys[Math.floor(ys.length / 2)],
        minY,
        maxY,
      });
    }
  }

  components.sort((a, b) => b.areaM2 - a.areaM2);
  for (const comp of components) {
    let keep = true;
    if (ceilingY !== null && ceilingY !== undefined && comp.medianY >= ceilingY - 0.35) keep = false;
    else if (comp.minY > floorY + maxFloorElevationDelta) keep = false;
    else if (comp.maxY < floorY - 1.2) keep = false;
    else if (comp.areaM2 < Math.min(0.15, minIslandAreaM2 * 0.5)) keep = false;
    if (!keep && components[0] === comp && comp.medianY <= floorY + maxFloorElevationDelta + 0.25) keep = true;
    for (const ref of comp.refs) navMesh.setPolyFlags(ref, keep ? 1 : 0);
  }
}
