import { brushThumbUrl, propThumbUrl, surfaceThumbUrl, tileSkinThumbUrl, tileThumbUrl, waterThumbUrl } from "../../api/client";
import { getRuneForbidLocations } from "../../engine/affixes";
import { defaultSlotForTile } from "../../engine/coords";
import { DIRECTOR_TRIGGER_LABELS } from "../../engine/labels";
import { useCatalogStore } from "../../store/catalogStore";
import type { PropCatalogItem, ThemeDetail } from "../../types/catalog";
import type {
  CellBrushPlacement, EditorProject, EditorTile, LevelGameplayOptions, PropPlacement, RegionSpec, SurfaceSlotKey, WaterPlacement, WaveActionModel, WaveFragmentModel,
} from "../../types/project";

export type Layer = "scene" | "mech" | "enemy" | "affix";
export type Tool =
  | "select" | "terrain" | "surface" | "brush" | "prop" | "water" | "light" | "erase"
  | "func" | "trap" | "region" | "env" | "rule" | "route" | "forbid";
/** 这些工具只切换左侧面板，在图上点击仍是选格子。 */
export const picksCells = (tool: Tool) => tool === "select" || tool === "env" || tool === "rule";
export type Cell = [row: number, col: number];

type Filled = "routes" | "extra_routes" | "waves" | "branches" | "level_options" | "enemies";
export type Project = EditorProject & Required<Pick<EditorProject, Filled>>;

export const LEVEL_DEFAULTS: LevelGameplayOptions = { initialCost: 10, maxCost: 99, maxLifePoint: 3, characterLimit: 8, moveMultiplier: 0.5, bgmEvent: "" };
const EMPTY: Pick<Project, Filled> = { routes: [], extra_routes: [], waves: [], branches: {}, level_options: LEVEL_DEFAULTS, enemies: [] };
const FILLED = Object.keys(EMPTY) as Filled[];
const views = new WeakMap<EditorProject, Project>();

/** 旧工程可能缺少这些字段。只在读取时补默认值，不写回工程。 */
export function viewOf(source: EditorProject): Project {
  if (FILLED.every((key) => source[key])) return source as Project;
  let view = views.get(source);
  if (!view) {
    const present = Object.fromEntries(Object.entries(source).filter(([, value]) => value !== undefined && value !== null));
    view = { ...EMPTY, ...present } as Project;
    views.set(source, view);
  }
  return view;
}

function indexed<Item, Value>(read: () => Item[], convert: (item: Item) => [string, Value]): () => Map<string, Value> {
  let source: Item[] | null = null;
  let index = new Map<string, Value>();
  return () => {
    const list = read();
    if (list !== source) {
      source = list;
      index = new Map(list.map(convert));
    }
    return index;
  };
}

export interface Enemy {
  id: string;
  name: string;
  level: "NORMAL" | "ELITE" | "BOSS";
  motion: "WALK" | "FLY";
  hp: number;
  atk: number;
  def: number;
  res: number;
  speed: number;
  weight: number;
  custom: boolean;
  desc: string;
  icon: string | null;
}

export const enemyIndex = indexed(
  () => useCatalogStore.getState().enemiesCatalog,
  (item): [string, Enemy] => [item.id, {
    id: item.id, name: item.name || item.id, level: item.levelType === "BOSS" || item.levelType === "ELITE" ? item.levelType : "NORMAL",
    motion: item.motion === "FLY" ? "FLY" : "WALK", hp: item.maxHp, atk: item.atk, def: item.def, res: item.magicResistance, speed: item.moveSpeed,
    weight: item.massLevel ?? 0, custom: Boolean(item.is_custom), desc: item.description ?? "", icon: item.icon_url ?? null,
  }],
);
export const enemyOf = (id: string) => enemyIndex().get(id);

let speedSource: Map<string, Enemy> | null = null;
let speedTable: Record<string, number> = {};
export function enemySpeeds(): Record<string, number> {
  const index = enemyIndex();
  if (index !== speedSource) {
    speedSource = index;
    speedTable = Object.fromEntries([...index].map(([id, enemy]) => [id, enemy.speed]));
  }
  return speedTable;
}

