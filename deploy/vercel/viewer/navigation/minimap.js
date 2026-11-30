/**
 * Shared 2D indoor map renderer (used by both the live bottom-right minimap and full-screen map).
 * Uses the exact bidirectional world <-> grid/canvas coordinate mapping from navigation_metadata.
 */

export class IndoorMapCanvas {
  constructor(canvas, options = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.interactive = options.interactive !== false;
    this.headingUp = false;
    this.zoom = options.initialZoom || 1.0;
    this.panX = 0; // metric offset from scene center
    this.panZ = 0;
    this.autoFollow = options.autoFollow ?? true;

    this.baseImage = null;
    this.projection = null;
    this.pois = [];
    this.selectedPoiId = null;
    this.userMetric = null; // { x, y, z, yawRad }
    this.routeMetric = null; // Array<{x,y,z}>

    this.onSelectPoi = options.onSelectPoi || null;
    this.onClickWorld = options.onClickWorld || null;

    this._dragging = false;
    this._dragMoved = false;
    this._lastPtr = { x: 0, y: 0 };

    if (this.interactive) {
      this._bindEvents();
    }
  }

  setMapData(floorMapImage, projection) {
    this.baseImage = floorMapImage;
    this.projection = projection;
    if (projection && this.panX === 0 && this.panZ === 0) {
      this.panX = projection.origin_x + 0.5 * projection.width * projection.resolution_m;
      this.panZ = projection.origin_z + 0.5 * projection.height * projection.resolution_m;
    }
    this.fitView();
  }

  fitView() {
    if (!this.projection) return;
    const p = this.projection;
    this.panX = p.origin_x + 0.5 * p.width * p.resolution_m;
    this.panZ = p.origin_z + 0.5 * p.height * p.resolution_m;
    const worldW = Math.max(1, p.width * p.resolution_m);
    const worldH = Math.max(1, p.height * p.resolution_m);
    const rect = this.canvas.getBoundingClientRect();
    const cw = Math.max(180, rect.width || this.canvas.width || 240);
    const ch = Math.max(160, rect.height || this.canvas.height || 200);
    const pxPerM = Math.min((cw * 0.86) / worldW, (ch * 0.86) / worldH);
    this.zoom = Math.max(4, Math.min(140, pxPerM));
  }

  recenterOnUser() {
    if (this.userMetric) {
      this.panX = this.userMetric.x;
      this.panZ = this.userMetric.z;
      this.autoFollow = true;
    } else {
      this.fitView();
    }
  }

  zoomBy(factor) {
    this.zoom = Math.max(4, Math.min(220, this.zoom * factor));
  }

  setHeadingUp(enabled) {
    this.headingUp = Boolean(enabled);
  }

  setState({ pois, selectedPoiId, userMetric, routeMetric }) {
    if (pois !== undefined) this.pois = pois;
    if (selectedPoiId !== undefined) this.selectedPoiId = selectedPoiId;
    if (userMetric !== undefined) {
      this.userMetric = userMetric;
      if (this.autoFollow && userMetric) {
        this.panX = userMetric.x;
        this.panZ = userMetric.z;
      }
    }
    if (routeMetric !== undefined) this.routeMetric = routeMetric;
  }

