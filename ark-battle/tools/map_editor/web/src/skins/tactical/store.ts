import { create } from "zustand";
import { useShallow } from "zustand/react/shallow";
import { affixHasForbidLocation, getRuneForbidLocations } from "../../engine/affixes";
import { BASE_TERRAINS } from "../../engine/labels";
import { useSkinStore } from "../skin";
import { useCatalogStore } from "../../store/catalogStore";
import { useProjectStore } from "../../store/projectStore";
import { useSessionStore } from "../../store/sessionStore";
import { useWorkspaceStore, type ActionContainerRef, type ActionSelectionRef } from "../../store/workspaceStore";
import type { EditorProject, LightPlacement, RouteModel, SurfacePatternRef, TrapPlacement, WaveActionModel } from "../../types/project";
import {
  MAIN, actionAt, allActions, cellId, enemyOf, forbiddenCells, fragmentsOf, isMain, picksCells, poolOf, regionCells, routeName, scopesOf, tileAt, usesRoute, viewOf,
  type ActionRef, type Cell, type Layer, type Pool, type Project, type Scope, type Tool,
} from "./model";
import { draftRoute, planOf } from "./sim";

export type Selection =
  | { kind: "tile"; row: number; col: number }
  | { kind: "prop" | "trap" | "water" | "light" | "rule"; index: number }
  | { kind: "region"; name: string }
  | { kind: "route"; pool: Pool; index: number }
  | { kind: "action"; ref: ActionRef }
  | { kind: "enemy"; id: string }
  | { kind: "affix"; id: string }
  | null;
export type Dialog = "new" | "open" | "keys" | "overwrite" | "theme" | "preview" | null;
export type Carry = { kind: "enemy"; id: string; x: number; y: number } | { kind: "action"; ref: ActionRef; x: number; y: number };
export interface Asset {
  theme: string;
  id: string;
}
export interface WaterPick {
  water_key: string;
  theme_id: string;
  label: string;
}

interface State {
  project: Project;
  dirty: boolean;
  canUndo: boolean;
  canRedo: boolean;
  layer: Layer;
  tool: Tool;
  pick: {
    terrain: string; func: string; trap: string; brush: Asset | null; prop: Asset | null;
    propLayer: string; trapDir: TrapPlacement["direction"]; surface: SurfacePatternRef | null; water: WaterPick | null; light: LightPlacement["kind"]; region: string;
  };
  /** 鼠标停留的词条，用来在图上预览影响。 */
  hoverAffix: string | null;
  /** 禁部署格写进哪个词条，为空时写进已启用的第一个。 */
  forbidAffix: string | null;
  boardShare: number;
  laneFilter: string | null;
  routeView: "all" | "focus" | "none";
  selection: Selection;
  stop: number | null;
  hover: ActionRef | null;
  hoverRoute: number | null;
  draft: Cell[] | null;
  draftFly: boolean;
  bind: ActionRef | null;
  picking: ActionRef | null;
  scope: Scope;
  view: "flow" | "rhythm";
  lanes: "enemy" | "route";
  attributes: boolean;
  dark: boolean;
  dialog: Dialog;
  pending: (() => void) | null;
  time: number;
  playing: boolean;
  rate: number;
  carry: Carry | null;
  fitTick: number;
  focus: { cell: Cell; tick: number } | null;
}

export const useStore = create<State>(() => ({
  project: null as unknown as Project,
  dirty: false,
  canUndo: false,
  canRedo: false,
  layer: "enemy",
  tool: "select",
  pick: { terrain: "tile_road", func: "", trap: "trap_001_crate", brush: null, prop: null, propLayer: "", trapDir: "RIGHT", surface: null, water: null, light: "point", region: "" },
  hoverAffix: null,
  forbidAffix: null,
  boardShare: 0.55,
  laneFilter: null,
  routeView: "all",
  selection: null,
  stop: null,
  hover: null,
  hoverRoute: null,
  draft: null,
  draftFly: false,
  bind: null,
  picking: null,
  scope: MAIN,
  view: "flow",
  lanes: "enemy",
  attributes: false,
  dark: false,
  dialog: null,
  pending: null,
  time: 0,
  playing: false,
  rate: 1,
  carry: null,
  fitTick: 0,
  focus: null,
}));

