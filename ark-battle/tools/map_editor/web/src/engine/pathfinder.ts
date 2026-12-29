import type { EditorTile, GridPos, RouteModel } from "../types/project";

export interface PathLeg {
  kind: "walk" | "fly" | "teleport" | "wait";
  points: GridPos[];
  waitSeconds?: number;
  waitMode?: "seconds" | "play_time" | "fragment_time" | "wave_time";
  unreachable?: boolean;
}

export interface SolvedRoute {
  legs: PathLeg[];
  reachable: boolean;
  totalGridLength: number;
}

export function buildTileGrid(width: number, height: number, tiles: EditorTile[]): (EditorTile | null)[][] {
  const grid: (EditorTile | null)[][] = Array.from({ length: height }, () =>
    Array.from({ length: width }, () => null)
  );
  for (const t of tiles) {
    if (t.row >= 0 && t.row < height && t.col >= 0 && t.col < width) {
      grid[t.row][t.col] = t;
    }
  }
  return grid;
}

function isWalkable(grid: (EditorTile | null)[][], r: number, c: number, isEndpoint: boolean): boolean {
  const h = grid.length;
  const w = grid[0]?.length ?? 0;
  if (r < 0 || r >= h || c < 0 || c >= w) return false;
  if (isEndpoint) return true;
  const t = grid[r][c];
  if (!t) return false;
  if (
    t.tile_key === "tile_hole" ||
    t.tile_key === "tile_empty" ||
    t.tile_key === "tile_deepwater" ||
    t.tile_key === "tile_forbidden" ||
    t.tile_key === "tile_wall" ||
    t.tile_key === "tile_fence" ||
    t.tile_key === "tile_fence_bound"
  ) {
    return false;
  }
  return (t.passable_mask & 1) !== 0;
}

export function solveAStarSegment(
  grid: (EditorTile | null)[][],
  start: GridPos,
  goal: GridPos,
  allowDiag: boolean
): { points: GridPos[]; reachable: boolean } {
  const h = grid.length;
  const w = grid[0]?.length ?? 0;
  if (start.row === goal.row && start.col === goal.col) {
    return { points: [start], reachable: true };
  }
  if (
    start.row < 0 ||
    start.row >= h ||
    start.col < 0 ||
    start.col >= w ||
    goal.row < 0 ||
    goal.row >= h ||
    goal.col < 0 ||
    goal.col >= w
  ) {
    return { points: [start, goal], reachable: false };
  }

  const dirs: [number, number, number][] = [
    [1, 0, 1],
    [-1, 0, 1],
    [0, 1, 1],
    [0, -1, 1],
  ];
  if (allowDiag) {
    dirs.push([1, 1, 1.414], [1, -1, 1.414], [-1, 1, 1.414], [-1, -1, 1.414]);
  }

  const key = (r: number, c: number) => r * w + c;
  const startK = key(start.row, start.col);
  const goalK = key(goal.row, goal.col);

  const gScore = new Map<number, number>([[startK, 0]]);
  const parent = new Map<number, number>();
  const closed = new Set<number>();
  const open: { k: number; r: number; c: number; f: number }[] = [
    { k: startK, r: start.row, c: start.col, f: Math.hypot(start.row - goal.row, start.col - goal.col) },
  ];

  while (open.length > 0) {
    let bestIdx = 0;
    for (let i = 1; i < open.length; i++) {
      if (open[i].f < open[bestIdx].f) bestIdx = i;
    }
    const cur = open.splice(bestIdx, 1)[0];
    if (cur.k === goalK) {
      const path: GridPos[] = [];
      let p: number | undefined = cur.k;
      while (p !== undefined) {
        path.push({ row: Math.floor(p / w), col: p % w });
        p = parent.get(p);
      }
      path.reverse();
      return { points: path, reachable: true };
    }
    if (closed.has(cur.k)) continue;
    closed.add(cur.k);
    const curG = gScore.get(cur.k) ?? 0;

    for (const [dr, dc, stepCost] of dirs) {
      const nr = cur.r + dr;
      const nc = cur.c + dc;
      if (nr < 0 || nr >= h || nc < 0 || nc >= w) continue;
      const nk = key(nr, nc);
      if (closed.has(nk)) continue;
      if (dr !== 0 && dc !== 0) {
        if (!isWalkable(grid, cur.r + dr, cur.c, false) || !isWalkable(grid, cur.r, cur.c + dc, false)) {
          continue;
        }
      }
      if (!isWalkable(grid, nr, nc, nk === goalK)) continue;
      const candG = curG + stepCost;
      if (candG < (gScore.get(nk) ?? Infinity)) {
        gScore.set(nk, candG);
        parent.set(nk, cur.k);
        open.push({
          k: nk,
          r: nr,
          c: nc,
          f: candG + Math.hypot(nr - goal.row, nc - goal.col),
        });
      }
    }
  }

  return { points: [start, goal], reachable: false };
}

export function solveRoute(grid: (EditorTile | null)[][], route: RouteModel): SolvedRoute {
  const legs: PathLeg[] = [];
  let allReachable = true;
  let totalLen = 0;
  let cur: GridPos = route.startPosition;
  let hidden = false;
  const isFly = route.motionMode === 1;

  const pushMove = (target: GridPos) => {
    if (isFly) {
      legs.push({ kind: "fly", points: [cur, target] });
      totalLen += Math.hypot(target.row - cur.row, target.col - cur.col);
    } else {
      const res = solveAStarSegment(grid, cur, target, route.allowDiagonalMove);
      if (!res.reachable) allReachable = false;
      legs.push({ kind: "walk", points: res.points, unreachable: !res.reachable });
      for (let i = 1; i < res.points.length; i++) {
        totalLen += Math.hypot(
          res.points[i].row - res.points[i - 1].row,
          res.points[i].col - res.points[i - 1].col
        );
      }
    }
    cur = target;
  };

  for (const cp of route.checkpoints || []) {
    if (cp.type === 5) {
      hidden = true;
    } else if (cp.type === 6) {
      legs.push({ kind: "teleport", points: [cur, cp.position] });
      cur = cp.position;
      hidden = false;
    } else if (cp.type === 1 || cp.type === 2 || cp.type === 3 || cp.type === 4) {
      if (cp.time > 0) {
        const waitMode =
          cp.type === 2
            ? "play_time"
            : cp.type === 3
            ? "fragment_time"
            : cp.type === 4
            ? "wave_time"
            : "seconds";
        legs.push({ kind: "wait", points: [cur], waitSeconds: cp.time, waitMode });
      }
    } else if (cp.type === 0 || cp.type === 8 || cp.type === 10) {
      if (!hidden) {
        pushMove(cp.position);
      } else {
        cur = cp.position;
      }
    }
  }

  if (!hidden) {
    pushMove(route.endPosition);
  }

  return { legs, reachable: allReachable, totalGridLength: totalLen };
}
