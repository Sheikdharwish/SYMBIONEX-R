/**
 * 3D spatial overlays for SYMBIONEX-R:
 * - Gold obstacle-aware route ribbon, directional chevrons, turn indicators, start & destination markers
 * - Spatial POI anchor + approach markers + crisp 2D projected HTML labels
 * - Developer diagnostics (NavMesh, obstacle AABBs, occupancy grid, floor plane, axes + 1m reference, waypoints)
 * Properly disposes geometries and materials whenever cleared or replaced.
 */
import * as THREE from "three";
import { getNavMeshPositionsAndIndices } from "@recast-navigation/core";

function disposeObject3D(group) {
  while (group.children.length > 0) {
    const child = group.children[0];
    group.remove(child);
    child.traverse((obj) => {
      if (obj.geometry && typeof obj.geometry.dispose === "function") {
        obj.geometry.dispose();
      }
      if (obj.material) {
        for (const mat of Array.isArray(obj.material) ? obj.material : [obj.material]) {
          if (mat.map && typeof mat.map.dispose === "function") mat.map.dispose();
          if (typeof mat.dispose === "function") mat.dispose();
        }
      }
    });
  }
}

export class SpatialOverlays {
  constructor(scene, camera, coords, labelsContainer, onSelectPoi) {
    this.scene = scene;
    this.camera = camera;
    this.coords = coords;
    this.labelsContainer = labelsContainer;
    this.onSelectPoi = onSelectPoi;

    this.routeGroup = new THREE.Group();
    this.routeGroup.name = "SymbionexRouteOverlay";
    this.routeGroup.renderOrder = 12;

    this.poiGroup = new THREE.Group();
    this.poiGroup.name = "SymbionexPoiOverlay";
    this.poiGroup.renderOrder = 14;

    this.draftGroup = new THREE.Group();
    this.draftGroup.name = "SymbionexDraftPoiOverlay";
    this.draftGroup.renderOrder = 15;

    this.diagGroup = new THREE.Group();
    this.diagGroup.name = "SymbionexDiagnosticsOverlay";
    this.diagGroup.renderOrder = 8;

    this.scene.add(this.routeGroup, this.poiGroup, this.draftGroup, this.diagGroup);

    this.pois = [];
    this.labelsVisible = true;
    this.routeVisible = true;
    this.selectedPoiId = null;
    this._labelNodes = new Map();
    this._destBeacon = null;
    this._animT = 0;

    // Diagnostic sub-groups
    this.diagFlags = {
      navmesh: false,
      obstacles: false,
      occupancy: false,
      floorPlane: false,
      axes: false,
      waypoints: false,
    };
    this._lastRouteWaypoints = null;
    this._diagData = {
      navMesh: null,
      obstacles: null,
      occupancy: null,
      floorY: 0,
    };
  }

  dispose() {
    disposeObject3D(this.routeGroup);
    disposeObject3D(this.poiGroup);
    disposeObject3D(this.draftGroup);
    disposeObject3D(this.diagGroup);
    this.labelsContainer.innerHTML = "";
    this._labelNodes.clear();
  }

  setRouteVisible(visible) {
    this.routeVisible = Boolean(visible);
    this.routeGroup.visible = this.routeVisible;
  }

  setLabelsVisible(visible) {
    this.labelsVisible = Boolean(visible);
    this.poiGroup.visible = this.labelsVisible;
    this.labelsContainer.style.display = this.labelsVisible ? "block" : "none";
  }

  clearRoute() {
    disposeObject3D(this.routeGroup);
    this._destBeacon = null;
    this._lastRouteWaypoints = null;
    if (this.diagFlags.waypoints) this.rebuildDiagnostics();
  }