const { getState: get, setState: set } = useStore;
/** 只订阅用到的字段。推演播放时 time 每帧都变，整份订阅会让所有面板跟着重渲染。 */
export const useParts = <Key extends keyof State>(...keys: Key[]): Pick<State, Key> =>
  useStore(useShallow((state) => Object.fromEntries(keys.map((key) => [key, state[key]])) as Pick<State, Key>));
const HISTORY = 40;

let editing = false;
let group: string | null = null;
let epoch = -1;
let origin: string | null = null;
let opening: string | null = null;

const idle = { stop: null, hover: null, hoverRoute: null, draft: null, bind: null, picking: null, tool: "select" as Tool };

function alive(project: Project, selection: Selection): boolean {
  if (!selection) return true;
  if (selection.kind === "action") return Boolean(actionAt(project, selection.ref));
  if (selection.kind === "route") return Boolean(project[selection.pool][selection.index]);
  if (selection.kind === "prop") return selection.index < project.props.length;
  if (selection.kind === "trap") return selection.index < project.traps.length;
  if (selection.kind === "water") return selection.index < project.waters.length;
  if (selection.kind === "light") return selection.index < project.lights.length;
  if (selection.kind === "rule") return selection.index < project.director.length;
  if (selection.kind === "region") return selection.name in project.regions;
  if (selection.kind === "affix") return project.affixes.some((affix) => affix.id === selection.id);
  if (selection.kind === "tile") return selection.row < project.height && selection.col < project.width;
  return true;
}

const keepScope = (project: Project, scope: Scope) => (scope.branch === null || scope.branch in project.branches ? scope : MAIN);

/** 工程只存在正式版的 projectStore 里，这里保留一份只读引用，供画布逐帧读取。 */
function sync() {
  const source = useProjectStore.getState();
  if (!source.project) return;
  const project = viewOf(source.project);
  const { project: before, selection, scope, fitTick, pick } = get();
  const common = { project, dirty: source.dirty, canUndo: source.past.length > 0, canRedo: source.future.length > 0 };
  if (source.projectEpoch !== epoch) {
    epoch = source.projectEpoch;
    origin = opening;
    opening = null;
    group = null;
    set({
      ...common, ...idle, selection: null, scope: MAIN, time: 0, playing: false, pending: null, fitTick: fitTick + 1, pick: { ...pick, brush: null, prop: null, propLayer: "", surface: null, water: null, region: "" }, hoverAffix: null, forbidAffix: null, laneFilter: null,
    });
    return;
  }
  if (project === before) {
    set(common);
    return;
  }
  const kept = alive(project, selection) ? selection : null;
  if (editing) set({ ...common, selection: kept });
  else {
    group = null;
    set({ ...common, selection: kept, scope: keepScope(project, scope), stop: null, hover: null, hoverRoute: null, picking: null, bind: null });
  }
  if (before?.scene_mode === "native" && project.scene_mode === "custom") toast("场景改过，已从官方原场景转为自定义场景，可撤销");
}
useProjectStore.subscribe(sync);
sync();

/** 一次操作只记一步撤销；相同 key 的连续操作（拖动、涂刷、连续输入）合并成一步。 */
export function run<Result>(operation: () => Result, key: string | null = null): Result {
  const { past, project } = useProjectStore.getState();
  const merge = key !== null && key === group;
  editing = true;
  try {
    return operation();
  } finally {
    if (project && useProjectStore.getState().project !== project) {
      useProjectStore.setState({ past: merge ? past : [...past.slice(-(HISTORY - 1)), project] });
      group = key;
    }
    editing = false;
  }
}

