import { collectEffectiveTileOverlays, getRuneForbidLocations } from "../../engine/affixes";
import type { AffixEntry, AtomicRuneSpec } from "../../types/project";
import { allActions, cellId, enemyOf, plain, poolOf, scopesOf, trapName, type ActionRef, type Pool, type Project } from "./model";

export interface CellImpact {
  kind: "forbid" | "tile" | "env";
  on: boolean;
  preview: boolean;
  names: string[];
  text: string;
}
export interface TrapImpact {
  shown: boolean;
  preview: boolean;
  name: string;
}
export interface GroupImpact extends TrapImpact {
  group: string;
}
export interface Impact {
  cells: Map<string, CellImpact[]>;
  traps: Map<number, TrapImpact>;
  groups: Map<string, GroupImpact>;
}

const words = (raw: unknown) => (typeof raw === "string" ? raw.split("|").map((item) => item.trim()).filter(Boolean) : []);
const META = new Set(["location", "locations", "tile", "key"]);
const SIGN: Record<string, string> = { map_tile_blackb_mul: "×", map_tile_blackb_add: "+", map_tile_blackb_assign: "=" };

const tileText = (rune: AtomicRuneSpec) =>
  Object.entries(rune.blackboard).filter(([key]) => !META.has(key)).map(([key, value]) => `${key} ${SIGN[rune.key]} ${value}`).join("，");

function trapSwitches(rune: AtomicRuneSpec): [alias: string, shown: boolean][] {
  if (rune.key !== "level_predefines_enable") return [];
  return [
    ...words(rune.blackboard.key).map((alias): [string, boolean] => [alias, true]),
    ...Object.entries(rune.blackboard).filter(([key, value]) => key !== "key" && Number.isFinite(Number(value))).map(([key, value]): [string, boolean] => [key, Number(value) > 0]),
  ];
}

const groupSwitches = (rune: AtomicRuneSpec): [group: string, shown: boolean][] =>
  rune.key === "level_hidden_group_enable" || rune.key === "level_hidden_group_disable" ? words(rune.blackboard.key).map((group) => [group, rune.key.endsWith("enable")]) : [];

/** 环境系统把初始污染写成 "行,列:数值"，多格用竖线分开。 */
const pollutedCells = (rune: AtomicRuneSpec) =>
  rune.key === "env_system_new"
    ? words(rune.blackboard.init_pollut_value).flatMap((item) => {
        const hit = item.match(/^\(?(\d+),(\d+)\)?:(-?[\d.]+)$/);
        return hit ? [{ row: Number(hit[1]), col: Number(hit[2]), value: hit[3] }] : [];
      })
    : [];

let cache: { project: Project; preview: string | null; result: Impact } | null = null;

/** 已启用的词条，加上正在看的那一条，会让地图变成什么样。 */
export function impactOf(project: Project, preview: string | null): Impact {
  if (cache && cache.preview === preview && cache.project.affixes === project.affixes && cache.project.tiles === project.tiles && cache.project.traps === project.traps) return cache.result;
  const result: Impact = { cells: new Map(), traps: new Map(), groups: new Map() };
  const mark = (id: string, kind: CellImpact["kind"], affix: AffixEntry, text: string) => {
    const list = result.cells.get(id) ?? [];
    const same = list.find((item) => item.kind === kind && item.text === text);
    if (same) {
      same.on ||= affix.enabled;
      same.preview ||= affix.id === preview;
      same.names.push(plain(affix.name));
    } else list.push({ kind, on: affix.enabled, preview: affix.id === preview, names: [plain(affix.name)], text });
    result.cells.set(id, list);
  };
  for (const affix of project.affixes) {
    if (!affix.enabled && affix.id !== preview) continue;
    for (const rune of affix.runes) {
      if (rune.key === "global_forbid_location") getRuneForbidLocations(rune).forEach(({ row, col }) => mark(cellId(row, col), "forbid", affix, "禁止部署"));
      if (rune.key in SIGN) {
        const text = tileText(rune);
        collectEffectiveTileOverlays(project.tiles, [{ ...affix, runes: [rune] }], affix.id).forEach((info, key) => {
          if (info.mutatedByEnabled || info.mutatedByPreview) mark(key.replace("_", ","), "tile", affix, text);
        });
      }
      pollutedCells(rune).forEach(({ row, col, value }) => mark(cellId(row, col), "env", affix, `初始污染 ${value}`));
      const source = { preview: affix.id === preview, name: affix.name };
      for (const [alias, shown] of trapSwitches(rune)) project.traps.forEach((trap, index) => trap.alias === alias && result.traps.set(index, { ...source, shown }));
      for (const [group, shown] of groupSwitches(rune)) result.groups.set(group, { ...source, group, shown });
    }
  }
  cache = { project, preview, result };
  return result;
}

