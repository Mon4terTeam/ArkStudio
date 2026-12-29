import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Eye, EyeOff, Maximize2, PanelLeftClose, PanelLeftOpen, PanelRightClose, PanelRightOpen, ZoomIn, ZoomOut } from "lucide-react";
import {
  brushThumbUrl,
  propThumbUrl,
  surfaceThumbUrl,
  tileSkinThumbUrl,
  tileThumbUrl,
} from "../api/client";
import {
  canvasToGrid,
  defaultSlotForTile,
  gridToCanvasCenter,
  gridToCanvasTopLeft,
  tileInRegion,
  type ViewportTransform,
} from "../engine/coords";
import {
  collectEffectiveTileOverlays,
  collectForbidTilesForCanvas,
  collectTrapVisibilityOverrides,
} from "../engine/affixes";
import { getCachedImage, subscribeImageLoads } from "../engine/imageCache";
import { BASE_TERRAINS, REGION_PALETTE, ROUTE_PALETTE } from "../engine/labels";
import { buildTileGrid, solveAStarSegment, type SolvedRoute } from "../engine/pathfinder";
import {
  buildVisualStops,
  formatWaitBadge,
  insertVisualStopInPlace,
  moveVisualStopInPlace,
  routeGeomSignature,
} from "../engine/routeStops";
import { buildBranchTimeline, buildWaveTimeline, simulateGhostsAtTime, solveAllProjectRoutes } from "../engine/waveSim";
import { useCatalogStore } from "../store/catalogStore";
import { useProjectStore } from "../store/projectStore";
import { useSessionStore } from "../store/sessionStore";
import { useWorkspaceStore, type RouteDisplayMode } from "../store/workspaceStore";
import { CHECKPOINT_TYPE, type EditorTile, type GridPos, type RouteModel } from "../types/project";
import { FloatingToolDock } from "./FloatingToolDock";
import { WaypointPopover } from "./WaypointPopover";

function drawChevron(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  angle: number,
  size: number,
  color: string
) {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(angle);
  ctx.strokeStyle = color;
  ctx.lineWidth = 2.1;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.beginPath();
  ctx.moveTo(-size * 0.65, -size * 0.65);
  ctx.lineTo(size * 0.45, 0);
  ctx.lineTo(-size * 0.65, size * 0.65);
  ctx.stroke();
  ctx.restore();
}

function drawPolylineWithArrows(
  ctx: CanvasRenderingContext2D,
  points: GridPos[],
  height: number,
  vp: ViewportTransform,
  color: string,
  lineWidth: number,
  dash: number[] | null,
  withArrows: boolean
) {
  if (points.length < 2) return;
  ctx.beginPath();
  points.forEach((pt, pi) => {
    const p = gridToCanvasCenter(pt.row, pt.col, height, vp);
    if (pi === 0) ctx.moveTo(p.x, p.y);
    else ctx.lineTo(p.x, p.y);
  });
  ctx.strokeStyle = color;
  ctx.lineWidth = lineWidth;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.setLineDash(dash || []);
  ctx.stroke();
  ctx.setLineDash([]);

  if (withArrows) {
    let accum = vp.tileSize * 0.45;
    const step = Math.max(36, vp.tileSize * 0.92);
    for (let i = 0; i < points.length - 1; i++) {
      const a = gridToCanvasCenter(points[i].row, points[i].col, height, vp);
      const b = gridToCanvasCenter(points[i + 1].row, points[i + 1].col, height, vp);
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const len = Math.hypot(dx, dy);
      if (len < 1) continue;
      const ang = Math.atan2(dy, dx);
      let pos = accum;
      while (pos < len - 10) {
        const t = pos / len;
        drawChevron(ctx, a.x + dx * t, a.y + dy * t, ang, 4.8, color);
        pos += step;
      }
      accum = pos - len;
    }
  }
}

function distToSegment(px: number, py: number, x1: number, y1: number, x2: number, y2: number): number {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const l2 = dx * dx + dy * dy;
  if (l2 === 0) return Math.hypot(px - x1, py - y1);
  const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / l2));
  return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
}