const store = () => useProjectStore.getState();
export const edit = (recipe: (draft: EditorProject) => void, key: string | null = null) => run(() => store().mutateProject(recipe), key);
export const endGroup = () => {
  group = null;
};
export const undo = () => store().undo();
export const redo = () => store().redo();
export const toast = (text: string) => useSessionStore.getState().showToast(text);

/** 后端用名称当文件名，不支持的字符会被替换，中文名全都会落到 untitled 上互相覆盖。 */
export const NAME_HINT = "只能用英文字母、数字、_ 和 -，最长 64 个字符，开头结尾不能是下划线";
export const validName = (name: string) => /^[A-Za-z0-9_-]{1,64}$/.test(name) && !/^_|_$/.test(name);

export async function save(overwrite = false): Promise<boolean> {
  const name = get().project.name.trim();
  if (!name) {
    toast("先给地图起个名字");
    return false;
  }
  if (!validName(name)) {
    useSessionStore.getState().showToast(`没有保存。地图名称${NAME_HINT}`, "err");
    return false;
  }
  if (!overwrite && name !== origin && useCatalogStore.getState().savedProjects.some((item) => item.name === name)) {
    set({ dialog: "overwrite" });
    return false;
  }
  await useSessionStore.getState().saveCurrentProject(name);
  const saved = useSessionStore.getState().toast?.tone !== "err";
  if (saved) origin = name;
  return saved;
}

export async function open(id: string, saved: boolean) {
  opening = saved ? id : null;
  await useSessionStore.getState().loadProjectByName(id);
  opening = null;
}

/** 有未保存修改时先询问，再执行会替换当前地图的操作。 */
export function guard(action: () => void) {
  if (get().dirty) set({ pending: action });
  else action();
}

export function toClassic(view: Partial<ReturnType<typeof useWorkspaceStore.getState>> = {}) {
  set({ playing: false });
  useSkinStore.getState().setSkin("classic");
  useWorkspaceStore.setState(view);
}

export const setLayer = (layer: Layer) => set({ layer, time: layer === "affix" ? 0 : get().time, playing: layer !== "affix" && get().playing, tool: "select", selection: null, stop: null, draft: null, picking: null, bind: null, hoverAffix: null, forbidAffix: null });
export const setScope = (scope: Scope) => set({ ...idle, scope, selection: null, time: 0, playing: false, laneFilter: null });
export const setTool = (tool: Tool) =>
  set({ tool, draft: tool === "route" ? [] : null, picking: null, bind: null, stop: null, forbidAffix: null, selection: picksCells(tool) ? get().selection : null });
export const select = (selection: Selection) => set({ selection, stop: null, picking: null });
export const focusCell = (cell: Cell) => set((state) => ({ focus: { cell, tick: (state.focus?.tick ?? 0) + 1 } }));

export function focusedRoute(state: Pick<State, "project" | "selection" | "hover" | "hoverRoute" | "scope" | "picking">): { pool: Pool; index: number } | null {
  const { project, selection, hover, hoverRoute, scope, picking } = state;
  if (hoverRoute !== null) return { pool: poolOf(scope), index: hoverRoute };
  const fromAction = (ref: ActionRef | null) => {
    const action = ref && actionAt(project, ref);
    if (!ref || !action || !usesRoute(action)) return null;
    const pool = poolOf(ref.scope, action);
    return project[pool][action.routeIndex] ? { pool, index: action.routeIndex } : null;
  };
  if (picking) return null;
  return fromAction(hover) ?? (selection?.kind === "route" ? { pool: selection.pool, index: selection.index } : selection?.kind === "action" ? fromAction(selection.ref) : null);
}

export function paint([row, col]: Cell, key: string, stroke: string) {
  const tile = tileAt(get().project, row, col);
  const preset = BASE_TERRAINS.find((item) => item.tile_key === key);
  const unchanged = tile?.tile_key === key && (!preset || (tile.height_type === preset.height_type && tile.buildable_type === preset.buildable_type && tile.passable_mask === preset.passable_mask));
  if (!unchanged) run(() => store().paintTileCell(row, col, key), stroke);
}

