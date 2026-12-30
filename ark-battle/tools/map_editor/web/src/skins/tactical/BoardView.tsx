import { Keyboard, Maximize, Minus, Plus } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  badge, drawArt, drawField, drawGates, drawGhosts, drawHandles, drawImpact, drawLights, drawNodes, drawRegions, drawRulers, nodeSpots, routeColor, strokeRoute, tileTitle, toX, toY, type View,
} from "./draw";
import { subscribeImageLoads } from "../../engine/imageCache";
import { buildTileGrid, solveRoute } from "../../engine/pathfinder";
import { insertVisualStopInPlace, moveVisualStopInPlace } from "../../engine/routeStops";
import { useCatalogStore } from "../../store/catalogStore";
import { useWorkspaceStore } from "../../store/workspaceStore";
import { impactLines, impactOf, pathsOf } from "./impact";
import {
  BUILD_NAME, PASS_NAME, actionAt, cellId, cellName, enemyOf, forbiddenCells, moveProp, picksCells, poolOf, propSpot, regionCells, routeName, tileAt, trapName, uid, type Cell, type Pool, type Project,
  plain,
} from "./model";
import { draftRoute, ghostsAt, insertHandles, planOf, poolInfo, type Shape } from "./sim";
import {
  addRegion, addWater, assignRoute, bannedBy, edit, endGroup, eraseAt, finishRoute, focusedRoute, mutateRoute, paint, paintBrush, paintRegion, paintSurface, placeLight, placeProp, placeTrap, select, toast, startDraw,
  toggleForbidden, useParts, useStore, type Selection,
} from "./store";
import { Seg } from "./ui";

type MoveList = "props" | "traps" | "lights";
type Drag =
  | { kind: "pan"; x: number; y: number }
  | { kind: "stroke"; group: string; last: string; add: boolean }
  | { kind: "box"; from: Cell; to: Cell }
  | { kind: "move"; list: MoveList; index: number; from: Cell; origin: Cell; group: string; moved: boolean }
  | { kind: "node"; pool: Pool; index: number; node: "start" | "stop" | "end"; stop: number; group: string; moved: boolean }
  | null;

interface Chooser {
  x: number;
  y: number;
  shapes: Shape[];
}

const same = (a: Cell | null, b: Cell | null) => a?.[0] === b?.[0] && a?.[1] === b?.[1];

function distanceToShape(project: Project, view: View, shape: Shape, px: number, py: number): number {
  let best = Infinity;
  for (const leg of shape.solved.legs) {
    if (leg.kind === "wait" || leg.kind === "teleport") continue;
    for (let index = 1; index < leg.points.length; index++) {
      const ax = toX(view, leg.points[index - 1].col);
      const ay = toY(view, project.height, leg.points[index - 1].row);
      const bx = toX(view, leg.points[index].col);
      const by = toY(view, project.height, leg.points[index].row);
      const t = Math.max(0, Math.min(1, ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2 || 1)));
      best = Math.min(best, Math.hypot(px - ax - (bx - ax) * t, py - ay - (by - ay) * t));
    }
  }
  return best;
}

/** 选择工具只认格子。已经从列表或格子面板选中的物体，按住它所在的位置才可以拖动。 */
function grabbed(project: Project, selection: Selection, x: number, y: number): { list: MoveList; index: number; origin: Cell } | null {
  if (selection?.kind === "prop") {
    const item = project.props[selection.index];
    const spot = item && propSpot(project, item);
    return spot && Math.abs(spot.x - x) <= spot.span / 2 && Math.abs(spot.y - y) <= spot.span / 2 ? { list: "props", index: selection.index, origin: [item.row, item.col] } : null;
  }
  if (selection?.kind !== "trap" && selection?.kind !== "light") return null;
  const list = selection.kind === "trap" ? "traps" : "lights";
  const item = project[list][selection.index];
  return item && Math.abs(item.col - x) <= 0.5 && Math.abs(item.row - y) <= 0.5 ? { list, index: selection.index, origin: [item.row, item.col] } : null;
}

