/* NikaS Notifications UI v0.1.0-beta005; generated, do not edit. */

// BEGIN templates/shell_v2/nikas-specialized-shell.js
/* NikaS specialized panel shell source kit v2.1.
 * Copy this file into a panel repository at build time and concatenate it into
 * that panel's single autonomous production bundle. Runtime imports are forbidden.
 */

const NIKAS_SHELL_V2_VERSION = "2.1";
const NIKAS_SOURCE_ROUTE_KEY = "nikas.specialized.source_route.v1";
const NIKAS_SOURCE_ROUTE_AT_KEY = "nikas.specialized.source_route_at.v1";
const NIKAS_SOURCE_ROUTE_MAX_AGE_MS = 30_000;
const NIKAS_SHELL_BOUNDARY_THRESHOLD_PX = 4;

const NIKAS_BASE_ROUTES = Object.freeze([
  Object.freeze({ root: "/home", entry: "/home/overview" }),
  Object.freeze({ root: "/dashboard-house-v13", entry: "/dashboard-house-v13/home" }),
  Object.freeze({ root: "/dashboard-rooms-v11", entry: "/dashboard-rooms-v11/rooms" }),
  Object.freeze({ root: "/dashboard-actions", entry: "/dashboard-actions/home" }),
  Object.freeze({ root: "/dashboard-infrastructure", entry: "/dashboard-infrastructure/overview" }),
]);
const NIKAS_SPECIALIZED_ROOTS = Object.freeze([
  "/dashboard-access-v1",
  "/dashboard-zont",
  "/starline",
  "/dashboard-s8-omni",
  "/dashboard-irrigation",
  "/dashboard-ups",
  "/dashboard-keenetic",
  "/dashboard-lider",
  "/dashboard-water-accounting",
]);

function nikasShellV2Styles() {
  return `
    :host{
      display:block;position:relative;inline-size:100%;block-size:100%;min-inline-size:0;min-block-size:0;
      overflow:hidden;overscroll-behavior:none;color:var(--primary-text-color,#15191d);
      background:var(--primary-background-color,#f4f6f8);
      font-family:var(--paper-font-body1_-_font-family,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif)
    }
    *{box-sizing:border-box}
    [hidden]{display:none!important}
    button{appearance:none;-webkit-appearance:none;font:inherit;touch-action:manipulation;-webkit-tap-highlight-color:transparent}
    .nikas-shell{
      position:absolute;inset:0;inline-size:100%;block-size:100%;display:grid;min-inline-size:0;min-block-size:0;
      container:nikas-panel / inline-size;
      grid-template-areas:"header" "viewport" "tabs";
      grid-template-rows:calc(60px + env(safe-area-inset-top,0px)) minmax(0,1fr)
        calc(64px + env(safe-area-inset-bottom,0px));
      overflow:hidden;overscroll-behavior:none;background:var(--primary-background-color,#f4f6f8)
    }
    .nikas-shell--with-peer{
      grid-template-areas:"header" "peer" "viewport" "tabs";
      grid-template-rows:calc(60px + env(safe-area-inset-top,0px)) 52px minmax(0,1fr)
        calc(64px + env(safe-area-inset-bottom,0px))
    }
    .nikas-shell__header{
      grid-area:header;position:relative;z-index:20;min-inline-size:0;
      padding:env(safe-area-inset-top,0px) calc(12px + env(safe-area-inset-right,0px)) 0
        calc(12px + env(safe-area-inset-left,0px));
      display:grid;grid-template-columns:52px minmax(0,1fr) 52px;align-items:center;
      background:color-mix(in srgb,var(--primary-background-color,#f4f6f8) 97%,transparent);
      border-bottom:1px solid color-mix(in srgb,var(--divider-color,#dfe3e8) 70%,transparent);
      backdrop-filter:blur(18px) saturate(130%);-webkit-backdrop-filter:blur(18px) saturate(130%)
    }
    .nikas-shell__side-action{
      inline-size:44px;block-size:44px;padding:0;
      border:1px solid color-mix(in srgb,var(--divider-color,#dfe3e8) 72%,transparent);
      border-radius:16px;background:var(--card-background-color,#fff);box-shadow:0 7px 20px rgba(23,45,76,.08);
      display:grid;place-items:center;color:var(--primary-text-color,#17191c);cursor:pointer
    }
    .nikas-shell__side-action--right{justify-self:end;color:var(--primary-color,#03a9d9)}
    .nikas-shell__side-action--refresh{color:#fff;background:#1c1c1c;background:color-mix(in srgb,var(--card-background-color,#fff) 8%,#1c1c1c)}
    .nikas-shell__side-action--refresh[data-nikas-color-mode="light"]{color:#000;background:#fff}
    .nikas-shell__side-action:disabled{opacity:.55;cursor:wait}
    .nikas-shell__side-action ha-icon{--mdc-icon-size:25px}
    .nikas-shell__title{
      justify-self:center;inline-size:min(360px,100%);block-size:52px;padding:5px 14px;
      border:1px solid color-mix(in srgb,var(--primary-color,#03a9d9) 12%,var(--divider-color,#dfe3e8));
      border-radius:16px;background:color-mix(in srgb,var(--primary-color,#03a9d9) 3%,var(--card-background-color,#fff));
      box-shadow:0 5px 16px rgba(23,45,76,.06);color:inherit;display:grid;grid-template-columns:minmax(0,1fr);align-content:center;justify-items:center;
      text-align:center;cursor:pointer;line-height:1.08
    }
    .nikas-shell__title strong{display:block;max-inline-size:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:22px;font-weight:700}
    .nikas-shell__title small{display:block;max-inline-size:100%;white-space:nowrap;font-size:clamp(11px,calc((100cqi - 150px) * .057),14px);font-weight:500;font-variant-numeric:tabular-nums;color:var(--secondary-text-color,#68737d)}
    .nikas-shell__title:active{
      transform:scale(.985);border-color:color-mix(in srgb,var(--primary-color,#03a9d9) 42%,var(--divider-color,#dfe3e8));
      background:color-mix(in srgb,var(--primary-color,#03a9d9) 13%,var(--card-background-color,#fff));
      box-shadow:0 2px 7px rgba(23,45,76,.05)
    }
    .nikas-shell__title:focus-visible,.nikas-shell__side-action:focus-visible{
      outline:2px solid var(--primary-color,#03a9d9);outline-offset:2px
    }
    .nikas-shell__side-action:active:not(:disabled){transform:scale(.985)}
    .nikas-shell__peer{grid-area:peer;min-inline-size:0;min-block-size:0}
    .nikas-shell__viewport{
      grid-area:viewport;position:relative;z-index:1;min-inline-size:0;min-block-size:0;
      overflow-y:auto;overflow-x:hidden;overscroll-behavior-x:none;overscroll-behavior-y:none;touch-action:pan-y;
      background:var(--primary-background-color,#f4f6f8);-webkit-overflow-scrolling:touch;overflow-anchor:none
    }
    .nikas-shell__viewport.zoomed{overflow:hidden;touch-action:none}
    .nikas-shell__canvas{inline-size:100%;min-block-size:100%;transform-origin:0 0}
    .nikas-shell__content{
      inline-size:100%;max-inline-size:1280px;min-block-size:100%;margin:0 auto;padding:12px 12px 20px
    }
    .nikas-shell__tabs{
      grid-area:tabs;position:relative;z-index:20;min-inline-size:0;min-block-size:0;
      padding:6px calc(6px + env(safe-area-inset-right,0px))
        calc(6px + env(safe-area-inset-bottom,0px)) calc(6px + env(safe-area-inset-left,0px));
      display:grid;grid-template-columns:repeat(var(--nikas-shell-tab-count,4),minmax(0,1fr));gap:2px;
      background:var(--card-background-color,#fff);border-top:1px solid var(--divider-color,#dfe3e8);
      box-shadow:0 -5px 22px rgba(23,45,76,.08)
    }
    .nikas-shell__tab{
      min-inline-size:0;block-size:52px;padding:2px 3px 6px;border:0;border-radius:16px;background:transparent;
      color:var(--secondary-text-color,#68737d);display:flex;flex-direction:column;align-items:center;
      justify-content:center;gap:1px;overflow:hidden;font-family:inherit;font-weight:700;line-height:1;cursor:pointer
    }
    .nikas-shell__tab ha-icon{--mdc-icon-size:26px;display:block;flex:0 0 26px}
    .nikas-shell__tab small{display:block;flex:0 0 14px;max-inline-size:100%;font-family:inherit;font-size:12px;font-weight:700;line-height:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .nikas-shell__tab.active{
      color:var(--primary-color,#2186d7);background:color-mix(in srgb,var(--primary-color,#2186d7) 11%,transparent)
    }
    @container nikas-panel (min-width:600px){.nikas-shell__content{padding-inline:16px}}
    @container nikas-panel (min-width:1024px){.nikas-shell__content{padding-inline:24px}}
    @container nikas-panel (max-width:359px){
      .nikas-shell__header{grid-template-columns:48px minmax(0,1fr) 48px}
      .nikas-shell__title{inline-size:100%;padding-inline:8px}
      .nikas-shell__title strong{font-size:20px}.nikas-shell__title small{font-size:clamp(11px,calc((100cqi - 135px) * .055),12px)}
    }
  `;
}

