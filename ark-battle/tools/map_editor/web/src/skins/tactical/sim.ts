import { buildTileGrid, solveAStarSegment, solveRoute, type SolvedRoute } from "../../engine/pathfinder";
import { buildVisualStops, routeGeomSignature, type VisualStop } from "../../engine/routeStops";
import { buildBranchTimeline, buildWaveTimeline, simulateGhostsAtTime, type GhostEnemy, type SimActionBar } from "../../engine/waveSim";
import { useProjectStore } from "../../store/projectStore";
import { allActions, cellName, enemyOf, enemySpeeds, fragmentsOf, isMain, poolOf, routeName, sameScope, scopesOf, usesRoute, type ActionRef, type Cell, type Pool, type Project, type Scope } from "./model";
import { isHeld } from "./impact";
import type { GridPos, RouteModel } from "../../types/project";

export interface Bar extends SimActionBar {
  ref: ActionRef;
}

export interface Shape {
  key: string;
  members: number[];
  color: number;
  solved: SolvedRoute;
  fly: boolean;
}

export interface PoolInfo {
  solved: Map<number, SolvedRoute>;
  shapes: Shape[];
  shapeOf: Map<number, Shape>;
}

const travelSeconds = (project: Project, bar: Bar, solved: SolvedRoute) => {
  const override = project.enemies.find((item) => item.id === bar.action.key)?.overrides?.moveSpeed;
  const speed = Math.max(0.2, (override ?? enemySpeeds()[bar.action.key] ?? 1) * project.level_options.moveMultiplier);
  let clock = bar.startSec;
  for (const leg of solved.legs) {
    if (leg.kind === "wait") {
      const value = leg.waitSeconds ?? 0;
      const base = { play_time: 0, fragment_time: bar.fragStartSec, wave_time: bar.waveStartSec }[leg.waitMode as string];
      clock = base === undefined ? clock + value : Math.max(clock, base + value);
    } else if (leg.kind !== "teleport") {
      for (let index = 1; index < leg.points.length; index++) {
        clock += Math.hypot(leg.points[index].row - leg.points[index - 1].row, leg.points[index].col - leg.points[index - 1].col) / speed;
      }
    }
  }
  return clock - bar.startSec;
};

const colorMemory = new Map<string, Map<number, number>>();
function assignColors(memoryKey: string, shapes: Shape[]) {
  const memory = colorMemory.get(memoryKey) ?? new Map<number, number>();
  const used = new Set<number>();
  const fresh = shapes.filter((shape) => {
    const color = shape.members.map((index) => memory.get(index)).find((value) => value !== undefined);
    if (color === undefined || used.has(color)) return true;
    shape.color = color;
    used.add(color);
    return false;
  });
  for (const shape of fresh) {
    let color = 0;
    while (used.has(color)) color++;
    shape.color = color;
    used.add(color);
  }
  shapes.forEach((shape) => shape.members.forEach((index) => memory.set(index, shape.color)));
  colorMemory.set(memoryKey, memory);
}

const poolCache = new Map<Pool, { tiles: unknown; routes: unknown; info: PoolInfo }>();
/** 路线求解结果，并把几何完全相同的路线归为一种走法。 */
export function poolInfo(project: Project, pool: Pool): PoolInfo {
  const hit = poolCache.get(pool);
  if (hit && hit.tiles === project.tiles && hit.routes === project[pool]) return hit.info;
  const grid = buildTileGrid(project.width, project.height, project.tiles);
  const solved = new Map<number, SolvedRoute>();
  const shapes = new Map<string, Shape>();
  const shapeOf = new Map<number, Shape>();
  project[pool].forEach((route, index) => {
    if (!route) return;
    const result = solveRoute(grid, route);
    solved.set(index, result);
    const key = routeGeomSignature(result) || `empty${index}`;
    const shape = shapes.get(key) ?? { key, members: [], color: 0, solved: result, fly: route.motionMode === 1 };
    shape.members.push(index);
    shapes.set(key, shape);
    shapeOf.set(index, shape);
  });
  assignColors(`${useProjectStore.getState().projectEpoch}:${pool}`, [...shapes.values()]);
  const info = { solved, shapes: [...shapes.values()], shapeOf };
  poolCache.set(pool, { tiles: project.tiles, routes: project[pool], info });
  return info;
}

export interface Plan {
  bars: Bar[];
  total: number;
  travel: Map<string, number>;
  pressure: number[];
}

let planCache: { project: Project; scope: Scope; plan: Plan } | null = null;
export function planOf(project: Project, scope: Scope): Plan {
  if (planCache?.project === project && sameScope(planCache.scope, scope)) return planCache.plan;
  const bars: Bar[] =
    scope.branch === null
      ? buildWaveTimeline(project).bars.map((bar) => ({ ...bar, ref: { scope, g: bar.waveIdx, f: bar.fragIdx, a: bar.actIdx } }))
      : buildBranchTimeline(project, scope.branch).bars.map((bar) => ({ ...bar, ref: { scope, g: 0, f: bar.phaseIdx, a: bar.actIdx } }));
  const travel = new Map<string, number>();
  const spans: [number, number][] = [];
  let last = 12;
  for (const bar of bars) {
    if (isHeld(project, bar.action)) continue;
    last = Math.max(last, bar.endSec);
    const route = bar.action.actionType === 0 ? poolInfo(project, poolOf(scope, bar.action)).solved.get(bar.action.routeIndex) : undefined;
    if (!route) continue;
    const seconds = travelSeconds(project, bar, route);
    travel.set(bar.id, seconds);
    for (let index = 0; index < bar.action.count; index++) {
      const start = bar.startSec + index * bar.action.interval;
      spans.push([start, start + seconds]);
      last = Math.max(last, start + Math.min(seconds, 60));
    }
  }
  const total = Math.ceil(last + 2);
  const pressure = Array.from({ length: total + 1 }, (_, second) => spans.filter(([start, end]) => start <= second && end > second).length);
  const plan = { bars, total, travel, pressure };
  planCache = { project, scope, plan };
  return plan;
}