export interface Trap {
  id: string;
  name: string;
  desc: string;
  category: string;
  icon: string | null;
  controller: boolean;
}
export const trapIndex = indexed(
  () => useCatalogStore.getState().trapsCatalog,
  (item): [string, Trap] => [item.trap_id, { id: item.trap_id, name: item.name || item.trap_id, desc: item.description ?? "", category: item.category || "其他", icon: item.icon_url ?? null, controller: Boolean(item.hidden_controller) }],
);
export const trapOf = (id: string) => trapIndex().get(id);
export const trapName = (id: string) => trapOf(id)?.name ?? `未收录装置 ${id.replace(/^trap_\d+_/, "")}`;

export const LEVEL_NAME = { NORMAL: "普通", ELITE: "精英", BOSS: "领袖" } as const;
export const BUILD_NAME = ["不可部署", "近战位", "远程位", "全部可部署"];
export const PASS_NAME = ["不可通行", "仅地面", "仅飞行", "地面与飞行"];
export const ROUTE_COLORS = ["#ff8a3d", "#45c4ff", "#c792ff", "#5fdc83", "#ff7db4", "#ffd84a", "#3fdcc6", "#ff6b5e"];

export interface TileType {
  key: string;
  name: string;
  hint: string;
  category: string;
  slot: SurfaceSlotKey;
}

const TERRAIN_HINTS: [key: string, hint: string][] = [
  ["tile_road", "近战可部署，敌人可通行"],
  ["tile_floor", "不可部署，敌人可通行"],
  ["tile_wall", "远程可部署，仅飞行通过"],
  ["tile_forbidden", "不可部署，仅飞行通过"],
  ["tile_hole", "落入即失去战斗能力"],
  ["tile_deepwater", "不可部署，仅飞行通过"],
  ["tile_start", "敌人从这里出现"],
  ["tile_flystart", "飞行敌人从这里出现"],
  ["tile_end", "敌人的终点"],
  ["tile_empty", "地图外的空洞"],
];
export const TERRAIN_KEYS = new Set(TERRAIN_HINTS.map(([key]) => key));
const HINTS = new Map(TERRAIN_HINTS);

const tileIndex = indexed(
  () => useCatalogStore.getState().tilesCatalog,
  (item): [string, TileType] => [item.tile_key, {
    key: item.tile_key, name: item.name || item.tile_key, hint: HINTS.get(item.tile_key) ?? item.description ?? "", category: item.category || "其他",
    slot: defaultSlotForTile({ row: 0, col: 0, tile_key: item.tile_key, height_type: item.height_type, buildable_type: item.buildable_type, passable_mask: item.passable_mask }),
  }],
);
export const tileType = (key: string): TileType => tileIndex().get(key) ?? { key, name: key, hint: "", category: "其他", slot: "lowland_floor" };
export const terrainTypes = () => TERRAIN_HINTS.map(([key]) => tileType(key));
const CATEGORY_ORDER = ["增益与环境", "位移与机关", "水体与流沙", "生态与特殊", "基础地形", "活动机制"];
const rank = (category: string) => (CATEGORY_ORDER.indexOf(category) + CATEGORY_ORDER.length + 1) % (CATEGORY_ORDER.length + 1);
export const functionalTypes = () => [...tileIndex().values()].filter((item) => !TERRAIN_KEYS.has(item.key)).sort((a, b) => rank(a.category) - rank(b.category));

export function surfaceUrl(project: Project, tile: EditorTile): string {
  const slot = defaultSlotForTile(tile);
  const custom = project.tile_surface_overrides?.[`${tile.row}_${tile.col}`] ?? project.surface_overrides?.[slot];
  return custom ? custom.texture_url || surfaceThumbUrl(custom.theme_id, custom.slot) : surfaceThumbUrl(project.theme_id, slot);
}

export function tileOverlay(tile: EditorTile): { url: string; turn: number } | null {
  const skin = tile.custom_skin;
  if (skin?.kind === "hidden") return null;
  if (skin?.kind === "variant") return { url: skin.thumb_url || tileSkinThumbUrl(skin.variant_id), turn: skin.rotation_deg ?? 0 };
  if (skin?.kind === "brush") return { url: skin.thumb_url || brushThumbUrl(skin.theme_id, skin.asset_id), turn: skin.rotation_deg ?? 0 };
  if (skin?.kind === "prop") return { url: skin.thumb_url || propThumbUrl(skin.theme_id, skin.asset_id), turn: skin.rotation_deg ?? 0 };
  return TERRAIN_KEYS.has(tile.tile_key) || tile.hide_default_overlay ? null : { url: tileThumbUrl(tile.tile_key), turn: 0 };
}