function shouldBlockNikasShellBoundaryMove({
  deltaX,
  deltaY,
  inViewport,
  scrollTop,
  scrollHeight,
  clientHeight,
}) {
  if (!Number.isFinite(deltaY) || Math.abs(deltaY) <= Math.abs(Number(deltaX) || 0)) return false;
  if (!inViewport) return true;
  const maximumScroll = Math.max(0, (Number(scrollHeight) || 0) - (Number(clientHeight) || 0));
  if (maximumScroll <= 1) return true;
  const currentScroll = Math.max(0, Number(scrollTop) || 0);
  if (deltaY > 0 && currentScroll <= 1) return true;
  return deltaY < 0 && currentScroll >= maximumScroll - 1;
}

function createNikasShellScrollBoundaryGuard({ host, viewport }) {
  if (!host?.addEventListener || !viewport) return () => {};
  let touch = null;

  const eventStartedInViewport = (event) => {
    const path = typeof event.composedPath === "function" ? event.composedPath() : [];
    return path.includes(viewport) || Boolean(viewport.contains?.(event.target));
  };
  const rememberTouch = (event) => {
    if (event.touches.length !== 1) {
      touch = null;
      return;
    }
    const current = event.touches[0];
    touch = {
      x: current.clientX,
      y: current.clientY,
      startX: current.clientX,
      startY: current.clientY,
      inViewport: eventStartedInViewport(event),
      blocked: false,
    };
  };
  const moveTouch = (event) => {
    if (event.touches.length !== 1) {
      touch = null;
      return;
    }
    const current = event.touches[0];
    if (!touch) {
      rememberTouch(event);
      return;
    }
    const deltaX = current.clientX - touch.x;
    const deltaY = current.clientY - touch.y;
    const travelX = current.clientX - touch.startX;
    const travelY = current.clientY - touch.startY;
    touch.x = current.clientX;
    touch.y = current.clientY;
    const verticalIntent = Math.abs(travelY) > NIKAS_SHELL_BOUNDARY_THRESHOLD_PX
      && Math.abs(travelY) > Math.abs(travelX);
    if (!touch.blocked && verticalIntent) {
      touch.blocked = shouldBlockNikasShellBoundaryMove({
        deltaX,
        deltaY,
        inViewport: touch.inViewport,
        scrollTop: viewport.scrollTop,
        scrollHeight: viewport.scrollHeight,
        clientHeight: viewport.clientHeight,
      });
    }
    if (touch.blocked && event.cancelable) {
      event.preventDefault();
    }
  };
  const endTouch = (event) => {
    if (event.touches.length === 1) rememberTouch(event);
    else touch = null;
  };
  const cancelTouch = () => {
    touch = null;
  };

  host.addEventListener("touchstart", rememberTouch, { passive: false, capture: true });
  host.addEventListener("touchmove", moveTouch, { passive: false, capture: true });
  host.addEventListener("touchend", endTouch, { passive: true, capture: true });
  host.addEventListener("touchcancel", cancelTouch, { passive: true, capture: true });

  return () => {
    host.removeEventListener("touchstart", rememberTouch, true);
    host.removeEventListener("touchmove", moveTouch, true);
    host.removeEventListener("touchend", endTouch, true);
    host.removeEventListener("touchcancel", cancelTouch, true);
    touch = null;
  };
}

