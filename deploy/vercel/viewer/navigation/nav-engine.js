/**
 * Browser-side Recast & Detour navigation engine:
 * - Loads serialized navmesh.bin via importNavMesh()
 * - Provides obstacle-aware pathfinding (NavMeshQuery.computePath)
 * - Generates turn-by-turn walking guidance from real route geometry
 * - Validates pedestrian collision-aware walking via moveAlongSurface()
 * - Resolves reachable pedestrian approach coordinates for POIs
 */
import {
  NavMeshQuery,
  getNavMeshPositionsAndIndices,
  importNavMesh,
  init as initRecast,
} from "@recast-navigation/core";

let recastReadyPromise = null;

export function ensureRecastInitialized() {
  if (!recastReadyPromise) {
    recastReadyPromise = initRecast();
  }
  return recastReadyPromise;
}

export class NavigationEngine {
  constructor() {
    this.navMesh = null;
    this.query = null;
    this.walkableTriangles = null;
    this.lastRouteLatencyMs = 0;
  }

  dispose() {
    if (this.query) {
      this.query.destroy();
      this.query = null;
    }
    if (this.navMesh) {
      this.navMesh.destroy();
      this.navMesh = null;
    }
    this.walkableTriangles = null;
  }

  async loadFromUrl(navmeshUrl) {
    await ensureRecastInitialized();
    const resp = await fetch(navmeshUrl, { cache: "no-store" });
    if (!resp.ok) {
      throw new Error(`Failed to fetch navmesh.bin (${resp.status})`);
    }
    const bytes = new Uint8Array(await resp.arrayBuffer());
    return this.loadFromBytes(bytes);
  }

  async loadFromBytes(bytes) {
    await ensureRecastInitialized();
    this.dispose();
    const { navMesh } = importNavMesh(bytes);
    this.navMesh = navMesh;
    this.query = new NavMeshQuery(navMesh, { maxNodes: 4096 });
    this.query.defaultFilter.includeFlags = 1;
    this.query.defaultFilter.excludeFlags = 0;
    this.walkableTriangles = getNavMeshPositionsAndIndices(navMesh, 1);
    return {
      positions: this.walkableTriangles[0],
      indices: this.walkableTriangles[1],
    };
  }

  isReady() {
    return Boolean(this.navMesh && this.query);
  }

  findNearestWalkable(metricPos, halfExtents = { x: 1.5, y: 2.0, z: 1.5 }) {
    if (!this.query) return { success: false };
    return this.query.findNearestPoly(metricPos, { halfExtents });
  }

  /**
   * Resolves a reachable pedestrian standing point in front of a 3D object anchor.
   * For example, a coffee machine on a counter maps to the nearest walkable floor spot nearby.
   */
  findApproachPoint(anchorMetric, floorY = 0) {
    if (!this.query) return null;
    const probe = { x: anchorMetric.x, y: floorY, z: anchorMetric.z };
    const radii = [
      { x: 0.6, y: 2.0, z: 0.6 },
      { x: 1.5, y: 2.2, z: 1.5 },
      { x: 3.0, y: 2.5, z: 3.0 },
      { x: 6.0, y: 3.0, z: 6.0 },
    ];
    for (const halfExtents of radii) {
      const res = this.query.findNearestPoly(probe, { halfExtents });
      if (res.success && res.nearestRef) {
        return {
          point: res.nearestPoint,
          polyRef: res.nearestRef,
          offsetM: Math.hypot(
            res.nearestPoint.x - anchorMetric.x,
            res.nearestPoint.z - anchorMetric.z
          ),
        };
      }
    }
    return null;
  }