export const brushUrl = (project: Project, item: CellBrushPlacement) => item.thumb_url || brushThumbUrl(item.theme || project.theme_id, item.brush_id);
export const propUrl = (project: Project, item: PropPlacement) => item.thumb_url || propThumbUrl(item.theme || project.theme_id, item.prop_id);

const waterIndex = indexed(() => useCatalogStore.getState().waters, (item): [string, string] => [item.water_key ?? item.water_id, item.thumb_url ?? ""]);
export function waterUrl(project: Project, item: WaterPlacement): string | null {
  if (!item.water) return null;
  const [theme, id] = item.water.includes(":") ? item.water.split(":") : [item.theme || project.theme_id, item.water];
  return waterIndex().get(item.water) || waterThumbUrl(theme, id);
}

const propSizes = new WeakMap<ThemeDetail, Map<string, PropCatalogItem>>();
function propInfo(theme: string, id: string): PropCatalogItem | undefined {
  const detail = useCatalogStore.getState().themeDetails[theme];
  if (!detail) return undefined;
  let items = propSizes.get(detail);
  if (!items) {
    items = new Map(detail.props.map((item) => [item.prop_id, item]));
    propSizes.set(detail, items);
  }
  return items.get(id);
}

/** 摆件在俯视图上的中心点和占用边长，单位是格。 */
export function propSpot(project: Project, item: PropPlacement): { x: number; y: number; span: number } {
  const [dx, dy] = item.offset ?? [0, 0, 0];
  const size = propInfo(item.theme || project.theme_id, item.prop_id)?.size ?? [1, 1, 1];
  const span = Math.min(3.2, Math.max(0.5, Math.max(...size) * Math.max(...(item.scale ?? [1, 1, 1]).map(Math.abs))));
  return {
    x: dx + (item.use_world_pos ? (project.width - 1) / 2 : item.col),
    y: dy + (item.use_world_pos ? (project.height - 1) / 2 : item.row),
    span,
  };
}

const BACKDROP = "原关外围景物";
export function shownProps(project: Project): { item: PropPlacement; index: number }[] {
  const hidden = new Set((project.visual_layers || []).filter((layer) => layer.initial_visible === false).map((layer) => layer.name));
  return project.props.map((item, index) => ({ item, index })).filter(({ item }) => item.layer !== BACKDROP && !(item.layer && hidden.has(item.layer)));
}

let forbidCache: { affixes: unknown; cells: Set<string> } = { affixes: null, cells: new Set() };
export function forbiddenCells(project: Project): Set<string> {
  if (forbidCache.affixes !== project.affixes) {
    const cells = project.affixes
      .filter((affix) => affix.enabled)
      .flatMap((affix) => affix.runes.filter((rune) => rune.key === "global_forbid_location").flatMap((rune) => getRuneForbidLocations(rune)));
    forbidCache = { affixes: project.affixes, cells: new Set(cells.map(({ row, col }) => cellId(row, col))) };
  }
  return forbidCache.cells;
}

export const rowLetter = (height: number, row: number) => {
  const index = height - 1 - row;
  return index < 26 ? String.fromCharCode(65 + index) : `A${String.fromCharCode(39 + index)}`;
};
export const cellName = (project: { height: number }, row: number, col: number) => `${rowLetter(project.height, row)}${col + 1}`;
/** 官方名称里的 <爱国者> 是高亮标记，不是要显示的字。 */
export const plain = (text: string) => text.replace(/<([^<>]+)>/g, "$1");
export const cellId = (row: number, col: number) => `${row},${col}`;
export const tileAt = (project: Project, row: number, col: number) => project.tiles.find((tile) => tile.row === row && tile.col === col);

export type Scope = { branch: string | null };
export const MAIN: Scope = { branch: null };
export const isMain = (scope: Scope) => scope.branch === null;
export const sameScope = (a: Scope, b: Scope) => a.branch === b.branch;
export interface ActionRef {
  scope: Scope;
  g: number;
  f: number;
  a: number;
}
export type Pool = "routes" | "extra_routes";
export const poolOf = (scope: Scope, action?: WaveActionModel): Pool => (!isMain(scope) || action?.useExtraRoute ? "extra_routes" : "routes");
export const routeName = (pool: Pool, index: number) => `${pool === "routes" ? "主" : "支"}#${index}`;
export const sameRef = (a: ActionRef | null | undefined, b: ActionRef | null | undefined) =>
  Boolean(a && b && sameScope(a.scope, b.scope) && a.g === b.g && a.f === b.f && a.a === b.a);

