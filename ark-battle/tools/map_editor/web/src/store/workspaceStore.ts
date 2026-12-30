import { create } from "zustand";
import type { CheckpointModel, EditorLayer, GridPos, SurfacePatternRef, SurfaceSlotKey } from "../types/project";

export type EditorTool =
  | "select"
  | "paint_base"
  | "paint_surface"
  | "paint_brush"
  | "paint_water"
  | "place_prop"
  | "place_light"
  | "erase"
  | "env_config"
  | "paint_func_tile"
  | "place_trap"
  | "paint_region"
  | "erase_region"
  | "draw_route"
  | "forbid_tile";

export type ActionSelectionRef =
  | { scope: "main"; waveIdx: number; fragIdx: number; actIdx: number }
  | { scope: "branch"; branchName: string; phaseIdx: number; actIdx: number };

export type ActionContainerRef =
  | { scope: "main"; waveIdx: number; fragIdx: number }
  | { scope: "branch"; branchName: string; phaseIdx: number };

export type SelectionTarget =
  | { kind: "tile"; row: number; col: number }
  | { kind: "prop"; index: number }
  | { kind: "trap"; index: number }
  | { kind: "water"; index: number }
  | { kind: "light"; index: number }
  | { kind: "region"; name: string }
  | { kind: "route"; isExtra: boolean; index: number }
  | { kind: "enemy"; id: string }
  | { kind: "action"; ref: ActionSelectionRef }
  | { kind: "director"; index: number }
  | { kind: "affix"; id: string }
  | null;

export type ViewMode = "2d" | "split" | "3d";
export type EditorMode = "edit" | "play" | "autochess" | "setup";
export type ModalKind = "new" | "open" | "import" | "surface_picker" | null;
export type WaveScope = { kind: "main" } | { kind: "branch"; name: string };
export type HoveredRouteTarget = { isExtra: boolean; index: number } | null;
export type RouteDisplayMode = "focus_ghost" | "focus_only" | "all" | "none";
export type DeckScope = "main" | "branches";
export type DeckView = "flow" | "rhythm";
export type RhythmGroupBy = "route" | "enemy";

export interface RouteDrawingSession {
  isExtra: boolean;
  motionMode: 0 | 1;
  start: GridPos | null;
  checkpoints: CheckpointModel[];
  /** Optional action ref to auto-bind when drawing completes */
  bindToAction?: ActionSelectionRef;
}

export interface PopoverStopTarget {
  isExtra: boolean;
  index: number;
  stopIdx: number;
}

export type SurfacePickerTarget =
  | { scope: "global"; slot: SurfaceSlotKey }
  | { scope: "brush" }
  | { scope: "cell"; row: number; col: number }
  | null;

export interface WorkspaceState {
  editorMode: EditorMode;
  activeLayer: EditorLayer;
  layer3Tab: "enemies" | "routes";
  layer4Tab: "active" | "templates";
  activeWaveScope: WaveScope;
  deckScope: DeckScope;
  deckView: DeckView;
  rhythmGroupBy: RhythmGroupBy;
  routeFilterInDeck: string | null;
  activeTool: EditorTool;
  viewMode: ViewMode;

  leftCollapsed: boolean;
  rightCollapsed: boolean;
  bottomOpen: boolean;
  bottomHeight: number;
  settingsDrawerOpen: boolean;

  modal: ModalKind;
  surfacePickerTarget: SurfacePickerTarget;

  selectedBaseTileKey: string;
  selectedSurfacePattern: SurfacePatternRef | null;
  selectedBrush: { theme_id: string; brush_id: string } | null;
  selectedWater: { water_key: string; theme_id: string; label: string } | null;
  selectedProp: { theme_id: string; prop_id: string; layer?: string | null } | null;
  selectedLightKind: "point" | "spot" | "area_panel";
  selectedFuncTileKey: string;
  selectedTrapId: string;
  selectedTrapDir: "UP" | "RIGHT" | "DOWN" | "LEFT";
  selectedRegionName: string | null;