export function paintBrush([row, col]: Cell, { theme, id }: Asset, stroke: string) {
  if (get().project.brushes.some((item) => item.row === row && item.col === col && item.brush_id === id && !item.rotation_deg)) return;
  useWorkspaceStore.setState({ selectedBrush: { theme_id: theme, brush_id: id } });
  run(() => store().paintCellBrush(row, col), stroke);
}

export function placeProp([row, col]: Cell, { theme, id }: Asset) {
  useWorkspaceStore.setState({ selectedProp: { theme_id: theme, prop_id: id, layer: get().pick.propLayer || null } });
  run(() => store().placePropAt(row, col));
  select({ kind: "prop", index: get().project.props.length - 1 });
}

export function paintSurface([row, col]: Cell, pattern: SurfacePatternRef, stroke: string) {
  const current = get().project.tile_surface_overrides?.[`${row}_${col}`];
  if (current?.theme_id === pattern.theme_id && current.slot === pattern.slot) return;
  run(() => store().paintCellSurface(row, col, pattern), stroke);
}

export function addWater(from: Cell, to: Cell) {
  useWorkspaceStore.setState({ selectedWater: get().pick.water });
  run(() => store().addWaterBox(from[0], from[1], to[0], to[1]));
  select({ kind: "water", index: get().project.waters.length - 1 });
}

export function placeLight([row, col]: Cell) {
  useWorkspaceStore.setState({ selectedLightKind: get().pick.light });
  run(() => store().placeLightAt(row, col));
  select({ kind: "light", index: get().project.lights.length - 1 });
}

export function addRegion(raw: string) {
  const { regions } = get().project;
  let count = Object.keys(regions).length + 1;
  while (`区域_${count}` in regions) count++;
  const name = raw.trim() || `区域_${count}`;
  if (!(name in regions)) edit((draft) => { draft.regions[name] = { rects: [], tiles: [] }; });
  set((state) => ({ pick: { ...state.pick, region: name }, selection: { kind: "region", name } }));
}

/** 从框选范围里擦掉一格时，先把矩形拆成格子，其余范围不变。 */
export function paintRegion([row, col]: Cell, name: string, add: boolean, stroke: string) {
  const region = get().project.regions[name];
  if (!region || regionCells(region).has(cellId(row, col)) === add) return;
  const here = ([r, c]: [number, number]) => r === row && c === col;
  edit((draft) => {
    const target = draft.regions[name];
    if (add) {
      if (target.exclude_tiles) target.exclude_tiles = target.exclude_tiles.filter((item) => !here(item));
      if (!regionCells(target).has(cellId(row, col))) target.tiles.push([row, col]);
      return;
    }
    const covers = ([r0, c0, r1, c1]: [number, number, number, number]) => row >= Math.min(r0, r1) && row <= Math.max(r0, r1) && col >= Math.min(c0, c1) && col <= Math.max(c0, c1);
    const split = target.rects.filter(covers);
    target.rects = target.rects.filter((rect) => !covers(rect));
    const kept = new Set(target.tiles.map(([r, c]) => cellId(r, c)));
    for (const id of regionCells({ rects: split, tiles: [] })) if (!kept.has(id)) target.tiles.push(id.split(",").map(Number) as [number, number]);
    target.tiles = target.tiles.filter((item) => !here(item));
  }, stroke);
}

export function showRegion(name: string, visible: boolean) {
  const { showRegions2D, hiddenRegions2D } = useWorkspaceStore.getState();
  const hidden = showRegions2D ? { ...hiddenRegions2D } : Object.fromEntries(Object.keys(get().project.regions).map((key) => [key, true]));
  if (visible) delete hidden[name];
  else hidden[name] = true;
  useWorkspaceStore.setState({ showRegions2D: true, hiddenRegions2D: hidden });
}

export function setTheme(id: string) {
  edit((draft) => { draft.theme_id = id; });
  useCatalogStore.getState().ensureThemeDetail(id).catch(() => toast("主题素材没读到，稍后在贴面或摆件里重试"));
}