  renderRoute(waypointsMetric, customLabel = null) {
    this.clearRoute();
    if (!waypointsMetric || waypointsMetric.length < 2) return;
    this._lastRouteWaypoints = waypointsMetric;

    const visPts = waypointsMetric.map((p) => {
      const v = this.coords.toVisual(p);
      return new THREE.Vector3(v.x, v.y + 0.045 / this.coords.scaleFactor, v.z);
    });

    // Continuous flat gold ribbon mesh along the floor (avoids WebGL 1px line limitations)
    const halfWidth = 0.085 / this.coords.scaleFactor;
    const ribbonPos = [];
    const ribbonIdx = [];
    let vertCursor = 0;

    for (let i = 0; i < visPts.length - 1; i++) {
      const a = visPts[i];
      const b = visPts[i + 1];
      const dir = new THREE.Vector3().subVectors(b, a);
      const len = dir.length();
      if (len < 1e-4) continue;
      dir.normalize();
      const perp = new THREE.Vector3(-dir.z, 0, dir.x).normalize().multiplyScalar(halfWidth);

      const p0 = new THREE.Vector3().addVectors(a, perp);
      const p1 = new THREE.Vector3().subVectors(a, perp);
      const p2 = new THREE.Vector3().addVectors(b, perp);
      const p3 = new THREE.Vector3().subVectors(b, perp);
      ribbonPos.push(p0.x, p0.y, p0.z, p1.x, p1.y, p1.z, p2.x, p2.y, p2.z, p3.x, p3.y, p3.z);
      ribbonIdx.push(vertCursor, vertCursor + 1, vertCursor + 2, vertCursor + 1, vertCursor + 3, vertCursor + 2);
      vertCursor += 4;
    }

    if (ribbonPos.length > 0) {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.Float32BufferAttribute(ribbonPos, 3));
      geo.setIndex(ribbonIdx);
      geo.computeVertexNormals();
      const mat = new THREE.MeshBasicMaterial({
        color: 0xffb81c,
        side: THREE.DoubleSide,
        transparent: true,
        opacity: 0.88,
        depthWrite: false,
        polygonOffset: true,
        polygonOffsetFactor: -2,
      });
      const ribbonMesh = new THREE.Mesh(geo, mat);
      ribbonMesh.renderOrder = 12;
      this.routeGroup.add(ribbonMesh);
    }

    // Center crisp bright spine line
    const lineGeo = new THREE.BufferGeometry().setFromPoints(
      visPts.map((p) => new THREE.Vector3(p.x, p.y + 0.01 / this.coords.scaleFactor, p.z))
    );
    const lineMat = new THREE.LineBasicMaterial({ color: 0xfff0a8, transparent: true, opacity: 0.95 });
    this.routeGroup.add(new THREE.Line(lineGeo, lineMat));

    // Directional arrows spaced along segments + turn ring indicators
    const arrowGeo = new THREE.ConeGeometry(0.11 / this.coords.scaleFactor, 0.24 / this.coords.scaleFactor, 10);
    arrowGeo.rotateX(Math.PI / 2);
    const arrowMat = new THREE.MeshBasicMaterial({ color: 0xffe066 });
    const turnGeo = new THREE.RingGeometry(0.11 / this.coords.scaleFactor, 0.17 / this.coords.scaleFactor, 20);
    turnGeo.rotateX(-Math.PI / 2);
    const turnMat = new THREE.MeshBasicMaterial({ color: 0xffb000, side: THREE.DoubleSide });

    for (let i = 0; i < visPts.length - 1; i++) {
      const a = visPts[i];
      const b = visPts[i + 1];
      const seg = new THREE.Vector3().subVectors(b, a);
      const len = seg.length();
      if (len < 0.2 / this.coords.scaleFactor) continue;
      const step = Math.max(0.8 / this.coords.scaleFactor, len / Math.max(1, Math.floor(len / (1.4 / this.coords.scaleFactor))));
      for (let d = step * 0.5; d < len - 0.15 / this.coords.scaleFactor; d += step) {
        const arrow = new THREE.Mesh(arrowGeo.clone(), arrowMat.clone());
        arrow.position.copy(a).addScaledVector(seg.clone().normalize(), d);
        arrow.position.y += 0.03 / this.coords.scaleFactor;
        arrow.lookAt(b.x, arrow.position.y, b.z);
        this.routeGroup.add(arrow);
      }
      if (i > 0) {
        const turnRing = new THREE.Mesh(turnGeo.clone(), turnMat.clone());
        turnRing.position.set(a.x, a.y + 0.015 / this.coords.scaleFactor, a.z);
        this.routeGroup.add(turnRing);
      }
    }
    arrowGeo.dispose();
    arrowMat.dispose();
    turnGeo.dispose();
    turnMat.dispose();

