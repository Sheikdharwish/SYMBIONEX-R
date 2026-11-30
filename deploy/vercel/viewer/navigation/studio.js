/**
 * SYMBIONEX-R Spatial Intelligence & Navigation Studio Controller.
 * Integrates seamlessly on top of the existing Three.js + Spark reconstruction viewer.
 */
import * as THREE from "three";
import { SpatialCoords } from "./coords.js";
import { NavigationEngine } from "./nav-engine.js";
import { POI_CATEGORIES, PoiSearchIndex } from "./poi-search.js";
import { SpatialOverlays } from "./overlays.js";
import { MapStudioController } from "./fullmap.js";

const $ = (id) => document.getElementById(id);

function escapeHtml(s) {
  return String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function pointToSegmentDistXZ(px, pz, ax, az, bx, bz) {
  const vx = bx - ax;
  const vz = bz - az;
  const wx = px - ax;
  const wz = pz - az;
  const len2 = vx * vx + vz * vz;
  if (len2 < 1e-8) return Math.hypot(px - ax, pz - az);
  const t = Math.max(0, Math.min(1, (wx * vx + wz * vz) / len2));
  return Math.hypot(px - (ax + t * vx), pz - (az + t * vz));
}

export class SymbionexStudio {
  constructor({ scene, camera, renderer, orbit, fly, sceneId, getPickRoot, setHint }) {
    this.scene = scene;
    this.camera = camera;
    this.renderer = renderer;
    this.orbit = orbit;
    this.fly = fly;
    this.sceneId = sceneId;
    this.getPickRoot = getPickRoot;
    this.setHint = setHint;

    this.coords = new SpatialCoords(1.0);
    this.nav = new NavigationEngine();
    this.searchIndex = new PoiSearchIndex([]);

    this.bundle = null;
    this.pois = [];
    this.selectedPoi = null;
    this.editingPoiId = null;
    this.editPoisMode = false;
    this.pickMode = null; // null | "poi_anchor" | "poi_approach" | "measure_a" | "measure_b" | "ar_marker"

    this.draftAnchor = null;
    this.draftApproach = null;
    this.measureA = null;
    this.measureB = null;
    this.arMarkers = [];

    this.mode = "orbit"; // orbit | explore | walk | map
    this.walkEyeHeight = 1.6;
    this.walkSpeed = 1.4;
    this.walkFootMetric = null;
    this.walkPolyRef = 0;

    this.activeRoute = null; // { waypoints, distanceM, estimatedTimeS, instructions, destinationName, destinationPoint, totalInitialM }
    this.guidedFollow = false;
    this.guidedSegmentIdx = 0;
    this.guidedSegmentT = 0;
    this._lastRerouteAt = 0;
    this._lastDistRefreshPos = null;

    this.raycaster = new THREE.Raycaster();
    this._walkLookDragging = false;
    this._walkLastPtr = { x: 0, y: 0 };
    this._walkYaw = 0;
    this._walkPitch = 0;

    // FPS & performance tracking
    this._fpsFrames = 0;
    this._fpsTimer = 0;
    this.currentFps = 0;

    this.overlays = new SpatialOverlays(
      scene,
      camera,
      this.coords,
      $("poiLabelsLayer"),
      (poi) => this.selectPoi(poi, { openNavigate: true })
    );

    this.maps = new MapStudioController({
      miniCanvas: $("minimapCanvas"),
      fullCanvas: $("fullmapCanvas"),
      miniWidget: $("minimapWidget"),
      fullOverlay: $("fullmapOverlay"),
      onSelectPoi: (poi) => this.selectPoi(poi, { openNavigate: true, autoRoute: true }),
      onClickMapWorld: (wx, wz) => this._handleMapClick(wx, wz),
      onExitFullMap: () => this.setMode("orbit"),
    });

    this._worker = null;
    this._searchActiveIdx = -1;
    this._bindUI();
    this._bindCanvasInteractions();
  }

  async init() {
    this._populateCategories();
    if (!this.sceneId) {
      this._setNavBanner("warn", "Scene opened directly without a scene ID; live navigation assets require ?scene=<id>.");
      return;
    }
    $("scenePill").textContent = this.sceneId;
    const forceStatic = new URLSearchParams(location.search).get("static") === "1";
    try {
      if (!forceStatic) {
        const resp = await fetch(`/api/scenes/${encodeURIComponent(this.sceneId)}/navigation?auto=1`, { cache: "no-store" });
        if (resp.ok) {
          const bundle = await resp.json();
          await this.applyBundle(bundle);
          return;
        }
      }
      await this._initStaticBundle();
    } catch (err) {
      try {
        await this._initStaticBundle();
      } catch (staticErr) {
        this._setNavBanner("error", `Navigation metadata error: ${err.message}`);
      }
    }
  }

  async _initStaticBundle() {
    this.staticMode = true;
    const base = this.sceneId === "example:creatine-jar"
      ? "/examples/creatine-jar"
      : `/projects/${encodeURIComponent(this.sceneId)}`;
    const fetchJson = async (url, fallback = null) => {
      try {
        const r = await fetch(url, { cache: "no-store" });
        return r.ok ? await r.json() : fallback;
      } catch {
        return fallback;
      }
    };
    const metadata = await fetchJson(`${base}/navigation/navigation_metadata.json`, null);
    const poisFile = await fetchJson(`${base}/navigation/pois.json`, { pois: [] });
    const obstacles = await fetchJson(`${base}/navigation/obstacles.json`, null);
    const floorRegions = await fetchJson(`${base}/navigation/floor_regions.json`, null);
    const calibration = await fetchJson(`${base}/navigation/scale_calibration.json`, { factor: 1.0 });

    const localKey = `symbionex_pois_${this.sceneId}`;
    let pois = poisFile?.pois || [];
    let usingBrowserPois = false;
    try {
      const saved = localStorage.getItem(localKey);
      if (saved) {
        pois = JSON.parse(saved);
        usingBrowserPois = true;
      }
    } catch {}
    const arMarkersFile = await fetchJson(`${base}/navigation/ar_markers.json`, { markers: [] });
    this.arMarkers = arMarkersFile?.markers || [];
    this._renderArMarkersList();

    await this.applyBundle({
      scene_id: this.sceneId,
      has_model_obj: true,
      has_splat: Boolean(metadata?.has_splat),
      navigation_ready: Boolean(metadata && metadata.status === "ready"),
      static_mode: true,
      using_browser_pois: usingBrowserPois,
      metadata,
      pois,
      obstacles,
      floor_regions: floorRegions,
      calibration,
      urls: {
        navmesh_url: `${base}/navigation/navmesh.bin`,
        floor_map_url: `${base}/navigation/floor_map.png`,
        occupancy_grid_url: `${base}/navigation/occupancy_grid.json`,
      },
    });
    this._configureStaticUi();
  }

  _configureStaticUi() {
    if (!this.staticMode) return;
    const setLocalOnly = (id, title) => {
      const el = $(id);
      if (!el) return;
      el.disabled = true;
      el.title = title;
      el.style.opacity = "0.52";
    };
    setLocalOnly("btnRebuildNav", "Server NavMesh rebuild requires Local Python Studio (use Worker Build beside it to rebuild directly in browser WASM).");
    setLocalOnly("btnPickArMarker", "Permanent AR marker registration writes to disk in Local Python Studio.");
    if ($("btnExportNavZip")) {
      $("btnExportNavZip").textContent = "Export POIs (.json)";
      $("btnExportNavZip").title = "Exports scene POIs as JSON in browser static mode.";
    }
    if ($("calMeasuredStatus")) {
      $("calMeasuredStatus").textContent = "Public static mode: calibration adjustments apply to your browser session only (permanent save requires Local Studio).";
    }
  }

  async applyBundle(bundle) {
    this.bundle = bundle;
    const calFactor = bundle.calibration?.factor || 1.0;
    this.coords.setScaleFactor(calFactor);
    this.coords.setMapProjection(bundle.metadata?.map?.projection || null);

    this.pois = Array.isArray(bundle.pois) ? bundle.pois : [];
    this.searchIndex.update(this.pois);

    // Populate settings inputs from metadata
    const p = bundle.metadata?.params;
    if (p) {
      $("cfgRadius").value = p.agent_radius_m ?? 0.22;
      $("cfgHeight").value = p.agent_height_m ?? 1.65;
      $("cfgClimb").value = p.max_climb_m ?? 0.20;
      $("cfgSlope").value = p.max_slope_deg ?? 35;
      $("cfgCell").value = p.cell_size_m ?? 0.05;
    }
    $("cfgScaleVal").textContent = `${calFactor.toFixed(4)}x`;

    if (bundle.navigation_ready && bundle.urls?.navmesh_url) {
      await this.nav.loadFromUrl(bundle.urls.navmesh_url);
      let occData = null;
      if (bundle.urls.occupancy_grid_url) {
        try {
          occData = await (await fetch(bundle.urls.occupancy_grid_url, { cache: "no-store" })).json();
        } catch {}
      }
      this.overlays.setDiagnosticsData({
        navMesh: this.nav.navMesh,
        obstacles: bundle.obstacles,
        occupancy: occData,
        floorY: bundle.metadata?.floor?.floor_y ?? 0,
      });
      this.maps.setMapAssets(bundle.urls.floor_map_url, bundle.metadata?.map?.projection);

      const warns = [...(bundle.metadata?.warnings || [])];
      if (this.staticMode) {
        const poiNote = bundle.using_browser_pois
          ? "Showing visitor-modified POIs (browser localStorage; shared published POIs unchanged)."
          : "Public browser WASM mode · Published POIs loaded; edits stay in browser localStorage.";
        this._setNavBanner("ok", `NavMesh ready · ${bundle.metadata.navmesh.walkable_area_m2} m² walkable · ${poiNote}`);
      } else if (warns.length) {
        this._setNavBanner("warn", warns.join(" "));
      } else {
        this._setNavBanner("ok", `NavMesh ready · ${bundle.metadata.navmesh.walkable_area_m2} m² walkable (${bundle.metadata.navmesh.walkable_polys} polys).`);
      }
    } else if (!bundle.has_model_obj) {
      this._setNavBanner("warn", "Accurate structural navigation requires a geometry source (model.obj). Use 'Convert to Mesh' in the main workspace.");
    } else if (this.staticMode) {
      this._setNavBanner("warn", "No prebuilt NavMesh for this capture — 3D Orbit/Explore inspection active (or click Worker Build in Settings).");
    } else {
      this._setNavBanner("warn", "Navigation mesh not generated yet. Click 'Rebuild NavMesh' in Settings.");
    }

    this.overlays.setPois(this.pois, this.selectedPoi?.id || null);
    this.renderPoiList();
    this._updateArInfo();
    this._updateDiagnosticsTelemetry();

    const qs = new URLSearchParams(location.search);
    const reqPoi = qs.get("poi");
    if (reqPoi && this.pois.length) {
      const targetPoi = this.pois.find((p) => p.id === reqPoi || p.name === reqPoi);
      if (targetPoi) {
        if (this.nav.isReady()) this.navigateToPoi(targetPoi);
        else this.selectPoi(targetPoi, { openNavigate: true });
      }
    }
    const reqMode = qs.get("mode");
    if (reqMode && ["orbit", "explore", "walk", "map"].includes(reqMode)) {
      this.setMode(reqMode);
    }
  }

  _setNavBanner(kind, msg) {
    const el = $("navStatusBanner");
    el.className = kind === "error" ? "error-banner" : kind === "ok" ? "ok-banner" : "warn-banner";
    el.textContent = msg;
    el.style.display = msg ? "block" : "none";
  }

  _populateCategories() {
    const sel = $("poiCatInput");
    const filter = $("poiCatFilter");
    sel.innerHTML = POI_CATEGORIES.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
    filter.innerHTML = `<option value="All">All Categories</option>` +
      POI_CATEGORIES.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
  }

  _bindUI() {
    // Mode buttons
    $("modeOrbit").onclick = () => this.setMode("orbit");
    $("modeExplore").onclick = () => this.setMode("explore");
    $("modeWalk").onclick = () => this.setMode("walk");
    $("modeMap").onclick = () => this.setMode("map");
    $("btnExitFullMap").onclick = () => this.setMode("orbit");

    // Drawer tabs
    $("tabPois").onclick = () => this.toggleDrawer("leftDrawer", "tabPois");
    $("tabNavigate").onclick = () => this.toggleDrawer("rightDrawer", "tabNavigate");
    $("tabAr").onclick = () => this.toggleDrawer("arDrawer", "tabAr");
    $("tabSettings").onclick = () => this.toggleDrawer("settingsDrawer", "tabSettings");

    document.querySelectorAll("[data-close-drawer]").forEach((btn) => {
      btn.onclick = () => {
        const id = btn.getAttribute("data-close-drawer");
        $(id).classList.remove("open");
        this._syncDrawerTabs();
      };
    });

    // Search & POI controls
    $("poiSearchInput").oninput = () => {
      this._searchActiveIdx = -1;
      this.renderPoiList();
    };
    $("poiSearchInput").onkeydown = (e) => this._handleSearchKeydown(e);
    $("poiCatFilter").onchange = () => {
      this._searchActiveIdx = -1;
      this.renderPoiList();
    };
    $("btnToggleEditPois").onclick = () => {
      this.editPoisMode = !this.editPoisMode;
      $("btnToggleEditPois").setAttribute("aria-pressed", String(this.editPoisMode));
      if (!this.editPoisMode) this.cancelPick();
      this.renderPoiList();
    };
    $("btnAddPoi").onclick = () => {
      this.editingPoiId = null;
      this.draftAnchor = null;
      this.draftApproach = null;
      $("poiFormTitle").textContent = "New Point of Interest";
      $("poiNameInput").value = "";
      $("poiDescInput").value = "";
      $("poiAliasInput").value = "";
      $("poiCatInput").value = "Custom";
      $("poiFormCard").style.display = "flex";
      this.startPick("poi_anchor", "Click a real object or surface in the 3D scene to place the POI marker.");
    };
    $("btnPickAnchor").onclick = () => this.startPick("poi_anchor", "Click the 3D object/location for this POI anchor.");
    $("btnPickApproach").onclick = () => this.startPick("poi_approach", "Click on the walkable floor to set the pedestrian approach point.");
    $("btnSavePoi").onclick = () => this.savePoiForm();
    $("btnCancelPoiForm").onclick = () => {
      $("poiFormCard").style.display = "none";
      this.overlays.setDraftMarker(null);
      this.cancelPick();
    };
    $("btnShowLabels").onclick = () => {
      const next = !this.overlays.labelsVisible;
      this.overlays.setLabelsVisible(next);
      $("btnShowLabels").setAttribute("aria-pressed", String(next));
    };
    $("btnExportPois").onclick = () => this.exportPois();
    $("btnImportPois").onclick = () => $("importPoisFile").click();
    $("importPoisFile").onchange = (e) => this.importPoisFile(e.target.files?.[0]);

    // Pick banner cancel
    $("btnCancelPick").onclick = () => this.cancelPick();

    // Navigation right drawer controls
    $("btnStartNav").onclick = () => this.startNavigationToSelected();
    $("btnRecalcRoute").onclick = () => this.recalculateActiveRoute();
    $("btnClearRoute").onclick = () => this.clearRoute();
    $("btnFollowRoute").onclick = () => this.toggleGuidedFollow();
    $("btnToggleRouteVis").onclick = () => {
      const next = !this.overlays.routeVisible;
      this.overlays.setRouteVisible(next);
      $("btnToggleRouteVis").setAttribute("aria-pressed", String(next));
    };

    // Minimap controls
    $("miniZoomIn").onclick = () => this.maps.miniMap.zoomBy(1.25);
    $("miniZoomOut").onclick = () => this.maps.miniMap.zoomBy(0.8);
    $("miniRecenter").onclick = () => this.maps.miniMap.recenterOnUser();
    $("miniHeading").onclick = () => {
      const next = !this.maps.miniMap.headingUp;
      this.maps.miniMap.setHeadingUp(next);
      $("miniHeading").setAttribute("aria-pressed", String(next));
      $("miniHeading").textContent = next ? "H" : "N";
    };
    $("miniExpand").onclick = () => this.setMode("map");
    $("miniCollapse").onclick = () => {
      this.maps.toggleCollapse();
      $("miniCollapse").textContent = this.maps.isCollapsed ? "+" : "–";
    };

    // Full map controls
    $("fullZoomIn").onclick = () => this.maps.fullMap.zoomBy(1.25);
    $("fullZoomOut").onclick = () => this.maps.fullMap.zoomBy(0.8);
    $("fullFit").onclick = () => this.maps.fullMap.fitView();
    $("fullRecenter").onclick = () => this.maps.fullMap.recenterOnUser();

    // Settings & Diagnostics
    $("btnRebuildNav").onclick = () => this.rebuildNavMeshServer();
    $("btnRebuildWorker").onclick = () => this.rebuildNavMeshWorker();
    $("walkSpeedInput").onchange = () => {
      this.walkSpeed = Math.max(0.4, Math.min(4.0, parseFloat($("walkSpeedInput").value) || 1.4));
    };
    $("eyeHeightInput").onchange = () => {
      this.walkEyeHeight = Math.max(1.0, Math.min(2.2, parseFloat($("eyeHeightInput").value) || 1.6));
      if (this.mode === "walk" && this.walkFootMetric) {
        const vis = this.coords.toVisual({ ...this.walkFootMetric, y: this.walkFootMetric.y + this.walkEyeHeight });
        this.camera.position.set(vis.x, vis.y, vis.z);
      }
    };

    // Scale Calibration
    $("btnMeasureScale").onclick = () => {
      this.measureA = null;
      this.measureB = null;
      $("calMeasuredStatus").textContent = "Pick Point A on the 3D scene…";
      this.startPick("measure_a", "Scale Calibration: Click Point A in the 3D scene.");
    };
    $("btnApplyScale").onclick = () => this.applyScaleCalibration();
    $("btnResetScale").onclick = () => this.resetScaleCalibration();

    // Developer diagnostics toggles (all hidden by default)
    $("diagNavMesh").onchange = (e) => this.overlays.setDiagnosticFlag("navmesh", e.target.checked);
    $("diagObstacles").onchange = (e) => this.overlays.setDiagnosticFlag("obstacles", e.target.checked);
    $("diagOccupancy").onchange = (e) => this.overlays.setDiagnosticFlag("occupancy", e.target.checked);
    $("diagFloor").onchange = (e) => this.overlays.setDiagnosticFlag("floorPlane", e.target.checked);
    $("diagAxes").onchange = (e) => this.overlays.setDiagnosticFlag("axes", e.target.checked);
    $("diagWaypoints").onchange = (e) => this.overlays.setDiagnosticFlag("waypoints", e.target.checked);

    // Export navigation zip (local) or POIs JSON (static)
    $("btnExportNavZip").onclick = () => {
      if (!this.sceneId) return;
      if (this.staticMode) {
        this.exportPois();
        return;
      }
      window.open(`/api/scenes/${encodeURIComponent(this.sceneId)}/navigation/export.zip`, "_blank");
    };

    // AR Marker Registration
    $("btnPickArMarker").onclick = () => {
      if (this.staticMode) {
        this._setNavBanner("warn", "AR marker disk registration is available in Local Studio.");
        return;
      }
      this.startPick("ar_marker", "Click a physical wall/surface location for the AR reference marker.");
    };
    $("btnOpenMobileAr").onclick = () => {
      if (this.sceneId) window.open(`/viewer/ar.html?scene=${encodeURIComponent(this.sceneId)}${this.staticMode ? "&static=1" : ""}`, "_blank");
    };
  }

  toggleDrawer(drawerId, tabId) {
    const el = $(drawerId);
    const willOpen = !el.classList.contains("open");
    // Close competing drawers on the same side
    if (drawerId === "leftDrawer") {
      el.classList.toggle("open", willOpen);
    } else {
      ["rightDrawer", "arDrawer", "settingsDrawer"].forEach((id) => {
        $(id).classList.toggle("open", id === drawerId ? willOpen : false);
      });
    }
    this._syncDrawerTabs();
    if (drawerId === "leftDrawer" && willOpen) {
      this.renderPoiList();
      $("poiSearchInput").focus();
    }
  }

  _syncDrawerTabs() {
    $("tabPois").setAttribute("aria-pressed", String($("leftDrawer").classList.contains("open")));
    const rOpen = $("rightDrawer").classList.contains("open");
    const aOpen = $("arDrawer").classList.contains("open");
    const sOpen = $("settingsDrawer").classList.contains("open");
    $("tabNavigate").setAttribute("aria-pressed", String(rOpen));
    $("tabAr").setAttribute("aria-pressed", String(aOpen));
    $("tabSettings").setAttribute("aria-pressed", String(sOpen));
    document.body.classList.toggle("right-drawer-open", rOpen || aOpen || sOpen);
  }

  setMode(nextMode) {
    if (nextMode === this.mode && nextMode !== "map") return;
    if (this.fly.isLocked) this.fly.unlock();
    this.guidedFollow = false;
    $("btnFollowRoute").setAttribute("aria-pressed", "false");

    document.body.classList.remove("fly", "navwalk", "fullmap-open");
    this.maps.setFullScreen(nextMode === "map");
    if (nextMode === "map") document.body.classList.add("fullmap-open");

    if (nextMode === "orbit" || nextMode === "map") {
      this.orbit.enabled = nextMode === "orbit";
      this.mode = nextMode;
      this.setHint(nextMode === "map" ? "Indoor Map · click POI or walkable floor to navigate" : "drag: orbit · right-drag: pan · wheel: zoom");
    } else if (nextMode === "explore") {
      this.mode = "explore";
      this.orbit.enabled = false;
      this.fly.lock();
    } else if (nextMode === "walk") {
      if (!this.nav.isReady()) {
        this._setNavBanner("warn", "Walk Nav Mode requires a valid NavMesh.");
        $("rightDrawer").classList.add("open");
        this._syncDrawerTabs();
        return;
      }
      this.mode = "walk";
      this.orbit.enabled = false;
      document.body.classList.add("navwalk");
      this._snapCameraIntoWalkableFloor();
      this.setHint("Walk Nav: WASD/Arrows move · Drag or Click to look · Shift boost · collision-constrained");
    }

    $("modeOrbit").classList.toggle("active", this.mode === "orbit");
    $("modeExplore").classList.toggle("active", this.mode === "explore");
    $("modeWalk").classList.toggle("active", this.mode === "walk");
    $("modeMap").classList.toggle("active", this.mode === "map");
  }

  _defaultWalkableStartMetric() {
    const regions = (this.bundle?.floor_regions?.regions || []).filter((r) => r.walkable);
    regions.sort((a, b) => (b.area_m2 || 0) - (a.area_m2 || 0));
    const mainReg = regions[0] || null;
    const wt = this.nav.walkableTriangles;
    if (wt && wt[0]?.length >= 9 && wt[1]?.length >= 3) {
      const [pos, idx] = wt;
      let best = null;
      let bestDist = Infinity;
      const targetX = mainReg ? 0.5 * (mainReg.bounds_min[0] + mainReg.bounds_max[0]) : 0;
      const targetZ = mainReg ? 0.5 * (mainReg.bounds_min[2] + mainReg.bounds_max[2]) : 0;
      for (let t = 0; t + 2 < idx.length; t += 3) {
        const i0 = idx[t] * 3, i1 = idx[t + 1] * 3, i2 = idx[t + 2] * 3;
        const cx = (pos[i0] + pos[i1] + pos[i2]) / 3;
        const cy = (pos[i0 + 1] + pos[i1 + 1] + pos[i2 + 1]) / 3;
        const cz = (pos[i0 + 2] + pos[i1 + 2] + pos[i2 + 2]) / 3;
        if (mainReg) {
          if (cx < mainReg.bounds_min[0] - 0.1 || cx > mainReg.bounds_max[0] + 0.1 ||
              cz < mainReg.bounds_min[2] - 0.1 || cz > mainReg.bounds_max[2] + 0.1) continue;
        }
        const d = Math.hypot(cx - targetX, cz - targetZ);
        if (d < bestDist) {
          bestDist = d;
          best = { x: cx, y: cy, z: cz };
        }
      }
      if (best) return best;
    }
    if (mainReg) {
      return {
        x: 0.5 * (mainReg.bounds_min[0] + mainReg.bounds_max[0]),
        y: mainReg.median_y,
        z: 0.5 * (mainReg.bounds_min[2] + mainReg.bounds_max[2]),
      };
    }
    return { x: 0, y: this.bundle?.metadata?.floor?.floor_y ?? 0, z: 0 };
  }

  _snapCameraIntoWalkableFloor() {
    const camMetric = this.coords.toMetric(this.camera.position);
    const floorY = this.bundle?.metadata?.floor?.floor_y ?? 0;
    let snap = this.nav.findNearestWalkable({ x: camMetric.x, y: floorY, z: camMetric.z }, { x: 2.0, y: 2.0, z: 2.0 });
    if (!snap.success || !snap.nearestRef) {
      const seed = this._defaultWalkableStartMetric();
      snap = this.nav.findNearestWalkable(seed, { x: 2.0, y: 2.0, z: 2.0 });
    }
    if (snap && snap.success && snap.nearestRef) {
      this.walkPolyRef = snap.nearestRef;
      this.walkFootMetric = { ...snap.nearestPoint };
      const eyeVis = this.coords.toVisual({
        x: this.walkFootMetric.x,
        y: this.walkFootMetric.y + this.walkEyeHeight,
        z: this.walkFootMetric.z,
      });
      this.camera.position.set(eyeVis.x, eyeVis.y, eyeVis.z);
    }
    const euler = new THREE.Euler().setFromQuaternion(this.camera.quaternion, "YXZ");
    this._walkYaw = euler.y;
    this._walkPitch = Math.max(-1.1, Math.min(1.1, euler.x));
    this.camera.quaternion.setFromEuler(new THREE.Euler(this._walkPitch, this._walkYaw, 0, "YXZ"));
  }

  startPick(mode, bannerText) {
    this.pickMode = mode;
    document.body.classList.add("picking");
    $("pickBannerText").textContent = bannerText;
    $("pickBanner").classList.add("show");
  }

  cancelPick() {
    this.pickMode = null;
    document.body.classList.remove("picking");
    $("pickBanner").classList.remove("show");
  }

  _bindCanvasInteractions() {
    const dom = this.renderer.domElement;
    let downPos = null;

    dom.addEventListener("pointerdown", (e) => {
      downPos = { x: e.clientX, y: e.clientY };
      if (this.mode === "walk" && !this.pickMode && !this.fly.isLocked && e.button === 0) {
        this._walkLookDragging = true;
        this._walkLastPtr = { x: e.clientX, y: e.clientY };
      }
    });

    dom.addEventListener("pointermove", (e) => {
      if (this.mode === "walk" && this._walkLookDragging && !this.fly.isLocked) {
        const dx = e.clientX - this._walkLastPtr.x;
        const dy = e.clientY - this._walkLastPtr.y;
        this._walkLastPtr = { x: e.clientX, y: e.clientY };
        this._walkYaw -= dx * 0.004;
        this._walkPitch = Math.max(-1.25, Math.min(1.25, this._walkPitch - dy * 0.004));
        this.camera.quaternion.setFromEuler(new THREE.Euler(this._walkPitch, this._walkYaw, 0, "YXZ"));
      }
    });

    dom.addEventListener("pointerup", (e) => {
      this._walkLookDragging = false;
      if (!downPos) return;
      const moved = Math.hypot(e.clientX - downPos.x, e.clientY - downPos.y);
      downPos = null;
      if (moved > 5 || e.button !== 0) return;
      if (this.pickMode) {
        this._handle3DPick(e.clientX, e.clientY);
      }
    });
  }

  _raycastSceneMetric(clientX, clientY) {
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(
      ((clientX - rect.left) / rect.width) * 2 - 1,
      -((clientY - rect.top) / rect.height) * 2 + 1
    );
    this.raycaster.setFromCamera(ndc, this.camera);
    const pickRoot = this.getPickRoot();
    if (pickRoot) {
      const hits = this.raycaster.intersectObject(pickRoot, true);
      if (hits.length > 0) {
        return this.coords.toMetric(hits[0].point);
      }
    }
    // Fallback intersection against detected floor plane only if mesh raycast missed
    const floorYVis = (this.bundle?.metadata?.floor?.floor_y ?? 0) / this.coords.scaleFactor;
    const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), -floorYVis);
    const target = new THREE.Vector3();
    if (this.raycaster.ray.intersectPlane(plane, target)) {
      return this.coords.toMetric(target);
    }
    return null;
  }

  async _handle3DPick(clientX, clientY) {
    const hitMetric = this._raycastSceneMetric(clientX, clientY);
    if (!hitMetric) {
      this._setNavBanner("warn", "No 3D surface hit at cursor. Try clicking directly on the reconstructed room.");
      return;
    }

    const mode = this.pickMode;
    this.cancelPick();

    if (mode === "poi_anchor") {
      this.draftAnchor = [hitMetric.x, hitMetric.y, hitMetric.z];
      const floorY = this.bundle?.metadata?.floor?.floor_y ?? 0;
      const app = this.nav.isReady() ? this.nav.findApproachPoint(hitMetric, floorY) : null;
      this.draftApproach = app ? [app.point.x, app.point.y, app.point.z] : [hitMetric.x, floorY, hitMetric.z];
      this.overlays.setDraftMarker(this.draftAnchor, this.draftApproach);
      this._updateDraftLabels();
      $("leftDrawer").classList.add("open");
      this._syncDrawerTabs();
      $("poiNameInput").focus();
    } else if (mode === "poi_approach") {
      const snap = this.nav.isReady() ? this.nav.findNearestWalkable(hitMetric, { x: 2, y: 2, z: 2 }) : null;
      const pt = snap?.success ? snap.nearestPoint : hitMetric;
      this.draftApproach = [pt.x, pt.y, pt.z];
      this.overlays.setDraftMarker(this.draftAnchor, this.draftApproach);
      this._updateDraftLabels();
    } else if (mode === "measure_a") {
      this.measureA = hitMetric;
      $("calMeasuredStatus").textContent = `Point A set (${hitMetric.x.toFixed(2)}, ${hitMetric.y.toFixed(2)}, ${hitMetric.z.toFixed(2)}). Now pick Point B…`;
      this.startPick("measure_b", "Scale Calibration: Click Point B in the 3D scene.");
    } else if (mode === "measure_b") {
      this.measureB = hitMetric;
      const distMetric = Math.hypot(
        this.measureB.x - this.measureA.x,
        this.measureB.y - this.measureA.y,
        this.measureB.z - this.measureA.z
      );
      const rawDist = distMetric / this.coords.scaleFactor;
      $("calRawDist").value = rawDist.toFixed(4);
      $("calMeasuredStatus").textContent = `Measured raw distance = ${rawDist.toFixed(3)} units (${distMetric.toFixed(3)} m at current scale). Enter real metres & click Apply.`;
    } else if (mode === "ar_marker") {
      await this._saveArMarkerAt(hitMetric);
    }
  }

  _updateDraftLabels() {
    const fmt = (a) => (a ? `${a[0].toFixed(2)}, ${a[1].toFixed(2)}, ${a[2].toFixed(2)}` : "not set");
    $("poiAnchorReadout").textContent = fmt(this.draftAnchor);
    $("poiApproachReadout").textContent = fmt(this.draftApproach);
  }

  async savePoiForm() {
    const name = $("poiNameInput").value.trim();
    if (!name) {
      this._setNavBanner("error", "Enter a POI name before saving.");
      $("poiNameInput").focus();
      return;
    }
    if (!this.draftAnchor) {
      this._setNavBanner("error", "Click a location in the 3D scene to set the POI anchor.");
      return;
    }
    const camPos = this.coords.toMetricArray(this.camera.position);
    const camTarget = this.coords.toMetricArray(this.orbit.target);
    const payload = {
      name,
      description: $("poiDescInput").value.trim(),
      category: $("poiCatInput").value || "Custom",
      aliases: $("poiAliasInput").value.split(",").map((s) => s.trim()).filter(Boolean),
      anchor: this.draftAnchor,
      approach: this.draftApproach || this.draftAnchor,
      camera_view: { position: camPos, target: camTarget },
      floor_id: 0,
    };

    try {
      let savedPoi;
      if (this.staticMode) {
        const now = new Date().toISOString();
        if (this.editingPoiId) {
          this.pois = this.pois.map((p) => (p.id === this.editingPoiId ? { ...p, ...payload, id: p.id, updated_at: now } : p));
          savedPoi = this.pois.find((p) => p.id === this.editingPoiId);
        } else {
          savedPoi = { id: `poi_${Date.now().toString(36)}`, ...payload, created_at: now, updated_at: now };
          this.pois = [...this.pois, savedPoi];
        }
        try { localStorage.setItem(`symbionex_pois_${this.sceneId}`, JSON.stringify(this.pois)); } catch {}
      } else {
        const url = this.editingPoiId
          ? `/api/scenes/${encodeURIComponent(this.sceneId)}/pois/${encodeURIComponent(this.editingPoiId)}`
          : `/api/scenes/${encodeURIComponent(this.sceneId)}/pois`;
        const method = this.editingPoiId ? "PUT" : "POST";
        const resp = await fetch(url, {
          method,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Failed to save POI.");
        this.pois = data.pois || [];
        savedPoi = data.poi;
      }
      this.searchIndex.update(this.pois);
      this.overlays.setDraftMarker(null);
      $("poiFormCard").style.display = "none";
      this.editingPoiId = null;
      this.selectPoi(savedPoi, { openNavigate: false });
      this.overlays.setPois(this.pois, savedPoi?.id);
      this.renderPoiList();
      this._setNavBanner("ok", `Saved POI "${savedPoi.name}".`);
    } catch (err) {
      this._setNavBanner("error", err.message);
    }
  }

  editPoi(poi) {
    this.editingPoiId = poi.id;
    this.draftAnchor = [...poi.anchor];
    this.draftApproach = [...(poi.approach || poi.anchor)];
    $("poiFormTitle").textContent = `Edit POI: ${poi.name}`;
    $("poiNameInput").value = poi.name;
    $("poiDescInput").value = poi.description || "";
    $("poiCatInput").value = poi.category || "Custom";
    $("poiAliasInput").value = (poi.aliases || []).join(", ");
    $("poiFormCard").style.display = "flex";
    this._updateDraftLabels();
    this.overlays.setDraftMarker(this.draftAnchor, this.draftApproach);
  }

  async deletePoi(poi) {
    try {
      if (this.staticMode) {
        this.pois = this.pois.filter((p) => p.id !== poi.id);
        try { localStorage.setItem(`symbionex_pois_${this.sceneId}`, JSON.stringify(this.pois)); } catch {}
      } else {
        const resp = await fetch(`/api/scenes/${encodeURIComponent(this.sceneId)}/pois/${encodeURIComponent(poi.id)}`, {
          method: "DELETE",
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Delete failed.");
        this.pois = data.pois || [];
      }
      this.searchIndex.update(this.pois);
      if (this.selectedPoi?.id === poi.id) {
        this.selectedPoi = null;
        this.clearRoute();
      }
      this.overlays.setPois(this.pois, this.selectedPoi?.id || null);
      this.renderPoiList();
    } catch (err) {
      this._setNavBanner("error", err.message);
    }
  }

  viewPoi(poi) {
    this.selectPoi(poi, { openNavigate: false });
    if (this.mode === "walk" || this.mode === "explore") this.setMode("orbit");
    if (poi.camera_view?.position && poi.camera_view?.target) {
      const p = this.coords.toVisual(poi.camera_view.position);
      const t = this.coords.toVisual(poi.camera_view.target);
      this.camera.position.set(p.x, p.y, p.z);
      this.orbit.target.set(t.x, t.y, t.z);
      this.orbit.update();
      return;
    }
    const a = this.coords.toVisual(poi.anchor);
    const app = this.coords.toVisual(poi.approach || poi.anchor);
    const dir = new THREE.Vector3(app.x - a.x, 0, app.z - a.z);
    if (dir.lengthSq() < 0.01) dir.set(0.8, 0, 0.8);
    dir.normalize();
    this.camera.position.set(a.x + dir.x * 1.8, a.y + 1.2, a.z + dir.z * 1.8);
    this.orbit.target.set(a.x, a.y, a.z);
    this.orbit.update();
  }

  selectPoi(poi, { openNavigate = true, autoRoute = false } = {}) {
    this.selectedPoi = poi;
    this.overlays.setSelectedPoi(poi?.id || null);
    if (poi) {
      $("navDestTitle").textContent = poi.name;
      $("navDestMeta").textContent = `${poi.category}${poi.description ? " · " + poi.description : ""}`;
    } else {
      $("navDestTitle").textContent = "No destination selected";
      $("navDestMeta").textContent = "Select a POI or click a walkable spot on the map.";
    }
    if (openNavigate) {
      $("rightDrawer").classList.add("open");
      this._syncDrawerTabs();
    }
    this.renderPoiList();
    if (autoRoute && poi) {
      this.navigateToPoi(poi);
    }
  }

  renderPoiList() {
    const q = $("poiSearchInput").value;
    const cat = $("poiCatFilter").value || "All";
    const results = this.searchIndex.search(q, cat);
    const container = $("poiList");
    container.innerHTML = "";
    $("poiCountBadge").textContent = `${results.length}/${this.pois.length}`;

    if (!this.pois.length) {
      container.innerHTML = `<div class="poi-item-desc">No POIs labeled for this scene yet. Click <b>+ Add POI</b> and select any reconstructed object or doorway.</div>`;
      return;
    }
    if (!results.length) {
      container.innerHTML = `<div class="poi-item-desc">No matching POIs for "${escapeHtml(q)}".</div>`;
      return;
    }

    const startMetric = this._currentUserMetricPose();

    results.forEach((poi, idx) => {
      const item = document.createElement("div");
      const isSelected = this.selectedPoi?.id === poi.id;
      const isKbActive = idx === this._searchActiveIdx;
      item.className = "poi-item" + (isSelected || isKbActive ? " selected" : "");

      let distLabel = "--";
      if (this.nav.isReady() && startMetric) {
        const app = poi.approach || poi.anchor;
        const d = this.nav.measureRouteDistance(startMetric, { x: app[0], y: app[1], z: app[2] });
        if (d !== null) distLabel = `${d.toFixed(1)} m`;
      }

      item.innerHTML = `
        <div class="poi-item-top">
          <span class="poi-item-name">${escapeHtml(poi.name)}</span>
          <span class="poi-badge">${escapeHtml(poi.category)}</span>
        </div>
        ${poi.description ? `<div class="poi-item-desc">${escapeHtml(poi.description)}</div>` : ""}
        <div class="poi-item-actions">
          <button type="button" class="sm primary act-nav">Navigate</button>
          <button type="button" class="sm act-view">View</button>
          ${this.editPoisMode ? `<button type="button" class="sm act-edit">Edit</button><button type="button" class="sm danger act-del">Del</button>` : ""}
          <span class="poi-dist">${distLabel}</span>
        </div>
      `;

      item.onclick = () => this.selectPoi(poi, { openNavigate: true });
      item.querySelector(".act-nav").onclick = (e) => { e.stopPropagation(); this.navigateToPoi(poi); };
      item.querySelector(".act-view").onclick = (e) => { e.stopPropagation(); this.viewPoi(poi); };
      if (this.editPoisMode) {
        item.querySelector(".act-edit").onclick = (e) => { e.stopPropagation(); this.editPoi(poi); };
        item.querySelector(".act-del").onclick = (e) => { e.stopPropagation(); this.deletePoi(poi); };
      }
      container.appendChild(item);
    });
    this._updateDiagnosticsTelemetry();
  }

  _handleSearchKeydown(e) {
    const items = $("poiList").querySelectorAll(".poi-item");
    if (!items.length) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      this._searchActiveIdx = Math.min(items.length - 1, this._searchActiveIdx + 1);
      this.renderPoiList();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      this._searchActiveIdx = Math.max(0, this._searchActiveIdx - 1);
      this.renderPoiList();
    } else if (e.key === "Enter" && this._searchActiveIdx >= 0) {
      e.preventDefault();
      const q = $("poiSearchInput").value;
      const cat = $("poiCatFilter").value || "All";
      const list = this.searchIndex.search(q, cat);
      if (list[this._searchActiveIdx]) {
        this.navigateToPoi(list[this._searchActiveIdx]);
      }
    }
  }

  _currentUserMetricPose() {
    if (this.mode === "walk" && this.walkFootMetric) {
      return { ...this.walkFootMetric };
    }
    const camMetric = this.coords.toMetric(this.camera.position);
    const floorY = this.bundle?.metadata?.floor?.floor_y ?? 0;
    return { x: camMetric.x, y: floorY, z: camMetric.z };
  }

  startNavigationToSelected() {
    if (!this.selectedPoi) {
      this._setNavBanner("warn", "Select a POI destination from the POIs panel or indoor map first.");
      return;
    }
    this.navigateToPoi(this.selectedPoi);
  }

  navigateToPoi(poi) {
    this.selectPoi(poi, { openNavigate: true });
    const app = poi.approach || poi.anchor;
    this.navigateToMetricPoint({ x: app[0], y: app[1], z: app[2] }, poi.name);
  }

  navigateToMetricPoint(destMetric, label = "Selected Point") {
    if (!this.nav.isReady()) {
      this._setNavBanner("error", "Cannot calculate route: NavMesh is not loaded.");
      return;
    }

    let startMetric = this._currentUserMetricPose();
    const startSnap = this.nav.findNearestWalkable(startMetric, { x: 1.8, y: 2.2, z: 1.8 });
    if (!startSnap.success) {
      startMetric = this._defaultWalkableStartMetric();
    }

    let res = this.nav.computeRoute(startMetric, destMetric, label, this.walkSpeed);
    if (!res.success && this.mode !== "walk") {
      // Orbit/overview cameras near a wall or disconnected sliver should retry from primary floor
      const fallbackStart = this._defaultWalkableStartMetric();
      if (fallbackStart) {
        res = this.nav.computeRoute(fallbackStart, destMetric, label, this.walkSpeed);
      }
    }
    if (!res.success) {
      this.clearRoute(false);
      this._setNavBanner("error", res.error);
      $("navNextText").textContent = "No walkable route found";
      $("navNextSub").textContent = res.reason || "";
      return;
    }

    this.activeRoute = {
      ...res,
      destinationName: label,
      destinationPoint: destMetric,
      totalInitialM: Math.max(0.01, res.distanceM),
      arrived: false,
    };
    this.guidedSegmentIdx = 0;
    this.guidedSegmentT = 0;

    this.overlays.renderRoute(res.waypoints, label);
    this._setNavBanner("ok", `Route calculated (${res.distanceM.toFixed(1)} m · ${res.waypoints.length} waypoints · ${res.latencyMs.toFixed(1)} ms).`);
    this._renderGuidanceHUD();
    this._updateDiagnosticsTelemetry();
  }

  recalculateActiveRoute() {
    if (!this.activeRoute) return;
    this.navigateToMetricPoint(this.activeRoute.destinationPoint, this.activeRoute.destinationName);
  }

  clearRoute(resetBanner = true) {
    this.activeRoute = null;
    this.guidedFollow = false;
    $("btnFollowRoute").setAttribute("aria-pressed", "false");
    this.overlays.clearRoute();
    if (resetBanner) this._setNavBanner("", "");
    $("navNextText").textContent = "Ready to navigate";
    $("navNextSub").textContent = "Pick any POI or click the map.";
    $("navRemainDist").textContent = "--";
    $("navEta").textContent = "--";
    $("navProgressPct").textContent = "0%";
    $("navProgressBar").style.width = "0%";
    $("navStepsList").innerHTML = "";
  }

  toggleGuidedFollow() {
    if (!this.activeRoute || !this.activeRoute.waypoints?.length) {
      this._setNavBanner("warn", "Calculate a route before starting Guided Route walkthrough.");
      return;
    }
    this.guidedFollow = !this.guidedFollow;
    $("btnFollowRoute").setAttribute("aria-pressed", String(this.guidedFollow));
    if (this.guidedFollow) {
      if (this.mode !== "walk") this.setMode("walk");
      const st = this.activeRoute.waypoints[0];
      const snap = this.nav.findNearestWalkable(st, { x: 1.0, y: 1.5, z: 1.0 });
      if (snap.success) {
        this.walkPolyRef = snap.nearestRef;
        this.walkFootMetric = { ...snap.nearestPoint };
      }
      this.guidedSegmentIdx = 0;
      this.guidedSegmentT = 0;
    }
  }

  _handleMapClick(wx, wz) {
    if (!this.nav.isReady()) return;
    const floorY = this.bundle?.metadata?.floor?.floor_y ?? 0;
    const snap = this.nav.findNearestWalkable({ x: wx, y: floorY, z: wz }, { x: 1.0, y: 2.0, z: 1.0 });
    if (!snap.success) {
      this._setNavBanner("warn", "Clicked map location is outside walkable NavMesh.");
      return;
    }
    this.selectedPoi = null;
    $("navDestTitle").textContent = `Map Target (${snap.nearestPoint.x.toFixed(1)}, ${snap.nearestPoint.z.toFixed(1)})`;
    $("navDestMeta").textContent = "Walkable floor point selected from 2D indoor map";
    this.navigateToMetricPoint(snap.nearestPoint, "Map Destination");
  }

  _renderGuidanceHUD() {
    const r = this.activeRoute;
    if (!r) return;
    const pose = this._currentUserMetricPose();

    // Compute remaining distance along active waypoints from closest segment
    let bestSeg = 0;
    let bestDist = Infinity;
    for (let i = 0; i < r.waypoints.length - 1; i++) {
      const a = r.waypoints[i];
      const b = r.waypoints[i + 1];
      const d = pointToSegmentDistXZ(pose.x, pose.z, a.x, a.z, b.x, b.z);
      if (d < bestDist) {
        bestDist = d;
        bestSeg = i;
      }
    }

    // Off-route automatic rerouting when in Walk Nav mode
    if (this.mode === "walk" && !this.guidedFollow && bestDist > 1.35 && performance.now() - this._lastRerouteAt > 1200) {
      this._lastRerouteAt = performance.now();
      this.recalculateActiveRoute();
      return;
    }

    const nextPt = r.waypoints[Math.min(bestSeg + 1, r.waypoints.length - 1)];
    let remainM = Math.hypot(nextPt.x - pose.x, nextPt.z - pose.z);
    for (let i = bestSeg + 1; i < r.waypoints.length - 1; i++) {
      const a = r.waypoints[i];
      const b = r.waypoints[i + 1];
      remainM += Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z);
    }

    const endPt = r.waypoints[r.waypoints.length - 1];
    const directToEnd = Math.hypot(endPt.x - pose.x, endPt.z - pose.z);
    const sameFloor = Math.abs(endPt.y - pose.y) <= 0.75;
    if (this.mode === "walk" && sameFloor && directToEnd <= 0.85 && bestSeg >= r.waypoints.length - 2) {
      r.arrived = true;
      remainM = 0;
      this.guidedFollow = false;
      $("btnFollowRoute").setAttribute("aria-pressed", "false");
    }

    const pct = r.arrived ? 100 : Math.max(0, Math.min(100, (1 - remainM / r.totalInitialM) * 100));
    const etaS = remainM / Math.max(0.3, this.walkSpeed);

    const activeStep = r.arrived
      ? r.instructions[r.instructions.length - 1]
      : r.instructions[Math.min(bestSeg, r.instructions.length - 1)];

    $("navNextText").textContent = r.arrived ? `Arrived at ${r.destinationName}` : (activeStep?.text || "Continue");
    $("navNextSub").textContent = r.arrived
      ? "Destination reached on connected floor"
      : `Next waypoint in ${Math.hypot(nextPt.x - pose.x, nextPt.z - pose.z).toFixed(1)} m`;
    $("navRemainDist").textContent = `${remainM.toFixed(1)} m`;
    $("navEta").textContent = etaS < 60 ? `${Math.ceil(etaS)}s` : `${Math.floor(etaS / 60)}m ${Math.ceil(etaS % 60)}s`;
    $("navProgressPct").textContent = `${pct.toFixed(0)}%`;
    $("navProgressBar").style.width = `${pct.toFixed(1)}%`;

    const list = $("navStepsList");
    list.innerHTML = "";
    r.instructions.forEach((step, idx) => {
      const row = document.createElement("div");
      const active = r.arrived ? idx === r.instructions.length - 1 : idx === bestSeg;
      row.className = "step-row" + (active ? " active" : "");
      row.innerHTML = `<span>${step.step}. ${escapeHtml(step.text)}</span><span>${step.distanceM > 0 ? step.distanceM.toFixed(1) + "m" : "✓"}</span>`;
      list.appendChild(row);
    });
  }

  stepFrame(dt, keys) {
    // Update rolling FPS
    this._fpsFrames++;
    this._fpsTimer += dt;
    if (this._fpsTimer >= 0.5) {
      this.currentFps = Math.round(this._fpsFrames / this._fpsTimer);
      this._fpsFrames = 0;
      this._fpsTimer = 0;
      $("diagFps").textContent = `${this.currentFps} fps`;
    }

    // Walk Nav Mode movement (collision-constrained to Recast NavMesh)
    if (this.mode === "walk" && this.nav.isReady() && this.walkFootMetric) {
      if (this.guidedFollow && this.activeRoute?.waypoints?.length >= 2) {
        this._stepGuidedFollow(dt);
      } else {
        this._stepPedestrianWalk(dt, keys);
      }
      if (this.activeRoute) {
        this._renderGuidanceHUD();
      }
    }

    // Update 3D projected labels and minimap/fullmap user pose
    const dir = new THREE.Vector3();
    this.camera.getWorldDirection(dir);
    const camMetric = this.coords.toMetric(this.camera.position);
    const poseX = this.mode === "walk" && this.walkFootMetric ? this.walkFootMetric.x : camMetric.x;
    const poseZ = this.mode === "walk" && this.walkFootMetric ? this.walkFootMetric.z : camMetric.z;
    const yawRad = Math.atan2(dir.x, -dir.z);

    this.maps.setState({
      pois: this.pois,
      selectedPoiId: this.selectedPoi?.id || null,
      userMetric: { x: poseX, y: camMetric.y, z: poseZ, yawRad },
      routeMetric: this.activeRoute?.waypoints || null,
    });
    this.maps.renderFrame();
    this.overlays.updateFrame(dt, window.innerWidth, window.innerHeight);
  }

  _stepPedestrianWalk(dt, keys) {
    const turnInput = (keys.has("ArrowLeft") ? 1 : 0) - (keys.has("ArrowRight") ? 1 : 0);
    if (turnInput !== 0 && !this.fly.isLocked) {
      this._walkYaw += turnInput * 1.8 * dt;
      this.camera.quaternion.setFromEuler(new THREE.Euler(this._walkPitch, this._walkYaw, 0, "YXZ"));
    }

    const fwdAxis = (keys.has("KeyW") || keys.has("ArrowUp") ? 1 : 0) - (keys.has("KeyS") || keys.has("ArrowDown") ? 1 : 0);
    const rightAxis = (keys.has("KeyD") ? 1 : 0) - (keys.has("KeyA") ? 1 : 0);
    if (fwdAxis === 0 && rightAxis === 0) return;

    const forward = new THREE.Vector3();
    this.camera.getWorldDirection(forward);
    forward.y = 0;
    if (forward.lengthSq() < 1e-6) forward.set(0, 0, -1);
    forward.normalize();
    const right = new THREE.Vector3().crossVectors(forward, new THREE.Vector3(0, 1, 0)).normalize();

    const moveDir = new THREE.Vector3()
      .addScaledVector(forward, fwdAxis)
      .addScaledVector(right, rightAxis)
      .normalize();

    const speed = this.walkSpeed * (keys.has("ShiftLeft") || keys.has("ShiftRight") ? 2.5 : 1.0);
    const desired = {
      x: this.walkFootMetric.x + moveDir.x * speed * dt,
      y: this.walkFootMetric.y,
      z: this.walkFootMetric.z + moveDir.z * speed * dt,
    };

    const maxClimb = this.bundle?.metadata?.params?.max_climb_m ?? 0.25;
    const step = this.nav.stepWalkSurface(this.walkPolyRef, this.walkFootMetric, desired, maxClimb);
    if (step) {
      this.walkPolyRef = step.polyRef;
      this.walkFootMetric = step.position;
      const eyeVis = this.coords.toVisual({
        x: step.position.x,
        y: step.position.y + this.walkEyeHeight,
        z: step.position.z,
      });
      this.camera.position.set(eyeVis.x, eyeVis.y, eyeVis.z);
    }
  }

  _stepGuidedFollow(dt) {
    const wps = this.activeRoute.waypoints;
    if (this.guidedSegmentIdx >= wps.length - 1) {
      this.guidedFollow = false;
      $("btnFollowRoute").setAttribute("aria-pressed", "false");
      return;
    }
    const a = wps[this.guidedSegmentIdx];
    const b = wps[this.guidedSegmentIdx + 1];
    const segLen = Math.max(0.01, Math.hypot(b.x - a.x, b.z - a.z));
    this.guidedSegmentT += (this.walkSpeed * dt) / segLen;
    if (this.guidedSegmentT >= 1.0) {
      this.guidedSegmentIdx++;
      this.guidedSegmentT = 0;
      if (this.guidedSegmentIdx >= wps.length - 1) {
        this.walkFootMetric = { ...wps[wps.length - 1] };
        const endVis = this.coords.toVisual({ ...this.walkFootMetric, y: this.walkFootMetric.y + this.walkEyeHeight });
        this.camera.position.set(endVis.x, endVis.y, endVis.z);
        return;
      }
    }
    const p0 = wps[this.guidedSegmentIdx];
    const p1 = wps[this.guidedSegmentIdx + 1];
    const desired = {
      x: p0.x + (p1.x - p0.x) * this.guidedSegmentT,
      y: p0.y + (p1.y - p0.y) * this.guidedSegmentT,
      z: p0.z + (p1.z - p0.z) * this.guidedSegmentT,
    };
    const step = this.nav.stepWalkSurface(this.walkPolyRef, this.walkFootMetric, desired, 0.3);
    if (step) {
      this.walkPolyRef = step.polyRef;
      this.walkFootMetric = step.position;
      const eyeVis = this.coords.toVisual({
        x: step.position.x,
        y: step.position.y + this.walkEyeHeight,
        z: step.position.z,
      });
      this.camera.position.set(eyeVis.x, eyeVis.y, eyeVis.z);
      const lookVis = this.coords.toVisual({ x: p1.x, y: p1.y + this.walkEyeHeight, z: p1.z });
      this.camera.lookAt(lookVis.x, lookVis.y, lookVis.z);
      const euler = new THREE.Euler().setFromQuaternion(this.camera.quaternion, "YXZ");
      this._walkYaw = euler.y;
      this._walkPitch = euler.x;
    }
  }

  async rebuildNavMeshServer() {
    if (!this.sceneId) return;
    if (this.staticMode) {
      this._setNavBanner("warn", "Server NavMesh rebuild requires Local Python Studio. Use 'Worker Build' to rebuild in browser WebAssembly.");
      return;
    }
    $("btnRebuildNav").disabled = true;
    this._setNavBanner("warn", "Rebuilding Recast NavMesh & indoor floor map…");
    try {
      const resp = await fetch(`/api/scenes/${encodeURIComponent(this.sceneId)}/navigation/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          force: true,
          params: {
            agent_radius_m: parseFloat($("cfgRadius").value),
            agent_height_m: parseFloat($("cfgHeight").value),
            max_climb_m: parseFloat($("cfgClimb").value),
            max_slope_deg: parseFloat($("cfgSlope").value),
            cell_size_m: parseFloat($("cfgCell").value),
            cell_height_m: parseFloat($("cfgCell").value),
          },
        }),
      });
      const bundle = await resp.json();
      if (!resp.ok) throw new Error(bundle.error || "Rebuild failed.");
      await this.applyBundle(bundle);
      if (this.activeRoute) this.recalculateActiveRoute();
    } catch (err) {
      this._setNavBanner("error", err.message);
    } finally {
      $("btnRebuildNav").disabled = false;
    }
  }

  async rebuildNavMeshWorker() {
    const pickRoot = this.getPickRoot();
    if (!pickRoot) {
      this._setNavBanner("warn", "No structural mesh loaded in browser for Web Worker build.");
      return;
    }
    $("btnRebuildWorker").disabled = true;
    this._setNavBanner("warn", "Building Recast NavMesh in background Web Worker…");
    try {
      const posList = [];
      const idxList = [];
      let base = 0;
      const sf = this.coords.scaleFactor;
      const vTmp = new THREE.Vector3();
      pickRoot.updateMatrixWorld(true);
      pickRoot.traverse((o) => {
        if (!o.isMesh || !o.geometry?.attributes?.position) return;
        const pos = o.geometry.attributes.position;
        for (let i = 0; i < pos.count; i++) {
          vTmp.fromBufferAttribute(pos, i).applyMatrix4(o.matrixWorld);
          posList.push(vTmp.x * sf, vTmp.y * sf, vTmp.z * sf);
        }
        const idx = o.geometry.index;
        if (idx) {
          for (let i = 0; i < idx.count; i++) idxList.push(base + idx.getX(i));
        } else {
          for (let i = 0; i < pos.count; i++) idxList.push(base + i);
        }
        base += pos.count;
      });

      const positions = new Float32Array(posList);
      const indices = new Uint32Array(idxList);
      const cs = parseFloat($("cfgCell").value) || 0.05;
      const radius = parseFloat($("cfgRadius").value) || 0.22;
      const height = parseFloat($("cfgHeight").value) || 1.65;
      const climb = parseFloat($("cfgClimb").value) || 0.20;
      const slope = parseFloat($("cfgSlope").value) || 35;

      if (!this._worker) {
        this._worker = new Worker("/viewer/navigation/navmesh-worker.js", { type: "module" });
      }
      const res = await new Promise((resolve, reject) => {
        const id = Date.now();
        const onMsg = (ev) => {
          if (ev.data?.id !== id) return;
          this._worker.removeEventListener("message", onMsg);
          resolve(ev.data);
        };
        const onErr = (err) => {
          this._worker.removeEventListener("error", onErr);
          reject(err);
        };
        this._worker.addEventListener("message", onMsg);
        this._worker.addEventListener("error", onErr);
        this._worker.postMessage(
          {
            id,
            positions,
            indices,
            useTiled: false,
            config: {
              cs,
              ch: cs,
              walkableSlopeAngle: slope,
              walkableHeight: Math.max(3, Math.ceil(height / cs)),
              walkableClimb: Math.max(1, Math.floor(climb / cs)),
              walkableRadius: Math.max(1, Math.round(radius / cs)),
              maxEdgeLen: Math.max(8, Math.round(1.2 / cs)),
              maxSimplificationError: 1.3,
              minRegionArea: Math.max(4, Math.round(0.4 / cs)),
              mergeRegionArea: Math.max(10, Math.round(1.0 / cs)),
            },
            filterOptions: {
              floorY: this.bundle?.metadata?.floor?.floor_y ?? 0,
              ceilingY: this.bundle?.metadata?.floor?.ceiling_y ?? null,
              minIslandAreaM2: 0.35,
              maxFloorElevationDelta: 0.45,
            },
          },
          [positions.buffer, indices.buffer]
        );
      });

      if (!res.success) throw new Error(res.error || "Worker NavMesh failed.");
      await this.nav.loadFromBytes(new Uint8Array(res.navMeshBytes));
      this.overlays.setDiagnosticsData({ navMesh: this.nav.navMesh });
      this._setNavBanner("ok", `Web Worker NavMesh ready in ${res.generationMs.toFixed(1)} ms.`);
      this._updateDiagnosticsTelemetry();
    } catch (err) {
      this._setNavBanner("error", err.message);
    } finally {
      $("btnRebuildWorker").disabled = false;
    }
  }

  async applyScaleCalibration() {
    if (!this.sceneId) return;
    const rawDist = parseFloat($("calRawDist").value);
    const realM = parseFloat($("calRealDist").value);
    if (!Number.isFinite(rawDist) || rawDist <= 0 || !Number.isFinite(realM) || realM <= 0) {
      this._setNavBanner("error", "Measure two points in 3D and enter a positive real-world distance in metres.");
      return;
    }
    const factor = realM / rawDist;
    if (this.staticMode) {
      this.coords.setScaleFactor(factor);
      $("cfgScaleVal").textContent = `${factor.toFixed(4)}x`;
      this.overlays.setPois(this.pois, this.selectedPoi?.id || null);
      if (this.activeRoute) this.recalculateActiveRoute();
      $("calMeasuredStatus").textContent = `Applied session-only scale calibration ${factor.toFixed(4)}x (local browser session).`;
      this._setNavBanner("ok", `Preview scale set to ${factor.toFixed(4)}x for this browser session.`);
      return;
    }
    try {
      const resp = await fetch(`/api/scenes/${encodeURIComponent(this.sceneId)}/calibration`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          factor,
          measured_distance_m: realM,
          raw_distance: rawDist,
          point_a: this.measureA ? [this.measureA.x, this.measureA.y, this.measureA.z] : null,
          point_b: this.measureB ? [this.measureB.x, this.measureB.y, this.measureB.z] : null,
          note: "User measured calibration",
        }),
      });
      const bundle = await resp.json();
      if (!resp.ok) throw new Error(bundle.error || "Calibration failed.");
      await this.applyBundle(bundle);
      $("calMeasuredStatus").textContent = `Applied calibration factor ${factor.toFixed(4)}x without modifying original model files.`;
    } catch (err) {
      this._setNavBanner("error", err.message);
    }
  }

  async resetScaleCalibration() {
    if (!this.sceneId) return;
    if (this.staticMode) {
      this.coords.setScaleFactor(1.0);
      $("cfgScaleVal").textContent = "1.0000x";
      this.overlays.setPois(this.pois, this.selectedPoi?.id || null);
      if (this.activeRoute) this.recalculateActiveRoute();
      $("calMeasuredStatus").textContent = "Scale calibration reset to 1.0000x for this browser session.";
      return;
    }
    const resp = await fetch(`/api/scenes/${encodeURIComponent(this.sceneId)}/calibration`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ factor: 1.0, note: "Reset to default reconstruction scale" }),
    });
    if (resp.ok) {
      await this.applyBundle(await resp.json());
      $("calMeasuredStatus").textContent = "Scale calibration reset to 1.0000x.";
    }
  }

  exportPois() {
    const blob = new Blob([JSON.stringify({ version: 1, scene_id: this.sceneId, pois: this.pois }, null, 2)], {
      type: "application/json",
    });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${this.sceneId || "scene"}_pois.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  async importPoisFile(file) {
    if (!file || !this.sceneId) return;
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      if (this.staticMode) {
        const list = Array.isArray(parsed) ? parsed : (Array.isArray(parsed?.pois) ? parsed.pois : []);
        this.pois = list;
        try { localStorage.setItem(`symbionex_pois_${this.sceneId}`, JSON.stringify(this.pois)); } catch {}
        this.searchIndex.update(this.pois);
        this.overlays.setPois(this.pois, this.selectedPoi?.id || null);
        this.renderPoiList();
        this._setNavBanner("ok", `Loaded ${list.length} POI(s) into browser localStorage.`);
        return;
      }
      const resp = await fetch(`/api/scenes/${encodeURIComponent(this.sceneId)}/pois/import`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(parsed),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Import failed.");
      this.pois = data.pois || [];
      this.searchIndex.update(this.pois);
      this.overlays.setPois(this.pois, this.selectedPoi?.id || null);
      this.renderPoiList();
      this._setNavBanner("ok", `Imported ${data.imported} POI(s).`);
    } catch (err) {
      this._setNavBanner("error", err.message);
    }
  }

  async _updateArInfo() {
    if (!this.sceneId) return;
    const link = `${location.origin}/viewer/ar.html?scene=${encodeURIComponent(this.sceneId)}${this.staticMode ? "&static=1" : ""}`;
    $("arCompanionUrl").textContent = link;
    if (this.staticMode) return;
    try {
      const resp = await fetch(`/api/scenes/${encodeURIComponent(this.sceneId)}/ar`, { cache: "no-store" });
      if (resp.ok) {
        const data = await resp.json();
        this.arMarkers = data.ar_markers || [];
        this._renderArMarkersList();
      }
    } catch {}
  }

  async _saveArMarkerAt(hitMetric) {
    const label = $("arMarkerLabel").value.trim() || `Reference Marker ${this.arMarkers.length + 1}`;
    const widthM = parseFloat($("arMarkerWidth").value) || 0.20;
    const yawDeg = parseFloat($("arMarkerYaw").value) || 0;
    const next = [
      ...this.arMarkers,
      {
        id: `ar_${Date.now().toString(36)}`,
        label,
        physical_width_m: widthM,
        world_position: [Number(hitMetric.x.toFixed(4)), Number(hitMetric.y.toFixed(4)), Number(hitMetric.z.toFixed(4))],
        world_yaw_deg: yawDeg,
      },
    ];
    const resp = await fetch(`/api/scenes/${encodeURIComponent(this.sceneId)}/ar/markers`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ markers: next }),
    });
    if (resp.ok) {
      const data = await resp.json();
      this.arMarkers = data.markers || [];
      this._renderArMarkersList();
      this._setNavBanner("ok", `Registered AR reference marker "${label}".`);
    }
  }

  _renderArMarkersList() {
    const box = $("arMarkersList");
    if (!this.arMarkers.length) {
      box.innerHTML = `<div class="poi-item-desc">No physical AR markers registered yet. Register a printed image marker at a known 3D wall/door location for smartphone alignment.</div>`;
      return;
    }
    box.innerHTML = this.arMarkers
      .map(
        (m) => `<div class="kv"><span>${escapeHtml(m.label)} (${m.physical_width_m}m)</span><span>[${m.world_position.join(", ")}]</span></div>`
      )
      .join("");
  }

  _updateDiagnosticsTelemetry() {
    const meta = this.bundle?.metadata;
    $("diagNavGen").textContent = meta?.timings_ms?.recast_navmesh_ms != null ? `${meta.timings_ms.recast_navmesh_ms} ms` : "--";
    $("diagMapGen").textContent = meta?.timings_ms?.indoor_map_ms != null ? `${meta.timings_ms.indoor_map_ms} ms` : "--";
    $("diagRouteMs").textContent = `${this.nav.lastRouteLatencyMs.toFixed(2)} ms`;
    $("diagSearchMs").textContent = `${this.searchIndex.lastSearchLatencyMs.toFixed(2)} ms`;
    $("diagWalkArea").textContent = meta?.navmesh?.walkable_area_m2 != null ? `${meta.navmesh.walkable_area_m2} m² (${meta.navmesh.walkable_polys} polys)` : "--";
    const mem = performance.memory ? `${(performance.memory.usedJSHeapSize / 1048576).toFixed(0)} MB` : "n/a";
    $("diagHeap").textContent = mem;
  }
}
