/**
 * Headless Recast Navigation WASM runner invoked by navigation/navmesh.py.
 * Reads packed Float32 positions + Uint32 indices from binary input file, builds Solo or Tiled
 * NavMesh, filters non-floor islands (tabletops, elevated shelves, roofs), extracts walkable
 * polygon geometry & floor regions, and writes navmesh.bin + diagnostics JSON.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const vendorRecastDir = path.resolve(__dirname, "..", "viewer", "vendor", "recast");
const bundlePath = path.join(vendorRecastDir, "recast-worker-bundle.mjs");

const {
  Detour,
  NavMeshQuery,
  exportNavMesh,
  generateSoloNavMesh,
  generateTiledNavMesh,
  getNavMeshPositionsAndIndices,
  importNavMesh,
  init,
  initRecastWasm,
} = await import(`file://${bundlePath.replace(/\\/g, "/")}`);

function polyAreaXZ(verts) {
  let area = 0;
  for (let i = 0; i < verts.length; i++) {
    const a = verts[i];
    const b = verts[(i + 1) % verts.length];
    area += a.x * b.z - b.x * a.z;
  }
  return Math.abs(area) * 0.5;
}

function analyzeAndPruneComponents(navMesh, options) {
  const { floorY, ceilingY, minIslandAreaM2, maxFloorElevationDelta } = options;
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

      // BFS across Detour polygon links
      const queue = [startRef];
      const refs = [];
      visited.add(startRef);
      const ys = [];
      let totalArea = 0;
      let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity, minZ = Infinity, maxZ = -Infinity;

      while (queue.length > 0) {
        const ref = queue.pop();
        const { poly, tile: pTile } = navMesh.getTileAndPolyByRefUnsafe(ref);
        if (poly.getType() === 1) continue;
        refs.push(ref);

        const vc = poly.vertCount();
        const pVerts = [];
        for (let vi = 0; vi < vc; vi++) {
          const vb = poly.verts(vi) * 3;
          const vx = pTile.verts(vb);
          const vy = pTile.verts(vb + 1);
          const vz = pTile.verts(vb + 2);
          pVerts.push({ x: vx, y: vy, z: vz });
          ys.push(vy);
          if (vx < minX) minX = vx;
          if (vx > maxX) maxX = vx;
          if (vy < minY) minY = vy;
          if (vy > maxY) maxY = vy;
          if (vz < minZ) minZ = vz;
          if (vz > maxZ) maxZ = vz;
        }
        totalArea += polyAreaXZ(pVerts);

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
      const medianY = ys[Math.floor(ys.length / 2)];
      components.push({
        id: components.length + 1,
        refs,
        polyCount: refs.length,
        areaM2: totalArea,
        medianY,
        minY,
        maxY,
        boundsMin: [minX, minY, minZ],
        boundsMax: [maxX, maxY, maxZ],
      });
    }
  }

  components.sort((a, b) => b.areaM2 - a.areaM2);

  const floorRegions = [];
  let walkablePolys = 0;
  let walkableAreaM2 = 0;
  let walkableRegionsCount = 0;

  for (const comp of components) {
    let keep = true;
    let reason = "valid_floor";

    if (ceilingY !== null && ceilingY !== undefined && comp.medianY >= ceilingY - 0.35) {
      keep = false;
      reason = "ceiling_or_roof_rejected";
    } else if (comp.minY > floorY + maxFloorElevationDelta) {
      // Disconnected surface whose lowest point sits above floor level (tables, desks, shelves)
      keep = false;
      reason = "elevated_surface_rejected";
    } else if (comp.maxY < floorY - 1.2) {
      keep = false;
      reason = "underfloor_artifact_rejected";
    } else if (comp.areaM2 < minIslandAreaM2 && Math.abs(comp.medianY - floorY) > 0.25) {
      keep = false;
      reason = "small_isolated_fragment";
    } else if (comp.areaM2 < Math.min(0.15, minIslandAreaM2 * 0.5)) {
      keep = false;
      reason = "tiny_fragment";
    } else if (
      components[0].areaM2 >= 15.0 &&
      comp !== components[0] &&
      comp.areaM2 < Math.min(1.5, components[0].areaM2 * 0.025)
    ) {
      keep = false;
      reason = "tiny_disconnected_sliver";
    }

    // Ensure at least the best floor-level component stays if everything was tiny
    if (!keep && components[0] === comp && comp.medianY <= floorY + maxFloorElevationDelta + 0.25 && (ceilingY == null || comp.medianY < ceilingY - 0.35)) {
      keep = true;
      reason = "primary_floor_fallback";
    }

    const flag = keep ? 1 : 0;
    for (const ref of comp.refs) {
      navMesh.setPolyFlags(ref, flag);
    }

    if (keep) {
      walkablePolys += comp.polyCount;
      walkableAreaM2 += comp.areaM2;
      walkableRegionsCount++;
    }

    floorRegions.push({
      id: comp.id,
      walkable: keep,
      reason,
      poly_count: comp.polyCount,
      area_m2: Number(comp.areaM2.toFixed(3)),
      median_y: Number(comp.medianY.toFixed(4)),
      min_y: Number(comp.minY.toFixed(4)),
      max_y: Number(comp.maxY.toFixed(4)),
      bounds_min: comp.boundsMin.map((n) => Number(n.toFixed(4))),
      bounds_max: comp.boundsMax.map((n) => Number(n.toFixed(4))),
    });
  }

  return {
    floorRegions,
    walkablePolys,
    walkableAreaM2,
    walkableRegionsCount,
    totalComponents: components.length,
  };
}

async function main() {
  const [, , mode, arg1, arg2] = process.argv;
  await init(initRecastWasm);

  if (mode === "build") {
    const metaIn = JSON.parse(fs.readFileSync(arg1, "utf8"));
    const buf = fs.readFileSync(metaIn.meshBinPath);
    const numVerts = buf.readUInt32LE(0);
    const numTris = buf.readUInt32LE(4);
    const posByteLen = numVerts * 3 * 4;
    const idxByteLen = numTris * 3 * 4;

    const positions = new Float32Array(
      buf.buffer,
      buf.byteOffset + 8,
      numVerts * 3
    );
    const indices = new Uint32Array(
      buf.buffer,
      buf.byteOffset + 8 + posByteLen,
      numTris * 3
    );

    const cfg = metaIn.recastConfig;
    const t0 = performance.now();
    const useTiled = Boolean(metaIn.useTiled);
    const genRes = useTiled
      ? generateTiledNavMesh(positions, indices, cfg)
      : generateSoloNavMesh(positions, indices, cfg);

    if (!genRes.success || !genRes.navMesh) {
      fs.writeFileSync(
        metaIn.reportOutPath,
        JSON.stringify({ success: false, error: genRes.error || "NavMesh generation failed." }, null, 2)
      );
      process.exitCode = 1;
      return;
    }

    const navMesh = genRes.navMesh;
    const pruning = analyzeAndPruneComponents(navMesh, metaIn.filterOptions);

    // Extract walkable triangles (flag=1) for Python 2D occupancy map alignment
    const [walkPos, walkIdx] = getNavMeshPositionsAndIndices(navMesh, 1);
    const walkPosArr = new Float32Array(walkPos);
    const walkIdxArr = new Uint32Array(walkIdx);

    const navBin = exportNavMesh(navMesh);
    fs.writeFileSync(metaIn.navMeshOutPath, Buffer.from(navBin));

    // Write walkable poly tris binary so Python mapgen uses exact Recast walkable area
    const walkOutBuf = Buffer.allocUnsafe(8 + walkPosArr.byteLength + walkIdxArr.byteLength);
    walkOutBuf.writeUInt32LE(walkPosArr.length / 3, 0);
    walkOutBuf.writeUInt32LE(walkIdxArr.length / 3, 4);
    Buffer.from(walkPosArr.buffer).copy(walkOutBuf, 8);
    Buffer.from(walkIdxArr.buffer).copy(walkOutBuf, 8 + walkPosArr.byteLength);
    fs.writeFileSync(metaIn.walkMeshOutPath, walkOutBuf);

    const elapsedMs = performance.now() - t0;
    fs.writeFileSync(
      metaIn.reportOutPath,
      JSON.stringify(
        {
          success: true,
          generator: useTiled ? "tiled" : "solo",
          generation_ms: Number(elapsedMs.toFixed(1)),
          navmesh_bytes: navBin.byteLength,
          walkable_polys: pruning.walkablePolys,
          walkable_area_m2: Number(pruning.walkableAreaM2.toFixed(3)),
          walkable_regions_count: pruning.walkableRegionsCount,
          total_components: pruning.totalComponents,
          floor_regions: pruning.floorRegions,
        },
        null,
        2
      )
    );
    navMesh.destroy();
  } else if (mode === "query") {
    // Route / point query helper for backend API & automated validation tests
    const req = JSON.parse(fs.readFileSync(arg1, "utf8"));
    const navBytes = new Uint8Array(fs.readFileSync(req.navMeshPath));
    const { navMesh } = importNavMesh(navBytes);
    const query = new NavMeshQuery(navMesh);
    query.defaultFilter.includeFlags = 1;
    query.defaultFilter.excludeFlags = 0;

    const halfExtents = req.halfExtents || { x: 1.5, y: 2.0, z: 1.5 };
    const t0 = performance.now();
    const startNearest = query.findNearestPoly(req.start, { halfExtents });
    const endNearest = query.findNearestPoly(req.end, { halfExtents });

    let out;
    if (!startNearest.success || !startNearest.nearestRef) {
      out = { success: false, reason: "start_outside_navmesh", latency_ms: performance.now() - t0 };
    } else if (!endNearest.success || !endNearest.nearestRef) {
      out = { success: false, reason: "destination_outside_navmesh", latency_ms: performance.now() - t0 };
    } else {
      const pathRes = query.computePath(startNearest.nearestPoint, endNearest.nearestPoint, {
        halfExtents: { x: 0.5, y: 1.0, z: 0.5 },
        maxPathPolys: 1024,
        maxStraightPathPoints: 512,
      });
      if (!pathRes.success || !pathRes.path.length) {
        out = {
          success: false,
          reason: pathRes.error?.name || "no_walkable_route",
          start_snapped: startNearest.nearestPoint,
          end_snapped: endNearest.nearestPoint,
          latency_ms: performance.now() - t0,
        };
      } else {
        // Verify route actually reached close to destination (reject partial blocked routes)
        const last = pathRes.path[pathRes.path.length - 1];
        const dx = last.x - endNearest.nearestPoint.x;
        const dz = last.z - endNearest.nearestPoint.z;
        const dy = last.y - endNearest.nearestPoint.y;
        const gap = Math.hypot(dx, dy, dz);
        if (gap > 0.65) {
          out = {
            success: false,
            reason: "unreachable_disconnected_region",
            end_gap_m: Number(gap.toFixed(3)),
            start_snapped: startNearest.nearestPoint,
            end_snapped: endNearest.nearestPoint,
            latency_ms: performance.now() - t0,
          };
        } else {
          let totalDist = 0;
          for (let i = 1; i < pathRes.path.length; i++) {
            const a = pathRes.path[i - 1], b = pathRes.path[i];
            totalDist += Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z);
          }
          out = {
            success: true,
            waypoints: pathRes.path,
            distance_m: Number(totalDist.toFixed(3)),
            start_snapped: startNearest.nearestPoint,
            end_snapped: endNearest.nearestPoint,
            latency_ms: Number((performance.now() - t0).toFixed(2)),
          };
        }
      }
    }
    fs.writeFileSync(arg2, JSON.stringify(out, null, 2));
    query.destroy();
    navMesh.destroy();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