    // Start marker (teal ring)
    const startPt = visPts[0];
    const startRing = new THREE.Mesh(
      new THREE.RingGeometry(0.14 / this.coords.scaleFactor, 0.23 / this.coords.scaleFactor, 24).rotateX(-Math.PI / 2),
      new THREE.MeshBasicMaterial({ color: 0x38d9a9, side: THREE.DoubleSide })
    );
    startRing.position.set(startPt.x, startPt.y + 0.02 / this.coords.scaleFactor, startPt.z);
    this.routeGroup.add(startRing);

    // Destination beacon (gold ring + floating pin)
    const endPt = visPts[visPts.length - 1];
    const destRing = new THREE.Mesh(
      new THREE.RingGeometry(0.18 / this.coords.scaleFactor, 0.3 / this.coords.scaleFactor, 28).rotateX(-Math.PI / 2),
      new THREE.MeshBasicMaterial({ color: 0xffb000, side: THREE.DoubleSide })
    );
    destRing.position.set(endPt.x, endPt.y + 0.02 / this.coords.scaleFactor, endPt.z);
    this.routeGroup.add(destRing);

    const beacon = new THREE.Mesh(
      new THREE.OctahedronGeometry(0.14 / this.coords.scaleFactor, 0),
      new THREE.MeshBasicMaterial({ color: 0xffc933, wireframe: false })
    );
    beacon.position.set(endPt.x, endPt.y + 0.45 / this.coords.scaleFactor, endPt.z);
    beacon.userData.baseY = beacon.position.y;
    beacon.userData.label = customLabel;
    this.routeGroup.add(beacon);
    this._destBeacon = beacon;