export function placeTrap([row, col]: Cell, id: string): number {
  const at = get().project.traps.findIndex((item) => item.row === row && item.col === col && item.trap_id === id);
  if (at >= 0) {
    toast("这一格已经有同样的装置");
    return at;
  }
  useWorkspaceStore.setState({ selectedTrapId: id, selectedTrapDir: get().pick.trapDir });
  run(() => store().placeTrapAt(row, col));
  return get().project.traps.length - 1;
}

/** 只擦当前层看得见的东西，避免顺手删掉别的层的内容。 */
export function eraseAt([row, col]: Cell, layer: Layer, stroke: string) {
  const { project } = get();
  const here = (item: { row: number; col: number }) => item.row === row && item.col === col;
  if (layer === "mech") {
    if (!project.traps.some(here)) return;
    edit((draft) => {
      draft.traps = draft.traps.filter((item) => !here(item));
    }, stroke);
    return;
  }
  const surface = `${row}_${col}`;
  const placed = (item: Project["props"][number]) => here(item) && !item.use_world_pos;
  const lit = (item: { row: number; col: number }) => Math.round(item.row) === row && Math.round(item.col) === col;
  if (!project.brushes.some(here) && !project.props.some(placed) && !project.lights.some(lit) && !project.tile_surface_overrides?.[surface]) return;
  edit((draft) => {
    draft.brushes = draft.brushes.filter((item) => !here(item));
    draft.props = draft.props.filter((item) => !placed(item));
    draft.lights = draft.lights.filter((item) => !lit(item));
    if (draft.tile_surface_overrides) delete draft.tile_surface_overrides[surface];
  }, stroke);
}

export const bannedBy = (affix: Project["affixes"][number]) =>
  new Set(affix.runes.filter((rune) => rune.key === "global_forbid_location").flatMap((rune) => getRuneForbidLocations(rune)).map(({ row, col }) => cellId(row, col)));

export function startForbid(affix: string) {
  setTool("forbid");
  set({ forbidAffix: affix, selection: { kind: "affix", id: affix } });
}

export function toggleForbidden([row, col]: Cell, ban: boolean, stroke: string) {
  const { project, forbidAffix } = get();
  const target = project.affixes.find((affix) => affix.id === forbidAffix);
  if (target) {
    if (bannedBy(target).has(cellId(row, col)) !== ban) run(() => store().toggleForbidLocationOnAffix(target.id, row, col), stroke);
    return;
  }
  if (forbiddenCells(project).has(cellId(row, col)) === ban) return;
  const holders = project.affixes.filter((affix) => affix.enabled && affixHasForbidLocation(affix));
  if (!ban) {
    run(() => {
      for (const holder of holders) {
        const covers = forbiddenCells({ ...project, affixes: [holder] }).has(cellId(row, col));
        if (covers) store().toggleForbidLocationOnAffix(holder.id, row, col);
      }
    }, stroke);
    return;
  }
  run(() => {
    if (holders.length) store().toggleForbidLocationOnAffix(holders[0].id, row, col);
    else {
      store().addAffix({
        name: "禁止部署地块", description: "限制指定地块不可部署干员", category: "map",
        runes: [{ key: "global_forbid_location", blackboard: { location: `(${row},${col})` } }],
      });
    }
  }, stroke);
}

export function clearForbidden() {
  const key = "clear-forbid";
  const target = get().project.affixes.find((affix) => affix.id === get().forbidAffix);
  for (const id of target ? bannedBy(target) : forbiddenCells(get().project)) {
    const [row, col] = id.split(",").map(Number);
    toggleForbidden([row, col], false, key);
  }
  endGroup();
}

const containerOf = (scope: Scope, g: number, f: number): ActionContainerRef =>
  scope.branch === null ? { scope: "main", waveIdx: g, fragIdx: f } : { scope: "branch", branchName: scope.branch, phaseIdx: f };
