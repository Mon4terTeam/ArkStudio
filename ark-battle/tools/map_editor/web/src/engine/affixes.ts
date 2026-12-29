import type { AffixPresetItem, RuneKeyMeta } from "../types/catalog";
import type {
  AffixCategory,
  AffixEntry,
  AffixScope,
  AtomicRuneSpec,
  BlackboardPair,
  EditorTile,
  GridPos,
} from "../types/project";

export const AFFIX_CATEGORIES: AffixCategory[] = [
  "enemy",
  "ally",
  "global",
  "map",
  "mechanic",
  "custom",
];

export const AFFIX_CATEGORY_META: Record<
  AffixCategory,
  { label: string; badgeClass: string }
> = {
  enemy: {
    label: "敌方",
    badgeClass: "bg-rose-500/20 text-rose-200 border-rose-500/40",
  },
  ally: {
    label: "我方",
    badgeClass: "bg-sky-500/20 text-sky-200 border-sky-500/40",
  },
  global: {
    label: "全局",
    badgeClass: "bg-amber-500/20 text-amber-200 border-amber-500/40",
  },
  map: {
    label: "地形波次",
    badgeClass: "bg-emerald-500/20 text-emerald-200 border-emerald-500/40",
  },
  mechanic: {
    label: "机制",
    badgeClass: "bg-purple-500/20 text-purple-200 border-purple-500/40",
  },
  custom: {
    label: "自定义",
    badgeClass: "bg-slate-600/30 text-slate-200 border-slate-500/40",
  },
};

export const AFFIX_SCOPE_META: Record<
  AffixScope,
  { label: string; shortLabel: string; desc: string; badgeClass: string; accentClass: string }
> = {
  always: {
    label: "常驻词条",
    shortLabel: "常驻",
    desc: "普通与突袭模式均生效",
    badgeClass: "bg-sky-500/20 text-sky-200 border-sky-500/40",
    accentClass: "text-sky-300",
  },
  challenge: {
    label: "突袭词条",
    shortLabel: "突袭",
    desc: "仅在突袭模式（FOUR_STAR）生效",
    badgeClass: "bg-rose-500/20 text-rose-200 border-rose-500/40",
    accentClass: "text-rose-300",
  },
  optional: {
    label: "自选合约",
    shortLabel: "自选合约",
    desc: "在 ④ 词条层勾选后生效（支持风险等级与互斥组）",
    badgeClass: "bg-amber-500/20 text-amber-200 border-amber-500/40",
    accentClass: "text-amber-300",
  },
};

export const AFFIX_SOURCE_LABELS: Record<string, string> = {
  official_crisis: "危机合约",
  official_sixstar: "15-17章险地",
  official_activity: "活动词条",
  template: "常用模板",
  custom: "自定义",
  imported: "原关导入",
};

// Official Arknights ProfessionCategory bitmask (ALL = 1023, 8-class CHARACTER = 639)
export const PROFESSION_BITMASK_OPTIONS: Array<{ bit: number; key: string; label: string }> = [
  { bit: 512, key: "PIONEER", label: "先锋" },
  { bit: 1, key: "WARRIOR", label: "近卫" },
  { bit: 4, key: "TANK", label: "重装" },
  { bit: 2, key: "SNIPER", label: "狙击" },
  { bit: 32, key: "CASTER", label: "术师" },
  { bit: 8, key: "MEDIC", label: "医疗" },
  { bit: 16, key: "SUPPORT", label: "辅助" },
  { bit: 64, key: "SPECIAL", label: "特种" },
  { bit: 128, key: "TOKEN", label: "召唤物" },
  { bit: 256, key: "TRAP", label: "装置" },
];

export const BUILDABLE_MASK_OPTIONS: Array<{ value: number; label: string }> = [
  { value: 0, label: "不限" },
  { value: 1, label: "地面" },
  { value: 2, label: "高台" },
  { value: 3, label: "全部" },
];

export const HEIGHT_TYPE_MASK_OPTIONS: Array<{ value: number; label: string }> = [
  { value: 0, label: "不限" },
  { value: 1, label: "低地" },
  { value: 2, label: "高台" },
  { value: 3, label: "全部" },
];

