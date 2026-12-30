import { REGION_PALETTE } from "../../engine/labels";
import type { SolvedRoute } from "../../engine/pathfinder";
import type { GhostEnemy } from "../../engine/waveSim";
import { getCachedImage } from "../../engine/imageCache";
import {
  ROUTE_COLORS, brushUrl, enemyOf, propSpot, propUrl, regionCells, rowLetter, shownProps, surfaceUrl, tileOverlay, tileType, trapOf, waitText, waterUrl, type Project,
} from "./model";
import { nodesOf } from "./sim";
import type { RouteModel } from "../../types/project";
import type { Impact } from "./impact";

export interface View {
  ox: number;
  oy: number;
  ts: number;
}

export const toX = (view: View, x: number) => view.ox + (x + 0.5) * view.ts;
export const toY = (view: View, height: number, y: number) => view.oy + (height - 0.5 - y) * view.ts;
export const routeColor = (index: number) => ROUTE_COLORS[index % ROUTE_COLORS.length];
const FONT = '"Barlow Semi Condensed", "PingFang SC", "Microsoft YaHei UI", sans-serif';

function drawTurned(ctx: CanvasRenderingContext2D, picture: HTMLImageElement, x: number, y: number, size: number, degrees = 0) {
  if (!degrees) {
    ctx.drawImage(picture, x - size / 2, y - size / 2, size, size);
    return;
  }
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate((-degrees * Math.PI) / 180);
  ctx.drawImage(picture, -size / 2, -size / 2, size, size);
  ctx.restore();
}

export function drawArt(ctx: CanvasRenderingContext2D, project: Project, view: View, showWaters = true) {
  const { ts } = view;
  const brushes = new Map(project.brushes.map((item) => [`${item.row},${item.col}`, item]));
  const waters = showWaters ? project.waters.filter((water) => !water.hidden_2d) : [];
  ctx.imageSmoothingQuality = "high";
  for (const tile of project.tiles) {
    if (tile.tile_key === "tile_empty") continue;
    const cx = toX(view, tile.col);
    const cy = toY(view, project.height, tile.row);
    const x = cx - ts / 2;
    const y = cy - ts / 2;
    ctx.fillStyle = tile.tile_key === "tile_deepwater" ? "#20323b" : tile.height_type === 1 ? "#5d6064" : "#43474b";
    ctx.fillRect(x, y, ts + 0.5, ts + 0.5);
    const surface = getCachedImage(surfaceUrl(project, tile));
    if (surface && tile.tile_key !== "tile_deepwater") ctx.drawImage(surface, x, y, ts + 0.5, ts + 0.5);
    const brush = brushes.get(`${tile.row},${tile.col}`);
    const covering = brush && getCachedImage(brushUrl(project, brush));
    if (covering) drawTurned(ctx, covering, cx, cy, ts, brush.rotation_deg);
    if (tile.height_type === 1) {
      ctx.fillStyle = tile.buildable_type ? "rgb(255 255 255 / 0.12)" : "rgb(12 13 15 / 0.42)";
      ctx.fillRect(x, y, ts + 0.5, ts + 0.5);
    }
    const overlay = tileOverlay(tile);
    const picture = overlay && getCachedImage(overlay.url);
    if (picture) drawTurned(ctx, picture, cx, cy, ts - 2, overlay.turn);
  }
  for (const water of waters) {
    const [r0, r1] = [Math.min(water.r0, water.r1), Math.max(water.r0, water.r1)];
    const [c0, c1] = [Math.min(water.c0, water.c1), Math.max(water.c0, water.c1)];
    ctx.save();
    ctx.beginPath();
    for (const tile of project.tiles) {
      if (tile.row < r0 || tile.row > r1 || tile.col < c0 || tile.col > c1 || tile.height_type === 1) continue;
      if (tile.tile_key !== "tile_deepwater" && brushes.has(`${tile.row},${tile.col}`)) continue;
      ctx.rect(toX(view, tile.col) - ts / 2, toY(view, project.height, tile.row) - ts / 2, ts + 0.5, ts + 0.5);
    }
    ctx.clip();
    ctx.globalAlpha = 0.6;
    const texture = getCachedImage(waterUrl(project, water));
    const step = ts * 2;
    const left = toX(view, c0) - ts / 2;
    const top = toY(view, project.height, r1) - ts / 2;
    ctx.fillStyle = "#2f6f86";
    ctx.fillRect(left, top, (c1 - c0 + 1) * ts, (r1 - r0 + 1) * ts);
    if (texture) for (let dx = 0; dx <= c1 - c0; dx += 2) for (let dy = 0; dy <= r1 - r0; dy += 2) ctx.drawImage(texture, left + dx * ts, top + dy * ts, step, step);
    ctx.restore();
  }
  for (const { item } of shownProps(project)) {
    const spot = propSpot(project, item);
    const picture = getCachedImage(propUrl(project, item));
    if (picture) drawTurned(ctx, picture, toX(view, spot.x), toY(view, project.height, spot.y), spot.span * ts);
  }
  for (const trap of project.traps) {
    const icon = getCachedImage(trapOf(trap.trap_id)?.icon);
    const x = toX(view, trap.col);
    const y = toY(view, project.height, trap.row);
    ctx.save();
    ctx.globalAlpha = trap.hidden ? 0.5 : 1;
    ctx.fillStyle = "rgb(16 17 19 / 0.72)";
    ctx.fillRect(x - ts * 0.38, y - ts * 0.38, ts * 0.76, ts * 0.76);
    if (icon) ctx.drawImage(icon, x - ts * 0.34, y - ts * 0.34, ts * 0.68, ts * 0.68);
    ctx.strokeStyle = "#ffb938";
    ctx.lineWidth = 1.5;
    if (trap.hidden) ctx.setLineDash([4, 3]);
    ctx.strokeRect(x - ts * 0.38, y - ts * 0.38, ts * 0.76, ts * 0.76);
    ctx.restore();
  }
}

