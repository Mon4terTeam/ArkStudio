import type { EditorProject, WaveActionModel } from "../types/project";
import { buildTileGrid, solveRoute, type SolvedRoute } from "./pathfinder";

export interface TimelineBar {
  id: string;
  waveIdx: number;
  fragIdx: number;
  actIdx: number;
  action: WaveActionModel;
  waveStartSec: number;
  fragStartSec: number;
  startSec: number;
  endSec: number;
}

export interface BranchTimelineBar {
  id: string;
  branchName: string;
  phaseIdx: number;
  actIdx: number;
  action: WaveActionModel;
  waveStartSec: number;
  fragStartSec: number;
  isBranch: true;
  startSec: number;
  endSec: number;
}

export interface SimActionBar {
  id: string;
  action: WaveActionModel;
  waveStartSec: number;
  fragStartSec: number;
  isBranch?: boolean;
  startSec: number;
  endSec: number;
}

export interface GhostEnemy {
  id: string;
  enemyKey: string;
  routeIdx: number;
  isExtraRoute: boolean;
  row: number;
  col: number;
  flying: boolean;
  waiting: boolean;
}

export function buildWaveTimeline(project: EditorProject): { bars: TimelineBar[]; totalDuration: number } {
  const waves = project.waves || [];
  const bars: TimelineBar[] = [];
  let waveCursor = 0;

  for (let wi = 0; wi < waves.length; wi++) {
    const wave = waves[wi];
    waveCursor += Math.max(0, wave.preDelay || 0);
    const waveStartSec = waveCursor;
    let fragCursor = waveCursor;

    for (let fi = 0; fi < (wave.fragments || []).length; fi++) {
      const frag = wave.fragments[fi];
      fragCursor += Math.max(0, frag.preDelay || 0);
      const fragStartSec = fragCursor;
      let fragEnd = fragCursor;

      for (let ai = 0; ai < (frag.actions || []).length; ai++) {
        const act = frag.actions[ai];
        const startSec = fragCursor + Math.max(0, act.preDelay || 0);
        const span = act.actionType === 0 ? Math.max(0, (act.count || 1) - 1) * Math.max(0, act.interval || 0) : 0.6;
        const endSec = startSec + Math.max(0.6, span);
        bars.push({
          id: `w_${wi}_${fi}_${ai}`,
          waveIdx: wi,
          fragIdx: fi,
          actIdx: ai,
          action: act,
          waveStartSec,
          fragStartSec,
          startSec,
          endSec,
        });
        if (endSec > fragEnd) fragEnd = endSec;
      }
      fragCursor = fragEnd;
    }
    waveCursor = fragCursor + Math.max(0, wave.postDelay || 0);
  }

  const maxEnd = bars.reduce((acc, b) => Math.max(acc, b.endSec), 12);
  return { bars, totalDuration: Math.max(20, Math.ceil(maxEnd + 14)) };
}

export function buildBranchTimeline(
  project: EditorProject,
  branchName: string
): { bars: BranchTimelineBar[]; totalDuration: number } {
  const branch = project.branches?.[branchName];
  const phases = branch?.phases || [];
  const bars: BranchTimelineBar[] = [];
  let phaseCursor = 0;

  for (let pi = 0; pi < phases.length; pi++) {
    const ph = phases[pi];
    phaseCursor += Math.max(0, ph.preDelay || 0);
    const phaseStartSec = phaseCursor;
    let phaseEnd = phaseCursor;

    for (let ai = 0; ai < (ph.actions || []).length; ai++) {
      const act = ph.actions[ai];
      const startSec = phaseCursor + Math.max(0, act.preDelay || 0);
      const span = act.actionType === 0 ? Math.max(0, (act.count || 1) - 1) * Math.max(0, act.interval || 0) : 0.6;
      const endSec = startSec + Math.max(0.6, span);
      bars.push({
        id: `b_${branchName}_${pi}_${ai}`,
        branchName,
        phaseIdx: pi,
        actIdx: ai,
        action: act,
        waveStartSec: 0,
        fragStartSec: phaseStartSec,
        isBranch: true,
        startSec,
        endSec,
      });
      if (endSec > phaseEnd) phaseEnd = endSec;
    }
    phaseCursor = phaseEnd;
  }

  const maxEnd = bars.reduce((acc, b) => Math.max(acc, b.endSec), 12);
  return { bars, totalDuration: Math.max(20, Math.ceil(maxEnd + 14)) };
}

interface RouteTimingContext {
  waveStartSec: number;
  fragStartSec: number;
  spawnAt: number;
}