export const ENEMY_LEVEL_TYPE_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "NORMAL", label: "普通" },
  { value: "ELITE", label: "精英" },
  { value: "BOSS", label: "领袖" },
];

const COORD_PAIR_RE = /\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)/g;

export function parseForbidLocations(raw: unknown): GridPos[] {
  if (typeof raw !== "string" || !raw.trim()) return [];
  const out: GridPos[] = [];
  const seen = new Set<string>();
  let match: RegExpExecArray | null;
  COORD_PAIR_RE.lastIndex = 0;
  while ((match = COORD_PAIR_RE.exec(raw)) !== null) {
    const row = Number(match[1]);
    const col = Number(match[2]);
    if (!Number.isInteger(row) || !Number.isInteger(col)) continue;
    const key = `${row}_${col}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({ row, col });
  }
  return out;
}

export function formatForbidLocations(coords: GridPos[]): string {
  const seen = new Set<string>();
  const parts: string[] = [];
  for (const pt of coords) {
    const key = `${pt.row}_${pt.col}`;
    if (seen.has(key)) continue;
    seen.add(key);
    parts.push(`(${pt.row},${pt.col})`);
  }
  return parts.join("|");
}

export function getForbidLocationKey(rune: AtomicRuneSpec, meta?: RuneKeyMeta): string {
  if ("location" in rune.blackboard) return "location";
  if ("locations" in rune.blackboard) return "locations";
  const param = meta?.params.find((p) => p.type === "locations");
  return param?.key || "location";
}

export function getRuneForbidLocations(rune: AtomicRuneSpec, meta?: RuneKeyMeta): GridPos[] {
  const key = getForbidLocationKey(rune, meta);
  return parseForbidLocations(rune.blackboard[key]);
}

export function affixHasForbidLocation(affix: AffixEntry): boolean {
  return affix.runes.some((r) => r.key === "global_forbid_location");
}

export interface ForbidTileCellInfo {
  row: number;
  col: number;
  selected: boolean;
  enabled: boolean;
  affixNames: string[];
}

export function collectForbidTilesForCanvas(
  affixes: AffixEntry[] | undefined,
  selectedAffixId: string | null
): Map<string, ForbidTileCellInfo> {
  const map = new Map<string, ForbidTileCellInfo>();
  for (const affix of affixes || []) {
    const isSelected = affix.id === selectedAffixId;
    if (!affix.enabled && !isSelected) continue;
    for (const rune of affix.runes || []) {
      if (rune.key !== "global_forbid_location") continue;
      for (const pt of getRuneForbidLocations(rune)) {
        const key = `${pt.row}_${pt.col}`;
        const prev = map.get(key);
        if (prev) {
          prev.selected = prev.selected || isSelected;
          prev.enabled = prev.enabled || affix.enabled;
          if (!prev.affixNames.includes(affix.name)) prev.affixNames.push(affix.name);
        } else {
          map.set(key, {
            row: pt.row,
            col: pt.col,
            selected: isSelected,
            enabled: affix.enabled,
            affixNames: [affix.name],
          });
        }
      }
    }
  }
  return map;
}

export function defaultScopeForPreset(preset: AffixPresetItem): AffixScope {
  if (preset.source === "official_crisis" || preset.score > 0 || preset.mutex_group) {
    return "optional";
  }
  if (preset.source === "official_sixstar") {
    return "challenge";
  }
  return "always";
}

export function generateAffixId(existing: AffixEntry[], prefix = "affix"): string {
  const used = new Set(existing.map((a) => a.id));
  const cleanPrefix = prefix.replace(/[^a-zA-Z0-9_-]/g, "_").slice(0, 32) || "affix";
  if (!used.has(cleanPrefix)) return cleanPrefix;
  let n = 1;
  while (used.has(`${cleanPrefix}_${n}`)) n += 1;
  return `${cleanPrefix}_${n}`;
}

export function cloneAtomicRunes(runes: AtomicRuneSpec[]): AtomicRuneSpec[] {
  return runes.map((r) => ({
    key: r.key,
    ...(r.selector
      ? {
          selector: Object.fromEntries(
            Object.entries(r.selector).map(([k, v]) => [k, Array.isArray(v) ? [...v] : v])
          ),
        }
      : {}),
    blackboard: { ...(r.blackboard || {}) },
  }));
}

export interface UnsatisfiedEssentialGroup {
  groupKey: string;
  label: string;
  affixes: AffixEntry[];
}

export function findUnsatisfiedEssentialGroups(
  optionalAffixes: AffixEntry[],
  selectedIds: Set<string>
): UnsatisfiedEssentialGroup[] {
  const grouped = new Map<string, AffixEntry[]>();
  const standalone: AffixEntry[] = [];

  for (const af of optionalAffixes) {
    if (af.mutex_group) {
      const list = grouped.get(af.mutex_group) || [];
      list.push(af);
      grouped.set(af.mutex_group, list);
    } else if (af.essential) {
      standalone.push(af);
    }
  }

  const missing: UnsatisfiedEssentialGroup[] = [];
  for (const [gKey, items] of grouped.entries()) {
    if (!items.some((a) => a.essential)) continue;
    const hasSelected = items.some((a) => selectedIds.has(a.id));
    if (!hasSelected) {
      missing.push({
        groupKey: gKey,
        label: gKey,
        affixes: items,
      });
    }
  }
  for (const af of standalone) {
    if (!selectedIds.has(af.id)) {
      missing.push({
        groupKey: `__solo:${af.id}`,
        label: af.name || af.id,
        affixes: [af],
      });
    }
  }
  return missing;
}

export function collectHiddenGroups(affixes: AffixEntry[] | undefined): string[] {
  const groups = new Set<string>();
  for (const affix of affixes || []) {
    for (const rune of affix.runes || []) {
      if (rune.key === "level_hidden_group_enable" || rune.key === "level_hidden_group_disable") {
        const rawKey = rune.blackboard?.key;
        if (typeof rawKey === "string" && rawKey.trim()) {
          groups.add(rawKey.trim());
        }
      }
      const selectorGroups = rune.selector?.enemyActionHiddenGroupFilter;
      if (Array.isArray(selectorGroups)) {
        for (const g of selectorGroups) {
          if (typeof g === "string" && g.trim()) {
            groups.add(g.trim());
          }
        }
      }
    }
  }
  return Array.from(groups).sort();
}

export interface EffectiveTileOverlayInfo {
  effectiveBb: Record<string, number | string>;
  previewBb: Record<string, number | string>;
  mutatedByEnabled: boolean;
  mutatedByPreview: boolean;
}

const TILE_BB_META_KEYS = new Set(["location", "locations", "tile", "key"]);

function tileBlackboardToMap(bb: BlackboardPair[] | undefined): Record<string, number | string> {
  const out: Record<string, number | string> = {};
  for (const pair of bb || []) {
    if (!pair || !pair.key) continue;
    if (pair.valueStr !== undefined && pair.valueStr !== null && pair.valueStr !== "") {
      out[pair.key] = pair.valueStr;
    } else if (pair.value !== undefined && Number.isFinite(Number(pair.value))) {
      out[pair.key] = Number(pair.value);
    }
  }
  return out;
}

function applyTileBlackboardMutation(
  target: Record<string, number | string>,
  runeKey: string,
  runeBb: Record<string, number | string>
): boolean {
  let changed = false;
  for (const [k, rawVal] of Object.entries(runeBb || {})) {
    if (TILE_BB_META_KEYS.has(k)) continue;
    if (runeKey === "map_tile_blackb_assign") {
      target[k] = rawVal;
      changed = true;
    } else if (runeKey === "map_tile_blackb_add") {
      const delta = Number(rawVal);
      if (Number.isFinite(delta)) {
        const cur = Number(target[k] ?? 0);
        target[k] = (Number.isFinite(cur) ? cur : 0) + delta;
        changed = true;
      }
    } else if (runeKey === "map_tile_blackb_mul") {
      const factor = Number(rawVal);
      if (Number.isFinite(factor)) {
        const cur = Number(target[k] ?? 0);
        target[k] = (Number.isFinite(cur) ? cur : 0) * factor;
        changed = true;
      }
    }
  }
  return changed;
}

function resolveTileMutationTargets(
  rune: AtomicRuneSpec,
  tiles: EditorTile[]
): string[] {
  const bb = rune.blackboard || {};
  const rawLoc = bb.location ?? bb.locations;
  if (typeof rawLoc === "string" && rawLoc.trim()) {
    return parseForbidLocations(rawLoc).map((pt) => `${pt.row}_${pt.col}`);
  }
  const tileFilterRaw =
    typeof bb.tile === "string" && bb.tile.trim()
      ? bb.tile
      : typeof bb.key === "string" && bb.key.trim()
      ? bb.key
      : "";
  const allowedKeys = new Set<string>();
  if (tileFilterRaw) {
    for (const part of tileFilterRaw.split("|")) {
      const clean = part.trim();
      if (clean) allowedKeys.add(clean);
    }
  }
  for (const tk of rune.selector?.tileKeyFilter || []) {
    if (tk && tk.trim()) allowedKeys.add(tk.trim());
  }
  if (allowedKeys.size === 0) return [];
  const hits: string[] = [];
  for (const t of tiles) {
    if (allowedKeys.has(t.tile_key)) hits.push(`${t.row}_${t.col}`);
  }
  return hits;
}

export function collectEffectiveTileOverlays(
  tiles: EditorTile[] | undefined,
  affixes: AffixEntry[] | undefined,
  selectedAffixId: string | null
): Map<string, EffectiveTileOverlayInfo> {
  const result = new Map<string, EffectiveTileOverlayInfo>();
  const tileList = tiles || [];
  for (const t of tileList) {
    const baseBb = tileBlackboardToMap(t.blackboard);
    result.set(`${t.row}_${t.col}`, {
      effectiveBb: { ...baseBb },
      previewBb: { ...baseBb },
      mutatedByEnabled: false,
      mutatedByPreview: false,
    });
  }

  for (const affix of affixes || []) {
    const isSelectedPreview = !affix.enabled && affix.id === selectedAffixId;
    if (!affix.enabled && !isSelectedPreview) continue;
    for (const rune of affix.runes || []) {
      if (
        rune.key !== "map_tile_blackb_assign" &&
        rune.key !== "map_tile_blackb_add" &&
        rune.key !== "map_tile_blackb_mul"
      ) {
        continue;
      }
      const targetKeys = resolveTileMutationTargets(rune, tileList);
      for (const cellKey of targetKeys) {
        const entry = result.get(cellKey);
        if (!entry) continue;
        if (affix.enabled) {
          if (applyTileBlackboardMutation(entry.effectiveBb, rune.key, rune.blackboard)) {
            entry.mutatedByEnabled = true;
          }
          applyTileBlackboardMutation(entry.previewBb, rune.key, rune.blackboard);
        } else if (isSelectedPreview) {
          if (applyTileBlackboardMutation(entry.previewBb, rune.key, rune.blackboard)) {
            entry.mutatedByPreview = true;
          }
        }
      }
    }
  }
  return result;
}

export interface TrapOverrideInfo {
  effectiveHidden?: boolean;
  previewHidden?: boolean;
  fromEnabled: boolean;
  fromPreview: boolean;
}

export function collectTrapVisibilityOverrides(
  affixes: AffixEntry[] | undefined,
  selectedAffixId: string | null
): Map<string, TrapOverrideInfo> {
  const overrides = new Map<string, TrapOverrideInfo>();
  for (const affix of affixes || []) {
    const isSelectedPreview = !affix.enabled && affix.id === selectedAffixId;
    if (!affix.enabled && !isSelectedPreview) continue;
    for (const rune of affix.runes || []) {
      if (rune.key !== "level_predefines_enable") continue;
      for (const [alias, rawVal] of Object.entries(rune.blackboard || {})) {
        if (!alias || alias === "key") continue;
        const num = Number(rawVal);
        if (!Number.isFinite(num)) continue;
        const nextHidden = num <= 0;
        const cur = overrides.get(alias) || { fromEnabled: false, fromPreview: false };
        if (affix.enabled) {
          cur.effectiveHidden = nextHidden;
          cur.fromEnabled = true;
        } else if (isSelectedPreview) {
          cur.previewHidden = nextHidden;
          cur.fromPreview = true;
        }
        overrides.set(alias, cur);
      }
    }
  }
  return overrides;
}