function hatch(ctx: CanvasRenderingContext2D, x: number, y: number, size: number) {
  ctx.save();
  ctx.beginPath();
  ctx.rect(x, y, size, size);
  ctx.clip();
  ctx.beginPath();
  for (let d = 0; d < size * 2; d += size / 5) {
    ctx.moveTo(x + d, y);
    ctx.lineTo(x + d - size, y + size);
  }
  ctx.stroke();
  ctx.restore();
}

export function drawField(ctx: CanvasRenderingContext2D, project: Project, view: View, mode: "art" | "route" | "attributes") {
  const { ts } = view;
  for (const tile of project.tiles) {
    const x = toX(view, tile.col) - ts / 2;
    const y = toY(view, project.height, tile.row) - ts / 2;
    if (mode === "route" && tile.tile_key !== "tile_empty") {
      const walk = (tile.passable_mask & 1) !== 0 && tile.height_type === 0;
      ctx.fillStyle = walk ? "rgb(16 17 19 / 0.26)" : "rgb(16 17 19 / 0.6)";
      ctx.fillRect(x, y, ts + 0.5, ts + 0.5);
    }
    if (mode === "attributes") {
      const melee = tile.buildable_type === 1 || tile.buildable_type === 3;
      const ranged = tile.buildable_type >= 2;
      ctx.fillStyle = "rgb(16 17 19 / 0.4)";
      ctx.fillRect(x, y, ts + 0.5, ts + 0.5);
      ctx.fillStyle = ranged ? "rgb(255 184 56 / 0.42)" : melee ? "rgb(69 196 255 / 0.3)" : "transparent";
      ctx.fillRect(x + 1, y + 1, ts - 2, ts - 2);
      if (!(tile.passable_mask & 1) && !ranged) {
        ctx.strokeStyle = "rgb(255 255 255 / 0.16)";
        ctx.lineWidth = 1;
        hatch(ctx, x + 1, y + 1, ts - 2);
      }
    }
  }
  ctx.strokeStyle = "rgb(255 255 255 / 0.13)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let col = 0; col <= project.width; col++) {
    ctx.moveTo(Math.round(view.ox + col * ts) + 0.5, view.oy);
    ctx.lineTo(Math.round(view.ox + col * ts) + 0.5, view.oy + project.height * ts);
  }
  for (let row = 0; row <= project.height; row++) {
    ctx.moveTo(view.ox, Math.round(view.oy + row * ts) + 0.5);
    ctx.lineTo(view.ox + project.width * ts, Math.round(view.oy + row * ts) + 0.5);
  }
  ctx.stroke();
}