function normalizeNikasBaseRoute(value) {
  if (typeof value !== "string" || !value || value.startsWith("//")) return null;
  try {
    const url = new URL(value, window.location.origin);
    if (url.origin !== window.location.origin) return null;
    const match = NIKAS_BASE_ROUTES.find(
      ({ root }) => url.pathname === root || url.pathname.startsWith(`${root}/`),
    );
    return match?.entry || null;
  } catch (_error) {
    return null;
  }
}

function consumeNikasSourceHandoff(now = Date.now()) {
  let route = null;
  let timestamp = null;
  try {
    route = window.sessionStorage.getItem(NIKAS_SOURCE_ROUTE_KEY);
    timestamp = window.sessionStorage.getItem(NIKAS_SOURCE_ROUTE_AT_KEY);
  } catch (_error) {
    return null;
  } finally {
    try {
      window.sessionStorage.removeItem(NIKAS_SOURCE_ROUTE_KEY);
      window.sessionStorage.removeItem(NIKAS_SOURCE_ROUTE_AT_KEY);
    } catch (_error) {
      // Storage is optional; both values were still consumed for this mount.
    }
  }
  if (!route || !timestamp) return null;
  const createdAt = Number(timestamp);
  const age = now - createdAt;
  if (!Number.isFinite(createdAt) || age < 0 || age > NIKAS_SOURCE_ROUTE_MAX_AGE_MS) return null;
  return normalizeNikasBaseRoute(route);
}

// Navigation contract v1.3: the declared hierarchy is the only authority.
function captureNikasShellReturnRoute({ parentRoute } = {}) {
  const overview = "/home/overview";
  if (typeof parentRoute !== "string" || !parentRoute.startsWith("/")
      || parentRoute.startsWith("//")) return overview;
  try {
    const parent = new URL(parentRoute, window.location.origin);
    if (parent.origin !== window.location.origin || parent.search || parent.hash
        || parent.pathname === window.location.pathname) return overview;
    return parent.pathname;
  } catch (_error) {
    return overview;
  }
}

function rememberNikasSpecializedSourceRoute(destination) {
  if (typeof destination !== "string" || !destination.startsWith("/")) return false;
  const target = new URL(destination, window.location.origin);
  const isSpecialized = target.origin === window.location.origin && NIKAS_SPECIALIZED_ROOTS.some(
    (root) => target.pathname === root || target.pathname.startsWith(`${root}/`),
  );
  if (!isSpecialized) return false;
  const sourceRoute = normalizeNikasBaseRoute(window.location.pathname);
  if (!sourceRoute) return false;
  try {
    window.sessionStorage.setItem(NIKAS_SOURCE_ROUTE_KEY, sourceRoute);
    window.sessionStorage.setItem(NIKAS_SOURCE_ROUTE_AT_KEY, String(Date.now()));
    return true;
  } catch (_error) {
    try {
      window.sessionStorage.removeItem(NIKAS_SOURCE_ROUTE_KEY);
      window.sessionStorage.removeItem(NIKAS_SOURCE_ROUTE_AT_KEY);
    } catch (_storageError) {
      // Destination navigation remains available without storage.
    }
    return false;
  }
}

function navigateNikasShell(path, { captureSource = false } = {}) {
  if (typeof path !== "string" || !path.startsWith("/") || path.startsWith("//")) return false;
  const target = new URL(path, window.location.origin);
  if (target.origin !== window.location.origin) return false;
  const destination = `${target.pathname}${target.search}${target.hash}`;
  const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  if (current === destination) return true;
  if (captureSource) rememberNikasSpecializedSourceRoute(destination);
  window.history.pushState(null, "", destination);
  window.dispatchEvent(new Event("location-changed"));
  return true;
}
// END templates/shell_v2/nikas-specialized-shell.js