/** 分支的每个阶段与主流程的片段同构，这里统一成“波次 → 片段”。 */
export function fragmentsOf(project: EditorProject, scope: Scope, group = 0): WaveFragmentModel[] {
  return scope.branch === null ? project.waves?.[group]?.fragments ?? [] : project.branches?.[scope.branch]?.phases ?? [];
}
export const actionAt = (project: EditorProject, ref: ActionRef): WaveActionModel | undefined => fragmentsOf(project, ref.scope, ref.g)[ref.f]?.actions[ref.a];
export const scopesOf = (project: Project): Scope[] => [MAIN, ...Object.keys(project.branches).map((branch) => ({ branch }))];

export function allActions(project: Project, scope: Scope): { ref: ActionRef; action: WaveActionModel }[] {
  const groups = isMain(scope) ? project.waves.length : 1;
  return Array.from({ length: groups }, (_, g) =>
    fragmentsOf(project, scope, g).flatMap((fragment, f) => fragment.actions.map((action, a) => ({ ref: { scope, g, f, a }, action }))),
  ).flat();
}

export const usesRoute = (action: WaveActionModel) => action.actionType === 0 || action.actionType === 1;

export const EVENT_NAME: Record<number, string> = {
  0: "出怪", 1: "红线预警", 2: "剧情", 3: "教学", 4: "切换 BGM", 5: "敌人弹窗介绍", 6: "激活预置装置", 7: "演出",
  8: "触发装置技能", 9: "关卡事件", 10: "撤除预置装置", 11: "对话", 12: "显示隐藏卡牌", 13: "空动作",
};
export const ADDABLE_EVENTS = [1, 5, 4, 6, 8, 10, 9, 7, 2, 11, 3, 13];

export function triggerText(project: Project, branch: string): string {
  const rule = project.director.find((item) => item.do.some((action) => action.action === "waves.trigger_branch" && action.branch === branch));
  if (!rule) return "没有导演规则触发它，由关卡里的敌人或机制触发";
  const unit = rule.on.unit ? enemyOf(rule.on.unit)?.name ?? rule.on.unit : "";
  if (rule.on.event === "unit_hp_below") return `${unit}生命低于 ${Math.max(1, Math.round((rule.on.ratio ?? 0) * 100))}% 时触发`;
  return `${DIRECTOR_TRIGGER_LABELS[rule.on.event] ?? rule.on.event}时触发，规则 ${rule.id}`;
}

let counter = 0;
export const uid = (prefix: string) => `${prefix}${(++counter).toString(36)}`;

const WAIT_CLOCK: Record<number, string> = { 2: "全局", 3: "片段", 4: "本波" };
export const waitText = (type: number, seconds: number) => (WAIT_CLOCK[type] ? `等到${WAIT_CLOCK[type]} ${seconds}s` : `停 ${seconds}s`);

export function regionCells(region: RegionSpec): Set<string> {
  const cells = new Set<string>();
  const each = (rects: RegionSpec["rects"] | undefined, visit: (id: string) => void) => {
    for (const [r0, c0, r1, c1] of rects ?? []) {
      for (let row = Math.min(r0, r1); row <= Math.max(r0, r1); row++) for (let col = Math.min(c0, c1); col <= Math.max(c0, c1); col++) visit(cellId(row, col));
    }
  };
  each(region.rects, (id) => cells.add(id));
  region.tiles?.forEach(([row, col]) => cells.add(cellId(row, col)));
  each(region.exclude_rects, (id) => cells.delete(id));
  region.exclude_tiles?.forEach(([row, col]) => cells.delete(cellId(row, col)));
  return cells;
}

/** 按场景坐标摆放的物件，位置实际由偏移决定，改行列时要把差值一起加进去。 */
export function moveProp(item: PropPlacement, row: number, col: number) {
  if (item.use_world_pos) {
    const [dx, dy, dz] = item.offset ?? [0, 0, 0];
    item.offset = [Number((dx + col - item.col).toFixed(4)), Number((dy + row - item.row).toFixed(4)), dz];
  }
  item.row = row;
  item.col = col;
}