/** 词条对地图的影响：红色斜线是禁部署，黄角是改了参数，虚线表示还没启用、只是预览。 */
export function drawImpact(ctx: CanvasRenderingContext2D, project: Project, view: View, impact: Impact) {
  const { ts } = view;
  ctx.save();
  for (const [id, list] of impact.cells) {
    const [row, col] = id.split(",").map(Number);
    if (row >= project.height || col >= project.width) continue;
    const x = toX(view, col) - ts / 2;
    const y = toY(view, project.height, row) - ts / 2;
    list.forEach((item, index) => {
      const color = { forbid: "255 104 90", tile: "255 210 31", env: "150 214 96" }[item.kind];
      ctx.setLineDash(item.on ? [] : [5, 4]);
      ctx.lineWidth = item.preview ? 2.5 : 1.5;
      ctx.strokeStyle = `rgb(${color} / ${item.on || item.preview ? 0.95 : 0.6})`;
      ctx.fillStyle = `rgb(${color} / ${item.on ? 0.24 : 0.14})`;
      ctx.fillRect(x + 1, y + 1, ts - 2, ts - 2);
      if (item.kind === "forbid") hatch(ctx, x + 1, y + 1, ts - 2);
      const inset = 2.5 + index * 3;
      ctx.strokeRect(x + inset, y + inset, ts - inset * 2, ts - inset * 2);
      if (item.kind !== "forbid" && ts > 38) {
        ctx.save();
        ctx.beginPath();
        ctx.rect(x, y, ts, ts);
        ctx.clip();
        ctx.setLineDash([]);
        badge(ctx, item.text, x + ts / 2, y + ts - 13 - index * 19, "#17181a", `rgb(${color})`);
        ctx.restore();
      }
    });
  }
  for (const [index, { shown }] of impact.traps) {
    const trap = project.traps[index];
    if (!trap) continue;
    const x = toX(view, trap.col);
    const y = toY(view, project.height, trap.row);
    ctx.setLineDash([]);
    ctx.lineWidth = 3;
    ctx.strokeStyle = shown ? "#5fdc83" : "#ff685a";
    ctx.strokeRect(x - ts * 0.44, y - ts * 0.44, ts * 0.88, ts * 0.88);
    badge(ctx, shown ? "出现" : "移除", x, y - ts * 0.44, ctx.strokeStyle, "#17181a");
  }
  ctx.restore();
}

export function drawRegions(ctx: CanvasRenderingContext2D, project: Project, view: View, visible: (name: string) => boolean, active: string | null) {
  const { ts } = view;
  Object.entries(project.regions).forEach(([name, region], order) => {
    if (!visible(name) && name !== active) return;
    const cells = regionCells(region);
    if (!cells.size) return;
    const color = REGION_PALETTE[order % REGION_PALETTE.length];
    ctx.save();
    ctx.fillStyle = color;
    ctx.strokeStyle = color;
    ctx.lineWidth = name === active ? 3 : 1.5;
    let top: [number, number] = [-1, 0];
    const edges = new Path2D();
    const fill = new Path2D();
    for (const id of cells) {
      const [row, col] = id.split(",").map(Number);
      const x = toX(view, col) - ts / 2;
      const y = toY(view, project.height, row) - ts / 2;
      fill.rect(x, y, ts, ts);
      if (!cells.has(`${row + 1},${col}`)) { edges.moveTo(x, y); edges.lineTo(x + ts, y); }
      if (!cells.has(`${row - 1},${col}`)) { edges.moveTo(x, y + ts); edges.lineTo(x + ts, y + ts); }
      if (!cells.has(`${row},${col - 1}`)) { edges.moveTo(x, y); edges.lineTo(x, y + ts); }
      if (!cells.has(`${row},${col + 1}`)) { edges.moveTo(x + ts, y); edges.lineTo(x + ts, y + ts); }
      if (row > top[0] || (row === top[0] && col < top[1])) top = [row, col];
    }
    ctx.globalAlpha = name === active ? 0.3 : 0.14;
    ctx.fill(fill);
    ctx.globalAlpha = 1;
    ctx.stroke(edges);
    ctx.font = `600 12px ${FONT}`;
    const width = ctx.measureText(name).width + 10;
    badge(ctx, name, toX(view, top[1]) - ts / 2 + width / 2, toY(view, project.height, top[0]) - ts / 2 + 9, color, "#17181a");
    ctx.restore();
  });
}