function samplePositionAlongRoute(
  solved: SolvedRoute,
  timeSec: number,
  speedTilesPerSec: number,
  timing: RouteTimingContext
): { row: number; col: number; waiting: boolean } | null {
  let curAbsTime = timing.spawnAt;
  if (timeSec < curAbsTime) return null;

  for (const leg of solved.legs) {
    if (leg.kind === "wait") {
      const val = leg.waitSeconds ?? 0;
      let waitEndAbs = curAbsTime + val;
      if (leg.waitMode === "play_time") {
        waitEndAbs = Math.max(curAbsTime, val);
      } else if (leg.waitMode === "fragment_time") {
        waitEndAbs = Math.max(curAbsTime, timing.fragStartSec + val);
      } else if (leg.waitMode === "wave_time") {
        waitEndAbs = Math.max(curAbsTime, timing.waveStartSec + val);
      }
      const waitDur = Math.max(0, waitEndAbs - curAbsTime);
      if (waitDur > 0 && timeSec <= waitEndAbs) {
        return { row: leg.points[0].row, col: leg.points[0].col, waiting: true };
      }
      curAbsTime = waitEndAbs;
      continue;
    }
    if (leg.kind === "teleport") continue;
    for (let i = 1; i < leg.points.length; i++) {
      const a = leg.points[i - 1];
      const b = leg.points[i];
      const dist = Math.hypot(b.row - a.row, b.col - a.col);
      const segDur = dist / Math.max(0.1, speedTilesPerSec);
      if (timeSec <= curAbsTime + segDur) {
        const frac = segDur > 0 ? (timeSec - curAbsTime) / segDur : 1;
        return {
          row: a.row + (b.row - a.row) * frac,
          col: a.col + (b.col - a.col) * frac,
          waiting: false,
        };
      }
      curAbsTime += segDur;
    }
  }
  return null;
}

export function solveAllProjectRoutes(project: EditorProject): {
  main: Map<number, SolvedRoute>;
  extra: Map<number, SolvedRoute>;
} {
  const grid = buildTileGrid(project.width, project.height, project.tiles);
  const main = new Map<number, SolvedRoute>();
  (project.routes || []).forEach((rt, idx) => {
    if (rt) main.set(idx, solveRoute(grid, rt));
  });
  const extra = new Map<number, SolvedRoute>();
  (project.extra_routes || []).forEach((rt, idx) => {
    if (rt) extra.set(idx, solveRoute(grid, rt));
  });
  return { main, extra };
}

export function simulateGhostsAtTime(
  project: EditorProject,
  solvedRoutes: { main: Map<number, SolvedRoute>; extra: Map<number, SolvedRoute> },
  bars: SimActionBar[],
  timeSec: number,
  enemySpeedById: Record<string, number>
): GhostEnemy[] {
  const ghosts: GhostEnemy[] = [];
  const mult = project.level_options?.moveMultiplier ?? 0.5;
  const mainRoutes = project.routes || [];
  const extraRoutes = project.extra_routes || [];
  const overrideSpeedById = new Map<string, number>();
  for (const en of project.enemies || []) {
    if (typeof en.overrides?.moveSpeed === "number" && Number.isFinite(en.overrides.moveSpeed)) {
      overrideSpeedById.set(en.id, en.overrides.moveSpeed);
    }
  }

  for (const bar of bars) {
    if (bar.action.actionType !== 0) continue;
    const isExtra = bar.isBranch ? true : Boolean(bar.action.useExtraRoute);
    const rtIdx = bar.action.routeIndex;
    const rt = isExtra ? extraRoutes[rtIdx] : mainRoutes[rtIdx];
    const solved = isExtra ? solvedRoutes.extra.get(rtIdx) : solvedRoutes.main.get(rtIdx);
    if (!rt || !solved) continue;

    const baseSpeed = overrideSpeedById.get(bar.action.key) ?? enemySpeedById[bar.action.key] ?? 1.0;
    const speedTiles = Math.max(0.2, baseSpeed * mult);

    for (let k = 0; k < (bar.action.count || 1); k++) {
      const spawnAt = bar.startSec + k * Math.max(0, bar.action.interval || 0);
      if (timeSec < spawnAt) continue;
      const pos = samplePositionAlongRoute(solved, timeSec, speedTiles, {
        waveStartSec: bar.waveStartSec,
        fragStartSec: bar.fragStartSec,
        spawnAt,
      });
      if (pos) {
        ghosts.push({
          id: `${bar.id}_${k}`,
          enemyKey: bar.action.key,
          routeIdx: rtIdx,
          isExtraRoute: isExtra,
          row: pos.row,
          col: pos.col,
          flying: rt.motionMode === 1,
          waiting: pos.waiting,
        });
      }
    }
  }
  return ghosts;
}