const storeRef = (ref: ActionRef): ActionSelectionRef => ({ ...containerOf(ref.scope, ref.g, ref.f), actIdx: ref.a }) as ActionSelectionRef;

export function patchAction(ref: ActionRef, patch: Partial<WaveActionModel>, key: string | null = null) {
  const { branch } = ref.scope;
  run(() => (branch === null ? store().updateWaveAction(ref.g, ref.f, ref.a, patch) : store().updateBranchAction(branch, ref.f, ref.a, patch)), key);
}

export const mutateRoute = (pool: Pool, index: number, recipe: (route: RouteModel) => void, key: string | null = null) =>
  edit((draft) => {
    const route = draft[pool]?.[index];
    if (route) recipe(route);
  }, key);

/** 敌人放进片段后立刻进入选路，因为没有路线的出怪动作没有意义。 */
export function addAction(scope: Scope, g: number, f: number, actionType: number, key = "", preDelay = 0, at?: number) {
  const { project } = get();
  const pool = poolOf(scope);
  const fragment = fragmentsOf(project, scope, g)[f];
  if (!fragment) return;
  const flying = enemyOf(key)?.motion === "FLY";
  const fits = (index: number) => Boolean(project[pool][index]) && (actionType !== 0 || (project[pool][index]!.motionMode === 1) === flying);
  const nearby = [...fragment.actions].reverse().find((action) => usesRoute(action) && poolOf(scope, action) === pool && fits(action.routeIndex))?.routeIndex;
  const routeIndex = nearby ?? project[pool].findIndex((_, index) => fits(index));
  const partial: Partial<WaveActionModel> = {
    actionType, preDelay, routeIndex: Math.max(0, routeIndex), count: actionType === 0 ? 3 : 1, interval: actionType === 0 ? 2 : 0,
    ...(actionType === 5 && !key ? {} : { key }),
  };
  const created = run(() => store().insertActionAt(containerOf(scope, g, f), at ?? fragment.actions.length, partial));
  if (!created) return;
  const ref = { scope, g, f, a: created.actIdx };
  set({ selection: { kind: "action", ref }, stop: null, hover: null, picking: null });
  if (actionType !== 0 && actionType !== 1) return;
  if (routeIndex < 0) startDraw(ref);
  else set({ picking: ref });
}

export function moveAction(from: ActionRef, g: number, f: number, at?: number) {
  const { length } = fragmentsOf(get().project, from.scope, g)[f].actions;
  if (from.g === g && from.f === f && at === undefined) return;
  const moved = run(() => store().moveAction(storeRef(from), containerOf(from.scope, g, f), at ?? length));
  if (moved) set({ selection: { kind: "action", ref: { ...from, g, f, a: moved.actIdx } }, hover: null });
}

export function duplicateAction(ref: ActionRef) {
  edit((draft) => {
    const actions = fragmentsOf(draft, ref.scope, ref.g)[ref.f]?.actions;
    const source = actions?.[ref.a];
    if (!source) return;
    const { actionId: _unique, ...copy } = source;
    actions.splice(ref.a + 1, 0, { ...copy });
  });
  select({ kind: "action", ref: { ...ref, a: ref.a + 1 } });
}

export const startPick = (ref: ActionRef) => set({ picking: ref, tool: "select", draft: null, stop: null, layer: "enemy" });
export function startDraw(ref: ActionRef | null) {
  const action = ref && actionAt(get().project, ref);
  const fly = action?.actionType === 0 && enemyOf(action.key)?.motion === "FLY";
  set({ tool: "route", draft: [], draftFly: Boolean(fly), bind: ref, picking: null, stop: null, layer: "enemy" });
}

const bindTo = (ref: ActionRef, pool: Pool, index: number) =>
  patchAction(ref, { routeIndex: index, useExtraRoute: pool === "extra_routes" });

export function assignRoute(ref: ActionRef, index: number) {
  const pool = poolOf(ref.scope);
  bindTo(ref, pool, index);
  set({ picking: null, selection: { kind: "action", ref }, hoverRoute: null });
  toast(`已改走 ${routeName(pool, index)}`);
}