export function drawLights(ctx: CanvasRenderingContext2D, project: Project, view: View, active: number | null) {
  const { ts } = view;
  project.lights.forEach((light, index) => {
    const on = index === active;
    const [r, g, b] = light.color.map((value) => Math.round(Math.min(1, value) * 255));
    const x = toX(view, light.col);
    const y = toY(view, project.height, light.row);
    ctx.save();
    ctx.strokeStyle = on ? "#ffd21f" : `rgb(${r} ${g} ${b})`;
    ctx.lineWidth = on ? 3 : 2;
    if (on && light.kind !== "area_panel") {
      ctx.fillStyle = `rgb(${r} ${g} ${b} / 0.12)`;
      ctx.beginPath();
      ctx.arc(x, y, light.range * ts, 0, Math.PI * 2);
      ctx.fill();
    }
    if (light.kind === "area_panel") {
      const r1 = light.r1 ?? light.row;
      const c1 = light.c1 ?? light.col;
      const left = toX(view, Math.min(light.col, c1)) - ts / 2;
      const top = toY(view, project.height, Math.max(light.row, r1)) - ts / 2;
      ctx.fillStyle = `rgb(${r} ${g} ${b} / 0.22)`;
      ctx.fillRect(left, top, (Math.abs(c1 - light.col) + 1) * ts, (Math.abs(r1 - light.row) + 1) * ts);
      ctx.strokeRect(left, top, (Math.abs(c1 - light.col) + 1) * ts, (Math.abs(r1 - light.row) + 1) * ts);
    }
    const radius = Math.max(6, ts * 0.15);
    ctx.fillStyle = `rgb(${r} ${g} ${b})`;
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    for (let turn = 0; turn < 8; turn++) {
      const angle = (turn * Math.PI) / 4;
      ctx.moveTo(x + Math.cos(angle) * radius * 1.45, y + Math.sin(angle) * radius * 1.45);
      ctx.lineTo(x + Math.cos(angle) * radius * 2, y + Math.sin(angle) * radius * 2);
    }
    ctx.stroke();
    ctx.restore();
  });
}

