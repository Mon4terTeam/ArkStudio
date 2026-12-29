import { create } from "zustand";
import { produce } from "immer";
import type { AffixPresetItem, ComponentHint } from "../types/catalog";
import type {
  AffixEntry,
  AffixScope,
  CameraComponentSpec,
  CheckpointModel,
  EditorProject,
  GridPos,
  LightPlacement,
  PropPlacement,
  RegionSpec,
  SceneMode,
  SurfacePatternRef,
  SurfaceSlotKey,
  TrapPlacement,
  VisionComponentSpec,
  WaterPlacement,
  WaveActionModel,
  WaveFragmentModel,
  WaveModel,
} from "../types/project";
import { WAVE_ACTION_TYPE } from "../types/project";
import {
  affixHasForbidLocation,
  cloneAtomicRunes,
  defaultScopeForPreset,
  formatForbidLocations,
  generateAffixId,
  getForbidLocationKey,
  parseForbidLocations,
} from "../engine/affixes";
import { BASE_TERRAINS } from "../engine/labels";
import { useCatalogStore } from "./catalogStore";
import {
  useWorkspaceStore,
  type ActionContainerRef,
  type ActionSelectionRef,
} from "./workspaceStore";

const MAX_HISTORY = 40;

type MutationListener = () => void;
const mutationListeners = new Set<MutationListener>();

export function subscribeProjectMutation(fn: MutationListener): () => void {
  mutationListeners.add(fn);
  return () => mutationListeners.delete(fn);
}

function notifyProjectMutation(): void {
  for (const fn of mutationListeners) fn();
}

export interface ProjectState {
  project: EditorProject | null;
  projectEpoch: number;
  past: EditorProject[];
  future: EditorProject[];
  dirty: boolean;

  mutateProject: (recipe: (draft: EditorProject) => void, recordHistory?: boolean) => void;
  setSceneMode: (mode: SceneMode) => void;
  undo: () => void;
  redo: () => void;
  setProjectDirect: (proj: EditorProject) => void;
  markClean: () => void;

  resizeMap: (width: number, height: number) => void;
  paintTileCell: (
    row: number,
    col: number,
    tileKey: string,
    defaults?: { height: number; buildable: number; passable: number }
  ) => void;
  paintCellSurface: (row: number, col: number, ref: SurfacePatternRef | null) => void;
  setGlobalSurfaceOverride: (slot: SurfaceSlotKey, ref: SurfacePatternRef | null) => void;
  paintCellBrush: (row: number, col: number) => void;
  addWaterBox: (r0: number, c0: number, r1: number, c1: number) => void;
  toggleWaterItemHidden2D: (idx: number) => void;
  placePropAt: (row: number, col: number) => void;
  placeLightAt: (row: number, col: number) => void;
  placeTrapAt: (row: number, col: number) => void;
  eraseAtCell: (row: number, col: number) => void;
  paintRegionCell: (row: number, col: number, remove?: boolean) => void;
  applyHintPatch: (hint: ComponentHint) => boolean;
  setCameraComponent: (cam: CameraComponentSpec) => void;
  setVisionComponent: (vis: VisionComponentSpec) => void;
  addEnemyToStage: (enemyId: string) => string | null;
  addCustomManifest: (manifestPath: string) => void;
  removeCustomManifest: (manifestPath: string) => void;
  addRoute: (isExtra?: boolean) => void;
  createRouteFromDraw: (
    isExtra: boolean,
    motionMode: 0 | 1,
    start: GridPos,
    end: GridPos,
    checkpoints: CheckpointModel[]
  ) => number;
  deleteRoute: (isExtra: boolean, index: number) => void;
  insertActionAt: (
    dst: ActionContainerRef,
    insertIdx: number,
    partial?: Partial<WaveActionModel>
  ) => ActionSelectionRef | null;
  moveAction: (
    src: ActionSelectionRef,
    dst: ActionContainerRef,
    insertIdx: number
  ) => ActionSelectionRef | null;
  addWave: () => void;
  removeWave: (waveIdx: number) => void;
  updateWave: (
    waveIdx: number,
    patch: Partial<Pick<WaveModel, "preDelay" | "postDelay" | "maxTimeWaitingForNextWave">>
  ) => void;
  addFragment: (waveIdx: number) => void;
  removeFragment: (waveIdx: number, fragIdx: number) => void;
  updateFragment: (waveIdx: number, fragIdx: number, patch: Partial<Pick<WaveFragmentModel, "preDelay">>) => void;
  addWaveAction: (waveIdx: number, fragIdx: number, action?: Partial<WaveActionModel>) => void;
  updateWaveAction: (
    waveIdx: number,
    fragIdx: number,
    actIdx: number,
    patch: Partial<WaveActionModel>
  ) => void;
  deleteWaveAction: (waveIdx: number, fragIdx: number, actIdx: number) => void;
  addBranch: (branchName: string) => boolean;
  renameBranch: (oldName: string, newName: string) => boolean;
  deleteBranch: (branchName: string) => void;
  addBranchPhase: (branchName: string, preDelay?: number) => void;
  deleteBranchPhase: (branchName: string, phaseIdx: number) => void;
  updateBranchPhasePreDelay: (branchName: string, phaseIdx: number, preDelay: number) => void;
  addBranchAction: (branchName: string, phaseIdx: number, action?: Partial<WaveActionModel>) => void;
  updateBranchAction: (
    branchName: string,
    phaseIdx: number,
    actIdx: number,
    patch: Partial<WaveActionModel>
  ) => void;
  deleteBranchAction: (branchName: string, phaseIdx: number, actIdx: number) => void;

  addAffix: (entry?: Partial<AffixEntry>) => string;
  addAffixFromPreset: (preset: AffixPresetItem, scopeOverride?: AffixScope) => string;
  updateAffix: (id: string, mutator: (draft: AffixEntry) => void) => void;
  toggleAffix: (id: string) => void;
  clearOptionalAffixes: () => void;
  deleteAffix: (id: string) => void;
  duplicateAffix: (id: string) => string | null;
  toggleForbidLocationOnAffix: (affixId: string | null, row: number, col: number) => string | null;
}