  /**
   * Computes an obstacle-aware walkable path using Detour NavMeshQuery.
   * Never returns straight-line shortcuts through walls or partial disconnected paths.
   */
  computeRoute(startMetric, endMetric, destinationName = "Destination", walkSpeedMps = 1.25) {
    if (!this.query) {
      return { success: false, reason: "navmesh_not_loaded", error: "Navigation mesh is not loaded." };
    }
    const t0 = performance.now();
    const halfExtents = { x: 1.8, y: 2.2, z: 1.8 };
    const startSnap = this.query.findNearestPoly(startMetric, { halfExtents });
    if (!startSnap.success || !startSnap.nearestRef) {
      this.lastRouteLatencyMs = performance.now() - t0;
      return {
        success: false,
        reason: "start_outside_navmesh",
        error: "No walkable route found: your current position is outside the walkable NavMesh.",
        latencyMs: this.lastRouteLatencyMs,
      };
    }

    const endSnap = this.query.findNearestPoly(endMetric, { halfExtents });
    if (!endSnap.success || !endSnap.nearestRef) {
      this.lastRouteLatencyMs = performance.now() - t0;
      return {
        success: false,
        reason: "destination_outside_navmesh",
        error: "No walkable route found: destination is outside the walkable NavMesh. Set a reachable approach position.",
        latencyMs: this.lastRouteLatencyMs,
      };
    }

    const res = this.query.computePath(startSnap.nearestPoint, endSnap.nearestPoint, {
      halfExtents: { x: 0.6, y: 1.2, z: 0.6 },
      maxPathPolys: 1024,
      maxStraightPathPoints: 512,
    });

    this.lastRouteLatencyMs = performance.now() - t0;

    if (!res.success || !res.path || res.path.length === 0) {
      return {
        success: false,
        reason: "no_walkable_route",
        error: "No walkable route found between your position and destination.",
        latencyMs: this.lastRouteLatencyMs,
      };
    }

    const last = res.path[res.path.length - 1];
    const gap = Math.hypot(
      last.x - endSnap.nearestPoint.x,
      last.y - endSnap.nearestPoint.y,
      last.z - endSnap.nearestPoint.z
    );
    if (gap > 0.65) {
      return {
        success: false,
        reason: "unreachable_disconnected_region",
        error: "No walkable route found: destination is separated by walls, obstacles, or disconnected geometry.",
        endGapM: Number(gap.toFixed(3)),
        latencyMs: this.lastRouteLatencyMs,
      };
    }

    let distanceM = 0;
    for (let i = 1; i < res.path.length; i++) {
      const a = res.path[i - 1];
      const b = res.path[i];
      distanceM += Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z);
    }

    const speed = Math.max(0.3, Math.min(3.5, Number(walkSpeedMps) || 1.25));
    const instructions = buildTurnInstructions(res.path, destinationName);

    return {
      success: true,
      waypoints: res.path,
      distanceM,
      estimatedTimeS: distanceM / speed,
      instructions,
      startSnapped: startSnap.nearestPoint,
      endSnapped: endSnap.nearestPoint,
      latencyMs: this.lastRouteLatencyMs,
    };
  }

  /**
   * Collision-aware step along the connected NavMesh surface.
   * Subdivides larger steps and uses Detour moveAlongSurface so the agent cannot tunnel through walls.
   */
  stepWalkSurface(currentPolyRef, currentPos, desiredPos, maxClimbM = 0.25) {
    if (!this.query || !currentPolyRef) return null;

    const dx = desiredPos.x - currentPos.x;
    const dz = desiredPos.z - currentPos.z;
    const dist = Math.hypot(dx, dz);
    if (dist < 1e-5) {
      return { polyRef: currentPolyRef, position: { ...currentPos } };
    }

    const substeps = Math.max(1, Math.min(8, Math.ceil(dist / 0.12)));
    let polyRef = currentPolyRef;
    let pos = { ...currentPos };

    for (let s = 1; s <= substeps; s++) {
      const target = {
        x: currentPos.x + (dx * s) / substeps,
        y: pos.y,
        z: currentPos.z + (dz * s) / substeps,
      };
      const mv = this.query.moveAlongSurface(polyRef, pos, target, { maxVisitedSize: 64 });
      if (!mv.success || !mv.visited || mv.visited.length === 0) {
        break;
      }
      const nextRef = mv.visited[mv.visited.length - 1];
      const nextPos = mv.resultPosition;
      const hRes = this.query.getPolyHeight(nextRef, nextPos);
      const nextY = hRes.success ? hRes.height : nextPos.y;
      if (Math.abs(nextY - pos.y) > maxClimbM * 1.5) {
        // Reject sudden vertical floor jumps
        break;
      }
      polyRef = nextRef;
      pos = { x: nextPos.x, y: nextY, z: nextPos.z };
    }

    return { polyRef, position: pos };
  }

  /** Shortest walkable distance along the NavMesh for POI search ranking (fast check). */
  measureRouteDistance(startMetric, endMetric) {
    const res = this.computeRoute(startMetric, endMetric);
    return res.success ? res.distanceM : null;
  }
}