const fitView = (project: Project, width: number, height: number): View => {
  const [top, bottom] = height < 420 ? [26, 46] : [38, 58];
  const ts = Math.max(12, Math.min((width - 88) / project.width, (height - top - bottom) / project.height, 92));
  return { ts, ox: (width - ts * project.width) / 2, oy: top + (height - top - bottom - ts * project.height) / 2 };
};

function ImpactNote() {
  const { project, selection, hoverAffix } = useParts("project", "selection", "hoverAffix");
  const id = hoverAffix ?? (selection?.kind === "affix" ? selection.id : null);
  const affix = project.affixes.find((item) => item.id === id);
  const lines = useMemo(() => (affix ? impactLines(project, affix) : []), [project, affix]);
  if (!affix) return <p className="impact-note dim">移到合约上，看它会怎样改变地图</p>;
  return (
    <div className="impact-note">
      <b>{plain(affix.name)}{!affix.enabled && <em>预览</em>}</b>
      {lines.length ? lines.map((line) => <span key={line}>{line}</span>) : <span className="dim">不改变地图</span>}
    </div>
  );
}

export function BoardView() {
  const host = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const size = useRef({ width: 0, height: 0 });
  const view = useRef<View>({ ox: 0, oy: 0, ts: 60 });
  const touched = useRef(false);
  const drag = useRef<Drag>(null);
  const hover = useRef<Cell | null>(null);
  const hotShape = useRef<string | null>(null);
  const hotHandle = useRef(-1);
  const [readout, setReadout] = useState<Cell | null>(null);
  const [chooser, setChooser] = useState<Chooser | null>(null);
  const stale = useRef(true);
  const artTick = useRef(0);
  const base = useRef<{ canvas: HTMLCanvasElement; key: unknown[] } | null>(null);
  const state = useParts("project", "layer", "tool", "selection", "draft", "draftFly", "picking", "bind", "fitTick", "focus", "scope", "attributes", "hover", "hoverRoute", "hoverAffix", "routeView");
  const { project, layer, tool, selection, draft, draftFly, picking, bind, fitTick, focus, scope } = state;
  const focused = focusedRoute(state);
  const editable = selection?.kind === "route" || selection?.kind === "action" ? focused : null;

  const fit = () => {
    stale.current = true;
    touched.current = false;
    view.current = fitView(useStore.getState().project, size.current.width, size.current.height);
  };

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      const element = canvas.current!;
      size.current = { width, height };
      element.width = Math.round(width * devicePixelRatio);
      element.height = Math.round(height * devicePixelRatio);
      stale.current = true;
      if (!touched.current) fit();
    });
    observer.observe(host.current!);
    return () => observer.disconnect();
  }, []);
  useEffect(fit, [fitTick]);
  useEffect(() => {
    if (!focus) return;
    const { width, height } = size.current;
    const { ts } = view.current;
    const x = view.current.ox + (focus.cell[1] + 0.5) * ts;
    const y = view.current.oy + (project.height - 0.5 - focus.cell[0]) * ts;
    if (x > 40 && y > 40 && x < width - 40 && y < height - 40) return;
    view.current = { ts, ox: view.current.ox + width / 2 - x, oy: view.current.oy + height / 2 - y };
    touched.current = true;
  }, [focus]);
  useEffect(() => setChooser(null), [picking, scope]);

  useEffect(() => {
    const redraw = () => {
      stale.current = true;
    };
    const repaint = () => {
      artTick.current++;
      stale.current = true;
    };
    const stops = [useStore.subscribe(redraw), useWorkspaceStore.subscribe(redraw), useCatalogStore.subscribe(repaint), subscribeImageLoads(repaint)];
    return () => stops.forEach((stop) => stop());
  }, []);

  useEffect(() => {
    let frame = 0;
    let last = performance.now();
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;

    /** 地面、贴面和摆件画在离屏画布上，只有工程、视角或图片变了才重画。 */
    const drawBase = (ctx: CanvasRenderingContext2D, map: Project, v: View, mode: "art" | "route" | "attributes") => {
      const { width, height } = size.current;
      const { showWaters2D } = useWorkspaceStore.getState();
      const key = [map, v.ox, v.oy, v.ts, width, height, devicePixelRatio, artTick.current, showWaters2D, mode];
      let cached = base.current;
      if (!cached || key.some((value, index) => value !== cached!.key[index])) {
        const sheet = cached?.canvas ?? document.createElement("canvas");
        const wide = Math.round(width * devicePixelRatio);
        const tall = Math.round(height * devicePixelRatio);
        if (sheet.width !== wide || sheet.height !== tall) {
          sheet.width = wide;
          sheet.height = tall;
        }
        const art = sheet.getContext("2d")!;
        art.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0);
        art.fillStyle = "#1a1b1e";
        art.fillRect(0, 0, width, height);
        drawArt(art, map, v, showWaters2D);
        art.fillStyle = "rgb(26 27 30 / 0.62)";
        art.beginPath();
        art.rect(0, 0, width, height);
        art.rect(v.ox, v.oy, map.width * v.ts, map.height * v.ts);
        art.fill("evenodd");
        drawField(art, map, v, mode);
        drawGates(art, map, v);
        cached = base.current = { canvas: sheet, key };
      }
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      if (cached.canvas.width && cached.canvas.height) ctx.drawImage(cached.canvas, 0, 0);
      ctx.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0);
    };

    const paintFrame = (now: number) => {
      frame = requestAnimationFrame(paintFrame);
      const delta = Math.min(0.1, (now - last) / 1000);
      last = now;
      const current = useStore.getState();
      if (current.playing) {
        const { total } = planOf(current.project, current.scope);
        const time = current.time + delta * current.rate;
        useStore.setState(time >= total ? { time: total, playing: false } : { time });
      }
      const active = current.tool === "route" ? null : focusedRoute(current);
      if (!stale.current && !(!still && (active || (current.picking && hotShape.current)))) return;
      const ctx = canvas.current?.getContext("2d");
      if (!ctx) return;
      stale.current = false;
      const map = current.project;
      const v = view.current;
      const { selection: chosen } = current;
      const routing = current.layer === "enemy" || current.tool === "route";
      drawBase(ctx, map, v, current.attributes ? "attributes" : routing ? "route" : "art");

      const preview = current.layer === "affix" ? current.hoverAffix ?? (chosen?.kind === "affix" ? chosen.id : null) : null;
      const impact = impactOf(map, preview);
      drawImpact(ctx, map, v, impact);
      const region = chosen?.kind === "region" ? chosen.name : current.tool === "region" ? current.pick.region : null;
      if (current.layer === "mech" || region) {
        const { showRegions2D, hiddenRegions2D } = useWorkspaceStore.getState();
        drawRegions(ctx, map, v, (name) => showRegions2D && !hiddenRegions2D[name], region);
      }
      if (current.layer === "scene" || chosen?.kind === "light") drawLights(ctx, map, v, chosen?.kind === "light" ? chosen.index : null);

      if (current.layer === "affix") {
        const starts = new Map<string, number>();
        for (const path of pathsOf(map, impact)) {
          const info = poolInfo(map, path.pool);
          const solved = info.solved.get(path.index);
          const start = map[path.pool][path.index]?.startPosition;
          if (!solved || !start) continue;
          strokeRoute(ctx, map, v, solved, path.shown ? "#ffd21f" : "#ff685a", path.preview ? 5 : 3, path.preview ? 0.95 : 0.5, path.preview);
          const spot = cellId(start.row, start.col);
          const nth = starts.get(spot) ?? 0;
          starts.set(spot, nth + 1);
          badge(ctx, `${path.shown ? "" : "不再出现 "}${enemyOf(path.enemy)?.name ?? path.enemy}×${path.count}`, toX(v, start.col), toY(v, map.height, start.row) - nth * 20, path.shown ? "#ffd21f" : "#ff685a", "#17181a");
        }
      }

      if (routing || current.playing) {
        const pool = poolOf(current.scope);
        const info = poolInfo(map, pool);
        const activeShape = active?.pool === pool ? info.shapeOf.get(active.index) : undefined;
        const phase = still ? 0.5 : (now / 1400) % 1;
        const all = current.picking || current.tool === "route" || current.routeView === "all";
        for (const shape of all ? [...info.shapes].sort((a, b) => Number(a.key === hotShape.current) - Number(b.key === hotShape.current)) : []) {
          if (shape === activeShape) continue;
          const alpha = current.picking ? (hotShape.current && hotShape.current !== shape.key ? 0.35 : 0.95) : active || current.tool === "route" ? 0.13 : 0.5;
          const hot = current.picking && hotShape.current === shape.key;
          const shift = hot ? 0 : (info.shapes.indexOf(shape) - (info.shapes.length - 1) / 2) * Math.min(4, v.ts / (info.shapes.length * 2));
          strokeRoute(ctx, map, { ...v, ox: v.ox + shift, oy: v.oy + shift }, shape.solved, routeColor(shape.color), hot ? 7 : current.picking ? 5 : 3, alpha, Boolean(hot), hot ? phase : -1);
        }
        if (active && current.routeView !== "none") {
          const route = map[active.pool][active.index];
          const solved = poolInfo(map, active.pool).solved.get(active.index);
          const shape = poolInfo(map, active.pool).shapeOf.get(active.index);
          if (route && solved && shape) {
            const color = routeColor(shape.color);
            strokeRoute(ctx, map, v, solved, color, 6, 1, true, phase);
            if (!current.playing) {
              const own = chosen?.kind === "route" || chosen?.kind === "action";
              if (own && !current.hover && current.hoverRoute === null) drawHandles(ctx, map, v, insertHandles(map, route), hotHandle.current);
              drawNodes(ctx, map, v, route, color, current.stop);
            }
          }
        }
        if (current.time > 0 || current.playing) {
          drawGhosts(ctx, map, v, ghostsAt(map, current.scope, current.time), (ghost) => routeColor(info.shapeOf.get(ghost.routeIdx)?.color ?? 0));
        }
      }

      const cell = hover.current;
      if (current.tool === "route" && current.draft) {
        const cells = cell && !same(cell, current.draft.at(-1) ?? null) ? [...current.draft, cell] : current.draft;
        if (cells.length > 1) {
          const route = draftRoute(cells, current.draftFly);
          strokeRoute(ctx, map, v, solveRoute(buildTileGrid(map.width, map.height, map.tiles), route), "#ffd21f", 6, 1, true, 0.5);
        }
        if (current.draft.length) {
          drawNodes(ctx, map, v, draftRoute(current.draft.length > 1 ? current.draft : [current.draft[0], current.draft[0]], current.draftFly), "#ffd21f", null);
        }
      }
      const box = (r0: number, c0: number, r1: number, c1: number, fill = false) => {
        const left = v.ox + Math.min(c0, c1) * v.ts;
        const top = v.oy + (map.height - 1 - Math.max(r0, r1)) * v.ts;
        const across = (Math.abs(c1 - c0) + 1) * v.ts;
        const down = (Math.abs(r1 - r0) + 1) * v.ts;
        if (fill) ctx.fillRect(left, top, across, down);
        ctx.strokeRect(left, top, across, down);
      };
      ctx.strokeStyle = "#ffd21f";
      ctx.fillStyle = "rgb(255 210 31 / 0.2)";
      ctx.lineWidth = 2;
      if (drag.current?.kind === "box") box(...drag.current.from, ...drag.current.to, true);
      else if (cell && current.tool !== "select") ctx.strokeRect(v.ox + cell[1] * v.ts + 1, v.oy + (map.height - 1 - cell[0]) * v.ts + 1, v.ts - 2, v.ts - 2);
      ctx.lineWidth = 2.5;
      if (chosen?.kind === "tile") box(chosen.row, chosen.col, chosen.row, chosen.col);
      const trap = chosen?.kind === "trap" ? map.traps[chosen.index] : undefined;
      if (trap) box(trap.row, trap.col, trap.row, trap.col);
      const water = chosen?.kind === "water" ? map.waters[chosen.index] : undefined;
      if (water) box(water.r0, water.c0, water.r1, water.c1);
      if (chosen?.kind === "prop" && map.props[chosen.index]) {
        const spot = propSpot(map, map.props[chosen.index]);
        const span = spot.span * v.ts;
        ctx.strokeRect(toX(v, spot.x) - span / 2, toY(v, map.height, spot.y) - span / 2, span, span);
      }
      drawRulers(ctx, map, v, cell);
    };
    frame = requestAnimationFrame(paintFrame);
    return () => cancelAnimationFrame(frame);
  }, []);

  const local = (event: { clientX: number; clientY: number }) => {
    const box = host.current!.getBoundingClientRect();
    return { x: event.clientX - box.left, y: event.clientY - box.top };
  };
  const toCell = (x: number, y: number): Cell | null => {
    const { ox, oy, ts } = view.current;
    const col = Math.floor((x - ox) / ts);
    const row = project.height - 1 - Math.floor((y - oy) / ts);
    return row >= 0 && col >= 0 && row < project.height && col < project.width ? [row, col] : null;
  };
  const zoom = (factor: number, x = size.current.width / 2, y = size.current.height / 2) => {
    const { ox, oy, ts } = view.current;
    const next = Math.max(12, Math.min(160, ts * factor));
    view.current = { ts: next, ox: x - ((x - ox) * next) / ts, oy: y - ((y - oy) * next) / ts };
    touched.current = true;
    stale.current = true;
  };

  useEffect(() => {
    const element = host.current!;
    const wheel = (event: WheelEvent) => {
      if ((event.target as HTMLElement).tagName !== "CANVAS") return;
      event.preventDefault();
      const { x, y } = local(event);
      zoom(Math.exp(-event.deltaY * (event.ctrlKey ? 0.01 : 0.0014)), x, y);
    };
    element.addEventListener("wheel", wheel, { passive: false });
    return () => element.removeEventListener("wheel", wheel);
  }, []);

  const apply = (cell: Cell, group: string, add: boolean) => {
    const { pick } = useStore.getState();
    if (tool === "terrain") paint(cell, pick.terrain, group);
    if (tool === "func") {
      if (pick.func) paint(cell, pick.func, group);
      else toast("先在左侧选一种功能地块");
    }
    if (tool === "brush") {
      if (pick.brush) paintBrush(cell, pick.brush, group);
      else toast("先在左侧选一个贴面");
    }
    if (tool === "surface") {
      if (pick.surface) paintSurface(cell, pick.surface, group);
      else toast("先在左侧选一种花纹");
    }
    if (tool === "region") paintRegion(cell, pick.region, add, group);
    if (tool === "erase") eraseAt(cell, layer, group);
    if (tool === "forbid") toggleForbidden(cell, add, group);
  };

  const place = (cell: Cell) => {
    const { pick } = useStore.getState();
    if (tool === "trap") select({ kind: "trap", index: placeTrap(cell, pick.trap) });
    else if (tool === "light") placeLight(cell);
    else if (pick.prop) placeProp(cell, pick.prop);
    else toast("先在左侧选一个摆件");
  };

  const hitNode = (x: number, y: number) => {
    const route = editable && project[editable.pool][editable.index];
    if (!route) return null;
    return [...nodeSpots(project, view.current, route)].reverse().find((spot) => Math.hypot(spot.x - x, spot.y - y) < 14)?.node ?? null;
  };
  const hitHandle = (x: number, y: number) => {
    const route = editable && project[editable.pool][editable.index];
    if (!route) return -1;
    return insertHandles(project, route).findIndex((handle) => Math.hypot(toX(view.current, handle.x) - x, toY(view.current, project.height, handle.y) - y) < 11);
  };
  const shapesAt = (x: number, y: number) =>
    poolInfo(project, poolOf(scope)).shapes
      .map((shape) => ({ shape, distance: distanceToShape(project, view.current, shape, x, y) }))
      .filter((entry) => entry.distance < 10)
      .sort((a, b) => a.distance - b.distance)
      .map((entry) => entry.shape);

  const onDown = (event: React.PointerEvent) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    (document.activeElement as HTMLElement | null)?.blur();
    setChooser(null);
    const { x, y } = local(event);
    const pan = () => {
      drag.current = { kind: "pan", x, y };
    };
    if (event.button !== 0 || event.shiftKey) {
      if (tool === "route" && event.button === 2 && draft?.length) useStore.setState({ draft: draft.slice(0, -1) });
      else pan();
      return;
    }
    const group = uid("g");
    if (picking) {
      const shapes = shapesAt(x, y);
      if (shapes.length > 1) setChooser({ x, y, shapes });
      else if (shapes.length) assignRoute(picking, shapes[0].members[0]);
      else pan();
      return;
    }
    const cell = toCell(x, y);
    if (picksCells(tool)) {
      const node = hitNode(x, y);
      if (node && editable) {
        drag.current = { kind: "node", ...editable, node: node.kind, stop: node.stop, group, moved: false };
        return;
      }
      const at = hitHandle(x, y);
      if (at >= 0 && editable && cell) {
        const handle = insertHandles(project, project[editable.pool][editable.index]!)[at];
        mutateRoute(editable.pool, editable.index, (route) => insertVisualStopInPlace(route, handle.at, { row: cell[0], col: cell[1] }), group);
        drag.current = { kind: "node", ...editable, node: "stop", stop: handle.at, group, moved: true };
        useStore.setState({ stop: handle.at });
        return;
      }
      if (layer === "enemy" && state.routeView === "all") {
        const [shape] = shapesAt(x, y);
        if (shape) {
          const pool = poolOf(scope);
          const current = selection?.kind === "route" && selection.pool === pool ? shape.members.indexOf(selection.index) : -1;
          select({ kind: "route", pool, index: shape.members[(current + 1) % shape.members.length] });
          return;
        }
      }
    }
    if (!cell) {
      if (picksCells(tool)) select(null);
      pan();
      return;
    }
    if (tool === "route") {
      const next = [...(draft ?? []), cell];
      useStore.setState({ draft: next });
      if (next.length > 1 && tileAt(project, ...cell)?.tile_key === "tile_end") finishRoute();
      return;
    }
    if (tool === "prop" || tool === "trap" || tool === "light") {
      place(cell);
      return;
    }
    if (tool === "water") {
      drag.current = { kind: "box", from: cell, to: cell };
      stale.current = true;
      return;
    }
    if (!picksCells(tool)) {
      if (tool === "region" && !(useStore.getState().pick.region in project.regions)) addRegion("");
      const { pick, forbidAffix } = useStore.getState();
      const region = useStore.getState().project.regions[pick.region];
      const target = project.affixes.find((affix) => affix.id === forbidAffix);
      const marked = tool === "region" ? region && regionCells(region) : target ? bannedBy(target) : forbiddenCells(project);
      const add = !marked?.has(cellId(...cell));
      drag.current = { kind: "stroke", group, last: cellId(...cell), add };
      apply(cell, group, add);
      return;
    }
    const gx = (x - view.current.ox) / view.current.ts - 0.5;
    const gy = project.height - 0.5 - (y - view.current.oy) / view.current.ts;
    const held = grabbed(project, selection, gx, gy);
    if (held) drag.current = { kind: "move", ...held, from: cell, group, moved: false };
    else select({ kind: "tile", row: cell[0], col: cell[1] });
  };

  const onMove = (event: React.PointerEvent) => {
    stale.current = true;
    const { x, y } = local(event);
    const active = drag.current;
    if (active?.kind === "pan") {
      view.current = { ...view.current, ox: view.current.ox + x - active.x, oy: view.current.oy + y - active.y };
      active.x = x;
      active.y = y;
      touched.current = true;
      return;
    }
    if (picking) hotShape.current = shapesAt(x, y)[0]?.key ?? null;
    else if (!active) hotHandle.current = hitNode(x, y) ? -1 : hitHandle(x, y);
    const interactive = picking ? hotShape.current !== null : hotHandle.current >= 0 || Boolean(hitNode(x, y));
    canvas.current!.style.cursor = interactive ? "pointer" : "";
    const cell = toCell(x, y);
    if (same(cell, hover.current)) return;
    hover.current = cell;
    setReadout(cell);
    if (!cell || !active) return;
    const [row, col] = cell;
    if (active.kind === "stroke" && active.last !== cellId(row, col)) {
      active.last = cellId(row, col);
      apply(cell, active.group, active.add);
    }
    if (active.kind === "box") active.to = cell;
    if (active.kind === "node") {
      active.moved = true;
      mutateRoute(active.pool, active.index, (route) => {
        if (active.node === "start") route.startPosition = { row, col };
        else if (active.node === "end") route.endPosition = { row, col };
        else moveVisualStopInPlace(route, active.stop, { row, col });
      }, active.group);
    }
    if (active.kind === "move") {
      active.moved = true;
      const { list, index, origin, from } = active;
      const at = (value: number, limit: number) => Math.max(0, Math.min(limit - 1, value));
      edit((draft) => {
        const item = draft[list][index];
        if (!item) return;
        const nextRow = at(origin[0] + row - from[0], draft.height);
        const nextCol = at(origin[1] + col - from[1], draft.width);
        if (list === "props") moveProp(draft.props[index], nextRow, nextCol);
        else {
          const light = list === "lights" ? draft.lights[index] : null;
          if (light?.r1 !== undefined) light.r1 += nextRow - item.row;
          if (light?.c1 !== undefined) light.c1 += nextCol - item.col;
          item.row = nextRow;
          item.col = nextCol;
        }
      }, active.group);
    }
  };

  const onUp = (event: React.PointerEvent) => {
    const active = drag.current;
    stale.current = true;
    if (active?.kind === "node") {
      if (selection?.kind === "action") select({ kind: "route", pool: active.pool, index: active.index });
      useStore.setState({ stop: active.node === "stop" ? active.stop : null });
    }
    if (active?.kind === "move" && !active.moved) select({ kind: "tile", row: active.from[0], col: active.from[1] });
    if (active?.kind === "box" && event.type === "pointerup") addWater(active.from, active.to);
    drag.current = null;
    endGroup();
  };

  const tile = readout && tileAt(project, ...readout);
  const shownAffix = layer === "affix" ? state.hoverAffix ?? (selection?.kind === "affix" ? selection.id : null) : null;
  const pickingAction = picking && actionAt(project, picking);
  const boundAction = bind && actionAt(project, bind);
  const labelOf = (action: typeof pickingAction) => (action ? (action.actionType === 0 ? enemyOf(action.key)?.name ?? action.key : "红线预警") : "");

  return (
    <div className="stage" ref={host}>
      <canvas
        ref={canvas}
        className="board"
        data-tool={picking || picksCells(tool) ? "pick" : tool}
        aria-label={`${project.name}俯视图`}
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={onUp}
        onPointerLeave={() => {
          hover.current = null;
          hotShape.current = null;
          stale.current = true;
          setReadout(null);
        }}
        onContextMenu={(event) => event.preventDefault()}
      />

      {picking && (
        <div className="draw-hint">
          <span>给<b>{labelOf(pickingAction)}</b>选路线：点图上的线</span>
          <button type="button" className="btn primary" onClick={() => startDraw(picking)}>现画一条</button>
          <button type="button" className="btn" onClick={() => useStore.setState({ picking: null })}>
            {pickingAction ? `就用 ${routeName(poolOf(picking.scope), pickingAction.routeIndex)}` : "取消"}
          </button>
        </div>
      )}
      {tool === "route" && (
        <div className="draw-hint">
          <span>{boundAction ? <>为<b>{labelOf(boundAction)}</b>画路线</> : "画路线"}：{draft?.length ? "继续点途经格，点到保护目标自动完成" : "先点起点"}</span>
          <Seg label="移动方式" value={draftFly ? 1 : 0} options={[{ value: 0, label: "地面" }, { value: 1, label: "飞行" }]} onChange={(value) => useStore.setState({ draftFly: value === 1 })} />
          <button type="button" className="btn primary" disabled={!draft || draft.length < 2} onClick={finishRoute}>完成</button>
          <button type="button" className="btn" onClick={() => useStore.setState({ tool: "select", draft: null, bind: null })}>取消</button>
        </div>
      )}
      {chooser && picking && (
        <div className="chooser" style={{ left: Math.min(chooser.x, size.current.width - 200), top: Math.min(chooser.y + 8, size.current.height - 40 - chooser.shapes.length * 34) }}>
          {chooser.shapes.map((shape) => (
            <button key={shape.key} type="button" onPointerEnter={() => { hotShape.current = shape.key; stale.current = true; }} onClick={() => assignRoute(picking, shape.members[0])}>
              <i style={{ background: routeColor(shape.color) }} />
              {routeName(poolOf(scope), shape.members[0])}
              <em>{Math.round(shape.solved.totalGridLength)} 格</em>
            </button>
          ))}
        </div>
      )}

      {layer === "affix" && !readout && <ImpactNote />}
      <div className="readout" aria-live="off">
        {readout && tile && (
          <>
            <b>{cellName(project, ...readout)}</b>
            <span>{tileTitle(project, ...readout)}</span>
            <span>{BUILD_NAME[tile.buildable_type]}，{PASS_NAME[tile.passable_mask]}通行</span>
            {project.traps.filter((trap) => trap.row === readout[0] && trap.col === readout[1]).map((trap) => <span key={trap.trap_id}>{trapName(trap.trap_id)}</span>)}
            {(impactOf(project, shownAffix).cells.get(cellId(...readout)) ?? []).map((item) => <span key={item.kind + item.text} className="tone-accent">{item.text}（{item.names.join("、")}）</span>)}
          </>
        )}
      </div>
      <div className="view-tools">
        <button type="button" className="btn" aria-pressed={state.attributes} title="用颜色标出近战位、远程位和不可通行格（T）" onClick={() => useStore.setState({ attributes: !state.attributes })}>
          地块属性
        </button>
        <button type="button" className="btn" title="让引擎渲染一张实际画面" onClick={() => useStore.setState({ dialog: "preview", playing: false })}>立体预览</button>
        <div className="btn-group">
          <button type="button" className="btn icon" aria-label="缩小" onClick={() => zoom(0.8)}><Minus size={16} /></button>
          <button type="button" className="btn icon" aria-label="放大" onClick={() => zoom(1.25)}><Plus size={16} /></button>
          <button type="button" className="btn icon" aria-label="适应画布" title="适应画布（0）" onClick={fit}><Maximize size={15} /></button>
        </div>
        <button type="button" className="btn icon" aria-label="快捷键" title="快捷键（?）" onClick={() => useStore.setState({ dialog: "keys" })}><Keyboard size={16} /></button>
      </div>
    </div>
  );
}