export const useProjectStore = create<ProjectState>((set, get) => ({
  project: null,
  projectEpoch: 1,
  past: [],
  future: [],
  dirty: false,

  mutateProject: (recipe, recordHistory = true) => {
    const cur = get().project;
    if (!cur) return;
    let next = produce(cur, recipe);
    if (next === cur) return;

    // Explicit SSOT scene_mode transition (zero hidden JSON hash guessing):
    // When an imported official stage is in "native" mode and the user edits any
    // Layer 1/2 visual/terrain/camera field (detected via Immer reference change),
    // automatically transition to "custom" (undo cleanly restores "native").
    // Layer 3 (waves/routes/enemies/traps/options) and Layer 4 (affixes) keep "native".
    if (cur.scene_mode === "native" && next.scene_mode === "native") {
      const visualTouched =
        next.width !== cur.width ||
        next.height !== cur.height ||
        next.theme_id !== cur.theme_id ||
        next.mounted_themes !== cur.mounted_themes ||
        next.stacked_mechanics !== cur.stacked_mechanics ||
        next.tiles !== cur.tiles ||
        next.surface_overrides !== cur.surface_overrides ||
        next.tile_surface_overrides !== cur.tile_surface_overrides ||
        next.brushes !== cur.brushes ||
        next.props !== cur.props ||
        next.waters !== cur.waters ||
        next.lights !== cur.lights ||
        next.lighting !== cur.lighting ||
        next.visual_layers !== cur.visual_layers ||
        next.director !== cur.director ||
        next.components?.camera !== cur.components?.camera ||
        next.components?.vision !== cur.components?.vision;

      if (visualTouched) {
        next = produce(next, (draft) => {
          draft.scene_mode = "custom";
          if (draft.theme_id !== cur.theme_id) {
            draft.options = { ...(draft.options || {}), explicit_theme_override: true };
            draft.scene_name = "";
          }
        });
      }
    } else if (next.theme_id !== cur.theme_id && next.scene_name) {
      next = produce(next, (draft) => {
        draft.scene_mode = "custom";
        draft.options = { ...(draft.options || {}), explicit_theme_override: true };
        draft.scene_name = "";
      });
    }

    set((s) => ({
      project: next,
      dirty: true,
      past: recordHistory ? [...s.past.slice(-(MAX_HISTORY - 1)), cur] : s.past,
      future: recordHistory ? [] : s.future,
    }));
    notifyProjectMutation();
  },

  setSceneMode: (mode) => {
    const cur = get().project;
    if (!cur) return;
    const targetMode: SceneMode = mode === "native" && cur.scene_name ? "native" : "custom";
    if (cur.scene_mode === targetMode) return;
    get().mutateProject((draft) => {
      draft.scene_mode = targetMode;
      if (targetMode === "native" && draft.options) {
        delete draft.options.force_custom_map;
        delete draft.options.explicit_theme_override;
      }
    });
  },

  undo: () => {
    const { past, project } = get();
    if (past.length === 0 || !project) return;
    const prev = past[past.length - 1];
    set((s) => ({
      project: prev,
      past: s.past.slice(0, -1),
      future: [project, ...s.future].slice(0, MAX_HISTORY),
      dirty: true,
    }));
    notifyProjectMutation();
  },

  redo: () => {
    const { future, project } = get();
    if (future.length === 0 || !project) return;
    const next = future[0];
    set((s) => ({
      project: next,
      past: [...s.past, project].slice(-MAX_HISTORY),
      future: s.future.slice(1),
      dirty: true,
    }));
    notifyProjectMutation();
  },

  setProjectDirect: (proj) => {
    const normalized: EditorProject = Array.isArray(proj.affixes)
      ? proj
      : { ...proj, affixes: [] };
    const firstValidRouteIdx = Math.max(0, (normalized.routes || []).findIndex((r) => r !== null));
    set((s) => ({
      project: normalized,
      projectEpoch: s.projectEpoch + 1,
      past: [],
      future: [],
      dirty: false,
    }));
    useWorkspaceStore.getState().resetForNewProject(firstValidRouteIdx);
  },

  markClean: () => set({ dirty: false }),

  resizeMap: (nextWidth, nextHeight) => {
    const cur = get().project;
    if (!cur) return;
    const w = Math.max(4, Math.min(64, Math.round(nextWidth)));
    const h = Math.max(4, Math.min(48, Math.round(nextHeight)));
    if (Number.isNaN(w) || Number.isNaN(h) || (w === cur.width && h === cur.height)) return;

    const clipRects = (
      rects: [number, number, number, number][] | undefined
    ): [number, number, number, number][] => {
      if (!rects) return [];
      const out: [number, number, number, number][] = [];
      for (const [r0, c0, r1, c1] of rects) {
        const loR = Math.max(0, Math.min(r0, r1));
        const hiR = Math.min(h - 1, Math.max(r0, r1));
        const loC = Math.max(0, Math.min(c0, c1));
        const hiC = Math.min(w - 1, Math.max(c0, c1));
        if (loR <= hiR && loC <= hiC) out.push([loR, loC, hiR, hiC]);
      }
      return out;
    };

    const clampPos = (pos: { row: number; col: number }) => {
      pos.row = Math.max(0, Math.min(h - 1, pos.row));
      pos.col = Math.max(0, Math.min(w - 1, pos.col));
    };

    get().mutateProject((draft) => {
      draft.width = w;
      draft.height = h;

      const existing = new Map<string, (typeof draft.tiles)[number]>();
      for (const t of draft.tiles) existing.set(`${t.row}_${t.col}`, t);

      const nextTiles: typeof draft.tiles = [];
      for (let r = 0; r < h; r++) {
        for (let c = 0; c < w; c++) {
          const hit = existing.get(`${r}_${c}`);
          nextTiles.push(
            hit || {
              row: r,
              col: c,
              tile_key: "tile_road",
              height_type: 0,
              buildable_type: 1,
              passable_mask: 3,
            }
          );
        }
      }
      draft.tiles = nextTiles;
      draft.brushes = (draft.brushes || []).filter((b) => b.row >= 0 && b.row < h && b.col >= 0 && b.col < w);

      if (draft.tile_surface_overrides) {
        for (const key of Object.keys(draft.tile_surface_overrides)) {
          const [rs, cs] = key.split("_");
          const r = Number(rs);
          const c = Number(cs);
          if (Number.isNaN(r) || Number.isNaN(c) || r < 0 || r >= h || c < 0 || c >= w) {
            delete draft.tile_surface_overrides[key];
          }
        }
      }

      draft.props = (draft.props || []).filter(
        (p) =>
          p.use_world_pos ||
          p.layer === "原关外围景物" ||
          (p.row >= 0 && p.row < h && p.col >= 0 && p.col < w)
      );
      draft.traps = (draft.traps || []).filter((t) => t.row >= 0 && t.row < h && t.col >= 0 && t.col < w);
      draft.lights = (draft.lights || []).filter((l) => l.row >= 0 && l.row < h && l.col >= 0 && l.col < w);
      draft.waters = (draft.waters || []).reduce<typeof draft.waters>((acc, wt) => {
        const loR = Math.max(0, Math.min(wt.r0, wt.r1));
        const hiR = Math.min(h - 1, Math.max(wt.r0, wt.r1));
        const loC = Math.max(0, Math.min(wt.c0, wt.c1));
        const hiC = Math.min(w - 1, Math.max(wt.c0, wt.c1));
        if (loR <= hiR && loC <= hiC) {
          wt.r0 = loR;
          wt.r1 = hiR;
          wt.c0 = loC;
          wt.c1 = hiC;
          acc.push(wt);
        }
        return acc;
      }, []);

      if (draft.regions) {
        for (const reg of Object.values(draft.regions)) {
          if (!reg) continue;
          reg.rects = clipRects(reg.rects);
          reg.tiles = (reg.tiles || []).filter(([r, c]) => r >= 0 && r < h && c >= 0 && c < w);
          if (reg.exclude_rects) reg.exclude_rects = clipRects(reg.exclude_rects);
          if (reg.exclude_tiles) {
            reg.exclude_tiles = reg.exclude_tiles.filter(([r, c]) => r >= 0 && r < h && c >= 0 && c < w);
          }
        }
      }

      for (const rlist of [draft.routes, draft.extra_routes]) {
        for (const rt of rlist || []) {
          if (!rt) continue;
          clampPos(rt.startPosition);
          clampPos(rt.endPosition);
          for (const cp of rt.checkpoints || []) clampPos(cp.position);
        }
      }

      for (const affix of draft.affixes || []) {
        for (const rune of affix.runes || []) {
          if (rune.key !== "global_forbid_location") continue;
          const locKey = getForbidLocationKey(rune);
          const coords = parseForbidLocations(rune.blackboard[locKey]).filter(
            (pt) => pt.row >= 0 && pt.row < h && pt.col >= 0 && pt.col < w
          );
          rune.blackboard[locKey] = formatForbidLocations(coords);
        }
      }
    });

    const sel = useWorkspaceStore.getState().selection;
    const updated = get().project;
    if (sel && updated) {
      if (
        (sel.kind === "tile" && (sel.row >= h || sel.col >= w)) ||
        (sel.kind === "prop" && sel.index >= updated.props.length) ||
        (sel.kind === "trap" && sel.index >= updated.traps.length) ||
        (sel.kind === "water" && sel.index >= updated.waters.length) ||
        (sel.kind === "light" && sel.index >= updated.lights.length)
      ) {
        useWorkspaceStore.getState().setSelection(null);
      }
    }
  },

  paintTileCell: (row, col, tileKey, defaults) => {
    const preset = BASE_TERRAINS.find((b) => b.tile_key === tileKey);
    const cat = useCatalogStore.getState().tilesCatalog.find((t) => t.tile_key === tileKey);
    const ht = defaults?.height ?? preset?.height_type ?? cat?.height_type ?? 0;
    const bt = defaults?.buildable ?? preset?.buildable_type ?? cat?.buildable_type ?? 1;
    const pm = defaults?.passable ?? preset?.passable_mask ?? cat?.passable_mask ?? 3;
    const defBb = cat?.default_blackboard ? cat.default_blackboard.map((b) => ({ ...b })) : undefined;
    get().mutateProject((draft) => {
      const idx = draft.tiles.findIndex((t) => t.row === row && t.col === col);
      const cell = {
        row,
        col,
        tile_key: tileKey,
        height_type: ht,
        buildable_type: bt,
        passable_mask: pm,
        ...(defBb && defBb.length > 0 ? { blackboard: defBb } : {}),
      };
      if (idx >= 0) draft.tiles[idx] = cell;
      else draft.tiles.push(cell);
    });
  },

  paintCellSurface: (row, col, ref) => {
    const key = `${row}_${col}`;
    get().mutateProject((draft) => {
      if (!draft.tile_surface_overrides) draft.tile_surface_overrides = {};
      if (ref === null) {
        delete draft.tile_surface_overrides[key];
      } else {
        draft.tile_surface_overrides[key] = { ...ref };
        if (ref.theme_id !== draft.theme_id && !draft.mounted_themes.includes(ref.theme_id)) {
          draft.mounted_themes.push(ref.theme_id);
        }
      }
    });
  },

  setGlobalSurfaceOverride: (slot, ref) => {
    get().mutateProject((draft) => {
      if (!draft.surface_overrides) draft.surface_overrides = {};
      if (ref === null) {
        delete draft.surface_overrides[slot];
      } else {
        draft.surface_overrides[slot] = { ...ref };
        if (ref.theme_id !== draft.theme_id && !draft.mounted_themes.includes(ref.theme_id)) {
          draft.mounted_themes.push(ref.theme_id);
        }
      }
    });
  },

  paintCellBrush: (row, col) => {
    const sel = useWorkspaceStore.getState().selectedBrush;
    if (!sel) return;
    get().mutateProject((draft) => {
      const idx = draft.brushes.findIndex((b) => b.row === row && b.col === col);
      const item = { row, col, brush_id: sel.brush_id, theme: sel.theme_id, rotation_deg: 0 };
      if (idx >= 0) draft.brushes[idx] = item;
      else draft.brushes.push(item);
      if (
        sel.theme_id !== draft.theme_id &&
        sel.theme_id !== "_scanned_decor" &&
        !draft.mounted_themes.includes(sel.theme_id)
      ) {
        draft.mounted_themes.push(sel.theme_id);
      }
    });
  },

  addWaterBox: (r0, c0, r1, c1) => {
    const sel = useWorkspaceStore.getState().selectedWater;
    const minR = Math.min(r0, r1);
    const maxR = Math.max(r0, r1);
    const minC = Math.min(c0, c1);
    const maxC = Math.max(c0, c1);
    const recessedKeys = new Set(["tile_deepwater", "tile_hole", "tile_empty"]);
    get().mutateProject((draft) => {
      const hasRecessed = draft.tiles.some(
        (t) => t.row >= minR && t.row <= maxR && t.col >= minC && t.col <= maxC && recessedKeys.has(t.tile_key)
      );
      const w: WaterPlacement = {
        name: `水面_${draft.waters.length + 1}`,
        r0: minR,
        c0: minC,
        r1: maxR,
        c1: maxC,
        water: sel?.water_key || null,
        preset: sel ? null : "clear_turquoise",
        surface_z: hasRecessed ? 0.12 : -0.025,
        basin_depth: hasRecessed ? 0.5 : 0.0,
      };
      draft.waters.push(w);
      if (sel?.theme_id && sel.theme_id !== draft.theme_id && !draft.mounted_themes.includes(sel.theme_id)) {
        draft.mounted_themes.push(sel.theme_id);
      }
    });
    const len = get().project?.waters.length ?? 0;
    if (len > 0) {
      useWorkspaceStore.setState({ selection: { kind: "water", index: len - 1 }, showWaters2D: true });
    }
  },

  toggleWaterItemHidden2D: (idx) => {
    get().mutateProject((draft) => {
      if (draft.waters[idx]) draft.waters[idx].hidden_2d = !draft.waters[idx].hidden_2d;
    }, false);
  },

  placePropAt: (row, col) => {
    const sel = useWorkspaceStore.getState().selectedProp;
    if (!sel) return;
    get().mutateProject((draft) => {
      const p: PropPlacement = {
        name: `摆件_${draft.props.length + 1}`,
        prop_id: sel.prop_id,
        theme: sel.theme_id,
        row,
        col,
        layer: sel.layer ?? null,
        offset: [0, 0, 0],
        rotation_deg: [0, 0, 0],
        scale: [1, 1, 1],
      };
      draft.props.push(p);
      if (
        sel.theme_id !== draft.theme_id &&
        sel.theme_id !== "_scanned_decor" &&
        !draft.mounted_themes.includes(sel.theme_id)
      ) {
        draft.mounted_themes.push(sel.theme_id);
      }
    });
    const len = get().project?.props.length ?? 0;
    if (len > 0) useWorkspaceStore.getState().setSelection({ kind: "prop", index: len - 1 });
  },

  placeLightAt: (row, col) => {
    const kind = useWorkspaceStore.getState().selectedLightKind;
    get().mutateProject((draft) => {
      const lt: LightPlacement = {
        name: `光源_${draft.lights.length + 1}`,
        kind,
        row,
        col,
        r1: kind === "area_panel" ? Math.min(draft.height - 1, row + 1) : undefined,
        c1: kind === "area_panel" ? Math.min(draft.width - 1, col + 1) : undefined,
        color: kind === "area_panel" ? [0.85, 0.92, 1.0] : [1.0, 0.84, 0.58],
        intensity: 2.0,
        range: 6.5,
        height: 2.2,
        spot_angle: kind === "spot" ? 55 : undefined,
      };
      draft.lights.push(lt);
    });
    const len = get().project?.lights.length ?? 0;
    if (len > 0) useWorkspaceStore.getState().setSelection({ kind: "light", index: len - 1 });
  },

  placeTrapAt: (row, col) => {
    const { selectedTrapId: tid, selectedTrapDir: dir } = useWorkspaceStore.getState();
    if (!tid) return;
    get().mutateProject((draft) => {
      const tr: TrapPlacement = { trap_id: tid, row, col, direction: dir, hidden: false };
      draft.traps.push(tr);
    });
    const len = get().project?.traps.length ?? 0;
    if (len > 0) useWorkspaceStore.getState().setSelection({ kind: "trap", index: len - 1 });
  },

  eraseAtCell: (row, col) => {
    const key = `${row}_${col}`;
    get().mutateProject((draft) => {
      draft.brushes = draft.brushes.filter((b) => !(b.row === row && b.col === col));
      draft.props = draft.props.filter((p) => !(p.row === row && p.col === col));
      draft.traps = draft.traps.filter((t) => !(t.row === row && t.col === col));
      draft.lights = draft.lights.filter((l) => !(Math.round(l.row) === row && Math.round(l.col) === col));
      if (draft.tile_surface_overrides) delete draft.tile_surface_overrides[key];
    });
  },

  paintRegionCell: (row, col, remove = false) => {
    const ws = useWorkspaceStore.getState();
    let rname = ws.selectedRegionName;
    if (!rname) {
      rname = "区域_1";
      ws.setSelectedRegionName(rname);
    }
    const targetName = rname;
    if (!remove && (!ws.showRegions2D || ws.hiddenRegions2D[targetName])) {
      useWorkspaceStore.setState((s) => {
        const nextHidden = { ...s.hiddenRegions2D };
        delete nextHidden[targetName];
        return { showRegions2D: true, hiddenRegions2D: nextHidden };
      });
    }
    get().mutateProject((draft) => {
      if (!draft.regions[targetName]) draft.regions[targetName] = { rects: [], tiles: [] };
      const reg: RegionSpec = draft.regions[targetName];
      const idx = reg.tiles.findIndex(([r, c]) => r === row && c === col);
      if (remove) {
        if (idx >= 0) reg.tiles.splice(idx, 1);
      } else if (idx < 0) {
        reg.tiles.push([row, col]);
      }
    });
  },

  applyHintPatch: (hint) => {
    const patch = hint.patch as { components?: Partial<EditorProject["components"]> };
    if (!patch?.components) return false;
    get().mutateProject((draft) => {
      if (patch.components?.camera) {
        draft.components.camera = { ...draft.components.camera, ...patch.components.camera };
      }
      if (patch.components?.vision) {
        draft.components.vision = { ...draft.components.vision, ...patch.components.vision };
      }
    });
    return true;
  },

  setCameraComponent: (cam) => {
    get().mutateProject((draft) => {
      draft.components.camera = cam;
    });
  },

  setVisionComponent: (vis) => {
    get().mutateProject((draft) => {
      draft.components.vision = vis;
    });
  },

  addEnemyToStage: (enemyId) => {
    const info = useCatalogStore.getState().enemiesCatalog.find((e) => e.id === enemyId);
    const manifestPath = info?.is_custom && info.manifest_path ? info.manifest_path : null;
    let addedManifest: string | null = null;
    get().mutateProject((draft) => {
      if (!draft.enemies) draft.enemies = [];
      if (!draft.enemies.some((e) => e.id === enemyId)) {
        draft.enemies.push({ id: enemyId, level: 0 });
      }
      if (manifestPath) {
        if (!draft.custom_manifests) draft.custom_manifests = [];
        if (!draft.custom_manifests.includes(manifestPath)) {
          draft.custom_manifests.push(manifestPath);
          addedManifest = manifestPath;
        }
      }
    });
    useWorkspaceStore.getState().setSelection({ kind: "enemy", id: enemyId });
    return addedManifest;
  },

  addCustomManifest: (manifestPath) => {
    const clean = manifestPath.trim().replace(/\\/g, "/");
    if (!clean) return;
    get().mutateProject((draft) => {
      if (!draft.custom_manifests) draft.custom_manifests = [];
      if (!draft.custom_manifests.includes(clean)) draft.custom_manifests.push(clean);
    });
  },

  removeCustomManifest: (manifestPath) => {
    get().mutateProject((draft) => {
      draft.custom_manifests = (draft.custom_manifests || []).filter((p) => p !== manifestPath);
    });
  },

  addRoute: (isExtra = false) => {
    get().mutateProject((draft) => {
      const list = isExtra ? (draft.extra_routes ||= []) : (draft.routes ||= []);
      const startTile = draft.tiles.find((t) => t.tile_key === "tile_start") || {
        row: Math.floor(draft.height / 2),
        col: draft.width - 2,
      };
      const endTile = draft.tiles.find((t) => t.tile_key === "tile_end") || {
        row: Math.floor(draft.height / 2),
        col: 1,
      };
      list.push({
        motionMode: 0,
        startPosition: { row: startTile.row, col: startTile.col },
        endPosition: { row: endTile.row, col: endTile.col },
        checkpoints: [],
        allowDiagonalMove: true,
      });
    });
    const proj = get().project;
    if (proj) {
      const list = isExtra ? proj.extra_routes || [] : proj.routes || [];
      useWorkspaceStore.getState().setActiveRoute(isExtra, Math.max(0, list.length - 1));
    }
  },

  createRouteFromDraw: (isExtra, motionMode, start, end, checkpoints) => {
    let createdIdx = 0;
    get().mutateProject((draft) => {
      const list = isExtra ? (draft.extra_routes ||= []) : (draft.routes ||= []);
      list.push({
        motionMode,
        startPosition: { row: start.row, col: start.col },
        endPosition: { row: end.row, col: end.col },
        checkpoints: checkpoints.map((cp) => ({
          ...cp,
          position: { row: cp.position.row, col: cp.position.col },
        })),
        allowDiagonalMove: true,
      });
      createdIdx = list.length - 1;
    });
    return createdIdx;
  },

  deleteRoute: (isExtra, index) => {
    get().mutateProject((draft) => {
      const arr = isExtra ? draft.extra_routes : draft.routes;
      if (!arr || index < 0 || index >= arr.length) return;
      arr.splice(index, 1);
    });
    const ws = useWorkspaceStore.getState();
    const proj = get().project;
    const len = proj ? (isExtra ? proj.extra_routes?.length || 0 : proj.routes?.length || 0) : 0;
    if (ws.activeRouteIsExtra === isExtra && ws.activeRouteIndex >= len) {
      useWorkspaceStore.setState({ activeRouteIndex: Math.max(0, len - 1) });
    }
    if (ws.selection?.kind === "route" && ws.selection.isExtra === isExtra && ws.selection.index === index) {
      ws.setSelection(null);
    }
  },

  insertActionAt: (dst, insertIdx, partial) => {
    const actionType = partial?.actionType ?? WAVE_ACTION_TYPE.SPAWN;
    const isBranch = dst.scope === "branch";
    const isRouteAction =
      actionType === WAVE_ACTION_TYPE.SPAWN || actionType === WAVE_ACTION_TYPE.PREVIEW_CURSOR;
    const isEnemyKeyed =
      actionType === WAVE_ACTION_TYPE.SPAWN || actionType === WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO;
    const enemiesCat = useCatalogStore.getState().enemiesCatalog;
    const proj = get().project;
    const resolvedKey =
      partial?.key !== undefined
        ? partial.key
        : isEnemyKeyed
        ? proj?.enemies?.[0]?.id || enemiesCat[0]?.id || "enemy_1007_slime"
        : "";
    const info = isEnemyKeyed ? enemiesCat.find((e) => e.id === resolvedKey) : undefined;
    const manifestPath = info?.is_custom && info.manifest_path ? info.manifest_path : null;
    const cleanHiddenGroup =
      typeof partial?.hiddenGroup === "string" && partial.hiddenGroup.trim()
        ? partial.hiddenGroup.trim()
        : null;

    let insertedIdx = 0;
    get().mutateProject((draft) => {
      if (isEnemyKeyed && resolvedKey) {
        if (!draft.enemies) draft.enemies = [];
        if (!draft.enemies.some((e) => e.id === resolvedKey)) {
          draft.enemies.push({ id: resolvedKey, level: 0 });
        }
      }
      if (manifestPath) {
        if (!draft.custom_manifests) draft.custom_manifests = [];
        if (!draft.custom_manifests.includes(manifestPath)) draft.custom_manifests.push(manifestPath);
      }

      let actionsArr: WaveActionModel[] | null = null;
      if (dst.scope === "main") {
        if (!draft.waves) draft.waves = [];
        while (draft.waves.length <= dst.waveIdx) {
          draft.waves.push({
            preDelay: 0,
            postDelay: 0,
            maxTimeWaitingForNextWave: -1,
            fragments: [{ preDelay: 0, actions: [] }],
          });
        }
        const w = draft.waves[dst.waveIdx];
        while (w.fragments.length <= dst.fragIdx) w.fragments.push({ preDelay: 0, actions: [] });
        actionsArr = w.fragments[dst.fragIdx].actions;
      } else {
        if (!draft.branches) draft.branches = {};
        if (!draft.branches[dst.branchName]) draft.branches[dst.branchName] = { phases: [] };
        const br = draft.branches[dst.branchName];
        while (br.phases.length <= dst.phaseIdx) br.phases.push({ preDelay: 0, actions: [] });
        actionsArr = br.phases[dst.phaseIdx].actions;
      }

      const safeIdx = Math.max(0, Math.min(actionsArr.length, insertIdx));
      const prevAct = safeIdx > 0 ? actionsArr[safeIdx - 1] : null;
      const defaultPreDelay = prevAct ? Math.round((prevAct.preDelay + 2) * 10) / 10 : 0;

      // Ensure route exists if spawning onto a branch/main with empty route pool
      const useExtra = isBranch ? true : Boolean(partial?.useExtraRoute);
      let routeIndex = partial?.routeIndex ?? 0;
      if (isRouteAction) {
        const routeList = useExtra ? (draft.extra_routes ||= []) : (draft.routes ||= []);
        if (routeList.length === 0) {
          const startTile = draft.tiles.find((t) => t.tile_key === "tile_start") || {
            row: Math.floor(draft.height / 2),
            col: Math.max(0, draft.width - 2),
          };
          const endTile = draft.tiles.find((t) => t.tile_key === "tile_end") || {
            row: Math.floor(draft.height / 2),
            col: Math.min(1, draft.width - 1),
          };
          routeList.push({
            motionMode: info?.motion === "FLY" ? 1 : 0,
            startPosition: { row: startTile.row, col: startTile.col },
            endPosition: { row: endTile.row, col: endTile.col },
            checkpoints: [],
            allowDiagonalMove: true,
          });
        }
        if (routeIndex < 0 || routeIndex >= routeList.length) routeIndex = 0;
      }

      const act: WaveActionModel = {
        actionType,
        key: resolvedKey,
        count: partial?.count ?? 1,
        preDelay: partial?.preDelay ?? defaultPreDelay,
        interval: partial?.interval ?? (actionType === WAVE_ACTION_TYPE.SPAWN ? 1.0 : 0),
        routeIndex,
        autoPreviewRoute:
          partial?.autoPreviewRoute !== undefined
            ? partial.autoPreviewRoute
            : actionType === WAVE_ACTION_TYPE.SPAWN,
        hiddenGroup: cleanHiddenGroup,
      };
      if (useExtra && isRouteAction) act.useExtraRoute = true;
      if (partial?.dontBlockWave) act.dontBlockWave = true;
      if (partial?.notCountInTotal) act.notCountInTotal = true;
      if (partial?.blockFragment) act.blockFragment = true;
      if (partial?.autoDisplayEnemyInfo) act.autoDisplayEnemyInfo = true;
      if (partial?.isUnharmfulAndAlwaysCountAsKilled) act.isUnharmfulAndAlwaysCountAsKilled = true;
      if (partial?.forceBlockWaveInBranch) act.forceBlockWaveInBranch = true;

      actionsArr.splice(safeIdx, 0, act);
      insertedIdx = safeIdx;
    });

    return dst.scope === "main"
      ? { scope: "main", waveIdx: dst.waveIdx, fragIdx: dst.fragIdx, actIdx: insertedIdx }
      : { scope: "branch", branchName: dst.branchName, phaseIdx: dst.phaseIdx, actIdx: insertedIdx };
  },

  moveAction: (src, dst, insertIdx) => {
    let finalIdx = -1;
    get().mutateProject((draft) => {
      const srcArr =
        src.scope === "main"
          ? draft.waves?.[src.waveIdx]?.fragments?.[src.fragIdx]?.actions
          : draft.branches?.[src.branchName]?.phases?.[src.phaseIdx]?.actions;
      const dstArr =
        dst.scope === "main"
          ? draft.waves?.[dst.waveIdx]?.fragments?.[dst.fragIdx]?.actions
          : draft.branches?.[dst.branchName]?.phases?.[dst.phaseIdx]?.actions;
      if (!srcArr || !dstArr || src.actIdx < 0 || src.actIdx >= srcArr.length) return;

      const sameArr = srcArr === dstArr;
      let targetIdx = Math.max(0, Math.min(dstArr.length, insertIdx));
      if (sameArr && (src.actIdx === targetIdx || src.actIdx + 1 === targetIdx)) {
        finalIdx = src.actIdx;
        return;
      }

      const [moved] = srcArr.splice(src.actIdx, 1);
      if (!moved) return;
      if (sameArr && src.actIdx < targetIdx) targetIdx -= 1;

      const isRouteAct =
        moved.actionType === WAVE_ACTION_TYPE.SPAWN ||
        moved.actionType === WAVE_ACTION_TYPE.PREVIEW_CURSOR;
      if (isRouteAct) {
        if (dst.scope === "branch") {
          moved.useExtraRoute = true;
          const extraLen = draft.extra_routes?.length || 0;
          if (extraLen > 0 && moved.routeIndex >= extraLen) moved.routeIndex = 0;
        } else if (src.scope === "branch") {
          delete moved.useExtraRoute;
          const mainLen = draft.routes?.length || 0;
          if (mainLen > 0 && moved.routeIndex >= mainLen) moved.routeIndex = 0;
        }
      }

      dstArr.splice(targetIdx, 0, moved);
      finalIdx = targetIdx;
    });

    if (finalIdx < 0) return null;
    return dst.scope === "main"
      ? { scope: "main", waveIdx: dst.waveIdx, fragIdx: dst.fragIdx, actIdx: finalIdx }
      : { scope: "branch", branchName: dst.branchName, phaseIdx: dst.phaseIdx, actIdx: finalIdx };
  },

  addWave: () => {
    get().mutateProject((draft) => {
      if (!draft.waves) draft.waves = [];
      draft.waves.push({
        preDelay: 0,
        postDelay: 0,
        maxTimeWaitingForNextWave: -1,
        fragments: [{ preDelay: 0, actions: [] }],
      });
    });
  },

  removeWave: (waveIdx) => {
    get().mutateProject((draft) => {
      if (!draft.waves || draft.waves.length <= 1) return;
      if (waveIdx < 0 || waveIdx >= draft.waves.length) return;
      draft.waves.splice(waveIdx, 1);
    });
  },

  updateWave: (waveIdx, patch) => {
    get().mutateProject((draft) => {
      const w = draft.waves?.[waveIdx];
      if (!w) return;
      if (patch.preDelay !== undefined) {
        w.preDelay = Number.isFinite(patch.preDelay) ? Math.max(0, patch.preDelay) : 0;
      }
      if (patch.postDelay !== undefined) {
        w.postDelay = Number.isFinite(patch.postDelay) ? Math.max(-1, patch.postDelay) : 0;
      }
      if (patch.maxTimeWaitingForNextWave !== undefined) {
        const v = patch.maxTimeWaitingForNextWave;
        w.maxTimeWaitingForNextWave = Number.isFinite(v) ? (v < 0 ? -1 : v) : -1;
      }
    });
  },

  addFragment: (waveIdx) => {
    get().mutateProject((draft) => {
      if (!draft.waves) draft.waves = [];
      while (draft.waves.length <= waveIdx) {
        draft.waves.push({
          preDelay: 0,
          postDelay: 0,
          maxTimeWaitingForNextWave: -1,
          fragments: [{ preDelay: 0, actions: [] }],
        });
      }
      draft.waves[waveIdx].fragments.push({ preDelay: 0, actions: [] });
    });
  },

  removeFragment: (waveIdx, fragIdx) => {
    get().mutateProject((draft) => {
      const w = draft.waves?.[waveIdx];
      if (!w || w.fragments.length <= 1) return;
      if (fragIdx < 0 || fragIdx >= w.fragments.length) return;
      w.fragments.splice(fragIdx, 1);
    });
  },

  updateFragment: (waveIdx, fragIdx, patch) => {
    get().mutateProject((draft) => {
      const f = draft.waves?.[waveIdx]?.fragments?.[fragIdx];
      if (!f) return;
      if (patch.preDelay !== undefined) {
        f.preDelay = Number.isFinite(patch.preDelay) ? Math.max(0, patch.preDelay) : 0;
      }
    });
  },

  addWaveAction: (waveIdx, fragIdx, partial) => {
    const actionType = partial?.actionType ?? WAVE_ACTION_TYPE.SPAWN;
    const isEnemyKeyed =
      actionType === WAVE_ACTION_TYPE.SPAWN || actionType === WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO;
    const enemiesCat = useCatalogStore.getState().enemiesCatalog;
    const resolvedKey =
      partial?.key !== undefined
        ? partial.key
        : isEnemyKeyed
        ? get().project?.enemies?.[0]?.id || enemiesCat[0]?.id || "enemy_1007_slime"
        : "";
    const info = isEnemyKeyed ? enemiesCat.find((e) => e.id === resolvedKey) : undefined;
    const manifestPath = info?.is_custom && info.manifest_path ? info.manifest_path : null;
    const cleanHiddenGroup =
      typeof partial?.hiddenGroup === "string" && partial.hiddenGroup.trim()
        ? partial.hiddenGroup.trim()
        : null;

    get().mutateProject((draft) => {
      if (isEnemyKeyed && resolvedKey) {
        if (!draft.enemies) draft.enemies = [];
        if (!draft.enemies.some((e) => e.id === resolvedKey)) {
          draft.enemies.push({ id: resolvedKey, level: 0 });
        }
      }
      if (manifestPath) {
        if (!draft.custom_manifests) draft.custom_manifests = [];
        if (!draft.custom_manifests.includes(manifestPath)) draft.custom_manifests.push(manifestPath);
      }
      if (!draft.waves) draft.waves = [];
      while (draft.waves.length <= waveIdx) {
        draft.waves.push({
          preDelay: 0,
          postDelay: 0,
          maxTimeWaitingForNextWave: -1,
          fragments: [{ preDelay: 0, actions: [] }],
        });
      }
      const w = draft.waves[waveIdx];
      while (w.fragments.length <= fragIdx) w.fragments.push({ preDelay: 0, actions: [] });
      const act: WaveActionModel = {
        actionType,
        key: resolvedKey,
        count: partial?.count ?? 1,
        preDelay: partial?.preDelay ?? 0,
        interval: partial?.interval ?? (actionType === WAVE_ACTION_TYPE.SPAWN ? 1.0 : 0),
        routeIndex: partial?.routeIndex ?? 0,
        autoPreviewRoute:
          partial?.autoPreviewRoute !== undefined
            ? partial.autoPreviewRoute
            : actionType === WAVE_ACTION_TYPE.SPAWN,
        hiddenGroup: cleanHiddenGroup,
      };
      if (partial?.useExtraRoute) act.useExtraRoute = true;
      if (partial?.dontBlockWave) act.dontBlockWave = true;
      if (partial?.notCountInTotal) act.notCountInTotal = true;
      if (partial?.blockFragment) act.blockFragment = true;
      if (partial?.autoDisplayEnemyInfo) act.autoDisplayEnemyInfo = true;
      if (partial?.isUnharmfulAndAlwaysCountAsKilled) act.isUnharmfulAndAlwaysCountAsKilled = true;
      w.fragments[fragIdx].actions.push(act);
    });
  },

  updateWaveAction: (waveIdx, fragIdx, actIdx, patch) => {
    const enemiesCat = useCatalogStore.getState().enemiesCatalog;
    get().mutateProject((draft) => {
      const act = draft.waves?.[waveIdx]?.fragments?.[fragIdx]?.actions?.[actIdx];
      if (!act) return;
      Object.assign(act, patch);
      if ("hiddenGroup" in patch) {
        const raw = typeof patch.hiddenGroup === "string" ? patch.hiddenGroup.trim() : "";
        act.hiddenGroup = raw ? raw : null;
      }
      if (!act.useExtraRoute) delete act.useExtraRoute;

      const isEnemyKeyed =
        act.actionType === WAVE_ACTION_TYPE.SPAWN || act.actionType === WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO;
      if (isEnemyKeyed && act.key) {
        if (!draft.enemies) draft.enemies = [];
        if (!draft.enemies.some((e) => e.id === act.key)) {
          draft.enemies.push({ id: act.key, level: 0 });
        }
        const info = enemiesCat.find((e) => e.id === act.key);
        const manifestPath = info?.is_custom && info.manifest_path ? info.manifest_path : null;
        if (manifestPath) {
          if (!draft.custom_manifests) draft.custom_manifests = [];
          if (!draft.custom_manifests.includes(manifestPath)) draft.custom_manifests.push(manifestPath);
        }
      }
    });
  },

  deleteWaveAction: (waveIdx, fragIdx, actIdx) => {
    get().mutateProject((draft) => {
      draft.waves?.[waveIdx]?.fragments?.[fragIdx]?.actions?.splice(actIdx, 1);
    });
  },

  addBranch: (branchName) => {
    const clean = branchName.trim();
    if (!clean || Boolean(get().project?.branches?.[clean])) return false;
    get().mutateProject((draft) => {
      if (!draft.branches) draft.branches = {};
      draft.branches[clean] = { phases: [{ preDelay: 0, actions: [] }] };
    });
    useWorkspaceStore.getState().setActiveWaveScope({ kind: "branch", name: clean });
    return true;
  },

  renameBranch: (oldName, newName) => {
    const next = newName.trim();
    const proj = get().project;
    if (!next || next === oldName || !proj?.branches?.[oldName] || proj.branches[next]) return false;
    get().mutateProject((draft) => {
      if (!draft.branches || !draft.branches[oldName]) return;
      const rebuilt: typeof draft.branches = {};
      for (const [k, v] of Object.entries(draft.branches)) rebuilt[k === oldName ? next : k] = v;
      draft.branches = rebuilt;
      for (const rule of draft.director || []) {
        for (const act of rule.do || []) {
          if (act.action === "waves.trigger_branch" && act.branch === oldName) act.branch = next;
        }
      }
    });
    const curScope = useWorkspaceStore.getState().activeWaveScope;
    if (curScope.kind === "branch" && curScope.name === oldName) {
      useWorkspaceStore.setState({ activeWaveScope: { kind: "branch", name: next } });
    }
    return true;
  },

  deleteBranch: (branchName) => {
    get().mutateProject((draft) => {
      if (draft.branches) delete draft.branches[branchName];
    });
    const curScope = useWorkspaceStore.getState().activeWaveScope;
    if (curScope.kind === "branch" && curScope.name === branchName) {
      useWorkspaceStore.getState().setActiveWaveScope({ kind: "main" });
    }
  },

  addBranchPhase: (branchName, preDelay = 0) => {
    get().mutateProject((draft) => {
      if (!draft.branches) draft.branches = {};
      if (!draft.branches[branchName]) draft.branches[branchName] = { phases: [] };
      draft.branches[branchName].phases.push({ preDelay: Math.max(0, preDelay), actions: [] });
    });
  },

  deleteBranchPhase: (branchName, phaseIdx) => {
    get().mutateProject((draft) => {
      const br = draft.branches?.[branchName];
      if (!br || phaseIdx < 0 || phaseIdx >= br.phases.length) return;
      br.phases.splice(phaseIdx, 1);
    });
  },

  updateBranchPhasePreDelay: (branchName, phaseIdx, preDelay) => {
    get().mutateProject((draft) => {
      const ph = draft.branches?.[branchName]?.phases?.[phaseIdx];
      if (ph) ph.preDelay = Math.max(0, preDelay);
    });
  },

  addBranchAction: (branchName, phaseIdx, partial) => {
    const proj = get().project;
    const actionType = partial?.actionType ?? WAVE_ACTION_TYPE.SPAWN;
    const isRouteAction =
      actionType === WAVE_ACTION_TYPE.SPAWN || actionType === WAVE_ACTION_TYPE.PREVIEW_CURSOR;
    const isEnemyKeyed =
      actionType === WAVE_ACTION_TYPE.SPAWN || actionType === WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO;
    const enemiesCat = useCatalogStore.getState().enemiesCatalog;
    const resolvedKey =
      partial?.key !== undefined
        ? partial.key
        : isEnemyKeyed
        ? proj?.enemies?.[0]?.id || enemiesCat[0]?.id || "enemy_1007_slime"
        : "";
    const info = isEnemyKeyed ? enemiesCat.find((e) => e.id === resolvedKey) : undefined;
    const manifestPath = info?.is_custom && info.manifest_path ? info.manifest_path : null;
    const cleanHiddenGroup =
      typeof partial?.hiddenGroup === "string" && partial.hiddenGroup.trim()
        ? partial.hiddenGroup.trim()
        : null;

    get().mutateProject((draft) => {
      if (isEnemyKeyed && resolvedKey) {
        if (!draft.enemies) draft.enemies = [];
        if (!draft.enemies.some((e) => e.id === resolvedKey)) {
          draft.enemies.push({ id: resolvedKey, level: 0 });
        }
      }
      if (manifestPath) {
        if (!draft.custom_manifests) draft.custom_manifests = [];
        if (!draft.custom_manifests.includes(manifestPath)) draft.custom_manifests.push(manifestPath);
      }
      if (!draft.branches) draft.branches = {};
      if (!draft.branches[branchName]) draft.branches[branchName] = { phases: [] };
      const br = draft.branches[branchName];
      while (br.phases.length <= phaseIdx) br.phases.push({ preDelay: 0, actions: [] });
      const act: WaveActionModel = {
        actionType,
        key: resolvedKey,
        count: partial?.count ?? 1,
        preDelay: partial?.preDelay ?? 0,
        interval: partial?.interval ?? (actionType === WAVE_ACTION_TYPE.SPAWN ? 1.0 : 0),
        routeIndex: partial?.routeIndex ?? 0,
        autoPreviewRoute:
          partial?.autoPreviewRoute !== undefined
            ? partial.autoPreviewRoute
            : actionType === WAVE_ACTION_TYPE.SPAWN,
        hiddenGroup: cleanHiddenGroup,
      };
      if (isRouteAction) {
        act.useExtraRoute = true;
      }
      if (partial?.dontBlockWave) act.dontBlockWave = true;
      if (partial?.notCountInTotal) act.notCountInTotal = true;
      if (partial?.blockFragment) act.blockFragment = true;
      if (partial?.autoDisplayEnemyInfo) act.autoDisplayEnemyInfo = true;
      if (partial?.isUnharmfulAndAlwaysCountAsKilled) act.isUnharmfulAndAlwaysCountAsKilled = true;
      if (partial?.forceBlockWaveInBranch) act.forceBlockWaveInBranch = true;
      br.phases[phaseIdx].actions.push(act);
    });
  },

  updateBranchAction: (branchName, phaseIdx, actIdx, patch) => {
    const enemiesCat = useCatalogStore.getState().enemiesCatalog;
    get().mutateProject((draft) => {
      const act = draft.branches?.[branchName]?.phases?.[phaseIdx]?.actions?.[actIdx];
      if (!act) return;
      Object.assign(act, patch);
      if ("hiddenGroup" in patch) {
        const raw = typeof patch.hiddenGroup === "string" ? patch.hiddenGroup.trim() : "";
        act.hiddenGroup = raw ? raw : null;
      }
      const isRouteAction =
        act.actionType === WAVE_ACTION_TYPE.SPAWN || act.actionType === WAVE_ACTION_TYPE.PREVIEW_CURSOR;
      if (isRouteAction) {
        act.useExtraRoute = true;
      } else if (!act.useExtraRoute) {
        delete act.useExtraRoute;
      }

      const isEnemyKeyed =
        act.actionType === WAVE_ACTION_TYPE.SPAWN || act.actionType === WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO;
      if (isEnemyKeyed && act.key) {
        if (!draft.enemies) draft.enemies = [];
        if (!draft.enemies.some((e) => e.id === act.key)) draft.enemies.push({ id: act.key, level: 0 });
        const info = enemiesCat.find((e) => e.id === act.key);
        const manifestPath = info?.is_custom && info.manifest_path ? info.manifest_path : null;
        if (manifestPath) {
          if (!draft.custom_manifests) draft.custom_manifests = [];
          if (!draft.custom_manifests.includes(manifestPath)) draft.custom_manifests.push(manifestPath);
        }
      }
    });
  },

  deleteBranchAction: (branchName, phaseIdx, actIdx) => {
    get().mutateProject((draft) => {
      draft.branches?.[branchName]?.phases?.[phaseIdx]?.actions?.splice(actIdx, 1);
    });
  },

  addAffix: (entry) => {
    const cur = get().project;
    const existing = cur?.affixes || [];
    const id = entry?.id && !existing.some((a) => a.id === entry.id)
      ? entry.id
      : generateAffixId(existing, "affix");
    const nextEntry: AffixEntry = {
      id,
      name: entry?.name ?? `自定义词条 ${existing.length + 1}`,
      description: entry?.description ?? "",
      enabled: entry?.enabled ?? true,
      category: entry?.category ?? "custom",
      scope: entry?.scope ?? "always",
      score: entry?.score ?? 0,
      mutex_group: entry?.mutex_group ?? null,
      essential: entry?.essential ?? false,
      source: entry?.source ?? "custom",
      source_ref: entry?.source_ref ?? null,
      runes: entry?.runes ? cloneAtomicRunes(entry.runes) : [],
    };
    get().mutateProject((draft) => {
      if (!Array.isArray(draft.affixes)) draft.affixes = [];
      if (nextEntry.enabled && nextEntry.scope === "optional" && nextEntry.mutex_group) {
        for (const other of draft.affixes) {
          if (other.scope === "optional" && other.mutex_group === nextEntry.mutex_group && other.enabled) {
            other.enabled = false;
          }
        }
      }
      draft.affixes.push(nextEntry);
    });
    useWorkspaceStore.getState().setSelection({ kind: "affix", id });
    return id;
  },

  addAffixFromPreset: (preset, scopeOverride) => {
    const cur = get().project;
    const existing = cur?.affixes || [];
    const id = generateAffixId(existing, preset.preset_id || "affix");
    const scope = scopeOverride ?? defaultScopeForPreset(preset);
    const nextEntry: AffixEntry = {
      id,
      name: preset.name,
      description: preset.description,
      enabled: true,
      category: preset.category,
      scope,
      score: preset.score ?? 0,
      mutex_group: preset.mutex_group ?? null,
      essential: Boolean(preset.essential),
      source: preset.source,
      source_ref: preset.preset_id,
      runes: cloneAtomicRunes(preset.runes || []),
    };
    get().mutateProject((draft) => {
      if (!Array.isArray(draft.affixes)) draft.affixes = [];
      if (nextEntry.enabled && nextEntry.scope === "optional" && nextEntry.mutex_group) {
        for (const other of draft.affixes) {
          if (other.scope === "optional" && other.mutex_group === nextEntry.mutex_group && other.enabled) {
            other.enabled = false;
          }
        }
      }
      draft.affixes.push(nextEntry);
    });
    useWorkspaceStore.getState().setSelection({ kind: "affix", id });
    return id;
  },

  updateAffix: (id, mutator) => {
    get().mutateProject((draft) => {
      const target = (draft.affixes || []).find((a) => a.id === id);
      if (target) mutator(target);
    });
  },

  toggleAffix: (id) => {
    get().mutateProject((draft) => {
      const list = draft.affixes || [];
      const target = list.find((a) => a.id === id);
      if (!target) return;
      const nextEnabled = !target.enabled;
      target.enabled = nextEnabled;
      if (nextEnabled && target.scope === "optional" && target.mutex_group) {
        for (const other of list) {
          if (
            other.id !== target.id &&
            other.scope === "optional" &&
            other.mutex_group === target.mutex_group &&
            other.enabled
          ) {
            other.enabled = false;
          }
        }
      }
    });
  },

  clearOptionalAffixes: () => {
    get().mutateProject((draft) => {
      for (const af of draft.affixes || []) {
        if (af.scope === "optional" && af.enabled) {
          af.enabled = false;
        }
      }
    });
  },

  deleteAffix: (id) => {
    get().mutateProject((draft) => {
      draft.affixes = (draft.affixes || []).filter((a) => a.id !== id);
    });
    const ws = useWorkspaceStore.getState();
    if (ws.selection?.kind === "affix" && ws.selection.id === id) {
      ws.setSelection(null);
    }
  },

  duplicateAffix: (id) => {
    const cur = get().project;
    if (!cur) return null;
    const list = cur.affixes || [];
    const idx = list.findIndex((a) => a.id === id);
    if (idx < 0) return null;
    const orig = list[idx];
    const newId = generateAffixId(list, `${orig.id}_copy`);
    const copy: AffixEntry = {
      ...orig,
      id: newId,
      name: `${orig.name}（副本）`,
      runes: cloneAtomicRunes(orig.runes || []),
    };
    get().mutateProject((draft) => {
      if (!Array.isArray(draft.affixes)) draft.affixes = [];
      draft.affixes.splice(idx + 1, 0, copy);
    });
    useWorkspaceStore.getState().setSelection({ kind: "affix", id: newId });
    return newId;
  },

  toggleForbidLocationOnAffix: (affixId, row, col) => {
    const cur = get().project;
    if (!cur) return null;
    const runeMeta = useCatalogStore
      .getState()
      .affixCatalog?.rune_keys.find((rk) => rk.key === "global_forbid_location");

    const existing = cur.affixes || [];
    let resolvedId: string | null = null;
    if (affixId) {
      const chosen = existing.find((a) => a.id === affixId);
      if (chosen && affixHasForbidLocation(chosen)) {
        resolvedId = chosen.id;
      }
    }
    if (!resolvedId) {
      const firstForbid =
        existing.find((a) => a.enabled && affixHasForbidLocation(a)) ||
        existing.find((a) => affixHasForbidLocation(a));
      if (firstForbid) resolvedId = firstForbid.id;
    }

    const createdId = resolvedId ? null : generateAffixId(existing, "forbid_tiles");
    const targetId = resolvedId ?? createdId!;

    get().mutateProject((draft) => {
      if (!Array.isArray(draft.affixes)) draft.affixes = [];
      let affix = draft.affixes.find((a) => a.id === targetId);
      if (!affix) {
        const defaultKey = runeMeta?.params.find((p) => p.type === "locations")?.key || "location";
        affix = {
          id: targetId,
          name: "禁止部署地块",
          description: "限制指定地块不可部署干员",
          enabled: true,
          category: "map",
          scope: "always",
          score: 0,
          mutex_group: null,
          essential: false,
          source: "custom",
          source_ref: null,
          runes: [
            {
              key: "global_forbid_location",
              blackboard: { [defaultKey]: `(${row},${col})` },
            },
          ],
        };
        draft.affixes.push(affix);
        return;
      }

      const forbidRunes = affix.runes.filter((r) => r.key === "global_forbid_location");
      if (forbidRunes.length === 0) {
        const defaultKey = runeMeta?.params.find((p) => p.type === "locations")?.key || "location";
        affix.runes.push({
          key: "global_forbid_location",
          blackboard: { [defaultKey]: `(${row},${col})` },
        });
        return;
      }

      // If (row, col) exists on any forbid rune of this affix, remove it; otherwise add to the first one
      let removed = false;
      for (const r of forbidRunes) {
        const locKey = getForbidLocationKey(r, runeMeta);
        const coords = parseForbidLocations(r.blackboard[locKey]);
        const idx = coords.findIndex((pt) => pt.row === row && pt.col === col);
        if (idx >= 0) {
          coords.splice(idx, 1);
          r.blackboard[locKey] = formatForbidLocations(coords);
          removed = true;
        }
      }
      if (!removed) {
        const primary = forbidRunes[0];
        const locKey = getForbidLocationKey(primary, runeMeta);
        const coords = parseForbidLocations(primary.blackboard[locKey]);
        coords.push({ row, col });
        primary.blackboard[locKey] = formatForbidLocations(coords);
      }
    });

    useWorkspaceStore.getState().setSelection({ kind: "affix", id: targetId });
    return targetId;
  },
}));