/** 隐藏组里的动作，要有启用的词条放出来才会执行。 */
const released = new WeakMap<AffixEntry[], Map<string, boolean>>();
export function isHeld(project: Project, action: { hiddenGroup?: string | null }) {
  if (!action.hiddenGroup) return false;
  let groups = released.get(project.affixes);
  if (!groups) {
    groups = new Map(project.affixes.filter((affix) => affix.enabled).flatMap((affix) => affix.runes.flatMap(groupSwitches)));
    released.set(project.affixes, groups);
  }
  return !groups.get(action.hiddenGroup);
}

export const groupActions = (project: Project, group: string) =>
  scopesOf(project).flatMap((scope) => allActions(project, scope)).filter(({ action }) => action.hiddenGroup === group);

export interface GroupPath {
  pool: Pool;
  index: number;
  shown: boolean;
  preview: boolean;
  enemy: string;
  count: number;
  ref: ActionRef;
}
export const pathsOf = (project: Project, impact: Impact): GroupPath[] =>
  [...impact.groups.values()].flatMap(({ group, shown, preview }) =>
    groupActions(project, group).filter(({ action }) => action.actionType === 0).map(({ ref, action }) => ({ pool: poolOf(ref.scope, action), index: action.routeIndex, shown, preview, enemy: action.key, count: action.count, ref })),
  );

/** 用一句话说明一条词条改了地图上的什么，没有影响时返回空数组。 */
export function impactLines(project: Project, affix: AffixEntry): string[] {
  const lines: string[] = [];
  let banned = 0;
  for (const rune of affix.runes) {
    if (rune.key === "global_forbid_location") banned += getRuneForbidLocations(rune).length;
    if (rune.key in SIGN) {
      const hits = [...collectEffectiveTileOverlays(project.tiles, [{ ...affix, enabled: true, runes: [rune] }], null).values()].filter((info) => info.mutatedByEnabled).length;
      if (hits) lines.push(`${hits} 格的参数改为 ${tileText(rune)}`);
    }
    const polluted = pollutedCells(rune);
    if (polluted.length) lines.push(`${polluted.length} 格开局带污染`);
    for (const [alias, shown] of trapSwitches(rune)) {
      const trap = project.traps.find((item) => item.alias === alias);
      lines.push(`${trap ? trapName(trap.trap_id) : `装置 ${alias}（图上没有）`}${shown ? "会出现" : "会移除"}`);
    }
    for (const [group, shown] of groupSwitches(rune)) {
      const found = groupActions(project, group);
      const counts = new Map<string, number>();
      for (const { action } of found) if (action.actionType === 0) counts.set(action.key, (counts.get(action.key) ?? 0) + action.count);
      const who = [...counts].map(([key, count]) => `${enemyOf(key)?.name ?? key}×${count}`).join("、");
      lines.push(found.length ? `${who || `${found.length} 个动作`}${shown ? "会加入出怪" : "不再出现"}` : `${shown ? "启用" : "关闭"}隐藏组 ${group}，编排里没用到`);
    }
    if (rune.key === "level_predefine_tokens_random_spawn_on_tile" && rune.blackboard.key) lines.push(`装置 ${rune.blackboard.key} 会随机换位置`);
    if (rune.key === "level_predefines_skill_replace" && rune.blackboard.key) lines.push(`装置 ${rune.blackboard.key} 的技能会替换`);
  }
  if (banned) lines.unshift(`${banned} 格禁止部署`);
  return lines;
}