/** 侵入点和保护目标用游戏里的红、蓝警戒框表示。 */
export function drawGates(ctx: CanvasRenderingContext2D, project: Project, view: View) {
  const { ts } = view;
  for (const tile of project.tiles) {
    const enter = tile.tile_key === "tile_start" || tile.tile_key === "tile_flystart";
    if (!enter && tile.tile_key !== "tile_end") continue;
    const x = toX(view, tile.col);
    const y = toY(view, project.height, tile.row);
    const color = enter ? "#ff4338" : "#2f9bff";
    const half = ts * 0.43;
    ctx.fillStyle = enter ? "rgb(255 67 56 / 0.2)" : "rgb(47 155 255 / 0.22)";
    ctx.fillRect(x - half, y - half, half * 2, half * 2);
    ctx.strokeStyle = color;
    ctx.lineWidth = Math.max(1.5, ts * 0.035);
    const arm = ts * 0.24;
    ctx.beginPath();
    for (const [sx, sy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
      ctx.moveTo(x + sx * half, y + sy * (half - arm));
      ctx.lineTo(x + sx * half, y + sy * half);
      ctx.lineTo(x + sx * (half - arm), y + sy * half);
    }
    ctx.stroke();
    const r = ts * 0.19;
    ctx.beginPath();
    ctx.moveTo(x, y - r);
    ctx.lineTo(x + r, y + r * 0.8);
    ctx.lineTo(x - r, y + r * 0.8);
    ctx.closePath();
    if (tile.tile_key === "tile_flystart") ctx.stroke();
    else {
      ctx.fillStyle = color;
      ctx.fill();
    }
  }
}

export function drawRulers(ctx: CanvasRenderingContext2D, project: Project, view: View, hover: [number, number] | null) {
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  const size = Math.max(10, Math.min(13, view.ts * 0.22));
  for (let col = 0; col < project.width; col++) {
    const on = hover?.[1] === col;
    ctx.font = `${on ? 600 : 500} ${size}px ${FONT}`;
    ctx.fillStyle = on ? "#ffd21f" : "#a5a9ac";
    ctx.fillText(String(col + 1), toX(view, col), Math.max(12, view.oy - 12));
  }
  for (let row = 0; row < project.height; row++) {
    const on = hover?.[0] === row;
    ctx.font = `${on ? 600 : 500} ${size}px ${FONT}`;
    ctx.fillStyle = on ? "#ffd21f" : "#a5a9ac";
    ctx.fillText(rowLetter(project.height, row), Math.max(12, view.ox - 14), toY(view, project.height, row));
  }
}

export function strokeRoute(ctx: CanvasRenderingContext2D, project: Project, view: View, solved: SolvedRoute, color: string, width: number, alpha: number, casing = false, phase = -1) {
  const H = project.height;
  ctx.save();
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.globalAlpha = alpha;
  const pass = (style: string, extra: number) => {
    for (const leg of solved.legs) {
      if (leg.kind === "wait" || leg.points.length < 2) continue;
      ctx.beginPath();
      leg.points.forEach((point, index) => ctx[index ? "lineTo" : "moveTo"](toX(view, point.col), toY(view, H, point.row)));
      ctx.strokeStyle = leg.unreachable && !extra ? "#ff4338" : style;
      ctx.lineWidth = leg.kind === "teleport" ? Math.max(1.5, width * 0.5) + extra : width + extra;
      ctx.setLineDash(leg.kind === "teleport" ? [2, width * 2.2] : leg.unreachable ? [width * 1.8, width * 2] : leg.kind === "fly" ? [width * 3.2, width * 1.9] : []);
      ctx.stroke();
    }
  };
  if (casing) pass("rgb(14 15 17 / 0.85)", 4);
  pass(color, 0);
  if (phase >= 0) {
    ctx.setLineDash([]);
    ctx.strokeStyle = "#0e0f11";
    ctx.lineWidth = Math.max(1.4, width * 0.42);
    const gap = view.ts;
    const head = width * 0.62;
    let carry = phase * gap;
    for (const leg of solved.legs) {
      if (leg.kind === "wait" || leg.kind === "teleport") continue;
      for (let index = 1; index < leg.points.length; index++) {
        const ax = toX(view, leg.points[index - 1].col);
        const ay = toY(view, H, leg.points[index - 1].row);
        const bx = toX(view, leg.points[index].col);
        const by = toY(view, H, leg.points[index].row);
        const length = Math.hypot(bx - ax, by - ay);
        const ux = (bx - ax) / (length || 1);
        const uy = (by - ay) / (length || 1);
        for (; carry < length; carry += gap) {
          const px = ax + ux * carry;
          const py = ay + uy * carry;
          ctx.beginPath();
          ctx.moveTo(px - ux * head - uy * head, py - uy * head + ux * head);
          ctx.lineTo(px + ux * head * 0.3, py + uy * head * 0.3);
          ctx.lineTo(px - ux * head + uy * head, py - uy * head - ux * head);
          ctx.stroke();
        }
        carry -= length;
      }
    }
  }
  ctx.restore();
}

export function badge(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, fill: string, ink: string) {
  ctx.font = `600 12px ${FONT}`;
  const width = ctx.measureText(text).width + 10;
  ctx.fillStyle = fill;
  ctx.fillRect(x - width / 2, y - 9, width, 18);
  ctx.fillStyle = ink;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(text, x, y + 0.5);
}

/** 同一格上叠了多个站点时依次错开，保证每个都点得到。 */
export function nodeSpots(project: Project, view: View, route: RouteModel) {
  const used = new Map<string, number>();
  return nodesOf(route).map((node) => {
    const key = `${node.position.row},${node.position.col}`;
    const nth = used.get(key) ?? 0;
    used.set(key, nth + 1);
    return { node, x: toX(view, node.position.col) + nth * 13, y: toY(view, project.height, node.position.row) - nth * 13 };
  });
}

export function drawNodes(ctx: CanvasRenderingContext2D, project: Project, view: View, route: RouteModel, color: string, activeStop: number | null) {
  const spots = nodeSpots(project, view, route);
  for (const { node, x, y } of spots) {
    const on = node.kind === "stop" && node.stop === activeStop;
    const radius = node.kind === "stop" ? 8 : 10;
    ctx.beginPath();
    if (node.kind === "stop") ctx.arc(x, y, radius, 0, Math.PI * 2);
    else ctx.rect(x - radius, y - radius, radius * 2, radius * 2);
    ctx.fillStyle = on ? "#ffd21f" : node.kind === "start" ? "#ff4338" : node.kind === "end" ? "#2f9bff" : "#fff";
    ctx.fill();
    ctx.strokeStyle = node.kind === "stop" ? (on ? "#0e0f11" : color) : "#fff";
    ctx.lineWidth = node.kind === "stop" ? 3 : 2;
    ctx.stroke();
    ctx.font = `600 11px ${FONT}`;
    ctx.fillStyle = node.kind === "stop" ? "#17181a" : "#fff";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(node.kind === "start" ? "起" : node.kind === "end" ? "终" : String(node.stop + 1), x, y + 0.5);
    const { data } = node;
    if (!data) continue;
    const notes = [data.type === 6 ? "现身" : "", data.disappearAfter ? "消失" : "", data.waitTime > 0 ? waitText(data.waitType, data.waitTime) : ""].filter(Boolean);
    if (notes.length) badge(ctx, notes.join("，"), x, y - 20, "#17181a", data.disappearAfter || data.type === 6 ? "#d9b8ff" : "#ffd21f");
  }
}

export function drawHandles(ctx: CanvasRenderingContext2D, project: Project, view: View, handles: { x: number; y: number }[], hot: number) {
  handles.forEach((handle, index) => {
    const x = toX(view, handle.x);
    const y = toY(view, project.height, handle.y);
    const radius = index === hot ? 9 : 6.5;
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fillStyle = index === hot ? "#ffd21f" : "rgb(23 24 26 / 0.9)";
    ctx.fill();
    ctx.strokeStyle = index === hot ? "#17181a" : "#fff";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(x - 3.5, y);
    ctx.lineTo(x + 3.5, y);
    ctx.moveTo(x, y - 3.5);
    ctx.lineTo(x, y + 3.5);
    ctx.stroke();
  });
}

export function drawGhosts(ctx: CanvasRenderingContext2D, project: Project, view: View, ghosts: GhostEnemy[], colorOf: (ghost: GhostEnemy) => string) {
  const stacked = new Map<string, number>();
  for (const ghost of ghosts) {
    const key = `${ghost.row.toFixed(1)},${ghost.col.toFixed(1)}`;
    const nth = stacked.get(key) ?? 0;
    stacked.set(key, nth + 1);
    const enemy = enemyOf(ghost.enemyKey);
    const size = view.ts * (enemy?.level === "BOSS" ? 0.74 : enemy?.level === "ELITE" ? 0.6 : 0.5);
    const x = toX(view, ghost.col) + nth * 5;
    const y = toY(view, project.height, ghost.row) - (ghost.flying ? view.ts * 0.14 : 0) - nth * 5;
    if (ghost.flying) {
      ctx.fillStyle = "rgb(0 0 0 / 0.35)";
      ctx.beginPath();
      ctx.ellipse(x, y + size * 0.72, size * 0.3, size * 0.12, 0, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.fillStyle = "#35383b";
    ctx.fillRect(x - size / 2, y - size / 2, size, size);
    const icon = getCachedImage(enemy?.icon);
    if (icon) ctx.drawImage(icon, x - size / 2, y - size / 2, size, size);
    ctx.strokeStyle = colorOf(ghost);
    ctx.lineWidth = 2.5;
    ctx.strokeRect(x - size / 2, y - size / 2, size, size);
  }
}

export const tileTitle = (project: Project, row: number, col: number) => {
  const tile = project.tiles.find((item) => item.row === row && item.col === col);
  return tile ? tileType(tile.tile_key).name : "";
};