export function buildTurnInstructions(waypoints, destinationName = "Destination") {
  if (!waypoints || waypoints.length < 2) return [];
  const pts = [waypoints[0]];
  for (let i = 1; i < waypoints.length - 1; i++) {
    const prev = pts[pts.length - 1];
    const wp = waypoints[i];
    if (Math.hypot(wp.x - prev.x, wp.z - prev.z) >= 0.15) pts.push(wp);
  }
  pts.push(waypoints[waypoints.length - 1]);

  const steps = [];
  let cumDist = 0;

  for (let i = 0; i < pts.length - 1; i++) {
    const a = pts[i];
    const b = pts[i + 1];
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const dz = b.z - a.z;
    const segLen = Math.hypot(dx, dy, dz);
    if (segLen < 1e-4) continue;

    let maneuver = "straight";
    let text = `Continue straight for ${segLen.toFixed(1)} m`;

    if (i === 0) {
      maneuver = "start";
      text = `Head forward ${segLen.toFixed(1)} m`;
    } else {
      const p0 = pts[i - 1];
      const vx0 = a.x - p0.x;
      const vz0 = a.z - p0.z;
      const l0 = Math.hypot(vx0, vz0);
      const l1 = Math.hypot(dx, dz);
      let angleDeg = 0;
      if (l0 > 1e-5 && l1 > 1e-5) {
        const dot = Math.max(-1, Math.min(1, (vx0 * dx + vz0 * dz) / (l0 * l1)));
        const crossY = vz0 * dx - vx0 * dz;
        angleDeg = (Math.atan2(crossY, dot) * 180) / Math.PI;
      }
      const absA = Math.abs(angleDeg);
      if (absA < 22) {
        maneuver = "straight";
        text = `Continue straight ${segLen.toFixed(1)} m`;
      } else if (absA < 58) {
        const side = angleDeg > 0 ? "left" : "right";
        maneuver = angleDeg > 0 ? "bear_left" : "bear_right";
        text = `Bear ${side}, continue ${segLen.toFixed(1)} m`;
      } else if (absA < 128) {
        const side = angleDeg > 0 ? "left" : "right";
        maneuver = angleDeg > 0 ? "turn_left" : "turn_right";
        text = `Turn ${side}, walk ${segLen.toFixed(1)} m`;
      } else {
        const side = angleDeg > 0 ? "left" : "right";
        maneuver = angleDeg > 0 ? "sharp_left" : "sharp_right";
        text = `Sharp ${side}, walk ${segLen.toFixed(1)} m`;
      }
    }

    steps.push({
      step: steps.length + 1,
      maneuver,
      text,
      distanceM: segLen,
      atDistanceM: cumDist,
      position: a,
      nextPosition: b,
    });
    cumDist += segLen;
  }

  const endPt = pts[pts.length - 1];
  steps.push({
    step: steps.length + 1,
    maneuver: "arrive",
    text: `Arrive at ${destinationName}`,
    distanceM: 0,
    atDistanceM: cumDist,
    position: endPt,
    nextPosition: endPt,
  });
  return steps;
}