  activeRouteIsExtra: boolean;
  activeRouteIndex: number;
  routeDisplayMode: RouteDisplayMode;
  showRoutesOutsideLayer3: boolean;
  routeDrawing: RouteDrawingSession | null;
  pickingRouteFor: ActionSelectionRef | null;
  popoverStop: PopoverStopTarget | null;

  selection: SelectionTarget;
  hoveredRoute: HoveredRouteTarget;
  hoveredEnemyId: string | null;
  hoveredTrapAlias: string | null;

  simPlaying: boolean;
  simTime: number;
  simSpeed: number;
  showGhosts: boolean;
  showWaters2D: boolean;
  showRegions2D: boolean;
  hiddenRegions2D: Record<string, boolean>;
  dismissedHintIds: string[];

  setEditorMode: (mode: EditorMode) => void;
  setActiveLayer: (layer: EditorLayer) => void;
  setLayer3Tab: (t: "enemies" | "routes") => void;
  setLayer4Tab: (t: "active" | "templates") => void;
  setActiveWaveScope: (scope: WaveScope) => void;
  setDeckScope: (scope: DeckScope) => void;
  setDeckView: (v: DeckView) => void;
  setRhythmGroupBy: (g: RhythmGroupBy) => void;
  setRouteFilterInDeck: (k: string | null) => void;
  setActiveTool: (tool: EditorTool) => void;
  setViewMode: (m: ViewMode) => void;

  setLeftCollapsed: (v: boolean) => void;
  setRightCollapsed: (v: boolean) => void;
  setBottomOpen: (open: boolean) => void;
  setBottomHeight: (h: number) => void;
  setSettingsDrawerOpen: (open: boolean) => void;

  setModal: (m: ModalKind) => void;
  openSurfacePicker: (target: NonNullable<SurfacePickerTarget>) => void;

  setSelectedBaseTileKey: (tk: string) => void;
  setSelectedSurfacePattern: (ref: SurfacePatternRef | null) => void;
  setSelectedBrush: (b: { theme_id: string; brush_id: string } | null) => void;
  setSelectedWater: (w: { water_key: string; theme_id: string; label: string } | null) => void;
  setSelectedProp: (p: { theme_id: string; prop_id: string; layer?: string | null } | null) => void;
  setSelectedLightKind: (k: "point" | "spot" | "area_panel") => void;
  setSelectedFuncTileKey: (tk: string) => void;
  setSelectedTrapId: (tid: string) => void;
  setSelectedTrapDir: (d: "UP" | "RIGHT" | "DOWN" | "LEFT") => void;
  setSelectedRegionName: (name: string | null) => void;

  setActiveRoute: (isExtra: boolean, index: number, selectInInspector?: boolean) => void;
  setRouteDisplayMode: (mode: RouteDisplayMode) => void;
  toggleShowRoutesOutsideLayer3: () => void;
  startRouteDrawing: (opts?: { isExtra?: boolean; motionMode?: 0 | 1; bindToAction?: ActionSelectionRef }) => void;
  updateRouteDrawing: (updater: (cur: RouteDrawingSession) => RouteDrawingSession | null) => void;
  cancelRouteDrawing: () => void;
  setPickingRouteFor: (ref: ActionSelectionRef | null) => void;
  setPopoverStop: (target: PopoverStopTarget | null) => void;

  setSelection: (sel: SelectionTarget) => void;
  setHoveredRoute: (target: HoveredRouteTarget) => void;
  setHoveredEnemyId: (id: string | null) => void;
  setHoveredTrapAlias: (alias: string | null) => void;

  setSimPlaying: (p: boolean) => void;
  setSimTime: (t: number) => void;
  setSimSpeed: (s: number) => void;
  setShowGhosts: (v: boolean) => void;
  toggleShowWaters2D: () => void;
  toggleShowRegions2D: () => void;
  toggleRegionHidden2D: (name: string) => void;
  showAllRegions2D: () => void;
  dismissHint: (id: string) => void;
  resetForNewProject: (firstValidRouteIdx: number) => void;
}