// BEGIN custom_components/nikas_notifications/frontend/src/zoom-controller.js
// Gesture-only hybrid zoom controller for specialized NikaS panels.
// At 100% the viewport owns native vertical scrolling. Transform panning starts only above 100%.
(() => {
  if (window.NikasPanelZoom?.version === 2) return;

  const DEFAULT_MIN = 0.75;
  const DEFAULT_MAX = 2.0;
  const PAN_THRESHOLD = 6;
  const TAP_DURATION = 300;
  const DOUBLE_TAP_GAP = 420;
  const CLICK_GUARD = 460;
  const AUTO_TARGETS = new Set(["NIKAS-GENERATED-SUBPANEL"]);
  const controllers = new WeakMap();
  const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
  const finite = (value, fallback) => Number.isFinite(Number(value)) ? Number(value) : fallback;

  class ZoomController {
    constructor(host, options = {}) {
      this.host = host;
      this.options = options;
      this.root = host.shadowRoot || host;
      this.viewport = null;
      this.canvas = null;
      this.state = { scale: 1, x: 0, y: 0 };
      this.session = null;
      this.lastTwoFingerTap = 0;
      this.suppressClicksUntil = 0;
      this.resizeObserver = null;
      this.boundStart = (event) => this._touchStart(event);
      this.boundMove = (event) => this._touchMove(event);
      this.boundEnd = (event) => this._touchEnd(event);
      this.boundGuard = (event) => this._guardActivation(event);
      this.observer = new MutationObserver(() => queueMicrotask(() => this.bind()));
      this.observer.observe(this.root, { childList: true, subtree: true });
      this.bind();
    }

    _min() { return clamp(finite(this.options.min, DEFAULT_MIN), 0.25, 1); }
    _max() { return clamp(finite(this.options.max, DEFAULT_MAX), 1, 4); }

    _panelKey() {
      const config = this.host?.panel?.config || this.host?.panel || {};
      const panel = this.options.key || config.id || this.host.localName || "specialized-panel";
      const device = this.host?._selectedDeviceId || this.host?._selectedDevice || "panel";
      return `${window.location.pathname}:${panel}:${device}`;
    }

    _storageKey() { return `nikas:panel-transform:v2:${this._panelKey()}`; }

    _loadState() {
      this.state = { scale: 1, x: 0, y: 0 };
      try {
        const stored = JSON.parse(window.localStorage.getItem(this._storageKey()) || "null");
        if (!stored) return;
        this.state = {
          scale: clamp(finite(stored.scale, 1), this._min(), this._max()),
          x: finite(stored.x, 0),
          y: finite(stored.y, 0),
        };
        if (this.state.scale <= 1) this.state = { scale: this.state.scale, x: 0, y: 0 };
      } catch (_error) {
        // Local persistence is optional.
      }
    }

    _saveState() {
      try { window.localStorage.setItem(this._storageKey(), JSON.stringify(this.state)); }
      catch (_error) { /* Keep the current session operational. */ }
    }

    bind() {
      const viewport = this.root.querySelector?.(".canvas-viewport");
      const canvas = viewport?.querySelector?.(":scope > .work-canvas");
      if (!viewport || !canvas) return;
      if (viewport === this.viewport && canvas === this.canvas) return;
      this._detach();
      this.viewport = viewport;
      this.canvas = canvas;
      this._loadState();
      viewport.addEventListener("touchstart", this.boundStart, { passive: false });
      viewport.addEventListener("touchmove", this.boundMove, { passive: false });
      viewport.addEventListener("touchend", this.boundEnd, { passive: false });
      viewport.addEventListener("touchcancel", this.boundEnd, { passive: false });
      viewport.addEventListener("click", this.boundGuard, true);
      viewport.addEventListener("contextmenu", this.boundGuard, true);
      if (typeof ResizeObserver === "function") {
        this.resizeObserver = new ResizeObserver(() => this._clampAndApply());
        this.resizeObserver.observe(viewport);
        this.resizeObserver.observe(canvas);
      }
      this._clampAndApply();
    }

    _detach() {
      this.resizeObserver?.disconnect();
      this.resizeObserver = null;
      if (!this.viewport) return;
      this.viewport.removeEventListener("touchstart", this.boundStart);
      this.viewport.removeEventListener("touchmove", this.boundMove);
      this.viewport.removeEventListener("touchend", this.boundEnd);
      this.viewport.removeEventListener("touchcancel", this.boundEnd);
      this.viewport.removeEventListener("click", this.boundGuard, true);
      this.viewport.removeEventListener("contextmenu", this.boundGuard, true);
      this.viewport = null;
      this.canvas = null;
    }

    _distance(touches) {
      return Math.hypot(touches[0].clientX - touches[1].clientX, touches[0].clientY - touches[1].clientY);
    }

    _midpoint(touches) {
      return { x: (touches[0].clientX + touches[1].clientX) / 2, y: (touches[0].clientY + touches[1].clientY) / 2 };
    }

    _bounds(scale = this.state.scale) {
      if (!this.viewport || !this.canvas || scale <= 1) return { minX: 0, minY: 0 };
      const width = Math.max(this.canvas.offsetWidth, this.canvas.scrollWidth);
      const height = Math.max(this.canvas.offsetHeight, this.canvas.scrollHeight);
      const availableWidth = Math.max(0, this.viewport.clientWidth - this.canvas.offsetLeft);
      const availableHeight = Math.max(0, this.viewport.clientHeight - this.canvas.offsetTop);
      return {
        minX: Math.min(0, availableWidth - width * scale),
        minY: Math.min(0, availableHeight - height * scale),
      };
    }

    _clampState(scale, x, y) {
      const safeScale = clamp(finite(scale, 1), this._min(), this._max());
      if (safeScale <= 1) return { scale: safeScale, x: 0, y: 0 };
      const bounds = this._bounds(safeScale);
      return {
        scale: safeScale,
        x: clamp(finite(x, 0), bounds.minX, 0),
        y: clamp(finite(y, 0), bounds.minY, 0),
      };
    }

    _apply() {
      if (!this.viewport || !this.canvas) return;
      const zoomed = this.state.scale > 1.0001;
      if (!zoomed) this.state = { scale: this.state.scale, x: 0, y: 0 };
      this.viewport.classList.toggle("zoomed", zoomed);
      this.canvas.style.transform = `translate3d(${this.state.x}px, ${this.state.y}px, 0) scale(${this.state.scale})`;
      this.canvas.classList.add("ready");
    }

    _clampAndApply() {
      this.state = this._clampState(this.state.scale, this.state.x, this.state.y);
      this._apply();
      this._saveState();
    }

    _cancelPendingHold(target) {
      if (!target?.dispatchEvent) return;
      const init = { bubbles: true, composed: true, cancelable: false, pointerType: "touch" };
      const event = typeof PointerEvent === "function" ? new PointerEvent("pointercancel", init) : new Event("pointercancel", init);
      target.dispatchEvent(event);
    }

    _touchStart(event) {
      if (event.touches.length === 1) {
        const touch = event.touches[0];
        this.session = {
          startedAt: performance.now(), maxTouches: 1, moved: false, multi: false,
          startX: touch.clientX, startY: touch.clientY, startState: { ...this.state }, target: event.composedPath?.()[0] || event.target,
        };
        return;
      }
      if (event.touches.length !== 2) return;
      const mid = this._midpoint(event.touches);
      const rect = this.viewport.getBoundingClientRect();
      const localX = mid.x - rect.left - this.canvas.offsetLeft;
      const localY = mid.y - rect.top - this.canvas.offsetTop;
      const nativeScrollY = this.state.scale <= 1 ? this.viewport.scrollTop : 0;
      this.session = {
        ...(this.session || {}), startedAt: this.session?.startedAt || performance.now(), maxTouches: 2, moved: false, multi: true,
        distance: Math.max(1, this._distance(event.touches)), scale: this.state.scale,
        contentX: (localX - this.state.x) / this.state.scale,
        contentY: (localY + nativeScrollY - this.state.y) / this.state.scale,
        midX: mid.x, midY: mid.y, target: this.session?.target || event.target,
      };
      this._cancelPendingHold(this.session.target);
      this.suppressClicksUntil = Date.now() + CLICK_GUARD;
      event.preventDefault();
    }

    _touchMove(event) {
      if (!this.session) return;
      if (this.session.multi && event.touches.length === 2) {
        const mid = this._midpoint(event.touches);
        const currentDistance = Math.max(1, this._distance(event.touches));
        const delta = Math.hypot(mid.x - this.session.midX, mid.y - this.session.midY);
        if (!this.session.moved && Math.abs(currentDistance - this.session.distance) < PAN_THRESHOLD && delta < PAN_THRESHOLD) return;
        this.session.moved = true;
        const rect = this.viewport.getBoundingClientRect();
        const localX = mid.x - rect.left - this.canvas.offsetLeft;
        const localY = mid.y - rect.top - this.canvas.offsetTop;
        const scale = clamp(this.session.scale * currentDistance / this.session.distance, this._min(), this._max());
        if (scale > 1) this.viewport.scrollTop = 0;
        this.state = this._clampState(scale, localX - this.session.contentX * scale, localY - this.session.contentY * scale);
        this._apply();
        this.suppressClicksUntil = Date.now() + CLICK_GUARD;
        event.preventDefault();
        return;
      }
      if (this.state.scale <= 1 || event.touches.length !== 1 || this.session.multi) return;
      const touch = event.touches[0];
      const dx = touch.clientX - this.session.startX;
      const dy = touch.clientY - this.session.startY;
      if (!this.session.moved && Math.hypot(dx, dy) < PAN_THRESHOLD) return;
      if (!this.session.moved) this._cancelPendingHold(this.session.target);
      this.session.moved = true;
      this.state = this._clampState(this.session.startState.scale, this.session.startState.x + dx, this.session.startState.y + dy);
      this._apply();
      this.suppressClicksUntil = Date.now() + CLICK_GUARD;
      event.preventDefault();
    }

    _touchEnd(event) {
      if (!this.session || event.touches.length) return;
      const session = this.session;
      const twoFingerTap = session.multi && !session.moved && performance.now() - session.startedAt <= TAP_DURATION;
      if (session.moved && this.state.scale >= 0.97 && this.state.scale <= 1.03) {
        this.reset(true);
      } else if (twoFingerTap) {
        const now = performance.now();
        if (now - this.lastTwoFingerTap <= DOUBLE_TAP_GAP) {
          this.lastTwoFingerTap = 0;
          this.reset(true);
        } else {
          this.lastTwoFingerTap = now;
        }
      } else {
        this._clampAndApply();
      }
      if (session.moved || session.multi) this.suppressClicksUntil = Date.now() + CLICK_GUARD;
      this.session = null;
    }

    _guardActivation(event) {
      if (Date.now() >= this.suppressClicksUntil) return;
      event.preventDefault();
      event.stopPropagation();
      event.stopImmediatePropagation?.();
    }

    reset(showStatus = false) {
      this.state = { scale: 1, x: 0, y: 0 };
      if (this.viewport) this.viewport.scrollTop = 0;
      this._apply();
      this._saveState();
      if (showStatus) {
        const status = this.root.querySelector?.(".scale-status");
        status?.classList.add("visible");
        window.setTimeout(() => status?.classList.remove("visible"), 1100);
      }
    }

    resetPosition() {
      if (this.viewport) this.viewport.scrollTop = 0;
      this.state = this._clampState(this.state.scale, 0, 0);
      this._apply();
      this._saveState();
    }

    contextChanged() {
      this._loadState();
      this.resetPosition();
    }

    destroy() { this.observer.disconnect(); this._detach(); }
  }

  function attach(host, options = {}) {
    if (!host?.shadowRoot) return null;
    const existing = controllers.get(host);
    if (existing) { existing.bind(); return existing; }
    const controller = new ZoomController(host, options);
    controllers.set(host, controller);
    return controller;
  }

  function detach(host) {
    const controller = controllers.get(host);
    if (!controller) return;
    controller.destroy();
    controllers.delete(host);
  }

  function discover(root = document) {
    const visit = (node) => {
      if (!node) return;
      if (node.nodeType === Node.ELEMENT_NODE) {
        if (AUTO_TARGETS.has(node.tagName) || node.getAttribute?.("data-nikas-panel-zoom") === "true") attach(node);
        if (node.shadowRoot) visit(node.shadowRoot);
      }
      for (const child of node.children || node.childNodes || []) visit(child);
    };
    visit(root);
  }

  window.NikasPanelZoom = { version: 2, attach, detach, discover, defaults: { min: DEFAULT_MIN, max: DEFAULT_MAX } };
  const observer = new MutationObserver((records) => {
    for (const record of records) for (const node of record.addedNodes) discover(node);
  });
  observer.observe(document.documentElement, { childList: true, subtree: true });
  discover(document);
})();
// END custom_components/nikas_notifications/frontend/src/zoom-controller.js