export function finishRoute() {
  const { draft, draftFly, bind, scope, project } = get();
  if (!draft || draft.length < 2) {
    toast("至少点两个格子：起点和终点");
    return;
  }
  const pool = poolOf(bind?.scope ?? scope);
  const route = draftRoute(draft, draftFly);
  const index = project[pool].length;
  const patch = { routeIndex: index, useExtraRoute: pool === "extra_routes" };
  run(() => {
    store().createRouteFromDraw(pool === "extra_routes", draftFly ? 1 : 0, route.startPosition, route.endPosition, route.checkpoints);
    if (!bind) return;
    if (bind.scope.branch === null) store().updateWaveAction(bind.g, bind.f, bind.a, patch);
    else store().updateBranchAction(bind.scope.branch, bind.f, bind.a, patch);
  });
  set({ draft: null, tool: "select", bind: null, selection: bind ? { kind: "action", ref: bind } : { kind: "route", pool, index } });
  toast(bind ? `已画好 ${routeName(pool, index)}，并绑定到这个动作` : `已画好 ${routeName(pool, index)}，可在出怪动作里引用`);
}

/** 路线是共享的，单独改一条之前先复制出来，再让当前动作指向副本。 */
export function forkRoute(ref: ActionRef) {
  const { project } = get();
  const source = actionAt(project, ref);
  if (!source) return;
  const pool = poolOf(ref.scope, source);
  const index = project[pool].length;
  edit((draft) => {
    const action = actionAt(draft, ref);
    const route = project[pool][source.routeIndex];
    if (!action || !route) return;
    (draft[pool] ??= []).push(structuredClone(route));
    action.routeIndex = index;
  });
  toast(`已复制为 ${routeName(pool, index)}，只影响这个动作`);
}

export const usersOf = (project: Project, pool: Pool, index: number) =>
  scopesOf(project).flatMap((scope) => allActions(project, scope)).filter(({ ref, action }) => usesRoute(action) && poolOf(ref.scope, action) === pool && action.routeIndex === index);

export function removeSelected() {
  const { selection, project } = get();
  if (!selection || selection.kind === "tile" || selection.kind === "enemy") return;
  if (selection.kind === "action") {
    const { ref } = selection;
    edit((draft) => {
      fragmentsOf(draft, ref.scope, ref.g)[ref.f]?.actions.splice(ref.a, 1);
    });
  } else if (selection.kind === "route") {
    const { pool, index } = selection;
    const users = usersOf(project, pool, index).length;
    const redirected = project.director.some((rule) => rule.do.some((action) => action.action === "routes.redirect" && action.route_index === index));
    if (users || redirected) {
      toast(users ? `还有 ${users} 个动作在用这条路线，先让它们改走别的路` : "导演规则里有“改变行进路线”用到这个序号，先在机制层的规则里改掉");
      return;
    }
    edit((draft) => {
      const routes = draft[pool];
      if (!routes) return;
      if (index === routes.length - 1) routes.pop();
      else routes[index] = null;
    });
  } else if (selection.kind === "affix") {
    run(() => store().deleteAffix(selection.id));
  } else if (selection.kind === "region") {
    const { name } = selection;
    const users = project.director.filter((rule) => rule.do.some((action) => action.region === name)).length;
    if (users) {
      toast(`还有 ${users} 条导演规则在用这个选区，先改掉再删`);
      return;
    }
    edit((draft) => { delete draft.regions[name]; });
    set((state) => ({ pick: { ...state.pick, region: "" } }));
  } else {
    const list = ({ prop: "props", trap: "traps", water: "waters", light: "lights", rule: "director" } as const)[selection.kind];
    edit((draft) => {
      draft[list].splice(selection.index, 1);
    });
  }
  select(null);
  toast("已删除，可撤销");
}

export function togglePlay() {
  const { playing, time, project, scope } = get();
  set({ playing: !playing, time: !playing && time >= planOf(project, scope).total ? 0 : time });
}