export const useWorkspaceStore = create<WorkspaceState>((set) => ({
  editorMode: "edit",
  activeLayer: 1,
  layer3Tab: "enemies",
  layer4Tab: "active",
  activeWaveScope: { kind: "main" },
  deckScope: "main",
  deckView: "flow",
  rhythmGroupBy: "route",
  routeFilterInDeck: null,
  activeTool: "select",
  viewMode: "split",

  leftCollapsed: false,
  rightCollapsed: false,
  bottomOpen: false,
  bottomHeight: 300,
  settingsDrawerOpen: false,

  modal: null,
  surfacePickerTarget: null,

  selectedBaseTileKey: "tile_road",
  selectedSurfacePattern: null,
  selectedBrush: null,
  selectedWater: null,
  selectedProp: null,
  selectedLightKind: "point",
  selectedFuncTileKey: "tile_healing",
  selectedTrapId: "trap_001_crate",
  selectedTrapDir: "RIGHT",
  selectedRegionName: null,

  activeRouteIsExtra: false,
  activeRouteIndex: 0,
  routeDisplayMode: "focus_ghost",
  showRoutesOutsideLayer3: false,
  routeDrawing: null,
  pickingRouteFor: null,
  popoverStop: null,

  selection: null,
  hoveredRoute: null,
  hoveredEnemyId: null,
  hoveredTrapAlias: null,

  simPlaying: false,
  simTime: 0,
  simSpeed: 1,
  showGhosts: true,
  showWaters2D: true,
  showRegions2D: true,
  hiddenRegions2D: {},
  dismissedHintIds: [],

  setEditorMode: (mode) => set({ editorMode: mode }),
  setActiveLayer: (layer) =>
    set({
      activeLayer: layer,
      activeTool: "select",
      routeDrawing: null,
      pickingRouteFor: null,
      popoverStop: null,
      bottomOpen: layer === 3,
    }),
  setLayer3Tab: (t) => set({ layer3Tab: t }),
  setLayer4Tab: (t) => set({ layer4Tab: t }),
  setActiveWaveScope: (scope) =>
    set({
      activeWaveScope: scope,
      deckScope: scope.kind === "branch" ? "branches" : "main",
      simPlaying: false,
      simTime: 0,
    }),
  setDeckScope: (deckScope) => set({ deckScope, simPlaying: false, simTime: 0 }),
  setDeckView: (deckView) => set({ deckView }),
  setRhythmGroupBy: (rhythmGroupBy) => set({ rhythmGroupBy }),
  setRouteFilterInDeck: (routeFilterInDeck) => set({ routeFilterInDeck }),
  setActiveTool: (tool) =>
    set((s) => ({
      activeTool: tool,
      routeDrawing: tool === "draw_route" ? s.routeDrawing : null,
      pickingRouteFor: tool === "draw_route" ? null : s.pickingRouteFor,
      popoverStop: null,
    })),
  setViewMode: (m) =>
    set((s) => ({
      viewMode: m,
      rightCollapsed: m === "split" ? false : s.rightCollapsed,
    })),

  setLeftCollapsed: (leftCollapsed) => set({ leftCollapsed }),
  setRightCollapsed: (rightCollapsed) => set({ rightCollapsed }),
  setBottomOpen: (bottomOpen) => set({ bottomOpen }),
  setBottomHeight: (bottomHeight) => set({ bottomHeight: Math.max(150, Math.min(540, bottomHeight)) }),
  setSettingsDrawerOpen: (settingsDrawerOpen) => set({ settingsDrawerOpen }),

  setModal: (modal) => set({ modal }),
  openSurfacePicker: (target) => set({ surfacePickerTarget: target, modal: "surface_picker" }),

  setSelectedBaseTileKey: (tk) => set({ selectedBaseTileKey: tk, activeTool: "paint_base" }),
  setSelectedSurfacePattern: (ref) => set({ selectedSurfacePattern: ref, activeTool: "paint_surface" }),
  setSelectedBrush: (b) => set({ selectedBrush: b, activeTool: "paint_brush" }),
  setSelectedWater: (w) => set({ selectedWater: w, activeTool: "paint_water" }),
  setSelectedProp: (p) => set({ selectedProp: p, activeTool: "place_prop" }),
  setSelectedLightKind: (k) => set({ selectedLightKind: k, activeTool: "place_light" }),
  setSelectedFuncTileKey: (tk) => set({ selectedFuncTileKey: tk, activeTool: "paint_func_tile" }),
  setSelectedTrapId: (tid) => set({ selectedTrapId: tid, activeTool: "place_trap" }),
  setSelectedTrapDir: (d) => set({ selectedTrapDir: d }),
  setSelectedRegionName: (name) => set({ selectedRegionName: name }),

  setActiveRoute: (isExtra, index, selectInInspector = true) =>
    set((s) => ({
      activeRouteIsExtra: isExtra,
      activeRouteIndex: index,
      popoverStop: null,
      selection: selectInInspector ? { kind: "route", isExtra, index } : s.selection,
      rightCollapsed: selectInInspector ? false : s.rightCollapsed,
    })),
  setRouteDisplayMode: (routeDisplayMode) => set({ routeDisplayMode }),
  toggleShowRoutesOutsideLayer3: () => set((s) => ({ showRoutesOutsideLayer3: !s.showRoutesOutsideLayer3 })),
  startRouteDrawing: (opts) =>
    set((s) => ({
      activeLayer: 3,
      activeTool: "draw_route",
      popoverStop: null,
      pickingRouteFor: null,
      routeDrawing: {
        isExtra: opts?.isExtra ?? s.deckScope === "branches",
        motionMode: opts?.motionMode ?? 0,
        start: null,
        checkpoints: [],
        bindToAction: opts?.bindToAction,
      },
    })),
  updateRouteDrawing: (updater) =>
    set((s) => {
      if (!s.routeDrawing) return s;
      const next = updater(s.routeDrawing);
      return next ? { routeDrawing: next } : { routeDrawing: null, activeTool: "select" };
    }),
  cancelRouteDrawing: () => set({ routeDrawing: null, activeTool: "select" }),
  setPickingRouteFor: (pickingRouteFor) =>
    set({
      pickingRouteFor,
      routeDrawing: null,
      popoverStop: null,
      activeTool: "select",
    }),
  setPopoverStop: (popoverStop) => set({ popoverStop }),

  setSelection: (sel) =>
    set((s) => ({
      selection: sel,
      rightCollapsed: sel !== null ? false : s.rightCollapsed,
    })),
  setHoveredRoute: (hoveredRoute) => set({ hoveredRoute }),
  setHoveredEnemyId: (hoveredEnemyId) => set({ hoveredEnemyId }),
  setHoveredTrapAlias: (hoveredTrapAlias) => set({ hoveredTrapAlias }),

  setSimPlaying: (simPlaying) => set({ simPlaying }),
  setSimTime: (t) => set({ simTime: Math.max(0, t) }),
  setSimSpeed: (simSpeed) => set({ simSpeed }),
  setShowGhosts: (showGhosts) => set({ showGhosts }),
  toggleShowWaters2D: () => set((s) => ({ showWaters2D: !s.showWaters2D })),
  toggleShowRegions2D: () => set((s) => ({ showRegions2D: !s.showRegions2D })),
  toggleRegionHidden2D: (name) =>
    set((s) => {
      const next = { ...s.hiddenRegions2D };
      if (next[name]) delete next[name];
      else next[name] = true;
      return { hiddenRegions2D: next };
    }),
  showAllRegions2D: () => set({ showRegions2D: true, hiddenRegions2D: {} }),
  dismissHint: (id) => set((s) => ({ dismissedHintIds: [...s.dismissedHintIds, id] })),

  resetForNewProject: (firstValidRouteIdx) =>
    set((s) => ({
      activeTool: "select",
      selection: null,
      dismissedHintIds: [],
      activeRouteIsExtra: false,
      activeRouteIndex: firstValidRouteIdx,
      activeWaveScope: { kind: "main" },
      deckScope: "main",
      routeFilterInDeck: null,
      routeDrawing: null,
      pickingRouteFor: null,
      popoverStop: null,
      hoveredRoute: null,
      hoveredEnemyId: null,
      hoveredTrapAlias: null,
      hiddenRegions2D: {},
      bottomOpen: s.activeLayer === 3,
      simPlaying: false,
      simTime: 0,
    })),
}));
