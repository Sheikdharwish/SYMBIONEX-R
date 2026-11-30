/**
 * Live bottom-right minimap and full-screen indoor map mode controller.
 * Shares exact navigation state (pois, route, user position/heading, floor map) with the 3D viewer.
 */
import { IndoorMapCanvas } from "./minimap.js";

export class MapStudioController {
  constructor({
    miniCanvas,
    fullCanvas,
    miniWidget,
    fullOverlay,
    onSelectPoi,
    onClickMapWorld,
    onExitFullMap,
  }) {
    this.miniWidget = miniWidget;
    this.fullOverlay = fullOverlay;
    this.isCollapsed = false;
    this.isFullScreen = false;

    this.miniMap = new IndoorMapCanvas(miniCanvas, {
      interactive: true,
      autoFollow: true,
      onSelectPoi,
      onClickWorld: onClickMapWorld,
    });
    this.fullMap = new IndoorMapCanvas(fullCanvas, {
      interactive: true,
      autoFollow: false,
      onSelectPoi,
      onClickWorld: onClickMapWorld,
    });

    this.onExitFullMap = onExitFullMap;
  }

  setMapAssets(imageUrl, projection) {
    if (!imageUrl || !projection) {
      this.miniMap.setMapData(null, null);
      this.fullMap.setMapData(null, null);
      return;
    }
    const img = new Image();
    img.onload = () => {
      this.miniMap.setMapData(img, projection);
      this.fullMap.setMapData(img, projection);
      this.miniMap.render();
      if (this.isFullScreen) this.fullMap.render();
    };
    img.src = imageUrl + (imageUrl.includes("?") ? "&" : "?") + "t=" + Date.now();
  }

  setState(state) {
    this.miniMap.setState(state);
    this.fullMap.setState(state);
  }

  toggleCollapse() {
    this.isCollapsed = !this.isCollapsed;
    this.miniWidget.classList.toggle("collapsed", this.isCollapsed);
  }

  setFullScreen(on) {
    this.isFullScreen = Boolean(on);
    this.fullOverlay.classList.toggle("open", this.isFullScreen);
    if (this.isFullScreen) {
      this.fullMap.fitView();
      this.fullMap.render();
    }
  }

  renderFrame() {
    if (!this.isCollapsed && !this.isFullScreen) {
      this.miniMap.render();
    } else if (this.isFullScreen) {
      this.fullMap.render();
    }
  }
}