  _viewportTransform() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const cssW = this.canvas.clientWidth || this.canvas.width || 240;
    const cssH = this.canvas.clientHeight || this.canvas.height || 200;
    const targetW = Math.round(cssW * dpr);
    const targetH = Math.round(cssH * dpr);
    if (this.canvas.width !== targetW || this.canvas.height !== targetH) {
      this.canvas.width = targetW;
      this.canvas.height = targetH;
    }
    const rot = this.headingUp && this.userMetric ? -(this.userMetric.yawRad || 0) : 0;
    return {
      dpr,
      cssW,
      cssH,
      cx: cssW * 0.5,
      cy: cssH * 0.5,
      rot,
      scale: this.zoom, // pixels per metre
    };
  }

  worldToCanvas(wx, wz, tf) {
    const dx = wx - this.panX;
    const dz = wz - this.panZ;
    const c = Math.cos(tf.rot);
    const s = Math.sin(tf.rot);
    const rx = dx * c - dz * s;
    const rz = dx * s + dz * c;
    return {
      x: tf.cx + rx * tf.scale,
      y: tf.cy + rz * tf.scale,
    };
  }

  canvasToWorld(sx, sy, tf) {
    const rx = (sx - tf.cx) / tf.scale;
    const rz = (sy - tf.cy) / tf.scale;
    const c = Math.cos(-tf.rot);
    const s = Math.sin(-tf.rot);
    return {
      x: this.panX + (rx * c - rz * s),
      z: this.panZ + (rx * s + rz * c),
    };
  }

  render() {
    const ctx = this.ctx;
    if (!ctx) return;
    const tf = this._viewportTransform();
    ctx.save();
    ctx.setTransform(tf.dpr, 0, 0, tf.dpr, 0, 0);

    // Background
    ctx.fillStyle = "#0b0c10";
    ctx.fillRect(0, 0, tf.cssW, tf.cssH);

    if (!this.projection) {
      ctx.fillStyle = "#7d7a74";
      ctx.font = "11px JetBrains Mono, Consolas, monospace";
      ctx.textAlign = "center";
      ctx.fillText("No indoor map generated", tf.cx, tf.cy);
      ctx.restore();
      return;
    }

    // Apply pan + heading rotation + zoom around canvas center
    ctx.save();
    ctx.translate(tf.cx, tf.cy);
    ctx.rotate(tf.rot);
    ctx.scale(tf.scale, tf.scale);
    ctx.translate(-this.panX, -this.panZ);

    if (this.baseImage) {
      const p = this.projection;
      const worldW = p.width * p.resolution_m;
      const worldH = p.height * p.resolution_m;
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(this.baseImage, p.origin_x, p.origin_z, worldW, worldH);
    }

    // Active route polyline in gold
    if (this.routeMetric && this.routeMetric.length >= 2) {
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.strokeStyle = "#ffb000";
      ctx.lineWidth = Math.max(0.08, 3.2 / tf.scale);
      ctx.beginPath();
      this.routeMetric.forEach((pt, idx) => {
        if (idx === 0) ctx.moveTo(pt.x, pt.z);
        else ctx.lineTo(pt.x, pt.z);
      });
      ctx.stroke();

      // Inner bright spine
      ctx.strokeStyle = "#fff1ad";
      ctx.lineWidth = Math.max(0.03, 1.2 / tf.scale);
      ctx.stroke();

      // Start & destination dots
      const st = this.routeMetric[0];
      const ed = this.routeMetric[this.routeMetric.length - 1];
      const rDot = Math.max(0.11, 5 / tf.scale);
      ctx.fillStyle = "#38d9a9";
      ctx.beginPath();
      ctx.arc(st.x, st.z, rDot, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = "#ffb000";
      ctx.beginPath();
      ctx.arc(ed.x, ed.z, rDot * 1.25, 0, Math.PI * 2);
      ctx.fill();
    }

    ctx.restore();

    // Draw POI markers & labels upright in screen space
    ctx.font = "600 10px Inter, Segoe UI, sans-serif";
    for (const poi of this.pois) {
      const pt = this.worldToCanvas(poi.anchor[0], poi.anchor[2], tf);
      if (pt.x < -30 || pt.y < -30 || pt.x > tf.cssW + 30 || pt.y > tf.cssH + 30) continue;
      const isSel = poi.id === this.selectedPoiId;
      ctx.fillStyle = isSel ? "#ffe066" : "#ffb000";
      ctx.strokeStyle = "#0b0c10";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(pt.x, pt.y, isSel ? 5.5 : 4.2, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();

      if (tf.scale >= 12 || isSel) {
        ctx.fillStyle = isSel ? "#ffffff" : "#d9d6cf";
        ctx.textAlign = "left";
        ctx.fillText(poi.name.slice(0, 18), pt.x + 7, pt.y + 3);
      }
    }

    // Draw live user position & heading wedge
    if (this.userMetric) {
      const u = this.worldToCanvas(this.userMetric.x, this.userMetric.z, tf);
      const yawScreen = (this.userMetric.yawRad || 0) + tf.rot;

      // View cone (heading along camera look vector in XZ)
      ctx.save();
      ctx.translate(u.x, u.y);
      ctx.rotate(yawScreen);
      const grad = ctx.createRadialGradient(0, 0, 2, 0, 0, 26);
      grad.addColorStop(0, "rgba(93, 211, 158, 0.55)");
      grad.addColorStop(1, "rgba(93, 211, 158, 0)");
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.arc(0, 0, 26, -Math.PI / 2 - 0.45, -Math.PI / 2 + 0.45);
      ctx.closePath();
      ctx.fill();

      // Heading arrow
      ctx.fillStyle = "#5dd39e";
      ctx.strokeStyle = "#0b0c10";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(0, -8);
      ctx.lineTo(5.5, 5);
      ctx.lineTo(0, 2.5);
      ctx.lineTo(-5.5, 5);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    }

    // Scale bar bottom-left
    const barM = tf.scale > 45 ? 1 : tf.scale > 15 ? 2 : 5;
    const barPx = barM * tf.scale;
    ctx.strokeStyle = "#8a867e";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(10, tf.cssH - 12);
    ctx.lineTo(10 + barPx, tf.cssH - 12);
    ctx.stroke();
    ctx.fillStyle = "#9a968e";
    ctx.font = "10px JetBrains Mono, Consolas, monospace";
    ctx.textAlign = "left";
    ctx.fillText(`${barM} m`, 10, tf.cssH - 16);

    ctx.restore();
  }

  _bindEvents() {
    this.canvas.addEventListener("pointerdown", (e) => {
      this._dragging = true;
      this._dragMoved = false;
      this._lastPtr = { x: e.clientX, y: e.clientY };
      this.canvas.setPointerCapture(e.pointerId);
    });

    this.canvas.addEventListener("pointermove", (e) => {
      if (!this._dragging) return;
      const dx = e.clientX - this._lastPtr.x;
      const dy = e.clientY - this._lastPtr.y;
      if (Math.hypot(dx, dy) > 3) {
        this._dragMoved = true;
        this.autoFollow = false;
        const tf = this._viewportTransform();
        const wx = -dx / tf.scale;
        const wz = -dy / tf.scale;
        const c = Math.cos(-tf.rot);
        const s = Math.sin(-tf.rot);
        this.panX += wx * c - wz * s;
        this.panZ += wx * s + wz * c;
        this._lastPtr = { x: e.clientX, y: e.clientY };
      }
    });

    this.canvas.addEventListener("pointerup", (e) => {
      if (!this._dragging) return;
      this._dragging = false;
      if (!this._dragMoved) {
        const rect = this.canvas.getBoundingClientRect();
        const sx = e.clientX - rect.left;
        const sy = e.clientY - rect.top;
        const tf = this._viewportTransform();

        // Check POI hit first (12px radius)
        let hitPoi = null;
        let bestDist = 14;
        for (const poi of this.pois) {
          const pt = this.worldToCanvas(poi.anchor[0], poi.anchor[2], tf);
          const d = Math.hypot(pt.x - sx, pt.y - sy);
          if (d < bestDist) {
            bestDist = d;
            hitPoi = poi;
          }
        }
        if (hitPoi && this.onSelectPoi) {
          this.onSelectPoi(hitPoi);
          return;
        }
        if (this.onClickWorld) {
          const w = this.canvasToWorld(sx, sy, tf);
          this.onClickWorld(w.x, w.z);
        }
      }
    });

    this.canvas.addEventListener(
      "wheel",
      (e) => {
        e.preventDefault();
        this.zoomBy(e.deltaY < 0 ? 1.15 : 1 / 1.15);
      },
      { passive: false }
    );
  }
}