    if (this.diagFlags.waypoints) this.rebuildDiagnostics();
  }

  setPois(pois, selectedId = null) {
    this.pois = Array.isArray(pois) ? pois : [];
    this.selectedPoiId = selectedId;
    disposeObject3D(this.poiGroup);
    this.labelsContainer.innerHTML = "";
    this._labelNodes.clear();

    const pinGeo = new THREE.SphereGeometry(0.085 / this.coords.scaleFactor, 16, 12);
    const approachGeo = new THREE.RingGeometry(0.09 / this.coords.scaleFactor, 0.14 / this.coords.scaleFactor, 20).rotateX(-Math.PI / 2);

    for (const poi of this.pois) {
      const isSelected = poi.id === this.selectedPoiId;
      const color = isSelected ? 0xffe066 : 0xffb000;
      const anchorVis = this.coords.toVisual(poi.anchor);
      const approachVis = this.coords.toVisual(poi.approach || poi.anchor);

      const pin = new THREE.Mesh(
        pinGeo.clone(),
        new THREE.MeshBasicMaterial({ color })
      );
      pin.position.set(anchorVis.x, anchorVis.y, anchorVis.z);
      this.poiGroup.add(pin);

      // Subtle dashed/thin stem between visual anchor and walkable approach spot
      const appRing = new THREE.Mesh(
        approachGeo.clone(),
        new THREE.MeshBasicMaterial({ color: isSelected ? 0x5dd39e : 0xb38218, side: THREE.DoubleSide, transparent: true, opacity: 0.85 })
      );
      appRing.position.set(approachVis.x, approachVis.y + 0.025 / this.coords.scaleFactor, approachVis.z);
      this.poiGroup.add(appRing);

      const stemGeo = new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(anchorVis.x, anchorVis.y, anchorVis.z),
        new THREE.Vector3(approachVis.x, approachVis.y + 0.03 / this.coords.scaleFactor, approachVis.z),
      ]);
      const stem = new THREE.Line(
        stemGeo,
        new THREE.LineBasicMaterial({ color: 0xffb000, transparent: true, opacity: 0.4 })
      );
      this.poiGroup.add(stem);

      // HTML projected badge
      const el = document.createElement("button");
      el.type = "button";
      el.className = "poi-tag" + (isSelected ? " active" : "");
      el.innerHTML = `<span class="poi-dot"></span><span class="poi-name"></span>`;
      el.querySelector(".poi-name").textContent = poi.name;
      el.title = `${poi.name} (${poi.category})`;
      el.onclick = (e) => {
        e.stopPropagation();
        if (this.onSelectPoi) this.onSelectPoi(poi);
      };
      this.labelsContainer.appendChild(el);
      this._labelNodes.set(poi.id, {
        el,
        worldPos: new THREE.Vector3(anchorVis.x, anchorVis.y + 0.16 / this.coords.scaleFactor, anchorVis.z),
      });
    }

    pinGeo.dispose();
    approachGeo.dispose();
  }

  setSelectedPoi(poiId) {
    if (this.selectedPoiId === poiId) return;
    this.setPois(this.pois, poiId);
  }

  setDraftMarker(anchorMetric, approachMetric = null) {
    disposeObject3D(this.draftGroup);
    if (!anchorMetric) return;
    const a = this.coords.toVisual(anchorMetric);
    const sphere = new THREE.Mesh(
      new THREE.SphereGeometry(0.1 / this.coords.scaleFactor, 16, 12),
      new THREE.MeshBasicMaterial({ color: 0x5dd39e })
    );
    sphere.position.set(a.x, a.y, a.z);
    this.draftGroup.add(sphere);

    if (approachMetric) {
      const p = this.coords.toVisual(approachMetric);
      const ring = new THREE.Mesh(
        new THREE.RingGeometry(0.12 / this.coords.scaleFactor, 0.2 / this.coords.scaleFactor, 24).rotateX(-Math.PI / 2),
        new THREE.MeshBasicMaterial({ color: 0x5dd39e, side: THREE.DoubleSide })
      );
      ring.position.set(p.x, p.y + 0.03 / this.coords.scaleFactor, p.z);
      this.draftGroup.add(ring);
    }
  }

  setDiagnosticsData({ navMesh, obstacles, occupancy, floorY }) {
    if (navMesh !== undefined) this._diagData.navMesh = navMesh;
    if (obstacles !== undefined) this._diagData.obstacles = obstacles;
    if (occupancy !== undefined) this._diagData.occupancy = occupancy;
    if (floorY !== undefined) this._diagData.floorY = floorY;
    this.rebuildDiagnostics();
  }

  setDiagnosticFlag(key, enabled) {
    if (!(key in this.diagFlags)) return;
    this.diagFlags[key] = Boolean(enabled);
    this.rebuildDiagnostics();
  }

  rebuildDiagnostics() {
    disposeObject3D(this.diagGroup);
    const inv = 1.0 / this.coords.scaleFactor;

    if (this.diagFlags.navmesh && this._diagData.navMesh) {
      const [positions, indices] = getNavMeshPositionsAndIndices(this._diagData.navMesh, 1);
      if (positions.length > 0 && indices.length > 0) {
        const geo = new THREE.BufferGeometry();
        geo.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
        geo.setIndex(indices);
        geo.computeVertexNormals();
        const fill = new THREE.Mesh(
          geo,
          new THREE.MeshBasicMaterial({
            color: 0x38bdf8,
            transparent: true,
            opacity: 0.44,
            depthWrite: false,
            side: THREE.DoubleSide,
          })
        );
        const wire = new THREE.LineSegments(
          new THREE.WireframeGeometry(geo),
          new THREE.LineBasicMaterial({ color: 0xbae6fd, transparent: true, opacity: 0.7 })
        );
        const group = new THREE.Group();
        group.add(fill, wire);
        group.scale.setScalar(inv);
        group.position.y += 0.025 * inv;
        this.diagGroup.add(group);
      }
    }

    if (this.diagFlags.obstacles && this._diagData.obstacles?.obstacles) {
      const mat = new THREE.LineBasicMaterial({ color: 0xff6b5b, transparent: true, opacity: 0.85 });
      for (const obs of this._diagData.obstacles.obstacles) {
        const [[x0, z0], [x1, z1]] = obs.bounds_xz;
        const h = Math.max(0.2, obs.height_m);
        const y0 = this._diagData.floorY;
        const box = new THREE.Box3(
          new THREE.Vector3(x0 * inv, y0 * inv, z0 * inv),
          new THREE.Vector3(x1 * inv, (y0 + h) * inv, z1 * inv)
        );
        this.diagGroup.add(new THREE.Box3Helper(box, 0xff6b5b));
      }
      mat.dispose();
    }

    if (this.diagFlags.occupancy && this._diagData.occupancy) {
      const occ = this._diagData.occupancy;
      const p = occ.projection;
      const canvas = document.createElement("canvas");
      canvas.width = p.width;
      canvas.height = p.height;
      const ctx = canvas.getContext("2d");
      const img = ctx.createImageData(p.width, p.height);
      const rle = occ.rle || [];
      let idx = 0;
      for (let i = 0; i < rle.length; i += 2) {
        const val = rle[i];
        const count = rle[i + 1];
        const color =
          val === 1 ? [56, 189, 248, 120] :
          val === 2 ? [255, 107, 91, 180] :
          val === 3 ? [255, 176, 0, 75] : [0, 0, 0, 0];
        for (let k = 0; k < count && idx < p.width * p.height; k++) {
          const o = idx * 4;
          img.data[o] = color[0];
          img.data[o + 1] = color[1];
          img.data[o + 2] = color[2];
          img.data[o + 3] = color[3];
          idx++;
        }
      }
      ctx.putImageData(img, 0, 0);
      const tex = new THREE.CanvasTexture(canvas);
      tex.magFilter = THREE.NearestFilter;
      tex.minFilter = THREE.NearestFilter;
      const wM = p.width * p.resolution_m * inv;
      const hM = p.height * p.resolution_m * inv;
      const plane = new THREE.Mesh(
        new THREE.PlaneGeometry(wM, hM).rotateX(-Math.PI / 2),
        new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false })
      );
      plane.position.set(
        (p.origin_x + 0.5 * p.width * p.resolution_m) * inv,
        (this._diagData.floorY + 0.015) * inv,
        (p.origin_z + 0.5 * p.height * p.resolution_m) * inv
      );
      this.diagGroup.add(plane);
    }

    if (this.diagFlags.floorPlane) {
      const planeGrid = new THREE.GridHelper(40 * inv, 40, 0x5dd39e, 0x1d4034);
      planeGrid.position.y = this._diagData.floorY * inv;
      this.diagGroup.add(planeGrid);
    }

    if (this.diagFlags.axes) {
      const axes = new THREE.AxesHelper(2.0 * inv);
      axes.position.set(0, 0.02 * inv, 0);
      this.diagGroup.add(axes);
      // 1-metre scale reference bar along +X at y=floorY
      const bar = new THREE.Mesh(
        new THREE.BoxGeometry(1.0 * inv, 0.04 * inv, 0.06 * inv),
        new THREE.MeshBasicMaterial({ color: 0xffb000 })
      );
      bar.position.set(0.5 * inv, (this._diagData.floorY + 0.02) * inv, 0);
      this.diagGroup.add(bar);
    }

    if (this.diagFlags.waypoints && this._lastRouteWaypoints) {
      const wpGeo = new THREE.SphereGeometry(0.08 * inv, 10, 8);
      const wpMat = new THREE.MeshBasicMaterial({ color: 0x38bdf8 });
      for (const wp of this._lastRouteWaypoints) {
        const m = new THREE.Mesh(wpGeo.clone(), wpMat.clone());
        const v = this.coords.toVisual(wp);
        m.position.set(v.x, v.y + 0.09 * inv, v.z);
        this.diagGroup.add(m);
      }
      wpGeo.dispose();
      wpMat.dispose();
    }
  }

  updateFrame(dt, viewportW, viewportH) {
    this._animT += dt;
    if (this._destBeacon) {
      this._destBeacon.rotation.y += dt * 1.8;
      this._destBeacon.position.y =
        this._destBeacon.userData.baseY + Math.sin(this._animT * 3.2) * (0.04 / this.coords.scaleFactor);
    }

    if (!this.labelsVisible || !this._labelNodes.size) return;
    const proj = new THREE.Vector3();
    for (const [, entry] of this._labelNodes) {
      proj.copy(entry.worldPos).project(this.camera);
      if (proj.z > 1 || proj.z < -1 || Math.abs(proj.x) > 1.08 || Math.abs(proj.y) > 1.08) {
        entry.el.style.display = "none";
        continue;
      }
      const sx = (proj.x * 0.5 + 0.5) * viewportW;
      const sy = (-proj.y * 0.5 + 0.5) * viewportH;
      entry.el.style.display = "inline-flex";
      entry.el.style.transform = `translate3d(${sx.toFixed(1)}px, ${sy.toFixed(1)}px, 0) translate(-50%, -100%)`;
    }
  }
}
