import type { CheckpointModel, GridPos, RouteModel } from "../types/project";
import { CHECKPOINT_TYPE } from "../types/project";
import type { SolvedRoute } from "./pathfinder";

export interface VisualStop {
  /** Index of the positional checkpoint inside route.checkpoints */
  moveIdx: number;
  /** Raw checkpoint type (0=MOVE, 6=APPEAR_AT_POS, 8=PATROL_MOVE, 10=MAP_OFFSET_MOVE) */
  type: number;
  position: GridPos;
  /** Index of immediately-following wait checkpoint, if any */
  waitIdx: number | null;
  /** Wait checkpoint type (1=SECONDS, 2=PLAY_TIME, 3=FRAGMENT_TIME, 4=WAVE_TIME) */
  waitType: number;
  waitTime: number;
  /** True if a DISAPPEAR(5) checkpoint follows this stop */
  disappearAfter: boolean;
}

export interface VisualStopsResult {
  stops: VisualStop[];
  startWaitIdx: number | null;
  startWaitType: number;
  startWaitTime: number;
}

export function isWaitCheckpointType(type: number): boolean {
  return (
    type === CHECKPOINT_TYPE.WAIT_FOR_SECONDS ||
    type === CHECKPOINT_TYPE.WAIT_FOR_PLAY_TIME ||
    type === CHECKPOINT_TYPE.WAIT_CURRENT_FRAGMENT_TIME ||
    type === CHECKPOINT_TYPE.WAIT_CURRENT_WAVE_TIME
  );
}

export function isSpatialCheckpointType(type: number): boolean {
  return (
    type === CHECKPOINT_TYPE.MOVE ||
    type === CHECKPOINT_TYPE.APPEAR_AT_POS ||
    type === CHECKPOINT_TYPE.PATROL_MOVE ||
    type === CHECKPOINT_TYPE.MAP_OFFSET_MOVE
  );
}

export function formatWaitBadge(waitType: number, seconds: number): string {
  const s = Number.isInteger(seconds) ? String(seconds) : seconds.toFixed(1).replace(/\.0$/, "");
  if (waitType === CHECKPOINT_TYPE.WAIT_CURRENT_FRAGMENT_TIME) return `段@${s}s`;
  if (waitType === CHECKPOINT_TYPE.WAIT_CURRENT_WAVE_TIME) return `波@${s}s`;
  if (waitType === CHECKPOINT_TYPE.WAIT_FOR_PLAY_TIME) return `局@${s}s`;
  return `${s}s`;
}

/**
 * Fold raw 2.8.01 checkpoints into unified draggable spatial stops:
 * every positional checkpoint + its immediately-following wait checkpoint
 * become a single draggable map node, keeping raw checkpoints 100% lossless.
 */
export function buildVisualStops(route: RouteModel): VisualStopsResult {
  const stops: VisualStop[] = [];
  let startWaitIdx: number | null = null;
  let startWaitType: number = CHECKPOINT_TYPE.WAIT_FOR_SECONDS;
  let startWaitTime = 0;

  const cps = route.checkpoints || [];
  for (let i = 0; i < cps.length; i++) {
    const cp = cps[i];
    if (isWaitCheckpointType(cp.type)) {
      if (stops.length > 0) {
        const last = stops[stops.length - 1];
        last.waitIdx = i;
        last.waitType = cp.type;
        last.waitTime = cp.time || 0;
      } else {
        startWaitIdx = i;
        startWaitType = cp.type;
        startWaitTime = cp.time || 0;
      }
    } else if (cp.type === CHECKPOINT_TYPE.DISAPPEAR) {
      if (stops.length > 0) {
        stops[stops.length - 1].disappearAfter = true;
      }
    } else if (isSpatialCheckpointType(cp.type)) {
      stops.push({
        moveIdx: i,
        type: cp.type,
        position: cp.position,
        waitIdx: null,
        waitType: CHECKPOINT_TYPE.WAIT_FOR_SECONDS,
        waitTime: 0,
        disappearAfter: false,
      });
    }
  }

  return { stops, startWaitIdx, startWaitType, startWaitTime };
}

export function moveVisualStopInPlace(route: RouteModel, stopIdx: number, pos: GridPos): void {
  const { stops } = buildVisualStops(route);
  const st = stops[stopIdx];
  if (!st) return;
  const moveCp = route.checkpoints[st.moveIdx];
  if (moveCp) moveCp.position = { row: pos.row, col: pos.col };
  if (st.waitIdx !== null && route.checkpoints[st.waitIdx]) {
    route.checkpoints[st.waitIdx].position = { row: pos.row, col: pos.col };
  }
}

export function setVisualStopWaitInPlace(
  route: RouteModel,
  stopIdx: number,
  waitType: number,
  seconds: number
): void {
  const { stops } = buildVisualStops(route);
  const st = stops[stopIdx];
  if (!st) return;
  if (seconds > 0) {
    if (st.waitIdx !== null && route.checkpoints[st.waitIdx]) {
      route.checkpoints[st.waitIdx].type = waitType;
      route.checkpoints[st.waitIdx].time = seconds;
    } else {
      route.checkpoints.splice(st.moveIdx + 1, 0, {
        type: waitType,
        time: seconds,
        position: { row: st.position.row, col: st.position.col },
      });
    }
  } else if (st.waitIdx !== null) {
    route.checkpoints.splice(st.waitIdx, 1);
  }
}

export function setVisualStopTypeInPlace(route: RouteModel, stopIdx: number, nextType: number): void {
  const { stops } = buildVisualStops(route);
  const st = stops[stopIdx];
  if (!st) return;
  const moveCp = route.checkpoints[st.moveIdx];
  if (moveCp) moveCp.type = nextType;
}

export function deleteVisualStopInPlace(route: RouteModel, stopIdx: number): void {
  const { stops } = buildVisualStops(route);
  const st = stops[stopIdx];
  if (!st) return;
  // Remove higher-indexed paired wait first, then positional move
  if (st.waitIdx !== null) {
    route.checkpoints.splice(st.waitIdx, 1);
  }
  route.checkpoints.splice(st.moveIdx, 1);
}

export function insertVisualStopInPlace(route: RouteModel, insertAtStopIdx: number, pos: GridPos): number {
  const { stops } = buildVisualStops(route);
  const rawInsert =
    insertAtStopIdx >= 0 && insertAtStopIdx < stops.length
      ? stops[insertAtStopIdx].moveIdx
      : route.checkpoints.length;
  const newCp: CheckpointModel = {
    type: CHECKPOINT_TYPE.MOVE,
    time: 0,
    position: { row: pos.row, col: pos.col },
  };
  route.checkpoints.splice(rawInsert, 0, newCp);
  return Math.max(0, Math.min(stops.length, insertAtStopIdx));
}

/** Deterministic geometric signature for deduplicating identical ghost polylines & merging rhythm tracks. */
export function routeGeomSignature(solved: SolvedRoute | undefined): string {
  if (!solved) return "";
  return solved.legs
    .filter((l) => l.kind !== "wait" && l.points.length >= 2)
    .map((l) => `${l.kind}:${l.points.map((p) => `${p.row},${p.col}`).join(">")}`)
    .join("|");
}