// BEGIN custom_components/nikas_notifications/frontend/src/panel.js
/* NikaS Notifications. Text from HA is escaped before insertion. */
const NN_TABS=[['attention','mdi:bell-alert-outline','Внимание'],['history','mdi:history','История'],['delivery','mdi:send-outline','Доставка'],['settings','mdi:cog-outline','Настройки']];
const nnEsc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const nnLocalRoute=value=>typeof value==='string'&&value.startsWith('/')&&!value.startsWith('//')&&!/[\\\x00-\x1f\x7f]/.test(value);
const nnSeverity={info:'Информация',warning:'Внимание',urgent:'Срочно',critical:'Критично'};
const nnAssessment={active:'активно',inactive:'неактивно',unknown:'неизвестно'};
const nnQuality={verified:'подтверждено',stale:'устарело',unavailable:'недоступно',invalid:'некорректно'};
const nnStatus={pending:'Ожидает',submitting:'Отправляется',submitted:'Передано службе',failed:'Ошибка отправки',unknown:'Результат неизвестен',cancelled:'Отменено'};
class NikasNotificationsPanel extends HTMLElement {
 constructor(){super();this.attachShadow({mode:'open'});this.tab='attention';this.snapshot=null;this.draft=null;this.dirty=false;this.error='';this._loading=false;this._inflight=false;this._manualSeq=0;this._manualBusy=false;}
 set hass(value){const initial=!this._hass;this._hass=value;this.syncTheme();if(initial&&this.isConnected)this.refresh();}
 get hass(){return this._hass;}
 connectedCallback(){this.mount();if(this._hass)this.refresh();this.timer=setInterval(()=>this.refresh(),30000);}
 disconnectedCallback(){clearInterval(this.timer);clearTimeout(this._refreshResultTimer);this._manualSeq++;this._manualBusy=false;this.refreshVisual('idle');this.removeGuard?.();window.NikasPanelZoom?.detach?.(this);}
 mount(){if(this.shadowRoot.querySelector('.nikas-shell')){this.activate();return;}this.shadowRoot.innerHTML=`<style>${nikasShellV2Styles()}
 /* Reserve usable text width at narrow panel sizes without moving the canonical rails or shrinking the 11px version font. */
 @container nikas-panel (max-width:429px){.nikas-shell__title{padding-inline:6px}.nikas-shell__title small{inline-size:100%;letter-spacing:-.12px}}
 @container nikas-panel (max-width:359px){.nikas-shell__title{padding-inline:2px}}
 @container nikas-panel (max-width:340px){.nikas-shell__title small{font-size:11px}}
 .refresh-status{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}.refresh-busy ha-icon{animation:nn-spin .9s linear infinite}.refresh-busy{outline:2px solid currentColor;outline-offset:-3px}@keyframes nn-spin{to{transform:rotate(360deg)}}@media(prefers-reduced-motion:reduce){.refresh-busy ha-icon{animation:none}}
 .cards{display:grid;gap:12px}.card{border:1px solid var(--divider-color,#dfe3e8);border-radius:18px;background:var(--card-background-color,#fff);padding:16px;box-shadow:0 4px 14px rgba(0,0,0,.05);overflow-wrap:anywhere}.card h2,.card h3{margin:0 0 8px;font-size:18px}.card p{margin:8px 0;line-height:1.4}.muted{color:var(--secondary-text-color,#68737d);font-size:14px}.severity{font-weight:700}.critical,.urgent{color:#d34b38}.warning{color:#b87500}.actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}.action{border:1px solid var(--divider-color,#dfe3e8);border-radius:12px;background:var(--card-background-color,#fff);color:var(--primary-text-color,#15191d);padding:10px 12px;min-height:44px;cursor:pointer}.action:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid var(--primary-color,#03a9d9);outline-offset:2px}.action:disabled{opacity:.5;cursor:default}.field{display:grid;gap:6px;margin:14px 0}.field input:not([type=checkbox]),.field select{width:100%;padding:10px;border:1px solid var(--divider-color,#dfe3e8);border-radius:10px;background:var(--card-background-color,#fff);color:inherit;font:inherit}.check{display:flex;align-items:start;gap:10px;margin:14px 0}.check input{margin-top:4px}.error{color:#c53932;font-weight:650}.badge{font-size:13px;color:var(--secondary-text-color,#68737d)}
 </style><div class="nikas-shell"><header class="nikas-shell__header"><button class="nikas-shell__side-action" id="menu" aria-label="Меню Home Assistant"><ha-icon icon="mdi:menu"></ha-icon></button><button class="nikas-shell__title" id="return-source" aria-label="На главную"><strong>Уведомления</strong><small id="versions">UI v0.1.0-beta005 / —</small></button><button class="nikas-shell__side-action nikas-shell__side-action--right nikas-shell__side-action--refresh" id="refresh" aria-label="Обновить" aria-busy="false"><ha-icon icon="mdi:refresh"></ha-icon></button><span id="refresh-status" class="refresh-status" role="status" aria-live="polite"></span></header><main class="nikas-shell__viewport canvas-viewport"><div class="nikas-shell__canvas work-canvas"><div class="nikas-shell__content"><div id="content"></div></div></div></main><nav class="nikas-shell__tabs" aria-label="Разделы">${NN_TABS.map(([id,icon,label])=>`<button class="nikas-shell__tab" data-tab="${id}" aria-label="${label}"><ha-icon icon="${icon}"></ha-icon><small>${label}</small></button>`).join('')}</nav></div>`;
 this.shadowRoot.getElementById('menu').onclick=()=>this.dispatchEvent(new CustomEvent('hass-toggle-menu',{bubbles:true,composed:true}));this.shadowRoot.getElementById('return-source').onclick=()=>navigateNikasShell('/home/overview');this.shadowRoot.getElementById('refresh').onclick=()=>this.manualRefresh();
 this.shadowRoot.querySelectorAll('[data-tab]').forEach(button=>button.onclick=()=>{this.tab=button.dataset.tab;this.error='';this.draw()});
 this.activate();this.syncTheme();this.draw();}
 activate(){this.removeGuard=createNikasShellScrollBoundaryGuard({host:this,viewport:this.shadowRoot.querySelector('.nikas-shell__viewport')});window.NikasPanelZoom?.attach(this,{min:.75,max:2});}
 syncTheme(){const btn=this.shadowRoot.getElementById('refresh');if(!btn)return;const value=this._hass?.themes?.darkMode;const rgb=getComputedStyle(this).backgroundColor.match(/[\d.]+/g)?.slice(0,3).map(Number);const dark=typeof value==='boolean'?value:rgb?.length===3&&(.299*rgb[0]+.587*rgb[1]+.114*rgb[2])<128;btn.dataset.nikasColorMode=dark?'dark':'light';}
 refreshVisual(state){const btn=this.shadowRoot.getElementById('refresh');if(!btn)return;const icon=btn.querySelector('ha-icon');const names={idle:'Обновить',busy:'Обновление данных',success:'Запрос обновления выполнен',error:'Не удалось обновить данные'};btn.setAttribute('aria-label',names[state]);btn.title=names[state];btn.disabled=state==='busy';btn.setAttribute('aria-busy',String(state==='busy'));this.shadowRoot.getElementById('refresh-status').textContent=state==='idle'?'':names[state];btn.classList.toggle('refresh-busy',state==='busy');icon.setAttribute('icon',state==='success'?'mdi:check':state==='error'?'mdi:alert-circle-outline':'mdi:refresh');icon.style.color=state==='success'?'#43a047':state==='error'?'#e53935':'';this.syncTheme();}
 async manualRefresh(){if(this._manualBusy||!this._hass)return;clearTimeout(this._refreshResultTimer);const seq=++this._manualSeq;this._manualBusy=true;this.refreshVisual('busy');const [ok]=await Promise.all([this.refresh(),new Promise(resolve=>setTimeout(resolve,900))]);if(seq!==this._manualSeq||!this.isConnected)return;this._manualBusy=false;this.refreshVisual(ok?'success':'error');this._refreshResultTimer=setTimeout(()=>{if(seq===this._manualSeq)this.refreshVisual('idle')},1400);}
 refresh(){if(!this._hass)return Promise.resolve(false);if(this._refreshPromise)return this._refreshPromise;this._refreshPromise=this.readSnapshot().finally(()=>{this._refreshPromise=null});return this._refreshPromise;}
 async readSnapshot(){try{const next=await this._hass.callWS({type:'nikas_notifications/get'});this.snapshot=next;const versions=this.shadowRoot.getElementById('versions');if(versions)versions.textContent='UI v0.1.0-beta005 / '+(next.integration_version||'—');if(!this.dirty){this.draft={...(next.settings||{})};this.draftRevision=next.revision;}this.readError='';return next.ready===true;}catch(_e){this.readError='Не удалось получить состояние центра уведомлений.';return false;}finally{this.syncTheme();this.draw();}}
 draw(){if(!this.isConnected||!this.shadowRoot.getElementById('content'))return;this.shadowRoot.querySelectorAll('[data-tab]').forEach(b=>{const active=b.dataset.tab===this.tab;b.classList.toggle('active',active);b.setAttribute('aria-current',active?'page':'false')});
 const target=this.shadowRoot.getElementById('content');if(this.tab==='settings'&&this.dirty&&this.snapshot?.ready&&!this.readError&&target.querySelector('[data-settings]')){this.updateNotice();return;}
 let html='';if(this.readError)html+=`<div class="card error" role="alert">${nnEsc(this.readError)}</div>`;if(this.readError){target.innerHTML=`<div class="cards">${html}<div id="notice" role="status"></div></div>`;this.updateNotice();return;}if(!this.snapshot&&!this.readError)html+='<div class="card" role="status">Загрузка уведомлений…</div>';else if(this.snapshot&&!this.snapshot.ready)html+=this.snapshot.error==='source_reconciling'?'<div class="card" role="status">Восстанавливаем события источника. Счётчик появится после полной сверки.</div>':'<div class="card error" role="alert">Хранилище уведомлений недоступно. Состояние и счётчик неизвестны.</div>';else if(this.snapshot?.ready){if(this.tab==='attention')html+=this.renderAttention();else if(this.tab==='history')html+=this.renderHistory();else if(this.tab==='delivery')html+=this.renderDelivery();else html+=this.renderSettings();}
 target.innerHTML=`<div class="cards">${html}<div id="notice" role="status"></div></div>`;this.bindContent();this.updateNotice();}
 updateNotice(){const el=this.shadowRoot.getElementById('notice');if(el)el.innerHTML=this.error?`<div class="card error" role="alert">${nnEsc(this.error)}</div>`:'';}
 renderAttention(){const rows=this.snapshot.problems||[];const count=Number.isInteger(this.snapshot.count)?String(this.snapshot.count):'неизвестно';const summary=`<div class="card">Открытых событий: <strong>${count}</strong></div>`;if(!rows.length)return summary+(count==='0'?'<div class="card">Нет открытых событий.</div>':'<div class="card">Список событий недоступен.</div>');return summary+rows.map((p,i)=>`<article class="card"><h2>${nnEsc(p.title||'Событие')}</h2><p class="severity ${nnEsc(p.severity)}">${nnEsc(nnSeverity[p.severity]||'Состояние неизвестно')}</p><p>${nnEsc(p.message)}</p><p class="muted">Оценка: ${nnEsc(nnAssessment[p.assessment]||'неизвестна')} · качество: ${nnEsc(nnQuality[p.quality]||'неизвестно')}${p.acknowledged?' · ознакомлен':''}${p.snoozed_until?' · отложено до '+nnEsc(p.snoozed_until):''}</p><div class="actions">${nnLocalRoute(p.url)?`<button class="action" data-open="${i}">Открыть</button>`:''}${this._hass?.user?.is_admin?`<button class="action" data-ack="${i}">Ознакомлен</button><button class="action" data-snooze="${i}">Отложить на 60 минут</button>`:''}</div></article>`).join('');}
 renderHistory(){const rows=this.snapshot.history||[];return rows.length?rows.map(p=>`<article class="card"><h2>${nnEsc(p.title||'Событие')}</h2><p>${nnEsc(p.message)}</p><p class="muted">Открыто: ${nnEsc(p.opened_at||'неизвестно')} · завершено: ${nnEsc(p.resolved_at||'неизвестно')}</p><p class="muted">Основание: ${nnEsc(p.resolution?.kind||'не указано')}</p></article>`).join(''):'<div class="card">История пока пуста.</div>';}
 renderDelivery(){const rows=this.snapshot.deliveries||[];return `<div class="card"><h2>Доставка</h2><p class="muted">Передача службе не подтверждает показ на iPhone.</p></div>`+(rows.length?rows.map(p=>`<article class="card"><h3>${nnEsc(nnStatus[p.status]||'Неизвестный статус')}</h3><p class="muted">${nnEsc(p.kind||'')} · попытка ${nnEsc(p.attempt??'—')} · ${nnEsc(p.updated_at||p.created_at||'')}</p></article>`).join(''):'<div class="card">Записей о доставке пока нет.</div>');}
 renderSettings(){const s=this.draft||{},admin=!!this._hass?.user?.is_admin;const options=(list,current)=>{const vals=(list||[]).map(x=>typeof x==='string'?x:x?.entity_id||x?.service||x?.name).filter(Boolean);return `<option value="">Не выбрано</option>`+vals.map(x=>`<option value="${nnEsc(x)}" ${current===x?'selected':''}>${nnEsc(x)}</option>`).join('')};return `<section class="card" data-settings><h2>Настройки</h2><p class="muted">Изменения не закрывают открытые события.</p><label class="check"><input type="checkbox" name="delivery_enabled" ${s.delivery_enabled?'checked':''} ${admin?'':'disabled'}> Отправлять push</label><label class="check"><input type="checkbox" name="ha_notifications_enabled" ${s.ha_notifications_enabled?'checked':''} ${admin?'':'disabled'}> Показывать сводку в Home Assistant</label><label class="check"><input type="checkbox" name="badge_owner_confirmed" ${s.badge_owner_confirmed?'checked':''} ${admin?'':'disabled'}> Подтверждаю, что этот центр управляет счётчиком приложения</label><label class="field">Действие отправки<select name="notify_service" ${admin?'':'disabled'}>${options(this.snapshot.notify_services,s.notify_service)}</select></label><label class="field">Объект обновления<select name="update_entity_id" ${admin?'':'disabled'}>${options(this.snapshot.update_entities,s.update_entity_id)}</select></label><label class="field">Репозиторий обновления<input name="update_repository" value="${nnEsc(s.update_repository)}" ${admin?'':'disabled'}></label>${admin?'<button class="action" data-save>Сохранить</button>':'<p class="muted">Изменять настройки может администратор.</p>'}<p class="muted">Интеграция: ${nnEsc(this.snapshot.integration_version||'неизвестно')} · UI v${nnEsc(this.snapshot.ui_version||'0.1.0-beta005')}</p></section>`;}
 bindContent(){this.shadowRoot.querySelectorAll('[data-open]').forEach(b=>b.onclick=()=>{const url=this.snapshot.problems[Number(b.dataset.open)]?.url;if(nnLocalRoute(url))navigateNikasShell(url)});this.shadowRoot.querySelectorAll('[data-ack],[data-snooze]').forEach(b=>b.onclick=()=>{const p=this.snapshot.problems[Number(b.dataset.ack??b.dataset.snooze)];const message={type:'nikas_notifications/'+(b.hasAttribute('data-ack')?'acknowledge':'snooze'),episode_id:p.episode_id,condition_revision:p.condition_revision};if(b.hasAttribute('data-snooze'))message.minutes=60;this.action(message)});this.shadowRoot.querySelectorAll('[data-settings] input,[data-settings] select').forEach(el=>el.addEventListener('input',()=>{this.dirty=true;this.draft[el.name]=el.type==='checkbox'?el.checked:el.value}));const save=this.shadowRoot.querySelector('[data-save]');if(save)save.onclick=()=>this.save();}
 async action(message){if(this._actionBusy)return;this._actionBusy=true;try{await this._hass.callWS(message);this.error='';await this.refresh()}catch(_e){this.error='Не удалось выполнить действие. Обновите состояние и повторите.';this.updateNotice()}finally{this._actionBusy=false}}
 async save(){const s=this.draft;if(s.delivery_enabled&&(!s.badge_owner_confirmed||!/^notify\.mobile_app_[a-z0-9_]+$/.test(s.notify_service||'')||!(this.snapshot.notify_services||[]).some(x=>(typeof x==='string'?x:x?.entity_id||x?.service||x?.name)===s.notify_service))){this.error='Для включения push выберите доступное действие и подтвердите управление счётчиком.';this.updateNotice();return;}try{await this._hass.callWS({type:'nikas_notifications/settings',revision:this.draftRevision,settings:{...s}});this.dirty=false;this.error='';await this.refresh()}catch(_e){this.error='Не удалось сохранить: настройки изменились или недоступны. Черновик сохранён в форме.';this.updateNotice()}}
}
customElements.define('nikas-notifications-panel',NikasNotificationsPanel);
// END custom_components/nikas_notifications/frontend/src/panel.js