export function ghostsAt(project: Project, scope: Scope, time: number): GhostEnemy[] {
  const bars = planOf(project, scope).bars.filter((bar) => !isHeld(project, bar.action));
  return simulateGhostsAtTime(project, { main: poolInfo(project, "routes").solved, extra: poolInfo(project, "extra_routes").solved }, bars, time, enemySpeeds());
}

export interface RouteNode {
  kind: "start" | "stop" | "end";
  stop: number;
  position: GridPos;
  data?: VisualStop;
}

export function nodesOf(route: RouteModel): RouteNode[] {
  const { stops } = buildVisualStops(route);
  return [
    { kind: "start", stop: -1, position: route.startPosition },
    ...stops.map((data, stop): RouteNode => ({ kind: "stop", stop, position: data.position, data })),
    { kind: "end", stop: stops.length, position: route.endPosition },
  ];
}

/** 每段路中点的插入手柄；消失到现身之间没有实际路径，所以不给。 */
const handleCache = new WeakMap<RouteModel, { tiles: unknown; handles: { at: number; x: number; y: number }[] }>();
export function insertHandles(project: Project, route: RouteModel): { at: number; x: number; y: number }[] {
  const hit = handleCache.get(route);
  if (hit?.tiles === project.tiles) return hit.handles;
  const grid = buildTileGrid(project.width, project.height, project.tiles);
  const nodes = nodesOf(route);
  const handles = nodes.slice(1).flatMap((node, index) => {
    const from = nodes[index];
    if (from.data?.disappearAfter || node.data?.type === 6) return [];
    const path = route.motionMode === 1 ? [from.position, node.position] : solveAStarSegment(grid, from.position, node.position, route.allowDiagonalMove).points;
    if (path.length < 2) return [];
    const middle = (path.length - 1) / 2;
    const a = path[Math.floor(middle)];
    const b = path[Math.ceil(middle)];
    if (path.length === 2 && Math.hypot(a.row - b.row, a.col - b.col) < 1.9) return [];
    return [{ at: index, x: (a.col + b.col) / 2, y: (a.row + b.row) / 2 }];
  });
  handleCache.set(route, { tiles: project.tiles, handles });
  return handles;
}

export function draftRoute(points: Cell[], fly: boolean): RouteModel {
  const [start, ...rest] = points.map(([row, col]) => ({ row, col }));
  const end = rest.pop() ?? start;
  return {
    motionMode: fly ? 1 : 0, startPosition: start, endPosition: end, allowDiagonalMove: true,
    checkpoints: rest.map((position) => ({ type: 0, time: 0, position })),
  };
}

export interface Issue {
  tone: "error" | "warn";
  text: string;
  ref?: ActionRef;
  cell?: Cell;
  affix?: string;
}

export function findIssues(project: Project): Issue[] {
  const issues: Issue[] = [];
  const has = (keys: string[]) => project.tiles.some((tile) => keys.includes(tile.tile_key));
  if (!has(["tile_start", "tile_flystart"])) issues.push({ tone: "error", text: "没有侵入点" });
  if (!has(["tile_end"])) issues.push({ tone: "error", text: "没有保护目标" });
  for (const scope of scopesOf(project)) {
    const seen = new Set<string>();
    for (const { ref, action } of allActions(project, scope)) {
      const pool = poolOf(scope, action);
      const route = routeName(pool, action.routeIndex);
      if (!usesRoute(action) || seen.has(route)) continue;
      seen.add(route);
      const name = action.actionType === 0 ? enemyOf(action.key)?.name ?? action.key : "红线预警";
      const result = poolInfo(project, pool).solved.get(action.routeIndex);
      if (!result) issues.push({ tone: "error", ref, text: `${name}用到的路线 ${route} 不存在` });
      else if (!result.reachable) {
        const broken = result.legs.find((leg) => leg.unreachable)!.points;
        const target = broken[broken.length - 1];
        issues.push({ tone: "error", ref, cell: [target.row, target.col], text: `${route} 走不到 ${cellName(project, target.row, target.col)}，${name}会卡住` });
      }
    }
  }
  return issues;
}

export interface Span {
  g: number;
  f: number;
  start: number;
  end: number;
}

/** 与 waveSim 相同的排程规则，但也包含没有动作的空片段。 */
export function spansOf(project: Project, scope: Scope): Span[] {
  const groups = isMain(scope) ? project.waves : [{ preDelay: 0, postDelay: 0, fragments: fragmentsOf(project, scope) }];
  const spans: Span[] = [];
  let cursor = 0;
  groups.forEach((group, g) => {
    cursor += Math.max(0, group.preDelay);
    group.fragments.forEach((fragment, f) => {
      const start = cursor + Math.max(0, fragment.preDelay);
      cursor = fragment.actions.reduce((end, action) => {
        const length = action.actionType === 0 ? Math.max(0, action.count - 1) * Math.max(0, action.interval) : 0;
        return Math.max(end, start + Math.max(0, action.preDelay) + Math.max(0.6, length));
      }, start);
      spans.push({ g, f, start, end: cursor });
    });
    cursor += Math.max(0, group.postDelay);
  });
  return spans;
}