export function TacticalCanvas() {
  const project = useProjectStore((s) => s.project);
  const activeLayer = useWorkspaceStore((s) => s.activeLayer);
  const activeTool = useWorkspaceStore((s) => s.activeTool);
  const selectedBaseTileKey = useWorkspaceStore((s) => s.selectedBaseTileKey);
  const selectedSurfacePattern = useWorkspaceStore((s) => s.selectedSurfacePattern);
  const selectedFuncTileKey = useWorkspaceStore((s) => s.selectedFuncTileKey);
  const selection = useWorkspaceStore((s) => s.selection);
  const setSelection = useWorkspaceStore((s) => s.setSelection);

  const paintTileCell = useProjectStore((s) => s.paintTileCell);
  const paintCellSurface = useProjectStore((s) => s.paintCellSurface);
  const paintCellBrush = useProjectStore((s) => s.paintCellBrush);
  const addWaterBox = useProjectStore((s) => s.addWaterBox);
  const placePropAt = useProjectStore((s) => s.placePropAt);
  const placeLightAt = useProjectStore((s) => s.placeLightAt);
  const placeTrapAt = useProjectStore((s) => s.placeTrapAt);
  const eraseAtCell = useProjectStore((s) => s.eraseAtCell);
  const paintRegionCell = useProjectStore((s) => s.paintRegionCell);
  const toggleForbidLocationOnAffix = useProjectStore((s) => s.toggleForbidLocationOnAffix);
  const createRouteFromDraw = useProjectStore((s) => s.createRouteFromDraw);
  const mutateProject = useProjectStore((s) => s.mutateProject);
  const updateWaveAction = useProjectStore((s) => s.updateWaveAction);
  const updateBranchAction = useProjectStore((s) => s.updateBranchAction);
  const showToast = useSessionStore((s) => s.showToast);

  const hoveredRoute = useWorkspaceStore((s) => s.hoveredRoute);
  const setHoveredRoute = useWorkspaceStore((s) => s.setHoveredRoute);
  const hoveredEnemyId = useWorkspaceStore((s) => s.hoveredEnemyId);
  const hoveredTrapAlias = useWorkspaceStore((s) => s.hoveredTrapAlias);
  const activeRouteIsExtra = useWorkspaceStore((s) => s.activeRouteIsExtra);
  const activeRouteIndex = useWorkspaceStore((s) => s.activeRouteIndex);
  const setActiveRoute = useWorkspaceStore((s) => s.setActiveRoute);
  const routeDisplayMode = useWorkspaceStore((s) => s.routeDisplayMode);
  const setRouteDisplayMode = useWorkspaceStore((s) => s.setRouteDisplayMode);
  const showRoutesOutsideLayer3 = useWorkspaceStore((s) => s.showRoutesOutsideLayer3);
  const routeDrawing = useWorkspaceStore((s) => s.routeDrawing);
  const updateRouteDrawing = useWorkspaceStore((s) => s.updateRouteDrawing);
  const cancelRouteDrawing = useWorkspaceStore((s) => s.cancelRouteDrawing);
  const pickingRouteFor = useWorkspaceStore((s) => s.pickingRouteFor);
  const setPickingRouteFor = useWorkspaceStore((s) => s.setPickingRouteFor);
  const popoverStop = useWorkspaceStore((s) => s.popoverStop);
  const setPopoverStop = useWorkspaceStore((s) => s.setPopoverStop);
  const deckScope = useWorkspaceStore((s) => s.deckScope);
  const activeWaveScope = useWorkspaceStore((s) => s.activeWaveScope);
  const leftCollapsed = useWorkspaceStore((s) => s.leftCollapsed);
  const setLeftCollapsed = useWorkspaceStore((s) => s.setLeftCollapsed);
  const rightCollapsed = useWorkspaceStore((s) => s.rightCollapsed);
  const setRightCollapsed = useWorkspaceStore((s) => s.setRightCollapsed);
  const simTime = useWorkspaceStore((s) => s.simTime);
  const showGhosts = useWorkspaceStore((s) => s.showGhosts);
  const showWaters2D = useWorkspaceStore((s) => s.showWaters2D);
  const toggleShowWaters2D = useWorkspaceStore((s) => s.toggleShowWaters2D);
  const showRegions2D = useWorkspaceStore((s) => s.showRegions2D);
  const hiddenRegions2D = useWorkspaceStore((s) => s.hiddenRegions2D);
  const toggleShowRegions2D = useWorkspaceStore((s) => s.toggleShowRegions2D);
  const enemiesCatalog = useCatalogStore((s) => s.enemiesCatalog);
  const trapsCatalog = useCatalogStore((s) => s.trapsCatalog);
  const tilesCatalog = useCatalogStore((s) => s.tilesCatalog);

  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState({ w: 800, h: 520 });
  const [vp, setVp] = useState<ViewportTransform>({ offsetX: 32, offsetY: 56, tileSize: 48 });
  const [hoverCell, setHoverCell] = useState<{ row: number; col: number } | null>(null);
  const [hoverMidpoint, setHoverMidpoint] = useState<{
    isExtra: boolean;
    index: number;
    insertAtStop: number;
    x: number;
    y: number;
    row: number;
    col: number;
  } | null>(null);
  const [cursorStyle, setCursorStyle] = useState<string>("default");
  const [waterDrag, setWaterDrag] = useState<{ r0: number; c0: number; r1: number; c1: number } | null>(null);
  const [imgTick, setImgTick] = useState(0);

  const dragStateRef = useRef<{
    panning: boolean;
    painting: boolean;
    lastX: number;
    lastY: number;
    lastCellKey: string;
    routeHandle: { isExtra: boolean; index: number; part: "start" | "end" | "stop"; stopIdx?: number } | null;
    routeHandleMoved: boolean;
  }>({
    panning: false,
    painting: false,
    lastX: 0,
    lastY: 0,
    lastCellKey: "",
    routeHandle: null,
    routeHandleMoved: false,
  });

  // Subscribe to async image loads so Canvas2D repaints cleanly
  useEffect(() => {
    return subscribeImageLoads(() => setImgTick((t) => t + 1));
  }, []);

  // Resize observer
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (rect && rect.width > 10 && rect.height > 10) {
        setSize({ w: Math.floor(rect.width), h: Math.floor(rect.height) });
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Auto-fit map leaving clean room for top floating tool dock and bottom HUD
  const fitMap = useCallback(() => {
    if (!project) return;
    const padX = 48;
    const padTop = 64;
    const padBottom = 46;
    const availW = Math.max(120, size.w - padX * 2);
    const availH = Math.max(120, size.h - padTop - padBottom);
    const ts = Math.max(16, Math.min(72, Math.floor(Math.min(availW / project.width, availH / project.height))));
    const mapPxW = ts * project.width;
    const mapPxH = ts * project.height;
    setVp({
      tileSize: ts,
      offsetX: Math.floor((size.w - mapPxW) / 2),
      offsetY: Math.floor(padTop + (availH - mapPxH) / 2),
    });
  }, [project, size.w, size.h]);

  useEffect(() => {
    fitMap();
  }, [fitMap]);

  const tileGrid = useMemo(() => {
    if (!project) return [];
    return buildTileGrid(project.width, project.height, project.tiles);
  }, [project]);

  const finishRouteDraw = useCallback(
    (explicitEnd?: GridPos) => {
      const curDraw = useWorkspaceStore.getState().routeDrawing;
      if (!curDraw || !curDraw.start) {
        showToast("请先点击格子设置起点", "warn");
        return;
      }
      const cps = [...curDraw.checkpoints];
      let endPos = explicitEnd;
      if (!endPos) {
        if (cps.length > 0) {
          endPos = cps.pop()!.position;
        } else {
          showToast("请再点击终点格（或点击蓝门完成）", "warn");
          return;
        }
      }
      const newIdx = createRouteFromDraw(curDraw.isExtra, curDraw.motionMode, curDraw.start, endPos, cps);
      cancelRouteDrawing();
      if (curDraw.bindToAction) {
        const ref = curDraw.bindToAction;
        if (ref.scope === "main") {
          updateWaveAction(ref.waveIdx, ref.fragIdx, ref.actIdx, {
            routeIndex: newIdx,
            useExtraRoute: curDraw.isExtra ? true : undefined,
          });
        } else {
          updateBranchAction(ref.branchName, ref.phaseIdx, ref.actIdx, {
            routeIndex: newIdx,
            useExtraRoute: true,
          });
        }
        setActiveRoute(curDraw.isExtra, newIdx, false);
        setSelection({ kind: "action", ref });
      } else {
        setActiveRoute(curDraw.isExtra, newIdx, true);
      }
      showToast(`已创建 ${curDraw.isExtra ? `支#${newIdx + 1}` : `主#${newIdx + 1}`}`, "ok");
    },
    [
      cancelRouteDrawing,
      createRouteFromDraw,
      setActiveRoute,
      setSelection,
      showToast,
      updateBranchAction,
      updateWaveAction,
    ]
  );

  // Keyboard shortcuts for route drawing (Enter finish, Backspace pop point, Esc cancel)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT")) {
        return;
      }
      const ws = useWorkspaceStore.getState();
      if (ws.editorMode !== "edit") return;
      if (ws.routeDrawing) {
        if (e.key === "Escape") {
          e.preventDefault();
          ws.cancelRouteDrawing();
        } else if (e.key === "Enter") {
          e.preventDefault();
          finishRouteDraw();
        } else if (e.key === "Backspace") {
          e.preventDefault();
          ws.updateRouteDrawing((cur) => {
            if (cur.checkpoints.length > 0) return { ...cur, checkpoints: cur.checkpoints.slice(0, -1) };
            if (cur.start) return { ...cur, start: null };
            return cur;
          });
        }
        return;
      }
      if (e.key === "Escape") {
        if (ws.pickingRouteFor) ws.setPickingRouteFor(null);
        else if (ws.popoverStop) ws.setPopoverStop(null);
      } else if (e.key.toLowerCase() === "v") {
        ws.setActiveTool("select");
      } else if (e.key.toLowerCase() === "r" && ws.activeLayer === 3) {
        e.preventDefault();
        ws.startRouteDrawing();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [finishRouteDraw]);

  const solvedRoutes = useMemo(() => {
    if (!project) return { main: new Map(), extra: new Map() };
    return solveAllProjectRoutes(project);
  }, [project]);

  const timeline = useMemo(() => {
    if (!project) return { bars: [], totalDuration: 20 };
    return buildWaveTimeline(project);
  }, [project]);

  const enemySpeedMap = useMemo(() => {
    const m: Record<string, number> = {};
    for (const e of enemiesCatalog) m[e.id] = e.moveSpeed || 1.0;
    return m;
  }, [enemiesCatalog]);

  const enemyIconMap = useMemo(() => {
    const m: Record<string, string | null> = {};
    for (const e of enemiesCatalog) m[e.id] = e.icon_url ?? null;
    return m;
  }, [enemiesCatalog]);

  const trapIconMap = useMemo(() => {
    const m: Record<string, string | null> = {};
    for (const t of trapsCatalog) m[t.trap_id] = t.icon_url ?? null;
    return m;
  }, [trapsCatalog]);

  const activeTimelineBars = useMemo(() => {
    if (!project) return [];
    if (activeWaveScope.kind === "branch" && project.branches?.[activeWaveScope.name]) {
      return buildBranchTimeline(project, activeWaveScope.name).bars;
    }
    return timeline.bars;
  }, [project, activeWaveScope, timeline.bars]);

  const highlightedRoutesFromEnemy = useMemo(() => {
    const set = new Set<string>();
    if (!hoveredEnemyId || !project) return set;
    for (const bar of timeline.bars) {
      if (bar.action.actionType === 0 && bar.action.key === hoveredEnemyId) {
        set.add(`${bar.action.useExtraRoute ? "extra" : "main"}:${bar.action.routeIndex}`);
      }
    }
    for (const br of Object.values(project.branches || {})) {
      for (const ph of br.phases || []) {
        for (const act of ph.actions || []) {
          if (act.actionType === 0 && act.key === hoveredEnemyId) {
            set.add(`extra:${act.routeIndex}`);
          }
        }
      }
    }
    return set;
  }, [hoveredEnemyId, project, timeline.bars]);

  const tileNameMap = useMemo(() => {
    const m: Record<string, string> = {};
    for (const b of BASE_TERRAINS) m[b.tile_key] = b.shortLabel;
    for (const t of tilesCatalog) m[t.tile_key] = t.name;
    return m;
  }, [tilesCatalog]);

  // Main Canvas2D render loop
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !project) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.floor(size.w * dpr);
    canvas.height = Math.floor(size.h * dpr);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    ctx.save();
    ctx.scale(dpr, dpr);

    // Background
    ctx.fillStyle = "#0a0e16";
    ctx.fillRect(0, 0, size.w, size.h);

    // Subtle dot grid behind board
    ctx.fillStyle = "#162033";
    for (let gx = (vp.offsetX % 24) + 24; gx < size.w; gx += 24) {
      for (let gy = (vp.offsetY % 24) + 24; gy < size.h; gy += 24) {
        ctx.fillRect(gx, gy, 1.5, 1.5);
      }
    }

    const baseMap = new Map(BASE_TERRAINS.map((b) => [b.tile_key, b]));
    const tileMap = new Map<string, EditorTile>();
    for (const t of project.tiles) tileMap.set(`${t.row}_${t.col}`, t);
    const brushMap = new Map<string, (typeof project.brushes)[number]>();
    for (const br of project.brushes || []) brushMap.set(`${br.row}_${br.col}`, br);

    const selectedAffixId = selection?.kind === "affix" ? selection.id : null;
    const effectiveTileOverlays = collectEffectiveTileOverlays(
      project.tiles,
      project.affixes,
      selectedAffixId
    );
    const trapOverrides = collectTrapVisibilityOverrides(project.affixes, selectedAffixId);

    const TOXIC_DYNAMIC_KEYS = new Set([
      "tile_toxic",
      "tile_toxicroad",
      "tile_toxicwall",
      "tile_toxichill",
    ]);
    const CREEP_DYNAMIC_KEYS = new Set(["tile_creep", "tile_creepf"]);
    const REED_DYNAMIC_KEYS = new Set(["tile_reed", "tile_reedf", "tile_reedw"]);
    const ZI_GLYPH_MAP: Record<string, { char: string; color: string }> = {
      Fortune: { char: "福", color: "#fbbf24" },
      Highland: { char: "台", color: "#38bdf8" },
      Camp: { char: "兵", color: "#f87171" },
      Wall: { char: "壁", color: "#cbd5e1" },
    };

    const hiddenLayers = new Set(
      (project.visual_layers || []).filter((l) => l.initial_visible === false).map((l) => l.name)
    );

    // 1. Draw Tiles + Surface Patterns + Dynamic-State & Functional Overlays + Highland Bevel
    for (let r = 0; r < project.height; r++) {
      for (let c = 0; c < project.width; c++) {
        const t = tileMap.get(`${r}_${c}`);
        const tl = gridToCanvasTopLeft(r, c, project.height, vp);
        const ts = vp.tileSize;
        if (tl.x + ts < 0 || tl.x > size.w || tl.y + ts < 0 || tl.y > size.h) continue;

        if (!t || t.tile_key === "tile_empty") {
          ctx.fillStyle = "#070a10";
          ctx.fillRect(tl.x, tl.y, ts, ts);
          ctx.strokeStyle = "#162031";
          ctx.lineWidth = 0.6;
          ctx.strokeRect(tl.x + 0.5, tl.y + 0.5, ts - 1, ts - 1);
          continue;
        }

        const cellOverlay = effectiveTileOverlays.get(`${r}_${c}`);
        const effBb = cellOverlay?.effectiveBb || {};
        const prevBb = cellOverlay?.previewBb || effBb;

        const isToxicTile = TOXIC_DYNAMIC_KEYS.has(t.tile_key);
        const isCreepTile = CREEP_DYNAMIC_KEYS.has(t.tile_key);
        const isReedTile = REED_DYNAMIC_KEYS.has(t.tile_key);
        const isCharTile = t.tile_key === "tile_character";

        const toxicActive = isToxicTile && Number(effBb.dynamic ?? 0) >= 1;
        const toxicPreview = isToxicTile && !toxicActive && Number(prevBb.dynamic ?? 0) >= 1;
        const creepActive = isCreepTile && Number(effBb.mode ?? 0) >= 1;
        const creepPreview = isCreepTile && !creepActive && Number(prevBb.mode ?? 0) >= 1;
        const reedBurnActive = isReedTile && Number(effBb.mode ?? 0) >= 1;
        const reedBurnPreview = isReedTile && !reedBurnActive && Number(prevBb.mode ?? 0) >= 1;
        const ziEff = isCharTile ? String(effBb.zi_tile_type ?? "Empty") : "";
        const ziPrev = isCharTile ? String(prevBb.zi_tile_type ?? "Empty") : "";
        const isDormantDynamicTile =
          (isToxicTile && !toxicActive) || (isCreepTile && !creepActive);

        const basePreset = baseMap.get(t.tile_key);
        const slot = defaultSlotForTile(t);
        const cellSurf = project.tile_surface_overrides?.[`${r}_${c}`];
        const globalSurf = project.surface_overrides?.[slot];
        const surfUrl = cellSurf
          ? cellSurf.texture_url || surfaceThumbUrl(cellSurf.theme_id, cellSurf.slot)
          : globalSurf
          ? globalSurf.texture_url || surfaceThumbUrl(globalSurf.theme_id, globalSurf.slot)
          : surfaceThumbUrl(project.theme_id, slot);

        // Fallback base fill (distinct highland vs lowland vs forbidden luminance)
        ctx.fillStyle =
          basePreset?.color ||
          (t.height_type === 1
            ? t.buildable_type === 0
              ? "#343c4c"
              : "#8a96aa"
            : t.buildable_type === 0
            ? "#475162"
            : "#626f82");
        ctx.fillRect(tl.x, tl.y, ts, ts);

        // Real official surface pattern texture
        const surfImg = getCachedImage(surfUrl);
        if (surfImg) {
          ctx.save();
          ctx.globalAlpha = t.tile_key === "tile_start" || t.tile_key === "tile_end" ? 0.45 : 0.92;
          ctx.drawImage(surfImg, tl.x, tl.y, ts, ts);
          ctx.restore();
        }

        // Per-cell 3D Brush thumbnail (drawn UNDER dynamic overlays, highland bevel & deployable pip
        // so unpacked official stage meshes never mask 2D elevation or contract effects!)
        const cellBrush = brushMap.get(`${r}_${c}`);
        if (cellBrush) {
          const bUrl =
            cellBrush.thumb_url || brushThumbUrl(cellBrush.theme || project.theme_id, cellBrush.brush_id);
          const bImg = getCachedImage(bUrl);
          if (bImg) {
            ctx.save();
            ctx.translate(tl.x + ts / 2, tl.y + ts / 2);
            if (cellBrush.rotation_deg) ctx.rotate((cellBrush.rotation_deg * Math.PI) / 180);
            ctx.drawImage(bImg, -ts / 2, -ts / 2, ts, ts);
            ctx.restore();
          } else {
            ctx.strokeStyle = "rgba(245, 158, 11, 0.55)";
            ctx.lineWidth = 1.25;
            ctx.strokeRect(tl.x + 2, tl.y + 2, ts - 4, ts - 4);
          }
        }

        // Subtle matte darkening on unbuildable highland (tile_forbidden / tile_toxichill)
        // so deployable ranged highground vs forbidden wall pop apart immediately in 2D
        if (t.height_type === 1 && t.buildable_type === 0) {
          ctx.fillStyle = "rgba(10, 15, 26, 0.36)";
          ctx.fillRect(tl.x, tl.y, ts, ts);
        }

        // Functional tile visual swatch overlay (skip dormant dynamic containers like inactive tile_toxic*/tile_creep*)
        const isBase = baseMap.has(t.tile_key);
        const cs = t.custom_skin;
        const skinThumb =
          cs && (cs.kind === "variant" || cs.kind === "brush" || cs.kind === "prop")
            ? cs.thumb_url ||
              (cs.kind === "variant"
                ? tileSkinThumbUrl(cs.variant_id)
                : cs.kind === "brush"
                ? brushThumbUrl(cs.theme_id, cs.asset_id)
                : propThumbUrl(cs.theme_id, cs.asset_id))
            : null;
        if (skinThumb) {
          const skImg = getCachedImage(skinThumb);
          if (skImg) {
            ctx.save();
            ctx.translate(tl.x + ts / 2, tl.y + ts / 2);
            if (cs && "rotation_deg" in cs && cs.rotation_deg) {
              ctx.rotate((cs.rotation_deg * Math.PI) / 180);
            }
            ctx.drawImage(skImg, -ts / 2 + 1, -ts / 2 + 1, ts - 2, ts - 2);
            ctx.restore();
          }
        } else if (
          !isBase &&
          !isDormantDynamicTile &&
          cs?.kind !== "hidden" &&
          !t.hide_default_overlay
        ) {
          const ftImg = getCachedImage(tileThumbUrl(t.tile_key));
          if (ftImg) {
            ctx.drawImage(ftImg, tl.x + 1, tl.y + 1, ts - 2, ts - 2);
          } else {
            ctx.fillStyle = "rgba(56, 189, 248, 0.25)";
            ctx.fillRect(tl.x + 2, tl.y + 2, ts - 4, ts - 4);
          }
        }

        // Active / Preview dynamic-state tile overlays (driven by tile blackboard + Layer 4 map_tile_blackb_*)
        if (toxicActive || toxicPreview) {
          ctx.save();
          ctx.fillStyle = toxicActive
            ? "rgba(217, 70, 239, 0.30)"
            : "rgba(232, 121, 249, 0.18)";
          ctx.fillRect(tl.x + 1, tl.y + 1, ts - 2, ts - 2);
          ctx.strokeStyle = toxicActive ? "#e879f9" : "#f0abfc";
          ctx.lineWidth = toxicActive ? 2 : 1.5;
          if (!toxicActive) ctx.setLineDash([4, 3]);
          ctx.strokeRect(tl.x + 2, tl.y + 2, ts - 4, ts - 4);
          ctx.setLineDash([]);
          ctx.restore();
        } else if (creepActive || creepPreview) {
          ctx.save();
          ctx.fillStyle = creepActive
            ? "rgba(45, 212, 191, 0.34)"
            : "rgba(45, 212, 191, 0.18)";
          ctx.fillRect(tl.x + 1, tl.y + 1, ts - 2, ts - 2);
          ctx.strokeStyle = "#2dd4bf";
          ctx.lineWidth = creepActive ? 2 : 1.5;
          if (!creepActive) ctx.setLineDash([4, 3]);
          ctx.strokeRect(tl.x + 2, tl.y + 2, ts - 4, ts - 4);
          ctx.setLineDash([]);
          ctx.restore();
        } else if (reedBurnActive || reedBurnPreview) {
          ctx.save();
          ctx.fillStyle = reedBurnActive
            ? "rgba(249, 115, 22, 0.38)"
            : "rgba(251, 146, 60, 0.22)";
          ctx.fillRect(tl.x + 1, tl.y + 1, ts - 2, ts - 2);
          ctx.strokeStyle = "#fb923c";
          ctx.lineWidth = reedBurnActive ? 2 : 1.5;
          if (!reedBurnActive) ctx.setLineDash([4, 3]);
          ctx.strokeRect(tl.x + 2, tl.y + 2, ts - 4, ts - 4);
          ctx.setLineDash([]);
          ctx.restore();
        } else if (isCharTile) {
          const glyphKey = ziEff && ziEff !== "Empty" ? ziEff : ziPrev;
          const isPreviewGlyph = (!ziEff || ziEff === "Empty") && ziPrev !== "Empty";
          const gSpec = ZI_GLYPH_MAP[glyphKey];
          if (gSpec && ts >= 22) {
            ctx.save();
            ctx.globalAlpha = isPreviewGlyph ? 0.65 : 0.96;
            ctx.font = `700 ${Math.max(11, Math.min(20, Math.floor(ts * 0.48)))}px system-ui, sans-serif`;
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillStyle = "rgba(9, 13, 22, 0.72)";
            ctx.beginPath();
            ctx.arc(tl.x + ts / 2, tl.y + ts / 2, ts * 0.3, 0, Math.PI * 2);
            ctx.fill();
            ctx.fillStyle = gSpec.color;
            ctx.fillText(gSpec.char, tl.x + ts / 2, tl.y + ts / 2 + 0.5);
            if (isPreviewGlyph) {
              ctx.strokeStyle = gSpec.color;
              ctx.setLineDash([3, 2]);
              ctx.lineWidth = 1.5;
              ctx.strokeRect(tl.x + 2, tl.y + 2, ts - 4, ts - 4);
              ctx.setLineDash([]);
            }
            ctx.restore();
          }
        }

        // Highland raised 3D bevel & rim drawn AFTER tile thumbnails so EVERY highland tile
        // (including tile_toxicwall, tile_toxichill, tile_reedw, tile_rarope, tile_bigforce...)
        // reads unmistakably as elevated terrain in 2D!
        if (t.height_type === 1) {
          const topH = Math.max(2.5, ts * 0.11);
          const botH = Math.max(3.5, ts * 0.15);
          ctx.fillStyle =
            t.buildable_type === 0 ? "rgba(203, 213, 225, 0.22)" : "rgba(248, 250, 252, 0.36)";
          ctx.fillRect(tl.x, tl.y, ts, topH);
          ctx.fillStyle = "rgba(226, 232, 240, 0.14)";
          ctx.fillRect(tl.x, tl.y, Math.max(1.5, ts * 0.06), ts - botH);
          ctx.fillStyle = "rgba(2, 6, 23, 0.58)";
          ctx.fillRect(tl.x, tl.y + ts - botH, ts, botH);
          ctx.strokeStyle =
            t.buildable_type === 0 ? "rgba(148, 163, 184, 0.5)" : "rgba(226, 232, 240, 0.72)";
          ctx.lineWidth = 1.25;
          ctx.strokeRect(tl.x + 1, tl.y + 1, ts - 2, ts - 2);
        }

        // Portal tint overlays for start/end/flystart
        if (t.tile_key === "tile_start" || t.tile_key === "tile_flystart") {
          ctx.fillStyle = "rgba(239, 68, 68, 0.34)";
          ctx.fillRect(tl.x, tl.y, ts, ts);
          ctx.strokeStyle = "#f87171";
          ctx.lineWidth = 2;
          ctx.strokeRect(tl.x + 2, tl.y + 2, ts - 4, ts - 4);
        } else if (t.tile_key === "tile_end") {
          ctx.fillStyle = "rgba(59, 130, 246, 0.36)";
          ctx.fillRect(tl.x, tl.y, ts, ts);
          ctx.strokeStyle = "#60a5fa";
          ctx.lineWidth = 2;
          ctx.strokeRect(tl.x + 2, tl.y + 2, ts - 4, ts - 4);
        } else if (t.tile_key === "tile_hole") {
          ctx.fillStyle = "rgba(6, 10, 18, 0.72)";
          ctx.fillRect(tl.x + 3, tl.y + 3, ts - 6, ts - 6);
          ctx.strokeStyle = "#475569";
          ctx.lineWidth = 1.5;
          ctx.strokeRect(tl.x + 3, tl.y + 3, ts - 6, ts - 6);
        }

        // Deployable corner indicator for ALL deployable tiles (including functional & dynamic tiles)
        if (ts >= 26 && t.buildable_type > 0) {
          ctx.fillStyle =
            t.buildable_type === 1
              ? "rgba(52, 211, 153, 0.85)"
              : t.buildable_type === 2
              ? "rgba(56, 189, 248, 0.9)"
              : "rgba(250, 204, 21, 0.9)";
          ctx.fillRect(tl.x + ts - 7, tl.y + 2.5, 4.5, 4.5);
        }

        // Grid line
        ctx.strokeStyle = "rgba(15, 23, 42, 0.55)";
        ctx.lineWidth = 1;
        ctx.strokeRect(tl.x + 0.5, tl.y + 0.5, ts - 1, ts - 1);

        // Subtle label for active functional tiles or portals at medium zoom (skip dormant dynamic containers)
        if (
          ts >= 36 &&
          ((!isBase && !isDormantDynamicTile) ||
            toxicPreview ||
            creepPreview ||
            t.tile_key === "tile_start" ||
            t.tile_key === "tile_end" ||
            t.tile_key === "tile_hole")
        ) {
          const lbl = toxicActive || toxicPreview
            ? "污染区"
            : creepActive || creepPreview
            ? "溟痕"
            : reedBurnActive || reedBurnPreview
            ? "燃芦苇"
            : tileNameMap[t.tile_key] || "";
          if (lbl) {
            ctx.font = `600 ${Math.max(9, Math.min(11, Math.floor(ts * 0.22)))}px system-ui, sans-serif`;
            ctx.textAlign = "center";
            ctx.textBaseline = "bottom";
            ctx.fillStyle = "rgba(7, 11, 18, 0.76)";
            ctx.fillRect(tl.x + 2, tl.y + ts - 14, ts - 4, 12);
            ctx.fillStyle = toxicActive || toxicPreview ? "#f5d0fe" : "#e2e8f0";
            ctx.fillText(lbl.slice(0, 4), tl.x + ts / 2, tl.y + ts - 3);
          }
        }
      }
    }

    // (Per-cell 3D Brushes are now composited inside Step 1 beneath highland bevel & contract overlays)

    // 3. Water Regions (respects 2D visibility toggle & per-water hidden_2d; never affects 3D)
    if (showWaters2D) {
      (project.waters || []).forEach((w, idx) => {
        if (w.hidden_2d) return;
        const loR = Math.min(w.r0, w.r1);
        const hiR = Math.max(w.r0, w.r1);
        const loC = Math.min(w.c0, w.c1);
        const hiC = Math.max(w.c0, w.c1);
        const topLeft = gridToCanvasTopLeft(hiR, loC, project.height, vp);
        const bw = (hiC - loC + 1) * vp.tileSize;
        const bh = (hiR - loR + 1) * vp.tileSize;
        const isSel = selection?.kind === "water" && selection.index === idx;
        ctx.fillStyle = "rgba(14, 165, 233, 0.34)";
        ctx.fillRect(topLeft.x, topLeft.y, bw, bh);
        ctx.strokeStyle = isSel ? "#facc15" : "#38bdf8";
        ctx.lineWidth = isSel ? 2.5 : 1.5;
        ctx.strokeRect(topLeft.x + 1, topLeft.y + 1, bw - 2, bh - 2);
      });
    }

    // Water drag preview
    if (waterDrag) {
      const loR = Math.min(waterDrag.r0, waterDrag.r1);
      const hiR = Math.max(waterDrag.r0, waterDrag.r1);
      const loC = Math.min(waterDrag.c0, waterDrag.c1);
      const hiC = Math.max(waterDrag.c0, waterDrag.c1);
      const topLeft = gridToCanvasTopLeft(hiR, loC, project.height, vp);
      ctx.fillStyle = "rgba(56, 189, 248, 0.38)";
      ctx.fillRect(topLeft.x, topLeft.y, (hiC - loC + 1) * vp.tileSize, (hiR - loR + 1) * vp.tileSize);
      ctx.strokeStyle = "#7dd3fc";
      ctx.setLineDash([5, 4]);
      ctx.lineWidth = 2;
      ctx.strokeRect(topLeft.x, topLeft.y, (hiC - loC + 1) * vp.tileSize, (hiR - loR + 1) * vp.tileSize);
      ctx.setLineDash([]);
    }

    // 4. 3D Props (respecting visual layer visibility; skip off-board outer backdrop props on 2D tactical grid)
    (project.props || []).forEach((pr, idx) => {
      if (pr.layer && hiddenLayers.has(pr.layer)) return;
      if (pr.layer === "原关外围景物") return;
      const tl = gridToCanvasTopLeft(pr.row, pr.col, project.height, vp);
      const isSel = selection?.kind === "prop" && selection.index === idx;
      const pUrl = pr.thumb_url || propThumbUrl(pr.theme || project.theme_id, pr.prop_id);
      const img = getCachedImage(pUrl);
      if (img) {
        ctx.drawImage(img, tl.x - vp.tileSize * 0.1, tl.y - vp.tileSize * 0.1, vp.tileSize * 1.2, vp.tileSize * 1.2);
      } else {
        ctx.fillStyle = "rgba(168, 85, 247, 0.45)";
        ctx.beginPath();
        ctx.arc(tl.x + vp.tileSize / 2, tl.y + vp.tileSize / 2, vp.tileSize * 0.3, 0, Math.PI * 2);
        ctx.fill();
      }
      if (isSel) {
        ctx.strokeStyle = "#facc15";
        ctx.lineWidth = 2;
        ctx.strokeRect(tl.x + 1, tl.y + 1, vp.tileSize - 2, vp.tileSize - 2);
      }
    });

    // 5. Named Regions Overlay (respects global showRegions2D & per-region hiddenRegions2D; never affects rules)
    if (showRegions2D) {
      const regionEntries = Object.entries(project.regions || {});
      regionEntries.forEach(([rname, rspec], rIdx) => {
        if (hiddenRegions2D[rname]) return;
        const color = REGION_PALETTE[rIdx % REGION_PALETTE.length];
        const isSel = selection?.kind === "region" && selection.name === rname;
        const fillAlpha = activeLayer === 2 ? (isSel ? 0.36 : 0.25) : isSel ? 0.28 : 0.16;
        const borderAlpha = activeLayer === 2 ? (isSel ? 0.98 : 0.9) : isSel ? 0.85 : 0.58;
        let labelAnchor: { x: number; y: number } | null = null;
        for (let r = 0; r < project.height; r++) {
          for (let c = 0; c < project.width; c++) {
            if (!tileInRegion(r, c, rspec)) continue;
            const tl = gridToCanvasTopLeft(r, c, project.height, vp);
            if (!labelAnchor) labelAnchor = tl;
            ctx.save();
            // Translucent warm fill
            ctx.fillStyle = color;
            ctx.globalAlpha = fillAlpha;
            ctx.fillRect(tl.x + 1, tl.y + 1, vp.tileSize - 2, vp.tileSize - 2);
            // Crisp diagonal hatch stripes inside cell
            ctx.beginPath();
            ctx.rect(tl.x + 2, tl.y + 2, vp.tileSize - 4, vp.tileSize - 4);
            ctx.clip();
            ctx.strokeStyle = color;
            ctx.globalAlpha = activeLayer === 2 ? 0.52 : 0.3;
            ctx.lineWidth = 1.25;
            const step = Math.max(8, Math.floor(vp.tileSize / 4));
            for (let d = -vp.tileSize; d < vp.tileSize * 2; d += step) {
              ctx.beginPath();
              ctx.moveTo(tl.x + d, tl.y);
              ctx.lineTo(tl.x + d - vp.tileSize, tl.y + vp.tileSize);
              ctx.stroke();
            }
            ctx.restore();

            // High-contrast dashed border
            ctx.save();
            ctx.strokeStyle = color;
            ctx.globalAlpha = borderAlpha;
            ctx.lineWidth = isSel ? 2.4 : 1.6;
            ctx.setLineDash([5, 3]);
            ctx.strokeRect(tl.x + 1.5, tl.y + 1.5, vp.tileSize - 3, vp.tileSize - 3);
            ctx.restore();
          }
        }
        if (labelAnchor) {
          ctx.save();
          ctx.font = "600 10px system-ui, sans-serif";
          ctx.fillStyle = "rgba(9, 13, 22, 0.9)";
          const tw = ctx.measureText(rname).width + 10;
          ctx.fillRect(labelAnchor.x + 2, labelAnchor.y + 2, tw, 16);
          ctx.strokeStyle = color;
          ctx.lineWidth = 1;
          ctx.strokeRect(labelAnchor.x + 2, labelAnchor.y + 2, tw, 16);
          ctx.fillStyle = color;
          ctx.textAlign = "left";
          ctx.textBaseline = "top";
          ctx.fillText(rname, labelAnchor.x + 7, labelAnchor.y + 4);
          ctx.restore();
        }
      });
    }

    // 6. Traps (with Official Icons + Live Layer 4 level_predefines_enable Overrides!)
    (project.traps || []).forEach((tr, idx) => {
      const ov = tr.alias ? trapOverrides.get(tr.alias) : undefined;
      const effHidden = ov?.effectiveHidden !== undefined ? ov.effectiveHidden : Boolean(tr.hidden);
      const previewDisabled = ov?.fromPreview && ov.previewHidden === true && !effHidden;
      const previewEnabled = ov?.fromPreview && ov.previewHidden === false && effHidden;
      const enabledByAffix = ov?.fromEnabled && ov.effectiveHidden === false && Boolean(tr.hidden);
      const disabledByAffix = ov?.fromEnabled && ov.effectiveHidden === true && !Boolean(tr.hidden);

      const tl = gridToCanvasTopLeft(tr.row, tr.col, project.height, vp);
      const isSel = selection?.kind === "trap" && selection.index === idx;
      const isAliasHovered = Boolean(hoveredTrapAlias && tr.alias && tr.alias === hoveredTrapAlias);
      const pad = Math.max(3, vp.tileSize * 0.1);
      const box = vp.tileSize - pad * 2;
      const img = getCachedImage(trapIconMap[tr.trap_id] ?? null);
      ctx.save();
      if (effHidden && !previewEnabled) ctx.globalAlpha = disabledByAffix ? 0.3 : 0.48;
      else if (previewEnabled) ctx.globalAlpha = 0.85;
      if (img) {
        ctx.drawImage(img, tl.x + pad, tl.y + pad, box, box);
      } else {
        ctx.fillStyle = "#f59e0b";
        ctx.fillRect(tl.x + pad, tl.y + pad, box, box);
      }
      ctx.strokeStyle =
        isSel || isAliasHovered
          ? "#facc15"
          : enabledByAffix || previewEnabled
          ? "#34d399"
          : disabledByAffix || previewDisabled
          ? "#f87171"
          : "#fbbf24";
      ctx.lineWidth =
        isSel || isAliasHovered
          ? 2.8
          : enabledByAffix || disabledByAffix || previewEnabled || previewDisabled
          ? 2
          : 1.5;
      if (effHidden || previewEnabled || previewDisabled) ctx.setLineDash([4, 3]);
      ctx.strokeRect(tl.x + pad, tl.y + pad, box, box);
      ctx.setLineDash([]);
      if (disabledByAffix || previewDisabled) {
        ctx.strokeStyle = "#f87171";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(tl.x + pad + 2, tl.y + pad + 2);
        ctx.lineTo(tl.x + pad + box - 2, tl.y + pad + box - 2);
        ctx.stroke();
      }
      ctx.restore();
    });

    // 7. Local Lights Halos (Layer 1)
    if (activeLayer === 1) {
      (project.lights || []).forEach((lt, idx) => {
        const ctr = gridToCanvasCenter(lt.row, lt.col, project.height, vp);
        const isSel = selection?.kind === "light" && selection.index === idx;
        const [cr, cg, cb] = lt.color || [1, 0.85, 0.6];
        const rgb = `${Math.round(cr * 255)}, ${Math.round(cg * 255)}, ${Math.round(cb * 255)}`;
        const rad = Math.max(18, (lt.range || 5) * vp.tileSize * 0.32);
        const grad = ctx.createRadialGradient(ctr.x, ctr.y, 2, ctr.x, ctr.y, rad);
        grad.addColorStop(0, `rgba(${rgb}, 0.55)`);
        grad.addColorStop(1, `rgba(${rgb}, 0)`);
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.arc(ctr.x, ctr.y, rad, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = `rgb(${rgb})`;
        ctx.strokeStyle = isSel ? "#ffffff" : "#0b0f17";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(ctr.x, ctr.y, isSel ? 7 : 5.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
      });
    }

    // 8. Routes (Focus + Deduplicated 10% Ghost Dashed, Directional Chevrons, Unified Draggable Stops)
    const showRoutesNow = activeLayer === 3 ? routeDisplayMode !== "none" : showRoutesOutsideLayer3;
    if (showRoutesNow) {
      type ScopedRouteItem = { rt: RouteModel; idx: number; isExtra: boolean; solved: SolvedRoute };
      const pool: ScopedRouteItem[] = [];
      const seenKeys = new Set<string>();
      const pushFrom = (arr: (RouteModel | null)[] | undefined, solvedMap: Map<number, SolvedRoute>, isExtra: boolean) => {
        (arr || []).forEach((rt, idx) => {
          if (!rt) return;
          const solved = solvedMap.get(idx);
          if (!solved) return;
          const k = `${isExtra ? "extra" : "main"}:${idx}`;
          if (seenKeys.has(k)) return;
          seenKeys.add(k);
          pool.push({ rt, idx, isExtra, solved });
        });
      };

      // Scope-aware pool: in Main Flow don't flood canvas with extra_routes; in Branches show extra_routes
      if (deckScope === "branches") {
        pushFrom(project.extra_routes, solvedRoutes.extra, true);
      } else {
        pushFrom(project.routes, solvedRoutes.main, false);
      }
      // Always include active / hovered / enemy-highlighted routes even if across scope
      const ensureOne = (isExtra: boolean, idx: number) => {
        const k = `${isExtra ? "extra" : "main"}:${idx}`;
        if (seenKeys.has(k)) return;
        const arr = isExtra ? project.extra_routes : project.routes;
        const rt = arr?.[idx];
        const solved = isExtra ? solvedRoutes.extra.get(idx) : solvedRoutes.main.get(idx);
        if (rt && solved) {
          seenKeys.add(k);
          pool.push({ rt, idx, isExtra, solved });
        }
      };
      ensureOne(activeRouteIsExtra, activeRouteIndex);
      if (hoveredRoute) ensureOne(hoveredRoute.isExtra, hoveredRoute.index);
      for (const rk of highlightedRoutesFromEnemy) {
        const [kind, rawIdx] = rk.split(":");
        ensureOne(kind === "extra", Number(rawIdx));
      }

      const focused: Array<ScopedRouteItem & { isActive: boolean; isHovered: boolean; isFromEnemy: boolean }> = [];
      const ghostsBg: ScopedRouteItem[] = [];

      for (const item of pool) {
        const k = `${item.isExtra ? "extra" : "main"}:${item.idx}`;
        const isActive =
          !routeDrawing &&
          ((activeLayer === 3 && activeRouteIsExtra === item.isExtra && activeRouteIndex === item.idx) ||
            (selection?.kind === "route" && selection.isExtra === item.isExtra && selection.index === item.idx));
        const isHovered =
          hoveredRoute !== null && hoveredRoute.isExtra === item.isExtra && hoveredRoute.index === item.idx;
        const isFromEnemy = highlightedRoutesFromEnemy.has(k);

        if (isActive || isHovered || isFromEnemy || routeDisplayMode === "all") {
          focused.push({ ...item, isActive, isHovered, isFromEnemy });
        } else if (routeDisplayMode === "focus_ghost" || pickingRouteFor) {
          ghostsBg.push(item);
        }
      }

      // 8a. Visually deduplicated 10% Ghost Dashed background routes
      const drawnGhostSigs = new Set<string>();
      for (const item of ghostsBg) {
        const sig = routeGeomSignature(item.solved);
        if (sig && drawnGhostSigs.has(sig)) continue;
        if (sig) drawnGhostSigs.add(sig);
        const color = ROUTE_PALETTE[(item.idx + (item.isExtra ? 4 : 0)) % ROUTE_PALETTE.length];
        ctx.save();
        ctx.globalAlpha = pickingRouteFor ? 0.28 : 0.12;
        for (const leg of item.solved.legs) {
          if (leg.kind === "wait" || leg.points.length < 2) continue;
          drawPolylineWithArrows(
            ctx,
            leg.points,
            project.height,
            vp,
            leg.unreachable ? "#ef4444" : color,
            pickingRouteFor ? 2.2 : 1.7,
            [4, 5],
            false
          );
        }
        ctx.restore();
      }

      // 8b. Focused / Hovered / All routes
      for (const item of focused) {
        const color = ROUTE_PALETTE[(item.idx + (item.isExtra ? 4 : 0)) % ROUTE_PALETTE.length];
        const isAllNonFocus = routeDisplayMode === "all" && !item.isActive && !item.isHovered && !item.isFromEnemy;
        const isHoverOnly = item.isHovered && !item.isActive && !item.isFromEnemy;

        ctx.save();
        ctx.globalAlpha = activeLayer !== 3 ? 0.65 : isHoverOnly ? 0.75 : isAllNonFocus ? 0.85 : 1.0;
        if (item.isActive || item.isFromEnemy) {
          ctx.shadowColor = color;
          ctx.shadowBlur = 9;
        }

        for (const leg of item.solved.legs) {
          if (leg.kind === "wait" || leg.points.length < 2) continue;
          const dash = leg.unreachable
            ? [6, 5]
            : leg.kind === "fly" || leg.kind === "teleport"
            ? [7, 5]
            : item.isExtra
            ? [10, 4]
            : null;
          const strokeColor = leg.unreachable ? "#ef4444" : leg.kind === "teleport" ? "#c084fc" : color;
          drawPolylineWithArrows(
            ctx,
            leg.points,
            project.height,
            vp,
            strokeColor,
            item.isActive ? 3.6 : 2.4,
            dash,
            !isAllNonFocus
          );
        }
        ctx.shadowBlur = 0;

        // Handles & unified spatial stops
        const sp = gridToCanvasCenter(item.rt.startPosition.row, item.rt.startPosition.col, project.height, vp);
        const ep = gridToCanvasCenter(item.rt.endPosition.row, item.rt.endPosition.col, project.height, vp);
        const { stops, startWaitTime, startWaitType } = buildVisualStops(item.rt);

        ctx.fillStyle = item.isExtra ? "#c084fc" : "#f43f5e";
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = item.isActive ? 2 : 1.4;
        ctx.beginPath();
        ctx.arc(sp.x, sp.y, item.isActive ? 8.5 : 5.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        if (item.isActive) {
          ctx.fillStyle = "#ffffff";
          ctx.font = "800 8.5px system-ui, sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText("起", sp.x, sp.y + 0.5);
        }

        ctx.fillStyle = "#0ea5e9";
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = item.isActive ? 2 : 1.4;
        ctx.beginPath();
        ctx.arc(ep.x, ep.y, item.isActive ? 8.5 : 5.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        if (item.isActive) {
          ctx.fillStyle = "#ffffff";
          ctx.font = "800 8.5px system-ui, sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText("终", ep.x, ep.y + 0.5);
        }

        if (!isAllNonFocus || item.isActive) {
          stops.forEach((st, si) => {
            const p = gridToCanvasCenter(st.position.row, st.position.col, project.height, vp);
            const isPop =
              popoverStop !== null &&
              popoverStop.isExtra === item.isExtra &&
              popoverStop.index === item.idx &&
              popoverStop.stopIdx === si;
            const hasWait = st.waitTime > 0;
            ctx.fillStyle = st.type === CHECKPOINT_TYPE.APPEAR_AT_POS ? "#a855f7" : color;
            ctx.strokeStyle = isPop ? "#facc15" : hasWait ? "#fbbf24" : "#0b0f17";
            ctx.lineWidth = isPop || hasWait ? 2.4 : 1.8;
            ctx.beginPath();
            ctx.arc(p.x, p.y, item.isActive ? 8.8 : 6.5, 0, Math.PI * 2);
            ctx.fill();
            ctx.stroke();
            ctx.fillStyle = "#ffffff";
            ctx.font = "800 9px system-ui, sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(st.type === CHECKPOINT_TYPE.APPEAR_AT_POS ? "现" : String(si + 1), p.x, p.y + 0.5);

            if (hasWait && (item.isActive || item.isHovered)) {
              const wText = formatWaitBadge(st.waitType, st.waitTime);
              ctx.font = "700 9px system-ui, sans-serif";
              const bw = ctx.measureText(wText).width + 8;
              const bx = p.x + 10;
              const by = p.y - 15;
              const isRelTime = st.waitType !== CHECKPOINT_TYPE.WAIT_FOR_SECONDS;
              ctx.fillStyle = isRelTime ? "rgba(168, 85, 247, 0.95)" : "rgba(245, 158, 11, 0.95)";
              ctx.beginPath();
              ctx.roundRect(bx, by, bw, 14, 4);
              ctx.fill();
              ctx.fillStyle = isRelTime ? "#ffffff" : "#0b0f17";
              ctx.textAlign = "center";
              ctx.textBaseline = "middle";
              ctx.fillText(wText, bx + bw / 2, by + 7.4);
            }
          });
        }

        if (item.isActive || item.isHovered || (isAllNonFocus && vp.tileSize >= 30)) {
          const flySuffix = item.rt.motionMode === 1 ? " 飞" : "";
          const swSuffix = startWaitTime > 0 ? ` ${formatWaitBadge(startWaitType, startWaitTime)}` : "";
          const tagText = `${item.isExtra ? `支#${item.idx + 1}` : `主#${item.idx + 1}`}${flySuffix}${swSuffix}`;
          ctx.font = "700 10px system-ui, sans-serif";
          const tw = ctx.measureText(tagText).width + 10;
          const tx = sp.x - tw / 2;
          const ty = sp.y - 23 - (isAllNonFocus ? (item.idx % 3) * 10 : 0);
          ctx.fillStyle = item.isExtra ? "rgba(38, 18, 62, 0.94)" : "rgba(11, 20, 34, 0.94)";
          ctx.strokeStyle = color;
          ctx.lineWidth = 1.1;
          ctx.beginPath();
          ctx.roundRect(tx, ty, tw, 16, 4);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = "#f8fafc";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(tagText, tx + tw / 2, ty + 8.3);
        }

        ctx.restore();
      }

      // Midpoint "+" insert affordance on active route
      if (hoverMidpoint && activeLayer === 3 && activeTool === "select" && !routeDrawing && !pickingRouteFor) {
        ctx.save();
        ctx.fillStyle = "#0ea5e9";
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 1.8;
        ctx.beginPath();
        ctx.arc(hoverMidpoint.x, hoverMidpoint.y, 7.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = "#ffffff";
        ctx.font = "800 11px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText("+", hoverMidpoint.x, hoverMidpoint.y + 0.5);
        ctx.restore();
      }
    }

    // 8.5. Live One-Stroke Route Drawing Preview (Rubber-band A*!)
    if (routeDrawing) {
      const col = routeDrawing.isExtra ? "#c084fc" : "#f43f5e";
      const isFly = routeDrawing.motionMode === 1;
      ctx.save();
      if (!routeDrawing.start) {
        if (hoverCell) {
          const c = gridToCanvasCenter(hoverCell.row, hoverCell.col, project.height, vp);
          ctx.fillStyle = "rgba(244, 63, 94, 0.28)";
          ctx.strokeStyle = "#f43f5e";
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.arc(c.x, c.y, 11, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = "#ffffff";
          ctx.font = "700 9.5px system-ui, sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText("起点", c.x, c.y);
        }
      } else {
        let prev: GridPos = routeDrawing.start;
        for (const cp of routeDrawing.checkpoints) {
          const seg = isFly
            ? { points: [prev, cp.position], reachable: true }
            : solveAStarSegment(tileGrid, prev, cp.position, true);
          drawPolylineWithArrows(
            ctx,
            seg.points,
            project.height,
            vp,
            seg.reachable ? col : "#ef4444",
            3.4,
            seg.reachable ? (isFly ? [7, 5] : null) : [5, 4],
            true
          );
          prev = cp.position;
        }
        if (hoverCell) {
          const seg = isFly
            ? { points: [prev, hoverCell], reachable: true }
            : solveAStarSegment(tileGrid, prev, hoverCell, true);
          ctx.globalAlpha = 0.88;
          drawPolylineWithArrows(
            ctx,
            seg.points,
            project.height,
            vp,
            seg.reachable ? "#38bdf8" : "#ef4444",
            2.8,
            [6, 5],
            true
          );
          ctx.globalAlpha = 1;
          const hc = gridToCanvasCenter(hoverCell.row, hoverCell.col, project.height, vp);
          const hTile = tileMap.get(`${hoverCell.row}_${hoverCell.col}`);
          const isBlue = hTile?.tile_key === "tile_end";
          ctx.fillStyle = isBlue ? "#0ea5e9" : seg.reachable ? "rgba(56,189,248,0.3)" : "rgba(239,68,68,0.35)";
          ctx.strokeStyle = isBlue ? "#ffffff" : seg.reachable ? "#38bdf8" : "#ef4444";
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.arc(hc.x, hc.y, isBlue ? 11.5 : 8.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
          if (isBlue || !seg.reachable) {
            ctx.fillStyle = "#ffffff";
            ctx.font = "700 9px system-ui, sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(isBlue ? "完成" : "受阻", hc.x, hc.y);
          }
        }
        const sp = gridToCanvasCenter(routeDrawing.start.row, routeDrawing.start.col, project.height, vp);
        ctx.fillStyle = col;
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(sp.x, sp.y, 8.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = "#ffffff";
        ctx.font = "800 8.5px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText("起", sp.x, sp.y + 0.5);

        routeDrawing.checkpoints.forEach((cp, ci) => {
          const p = gridToCanvasCenter(cp.position.row, cp.position.col, project.height, vp);
          ctx.fillStyle = col;
          ctx.strokeStyle = "#0b0f17";
          ctx.lineWidth = 1.8;
          ctx.beginPath();
          ctx.arc(p.x, p.y, 8, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = "#ffffff";
          ctx.font = "700 9px system-ui, sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(String(ci + 1), p.x, p.y + 0.5);
        });
      }
      ctx.restore();
    }

    // 9. Animated Ghost Enemies along routes (Main or Active Branch Timeline Playback!)
    if (showGhosts && simTime > 0) {
      const ghosts = simulateGhostsAtTime(project, solvedRoutes, activeTimelineBars, simTime, enemySpeedMap);
      for (const g of ghosts) {
        const p = gridToCanvasCenter(g.row, g.col, project.height, vp);
        const rPx = Math.max(10, vp.tileSize * 0.34);
        const icon = getCachedImage(enemyIconMap[g.enemyKey] ?? null);
        ctx.save();
        ctx.beginPath();
        ctx.arc(p.x, p.y, rPx, 0, Math.PI * 2);
        ctx.clip();
        if (icon) {
          ctx.drawImage(icon, p.x - rPx, p.y - rPx, rPx * 2, rPx * 2);
        } else {
          ctx.fillStyle = "#f97316";
          ctx.fillRect(p.x - rPx, p.y - rPx, rPx * 2, rPx * 2);
        }
        ctx.restore();
        ctx.strokeStyle = g.waiting ? "#facc15" : g.flying ? "#38bdf8" : "#fb923c";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(p.x, p.y, rPx, 0, Math.PI * 2);
        ctx.stroke();
      }
    }

    // 9.5. Affix Forbidden Deployment Tiles Overlay (global_forbid_location)
    const forbidTiles = collectForbidTilesForCanvas(project.affixes, selectedAffixId);
    for (const info of forbidTiles.values()) {
      if (info.row < 0 || info.row >= project.height || info.col < 0 || info.col >= project.width) {
        continue;
      }
      const tl = gridToCanvasTopLeft(info.row, info.col, project.height, vp);
      const ts = vp.tileSize;
      if (tl.x + ts < 0 || tl.x > size.w || tl.y + ts < 0 || tl.y > size.h) continue;

      const bright = info.selected;
      const alphaScale = info.enabled ? 1 : 0.45;

      ctx.save();
      // Translucent crimson fill
      ctx.fillStyle = bright
        ? `rgba(244, 63, 94, ${0.36 * alphaScale})`
        : `rgba(239, 68, 68, ${0.22 * alphaScale})`;
      ctx.fillRect(tl.x + 1, tl.y + 1, ts - 2, ts - 2);

      // Diagonal crimson hatch stripes
      ctx.save();
      ctx.beginPath();
      ctx.rect(tl.x + 2, tl.y + 2, ts - 4, ts - 4);
      ctx.clip();
      ctx.strokeStyle = bright ? "#fda4af" : "#ef4444";
      ctx.globalAlpha = (bright ? 0.55 : 0.38) * alphaScale;
      ctx.lineWidth = 1.4;
      const step = Math.max(7, Math.floor(ts / 4));
      for (let d = -ts; d < ts * 2; d += step) {
        ctx.beginPath();
        ctx.moveTo(tl.x + d, tl.y);
        ctx.lineTo(tl.x + d + ts, tl.y + ts);
        ctx.stroke();
      }
      ctx.restore();

      // Bold red X cross
      const inset = Math.max(5, ts * 0.22);
      ctx.strokeStyle = bright ? "#fecdd3" : "#f87171";
      ctx.globalAlpha = 0.95 * alphaScale;
      ctx.lineWidth = bright ? 2.8 : 2.1;
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(tl.x + inset, tl.y + inset);
      ctx.lineTo(tl.x + ts - inset, tl.y + ts - inset);
      ctx.moveTo(tl.x + ts - inset, tl.y + inset);
      ctx.lineTo(tl.x + inset, tl.y + ts - inset);
      ctx.stroke();

      // Tile border
      ctx.strokeStyle = bright ? "#fb7185" : "#dc2626";
      ctx.lineWidth = bright ? 2.4 : 1.5;
      if (!info.enabled) ctx.setLineDash([4, 3]);
      ctx.strokeRect(tl.x + 1.5, tl.y + 1.5, ts - 3, ts - 3);
      ctx.setLineDash([]);
      ctx.restore();
    }

    // 10. Selected tile highlight & Hover cursor
    if (selection?.kind === "tile") {
      const tl = gridToCanvasTopLeft(selection.row, selection.col, project.height, vp);
      ctx.strokeStyle = "#facc15";
      ctx.lineWidth = 2.5;
      ctx.strokeRect(tl.x + 1, tl.y + 1, vp.tileSize - 2, vp.tileSize - 2);
    }

    if (hoverCell) {
      const tl = gridToCanvasTopLeft(hoverCell.row, hoverCell.col, project.height, vp);
      ctx.strokeStyle = "rgba(255, 255, 255, 0.78)";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(tl.x + 1, tl.y + 1, vp.tileSize - 2, vp.tileSize - 2);
    }

    ctx.restore();
  }, [
    project,
    size,
    vp,
    hoverCell,
    hoverMidpoint,
    waterDrag,
    selection,
    activeLayer,
    activeTool,
    deckScope,
    routeDisplayMode,
    showRoutesOutsideLayer3,
    routeDrawing,
    pickingRouteFor,
    popoverStop,
    hoveredRoute,
    hoveredTrapAlias,
    highlightedRoutesFromEnemy,
    activeRouteIsExtra,
    activeRouteIndex,
    solvedRoutes,
    tileGrid,
    activeTimelineBars,
    enemySpeedMap,
    enemyIconMap,
    trapIconMap,
    simTime,
    showGhosts,
    showWaters2D,
    showRegions2D,
    hiddenRegions2D,
    tileNameMap,
    imgTick,
  ]);

  const hitTestActiveHandles = (mx: number, my: number) => {
    if (!project || activeLayer !== 3 || routeDrawing || pickingRouteFor) return null;
    const list = activeRouteIsExtra ? project.extra_routes : project.routes;
    const rt = list?.[activeRouteIndex];
    if (!rt) return null;
    const { stops } = buildVisualStops(rt);
    const R = 13;
    for (let i = stops.length - 1; i >= 0; i--) {
      const p = gridToCanvasCenter(stops[i].position.row, stops[i].position.col, project.height, vp);
      if (Math.hypot(mx - p.x, my - p.y) <= R) {
        return { isExtra: activeRouteIsExtra, index: activeRouteIndex, part: "stop" as const, stopIdx: i };
      }
    }
    const sp = gridToCanvasCenter(rt.startPosition.row, rt.startPosition.col, project.height, vp);
    if (Math.hypot(mx - sp.x, my - sp.y) <= R) {
      return { isExtra: activeRouteIsExtra, index: activeRouteIndex, part: "start" as const };
    }
    const ep = gridToCanvasCenter(rt.endPosition.row, rt.endPosition.col, project.height, vp);
    if (Math.hypot(mx - ep.x, my - ep.y) <= R) {
      return { isExtra: activeRouteIsExtra, index: activeRouteIndex, part: "end" as const };
    }
    return null;
  };

  const hitTestActiveMidpoint = (mx: number, my: number) => {
    if (!project || activeLayer !== 3 || activeTool !== "select" || routeDrawing || pickingRouteFor) return null;
    const solved = activeRouteIsExtra
      ? solvedRoutes.extra.get(activeRouteIndex)
      : solvedRoutes.main.get(activeRouteIndex);
    if (!solved) return null;
    let moveLegIdx = 0;
    for (const leg of solved.legs) {
      if (leg.kind === "wait") continue;
      if (leg.points.length >= 2) {
        const a = gridToCanvasCenter(leg.points[0].row, leg.points[0].col, project.height, vp);
        const b = gridToCanvasCenter(
          leg.points[leg.points.length - 1].row,
          leg.points[leg.points.length - 1].col,
          project.height,
          vp
        );
        const midPt =
          leg.points.length > 2
            ? gridToCanvasCenter(
                leg.points[Math.floor(leg.points.length / 2)].row,
                leg.points[Math.floor(leg.points.length / 2)].col,
                project.height,
                vp
              )
            : { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
        if (Math.hypot(mx - midPt.x, my - midPt.y) <= 13) {
          const cell = canvasToGrid(midPt.x, midPt.y, project.width, project.height, vp);
          if (cell) {
            return {
              isExtra: activeRouteIsExtra,
              index: activeRouteIndex,
              insertAtStop: moveLegIdx,
              x: midPt.x,
              y: midPt.y,
              row: cell.row,
              col: cell.col,
            };
          }
        }
      }
      moveLegIdx += 1;
    }
    return null;
  };

  const hitTestAnyRoutePolyline = (mx: number, my: number): { isExtra: boolean; index: number } | null => {
    if (!project || activeLayer !== 3 || routeDisplayMode === "none") return null;
    let bestIsExtra = false;
    let bestIndex = -1;
    let bestDist = Infinity;
    const checkList = (isExtra: boolean, solvedMap: Map<number, SolvedRoute>) => {
      solvedMap.forEach((solved, idx) => {
        for (const leg of solved.legs) {
          if (leg.kind === "wait" || leg.points.length < 2) continue;
          for (let i = 0; i < leg.points.length - 1; i++) {
            const a = gridToCanvasCenter(leg.points[i].row, leg.points[i].col, project.height, vp);
            const b = gridToCanvasCenter(leg.points[i + 1].row, leg.points[i + 1].col, project.height, vp);
            const d = distToSegment(mx, my, a.x, a.y, b.x, b.y);
            if (d <= 11 && d < bestDist) {
              bestIsExtra = isExtra;
              bestIndex = idx;
              bestDist = d;
            }
          }
        }
      });
    };
    if (deckScope === "branches") {
      checkList(true, solvedRoutes.extra);
    } else {
      checkList(false, solvedRoutes.main);
    }
    return bestIndex >= 0 ? { isExtra: bestIsExtra, index: bestIndex } : null;
  };

  const applyToolAt = (row: number, col: number, isClick: boolean) => {
    if (!project) return;
    if (activeTool === "select") {
      if (!isClick) return;
      setPopoverStop(null);
      setSelection({ kind: "tile", row, col });
      return;
    }
    if (activeTool === "paint_base") {
      paintTileCell(row, col, selectedBaseTileKey);
      return;
    }
    if (activeTool === "paint_surface") {
      paintCellSurface(row, col, selectedSurfacePattern);
      return;
    }
    if (activeTool === "paint_brush") {
      paintCellBrush(row, col);
      return;
    }
    if (activeTool === "paint_func_tile") {
      paintTileCell(row, col, selectedFuncTileKey);
      return;
    }
    if (activeTool === "place_prop" && isClick) {
      placePropAt(row, col);
      return;
    }
    if (activeTool === "place_light" && isClick) {
      placeLightAt(row, col);
      return;
    }
    if (activeTool === "place_trap" && isClick) {
      placeTrapAt(row, col);
      return;
    }
    if (activeTool === "erase") {
      eraseAtCell(row, col);
      return;
    }
    if (activeTool === "paint_region") {
      paintRegionCell(row, col, false);
      return;
    }
    if (activeTool === "erase_region") {
      paintRegionCell(row, col, true);
      return;
    }
    if (activeTool === "forbid_tile" && isClick) {
      const selectedAffixId = selection?.kind === "affix" ? selection.id : null;
      toggleForbidLocationOnAffix(selectedAffixId, row, col);
    }
  };

  const getLocalPos = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!canvasRef.current) return null;
    const rect = canvasRef.current.getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  };

  const getCellFromEvent = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!project) return null;
    const pt = getLocalPos(e);
    if (!pt) return null;
    return canvasToGrid(pt.x, pt.y, project.width, project.height, vp);
  };

  const onMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!project) return;
    // Right click during route drawing pops the last waypoint
    if (e.button === 2 && routeDrawing) {
      updateRouteDrawing((cur) => {
        if (cur.checkpoints.length > 0) return { ...cur, checkpoints: cur.checkpoints.slice(0, -1) };
        if (cur.start) return { ...cur, start: null };
        return cur;
      });
      return;
    }
    if (e.button === 1 || e.button === 2 || e.altKey) {
      dragStateRef.current.panning = true;
      dragStateRef.current.lastX = e.clientX;
      dragStateRef.current.lastY = e.clientY;
      return;
    }

    const pt = getLocalPos(e);
    if (!pt) return;

    // Pick-route-from-canvas mode
    if (pickingRouteFor) {
      const hitRt = hitTestAnyRoutePolyline(pt.x, pt.y);
      if (hitRt) {
        const ref = pickingRouteFor;
        setPickingRouteFor(null);
        if (ref.scope === "main") {
          updateWaveAction(ref.waveIdx, ref.fragIdx, ref.actIdx, {
            routeIndex: hitRt.index,
            useExtraRoute: hitRt.isExtra ? true : undefined,
          });
        } else {
          updateBranchAction(ref.branchName, ref.phaseIdx, ref.actIdx, {
            routeIndex: hitRt.index,
            useExtraRoute: true,
          });
        }
        setActiveRoute(hitRt.isExtra, hitRt.index, false);
        setSelection({ kind: "action", ref });
        showToast(`已绑定 ${hitRt.isExtra ? `支#${hitRt.index + 1}` : `主#${hitRt.index + 1}`}`, "ok");
      } else {
        showToast("请点击画布上的路线", "info");
      }
      return;
    }

    const cell = canvasToGrid(pt.x, pt.y, project.width, project.height, vp);

    // One-stroke route drawing
    if (routeDrawing && cell) {
      const clickedTile = project.tiles.find((t) => t.row === cell.row && t.col === cell.col);
      if (!routeDrawing.start) {
        updateRouteDrawing((cur) => ({ ...cur, start: cell }));
      } else if (clickedTile?.tile_key === "tile_end") {
        finishRouteDraw(cell);
      } else {
        updateRouteDrawing((cur) => ({
          ...cur,
          checkpoints: [...cur.checkpoints, { type: CHECKPOINT_TYPE.MOVE, time: 0, position: cell }],
        }));
      }
      return;
    }

    // Layer 3 direct route manipulation (midpoint insert, node drag, polyline select)
    if (activeLayer === 3 && activeTool === "select") {
      const mid = hitTestActiveMidpoint(pt.x, pt.y);
      if (mid) {
        let insertedStopIdx = mid.insertAtStop;
        mutateProject((draft) => {
          const arr = mid.isExtra ? draft.extra_routes : draft.routes;
          const rt = arr?.[mid.index];
          if (rt) {
            insertedStopIdx = insertVisualStopInPlace(rt, mid.insertAtStop, { row: mid.row, col: mid.col });
          }
        });
        setPopoverStop({ isExtra: mid.isExtra, index: mid.index, stopIdx: insertedStopIdx });
        return;
      }

      const handle = hitTestActiveHandles(pt.x, pt.y);
      if (handle) {
        dragStateRef.current.routeHandle = handle;
        dragStateRef.current.routeHandleMoved = false;
        return;
      }

      const hitRt = hitTestAnyRoutePolyline(pt.x, pt.y);
      if (hitRt) {
        setActiveRoute(hitRt.isExtra, hitRt.index, true);
        return;
      }
    }

    if (!cell) return;
    if (activeTool === "paint_water") {
      setWaterDrag({ r0: cell.row, c0: cell.col, r1: cell.row, c1: cell.col });
      return;
    }
    dragStateRef.current.painting = true;
    dragStateRef.current.lastCellKey = `${cell.row}_${cell.col}`;
    applyToolAt(cell.row, cell.col, true);
  };

  const onDoubleClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!routeDrawing || !project) return;
    const cell = getCellFromEvent(e);
    if (!cell) return;
    const cur = useWorkspaceStore.getState().routeDrawing;
    if (cur && cur.checkpoints.length > 0) {
      const last = cur.checkpoints[cur.checkpoints.length - 1].position;
      if (last.row === cell.row && last.col === cell.col) {
        updateRouteDrawing((c) => ({ ...c, checkpoints: c.checkpoints.slice(0, -1) }));
      }
    }
    finishRouteDraw(cell);
  };

  const onMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!project) return;
    if (dragStateRef.current.panning) {
      const dx = e.clientX - dragStateRef.current.lastX;
      const dy = e.clientY - dragStateRef.current.lastY;
      dragStateRef.current.lastX = e.clientX;
      dragStateRef.current.lastY = e.clientY;
      setVp((v) => ({ ...v, offsetX: v.offsetX + dx, offsetY: v.offsetY + dy }));
      return;
    }
    const pt = getLocalPos(e);
    if (!pt) return;
    const cell = canvasToGrid(pt.x, pt.y, project.width, project.height, vp);
    setHoverCell(cell);

    // Dragging route handle (Start / End / Unified Stop)
    const rh = dragStateRef.current.routeHandle;
    if (rh && cell) {
      const list = rh.isExtra ? project.extra_routes : project.routes;
      const rt = list?.[rh.index];
      if (rt) {
        let changed = false;
        if (rh.part === "start" && (rt.startPosition.row !== cell.row || rt.startPosition.col !== cell.col)) {
          changed = true;
        } else if (rh.part === "end" && (rt.endPosition.row !== cell.row || rt.endPosition.col !== cell.col)) {
          changed = true;
        } else if (rh.part === "stop" && rh.stopIdx !== undefined) {
          const st = buildVisualStops(rt).stops[rh.stopIdx];
          if (st && (st.position.row !== cell.row || st.position.col !== cell.col)) changed = true;
        }
        if (changed) {
          dragStateRef.current.routeHandleMoved = true;
          if (popoverStop) setPopoverStop(null);
          mutateProject(
            (draft) => {
              const arr = rh.isExtra ? draft.extra_routes : draft.routes;
              const curRt = arr?.[rh.index];
              if (!curRt) return;
              if (rh.part === "start") curRt.startPosition = { row: cell.row, col: cell.col };
              else if (rh.part === "end") curRt.endPosition = { row: cell.row, col: cell.col };
              else if (rh.part === "stop" && rh.stopIdx !== undefined) {
                moveVisualStopInPlace(curRt, rh.stopIdx, cell);
              }
            },
            false
          );
        }
      }
      return;
    }

    if (waterDrag && cell) {
      setWaterDrag((w) => (w ? { ...w, r1: cell.row, c1: cell.col } : null));
      return;
    }
    if (dragStateRef.current.painting && cell) {
      const k = `${cell.row}_${cell.col}`;
      if (k !== dragStateRef.current.lastCellKey) {
        dragStateRef.current.lastCellKey = k;
        applyToolAt(cell.row, cell.col, false);
      }
      return;
    }

    // Layer 3 hover affordances
    if (activeLayer === 3 && !routeDrawing) {
      const handle = hitTestActiveHandles(pt.x, pt.y);
      const mid = handle ? null : hitTestActiveMidpoint(pt.x, pt.y);
      setHoverMidpoint(mid);
      if (handle) {
        setCursorStyle("grab");
      } else if (mid) {
        setCursorStyle("pointer");
      } else {
        const hitRt = hitTestAnyRoutePolyline(pt.x, pt.y);
        const sameHover =
          (hitRt === null && hoveredRoute === null) ||
          (hitRt !== null &&
            hoveredRoute !== null &&
            hitRt.isExtra === hoveredRoute.isExtra &&
            hitRt.index === hoveredRoute.index);
        if (!sameHover) setHoveredRoute(hitRt);
        setCursorStyle(hitRt ? "pointer" : pickingRouteFor ? "crosshair" : "default");
      }
    } else {
      if (hoverMidpoint) setHoverMidpoint(null);
      setCursorStyle(routeDrawing || activeTool !== "select" ? "crosshair" : "default");
    }
  };

  const onMouseUp = () => {
    const rh = dragStateRef.current.routeHandle;
    if (rh) {
      if (!dragStateRef.current.routeHandleMoved && rh.part === "stop" && rh.stopIdx !== undefined) {
        const same =
          popoverStop !== null &&
          popoverStop.isExtra === rh.isExtra &&
          popoverStop.index === rh.index &&
          popoverStop.stopIdx === rh.stopIdx;
        setPopoverStop(same ? null : { isExtra: rh.isExtra, index: rh.index, stopIdx: rh.stopIdx });
      }
      dragStateRef.current.routeHandle = null;
      dragStateRef.current.routeHandleMoved = false;
    }
    dragStateRef.current.panning = false;
    dragStateRef.current.painting = false;
    dragStateRef.current.lastCellKey = "";
    if (waterDrag) {
      addWaterBox(waterDrag.r0, waterDrag.c0, waterDrag.r1, waterDrag.c1);
      setWaterDrag(null);
    }
  };

  const onWheel = (e: React.WheelEvent<HTMLCanvasElement>) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.12 : 0.89;
    setVp((v) => {
      const nextSize = Math.max(14, Math.min(96, Math.round(v.tileSize * factor)));
      return { ...v, tileSize: nextSize };
    });
  };

  return (
    <div ref={wrapRef} className="relative flex-1 min-w-0 min-h-0 overflow-hidden bg-[#0a0e16]">
      <canvas
        ref={canvasRef}
        style={{ width: size.w, height: size.h, cursor: cursorStyle }}
        className="block"
        onMouseDown={onMouseDown}
        onDoubleClick={onDoubleClick}
        onMouseMove={onMouseMove}
        onMouseUp={onMouseUp}
        onMouseLeave={() => {
          setHoverCell(null);
          setHoverMidpoint(null);
          onMouseUp();
        }}
        onWheel={onWheel}
        onContextMenu={(e) => e.preventDefault()}
      />

      {/* Left / Right Sidebar Edge Toggles */}
      <button
        type="button"
        onClick={() => setLeftCollapsed(!leftCollapsed)}
        title={leftCollapsed ? "展开左侧栏" : "收起左侧栏"}
        className="absolute left-3 top-3 z-18 h-8 w-8 rounded-lg bg-[#0e141f]/88 backdrop-blur-md border border-[#253247] hover:border-[#3b5276] text-slate-300 hover:text-white flex items-center justify-center cursor-pointer"
      >
        {leftCollapsed ? <PanelLeftOpen className="w-4 h-4" /> : <PanelLeftClose className="w-4 h-4" />}
      </button>

      <button
        type="button"
        onClick={() => setRightCollapsed(!rightCollapsed)}
        title={rightCollapsed ? "展开右侧检查器" : "收起右侧检查器"}
        className="absolute right-3 top-3 z-18 h-8 w-8 rounded-lg bg-[#0e141f]/88 backdrop-blur-md border border-[#253247] hover:border-[#3b5276] text-slate-300 hover:text-white flex items-center justify-center cursor-pointer"
      >
        {rightCollapsed ? <PanelRightOpen className="w-4 h-4" /> : <PanelRightClose className="w-4 h-4" />}
      </button>

      {/* Top Centered Floating Tool Dock (Replaces ToolRail) */}
      <FloatingToolDock onFinishDraw={() => finishRouteDraw()} />

      {/* In-Place Waypoint Popover */}
      <WaypointPopover vp={vp} canvasWidth={size.w} canvasHeight={size.h} />

      {/* Minimal Bottom-Left Coord Pill */}
      <div className="absolute left-3 bottom-3 px-2.5 py-1 rounded-md bg-[#111722]/90 border border-[#253247] text-[11px] text-slate-300 pointer-events-none flex items-center gap-2 tabular-nums">
        {activeTool === "forbid_tile" && (
          <span className="px-1.5 py-0.2 rounded bg-rose-500/25 border border-rose-500/50 text-rose-200 font-medium">
            禁部署画笔
          </span>
        )}
        {hoverCell ? (
          <span>
            行 {hoverCell.row} · 列 {hoverCell.col}
          </span>
        ) : (
          <span className="text-slate-500">滚轮缩放 · 右键拖动画布</span>
        )}
      </div>

      {/* Minimal Bottom-Right View HUD */}
      <div className="absolute right-3 bottom-3 flex items-center gap-1.5">
        {activeLayer === 3 && (
          <select
            value={routeDisplayMode}
            onChange={(e) => setRouteDisplayMode(e.target.value as RouteDisplayMode)}
            title="路线显示模式"
            className="h-8 px-2 rounded-md bg-[#111722]/92 border border-sky-500/45 text-[11px] text-sky-100 font-medium cursor-pointer"
          >
            <option value="focus_ghost">路线：当前高亮 + 淡虚线</option>
            <option value="focus_only">路线：仅当前路线</option>
            <option value="all">路线：全部显示</option>
            <option value="none">路线：隐藏</option>
          </select>
        )}
        {(() => {
          const allRegionNames = Object.keys(project?.regions || {});
          if (allRegionNames.length === 0) return null;
          const visibleCount = showRegions2D
            ? allRegionNames.filter((rn) => !hiddenRegions2D[rn]).length
            : 0;
          return (
            <button
              onClick={toggleShowRegions2D}
              title={showRegions2D ? "隐藏选区" : "显示选区"}
              className={`h-8 px-2.5 rounded-md border text-[11px] font-medium flex items-center gap-1.5 cursor-pointer transition-colors ${
                showRegions2D
                  ? "bg-[#111722]/90 border-amber-500/50 text-amber-200 hover:bg-[#1d1c22]"
                  : "bg-[#111722]/90 border-[#253247] text-slate-400 hover:text-slate-200 hover:bg-[#1a2232]"
              }`}
            >
              {showRegions2D ? (
                <Eye className="w-3.5 h-3.5 text-amber-400" />
              ) : (
                <EyeOff className="w-3.5 h-3.5 text-slate-500" />
              )}
              <span>选区</span>
              <span className="px-1 py-0.2 rounded bg-black/35 text-[10px] tabular-nums">
                {showRegions2D && visibleCount < allRegionNames.length
                  ? `${visibleCount}/${allRegionNames.length}`
                  : allRegionNames.length}
              </span>
            </button>
          );
        })()}
        {(project?.waters?.length || 0) > 0 && (
          <button
            onClick={toggleShowWaters2D}
            title={showWaters2D ? "隐藏水面" : "显示水面"}
            className={`h-8 px-2.5 rounded-md border text-[11px] font-medium flex items-center gap-1.5 cursor-pointer transition-colors ${
              showWaters2D
                ? "bg-[#111722]/90 border-cyan-500/50 text-cyan-200 hover:bg-[#162233]"
                : "bg-[#111722]/90 border-[#253247] text-slate-400 hover:text-slate-200 hover:bg-[#1a2232]"
            }`}
          >
            {showWaters2D ? (
              <Eye className="w-3.5 h-3.5 text-cyan-400" />
            ) : (
              <EyeOff className="w-3.5 h-3.5 text-slate-500" />
            )}
            <span>水面</span>
            <span className="px-1 py-0.2 rounded bg-black/35 text-[10px] tabular-nums">
              {project!.waters.length}
            </span>
          </button>
        )}
        <div className="flex items-center gap-1 bg-[#111722]/90 border border-[#253247] rounded-md p-1">
          <button
            onClick={() => setVp((v) => ({ ...v, tileSize: Math.max(14, v.tileSize - 6) }))}
            title="缩小"
            className="w-6 h-6 rounded hover:bg-[#1e293d] flex items-center justify-center text-slate-300 cursor-pointer"
          >
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={fitMap}
            title="适配画布"
            className="w-6 h-6 rounded hover:bg-[#1e293d] flex items-center justify-center text-slate-300 cursor-pointer"
          >
            <Maximize2 className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => setVp((v) => ({ ...v, tileSize: Math.min(96, v.tileSize + 6) }))}
            title="放大"
            className="w-6 h-6 rounded hover:bg-[#1e293d] flex items-center justify-center text-slate-300 cursor-pointer"
          >
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}
