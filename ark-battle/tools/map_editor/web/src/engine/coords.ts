import type { EditorTile, SurfaceSlotKey } from "../types/project";

export interface ViewportTransform {
  offsetX: number;
  offsetY: number;
  tileSize: number;
}

export function gridToCanvasTopLeft(
  row: number,
  col: number,
  mapHeight: number,
  vp: ViewportTransform
): { x: number; y: number } {
  const visualRow = mapHeight - 1 - row;
  return {
    x: vp.offsetX + col * vp.tileSize,
    y: vp.offsetY + visualRow * vp.tileSize,
  };
}

export function gridToCanvasCenter(
  row: number,
  col: number,
  mapHeight: number,
  vp: ViewportTransform
): { x: number; y: number } {
  const tl = gridToCanvasTopLeft(row, col, mapHeight, vp);
  return {
    x: tl.x + vp.tileSize * 0.5,
    y: tl.y + vp.tileSize * 0.5,
  };
}

export function canvasToGrid(
  px: number,
  py: number,
  mapWidth: number,
  mapHeight: number,
  vp: ViewportTransform
): { row: number; col: number } | null {
  const col = Math.floor((px - vp.offsetX) / vp.tileSize);
  const visualRow = Math.floor((py - vp.offsetY) / vp.tileSize);
  const row = mapHeight - 1 - visualRow;
  if (row < 0 || row >= mapHeight || col < 0 || col >= mapWidth) return null;
  return { row, col };
}

export function defaultSlotForTile(t: EditorTile): SurfaceSlotKey {
  if (t.tile_key === "tile_hole") return "pit";
  if (t.height_type === 1) {
    return t.buildable_type === 0 ? "highland_forbidden" : "highland_top";
  }
  return t.buildable_type === 0 ? "lowland_floor" : "lowland_road";
}

export function tileInRegion(
  r: number,
  c: number,
  reg: { rects: [number, number, number, number][]; tiles: [number, number][] }
): boolean {
  for (const [r0, c0, r1, c1] of reg.rects || []) {
    if (
      r >= Math.min(r0, r1) &&
      r <= Math.max(r0, r1) &&
      c >= Math.min(c0, c1) &&
      c <= Math.max(c0, c1)
    ) {
      return true;
    }
  }
  for (const [tr, tc] of reg.tiles || []) {
    if (tr === r && tc === c) return true;
  }
  return false;
}
