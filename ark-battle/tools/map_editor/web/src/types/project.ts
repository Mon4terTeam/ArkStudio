export type EditorLayer = 1 | 2 | 3 | 4;

export interface GridPos {
  row: number;
  col: number;
}

export interface BlackboardPair {
  key: string;
  value?: number;
  valueStr?: string | null;
}

export type CustomTileSkin =
  | { kind: "default" }
  | { kind: "hidden" }
  | {
      kind: "variant";
      variant_id: string;
      label?: string;
      thumb_url?: string;
      rotation_deg?: number;
      z_offset?: number | null;
      hide_base_cell?: boolean;
    }
  | {
      kind: "brush";
      theme_id: string;
      asset_id: string;
      label?: string;
      thumb_url?: string;
      rotation_deg?: number;
      z_offset?: number | null;
      hide_base_cell?: boolean;
    }
  | {
      kind: "prop";
      theme_id: string;
      asset_id: string;
      label?: string;
      thumb_url?: string;
      rotation_deg?: number;
      z_offset?: number | null;
      hide_base_cell?: boolean;
    };

export interface EditorTile {
  row: number;
  col: number;
  tile_key: string;
  height_type: number; // 0=低地, 1=高台
  buildable_type: number; // 0=不可部署, 1=近战, 2=远程, 3=全部
  passable_mask: number; // 0=不可通行, 1=地面, 2=飞行, 3=全部
  blackboard?: BlackboardPair[];
  effects?: unknown[];
  hide_default_overlay?: boolean;
  custom_skin?: CustomTileSkin | null;
}

export type SurfaceSlotKey =
  | "highland_top"
  | "highland_forbidden"
  | "highland_cliff"
  | "lowland_road"
  | "lowland_floor"
  | "outer_skirt"
  | "pit";

export interface SurfacePatternRef {
  theme_id: string;
  slot: SurfaceSlotKey;
  texture_url?: string;
}

export interface CellBrushPlacement {
  row: number;
  col: number;
  brush_id: string;
  name?: string;
  theme?: string;
  rotation_deg?: number;
  z_offset?: number | null;
  hide_base_cell?: boolean;
  skip_outer_skirt?: boolean;
  source_cache?: string;
  stage_mesh?: Record<string, unknown>;
  thumb_url?: string;
}

export interface WaterPlacement {
  name?: string;
  r0: number;
  c0: number;
  r1: number;
  c1: number;
  water?: string | null;
  preset?: string | null;
  theme?: string | null;
  shallow_color?: [number, number, number, number];
  deep_color?: [number, number, number, number];
  foam_color?: [number, number, number, number];
  surface_z?: number;
  basin_depth?: number;
  hidden_2d?: boolean;
}

export interface PropPlacement {
  id?: string;
  name?: string;
  prop_id: string;
  theme?: string;
  row: number;
  col: number;
  layer?: string | null;
  use_world_pos?: boolean;
  align?: string | null;
  offset?: [number, number, number];
  rotation_deg?: [number, number, number];
  scale?: [number, number, number];
  fit_xy?: number;
  cast_shadows?: boolean;
  receive_shadows?: boolean;
  source_cache?: string;
  stage_mesh_path?: string;
  stage_material?: Record<string, unknown>;
  thumb_url?: string;
}

export interface VisualLayerSpec {
  name: string;
  initial_visible: boolean;
  props?: Record<string, unknown>[];
  tile_overrides?: Record<string, unknown>[];
}

export interface TrapPlacement {
  id?: string;
  trap_id: string;
  row: number;
  col: number;
  direction: "UP" | "RIGHT" | "DOWN" | "LEFT";
  hidden?: boolean;
  alias?: string | null;
  skill_index?: number;
  main_skill_lvl?: number;
  extra_bb?: BlackboardPair[] | null;
}

export interface LightPlacement {
  id?: string;
  name?: string;
  kind: "point" | "spot" | "area_panel";
  row: number;
  col: number;
  r1?: number;
  c1?: number;
  color: [number, number, number];
  intensity: number;
  range: number;
  height: number;
  spot_angle?: number;
  target_tile?: [number, number] | null;
}

export interface LightingSettings {
  exposure: number;
  mood: string | null;
  shadow_profile: string | null;
  cast_from_backdrop: boolean;
  sun_euler: [number, number, number];
  sun_color: [number, number, number];
  sun_intensity: number;
  shadow_strength: number;
  ambient_sky: [number, number, number];
  ambient_equator: [number, number, number];
  ambient_ground: [number, number, number];
  area_scale: number;
  point_scale: number;
  backdrop_color: [number, number, number];
}

export type CameraModeType = "none" | "draggable" | "scripted_move";
export type CameraViewMode = "auto" | "default" | "medium" | "max" | "ultimate" | "up" | "custom";
export type VisionModeType = "none" | "night" | "pollute" | "fog" | "sight" | "night+pollute";

export interface CameraComponentSpec {
  type: CameraModeType;
  view_level?: number;
  start_grid?: [number, number] | null;
  origin_offset?: [number, number, number];
  move_time?: number;
  view_mode?: CameraViewMode;
  view_pos?: [number, number, number];
  fov?: number;
}

export interface VisionComponentSpec {
  mode: VisionModeType;
}

export interface ComponentsSpec {
  camera: CameraComponentSpec;
  vision: VisionComponentSpec;
}

export interface RegionSpec {
  rects: [number, number, number, number][];
  tiles: [number, number][];
  tags?: string[];
  exclude_rects?: [number, number, number, number][];
  exclude_tiles?: [number, number][];
}

export interface DirectorTrigger {
  event:
    | "battle_start"
    | "time"
    | "periodic"
    | "wave_start"
    | "wave_clear"
    | "unit_hp_below"
    | "unit_phase_change"
    | "unit_dead"
    | "var_changed"
    | "custom_event";
  at?: number;
  interval?: number;
  start_delay?: number;
  max_count?: number;
  wave?: number;
  unit?: string;
  ratio?: number;
  phase?: number;
  count?: number;
  key?: string;
  equals?: number | string | boolean | null;
  name?: string;
}

export interface DirectorCondition {
  var: string;
  op: "eq" | "ne" | "gt" | "gte" | "lt" | "lte";
  value: number | string | boolean;
}

export interface DirectorAction {
  delay?: number;
  action:
    | "tile.set_state"
    | "tile.set_tile_type"
    | "visual_layer.set_active"
    | "camera.move"
    | "camera.shake"
    | "units.clear"
    | "waves.trigger_branch"
    | "waves.skip_wave"
    | "routes.redirect"
    | "predefined.activate"
    | "predefined.withdraw"
    | "audio.play_bgm"
    | "audio.play_se"
    | "lighting.set"
    | "var.set"
    | "event.emit";
  region?: string | RegionSpec | null;
  buildable?: "NONE" | "MELEE" | "RANGED" | "ALL";
  passable?: boolean;
  restore_initial?: boolean;
  visible?: boolean;
  block_input?: boolean;
  tile_key?: string;
  height_type?: "LOWLAND" | "HIGHLAND";
  transition?: { type: "instant" | "dissolve"; duration: number };
  occupants?: { mode: "keep" | "force_withdraw" | "kill"; respawn_ratio?: number };
  exclude_unit_path?: string;
  layer?: string;
  offset?: [number, number, number];
  target_grid?: [number, number] | null;
  duration?: number;
  tween?: boolean;
  intensity?: number;
  characters?: { mode: "none" | "force_withdraw" | "kill"; respawn_ratio?: number };
  enemies?: { mode: "none" | "kill"; exclude_units?: string[]; enemy_level_mask?: EnemyLevelType[] };
  branch?: string;
  loop?: boolean;
  enemy?: string;
  action_index?: number;
  route_index?: number;
  alias?: string;
  bgm?: string;
  signal?: string;
  exposure?: number;
  dir_color?: [number, number, number];
  dir_intensity?: number;
  ambient_scale?: number;
  key?: string;
  value?: number | string | boolean;
  delta?: number | null;
  name?: string;
  [k: string]: unknown;
}

export interface DirectorRule {
  id: string;
  once: boolean;
  on: DirectorTrigger;
  if?: DirectorCondition[];
  do: DirectorAction[];
}

export const WAVE_ACTION_TYPE = {
  SPAWN: 0,
  PREVIEW_CURSOR: 1,
  STORY: 2,
  TUTORIAL: 3,
  PLAY_BGM: 4,
  DISPLAY_ENEMY_INFO: 5,
  ACTIVATE_PREDEFINED: 6,
  PLAY_OPERA: 7,
  TRIGGER_PREDEFINED: 8,
  BATTLE_EVENTS: 9,
  WITHDRAW_PREDEFINED: 10,
  DIALOG: 11,
  SHOW_ALL_HIDDEN_CARDS: 12,
  EMPTY: 13,
} as const;

export const CHECKPOINT_TYPE = {
  MOVE: 0,
  WAIT_FOR_SECONDS: 1,
  WAIT_FOR_PLAY_TIME: 2,
  WAIT_CURRENT_FRAGMENT_TIME: 3,
  WAIT_CURRENT_WAVE_TIME: 4,
  DISAPPEAR: 5,
  APPEAR_AT_POS: 6,
  ALERT: 7,
  PATROL_MOVE: 8,
  WAIT_BOSSRUSH_WAVE: 9,
  MAP_OFFSET_MOVE: 10,
  INVALID: 11,
} as const;

export type EnemyImmunityKey =
  | "stunImmune"
  | "silenceImmune"
  | "sleepImmune"
  | "frozenImmune"
  | "levitateImmune"
  | "disarmedCombatImmune"
  | "fearedImmune"
  | "palsyImmune"
  | "attractImmune"
  | "teleportImmune"
  | "groundBoundImmune"
  | "isolateImmune";

export type EnemyLevelType = "NORMAL" | "ELITE" | "BOSS";
export type EnemyMotionType = "WALK" | "FLY";
export type EnemyApplyWay = "NONE" | "MELEE" | "RANGED" | "ALL";

export interface EnemySkillOverride {
  prefabKey: string;
  priority?: number;
  cooldown?: number;
  initCooldown?: number;
  spCost?: number;
  blackboard?: Record<string, number | string>;
}

export interface EnemySpData {
  spType: number;
  maxSp: number;
  initSp: number;
  increment: number;
}

export interface EnemyOverrides {
  maxHp?: number | null;
  atk?: number | null;
  def?: number | null;
  magicResistance?: number | null;
  moveSpeed?: number | null;
  baseAttackTime?: number | null;
  attackSpeed?: number | null;
  massLevel?: number | null;
  hpRecoveryPerSec?: number | null;
  epDamageResistance?: number | null;
  epResistance?: number | null;
  blockVolume?: number | null;
  tauntLevel?: number | null;
  lifePointReduce?: number | null;
  rangeRadius?: number | null;
  notCountInTotal?: boolean | null;
  levelType?: EnemyLevelType | null;
  motion?: EnemyMotionType | null;
  applyWay?: EnemyApplyWay | null;
  enemyTags?: string[] | null;
  immunities?: Partial<Record<EnemyImmunityKey, boolean>>;
  skills?: EnemySkillOverride[];
  spData?: Partial<EnemySpData>;
  talentBlackboard?: Record<string, number | string>;
}

export interface CheckpointModel {
  type: number; // 0=MOVE, 1=WAIT_FOR_SECONDS, 2=WAIT_FOR_PLAY_TIME, 3=WAIT_CURRENT_FRAGMENT_TIME, 4=WAIT_CURRENT_WAVE_TIME, 5=DISAPPEAR, 6=APPEAR_AT_POS, 7=ALERT, 8=PATROL_MOVE, 9=WAIT_BOSSRUSH_WAVE, 10=MAP_OFFSET_MOVE, 11=INVALID
  time: number;
  position: GridPos;
  reachOffset?: { x: number; y: number };
  randomizeReachOffset?: boolean;
  reachDistance?: number;
}

export interface RouteModel {
  motionMode: number; // 0=地面, 1=飞行
  startPosition: GridPos;
  endPosition: GridPos;
  spawnRandomRange?: { x: number; y: number };
  spawnOffset?: { x: number; y: number };
  checkpoints: CheckpointModel[];
  allowDiagonalMove: boolean;
  visitEveryTileCenter?: boolean;
  visitEveryNodeCenter?: boolean;
  visitEveryCheckPoint?: boolean;
}

export interface WaveActionModel {
  actionType: number; // See WAVE_ACTION_TYPE (0..13)
  key: string;
  count: number;
  preDelay: number;
  interval: number;
  routeIndex: number;
  useExtraRoute?: boolean;
  blockFragment?: boolean;
  autoPreviewRoute?: boolean;
  autoDisplayEnemyInfo?: boolean;
  isUnharmfulAndAlwaysCountAsKilled?: boolean;
  dontBlockWave?: boolean;
  forceBlockWaveInBranch?: boolean;
  notCountInTotal?: boolean;
  hiddenGroup?: string | null;
  managedByScheduler?: boolean;
  actionId?: string;
}

export interface WaveFragmentModel {
  preDelay: number;
  actions: WaveActionModel[];
}

export interface WaveModel {
  preDelay: number;
  postDelay: number;
  maxTimeWaitingForNextWave?: number;
  fragments: WaveFragmentModel[];
}

export interface BranchPhaseModel {
  preDelay: number;
  actions: WaveActionModel[];
}

export interface BranchModel {
  phases: BranchPhaseModel[];
}

export interface EnemyEntryModel {
  id: string;
  level: number;
  overrides?: EnemyOverrides;
}

export interface LevelGameplayOptions {
  initialCost: number;
  maxCost: number;
  maxLifePoint: number;
  characterLimit: number;
  moveMultiplier: number;
  bgmEvent?: string;
}

export type AffixCategory = "enemy" | "ally" | "global" | "map" | "mechanic" | "custom";
export type AffixScope = "always" | "challenge" | "optional";
export type SceneMode = "native" | "custom";

export interface RuneSelectorSpec {
  professionMask?: number;
  buildableMask?: number;
  sideType?: number;
  heightTypeMask?: number;
  playerSideMask?: number;
  mapLayerMask?: number;
  charIdFilter?: string[];
  charIdExcludeFilter?: string[];
  enemyIdFilter?: string[];
  enemyIdExcludeFilter?: string[];
  enemyLevelTypeFilter?: string[];
  enemyActionHiddenGroupFilter?: string[];
  skillIdFilter?: string[];
  tileKeyFilter?: string[];
  groupTagFilter?: string[];
  filterTagFilter?: string[];
  filterTagExcludeFilter?: string[];
  subProfessionExcludeFilter?: string[];
  mapTagFilter?: string[];
}

export interface AtomicRuneSpec {
  key: string;
  selector?: RuneSelectorSpec;
  blackboard: Record<string, number | string>;
}

export interface AffixEntry {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  category: AffixCategory;
  scope: AffixScope;
  score: number;
  mutex_group: string | null;
  essential: boolean;
  source: string;
  source_ref?: string | null;
  runes: AtomicRuneSpec[];
}

export interface EditorProject {
  name: string;
  source_stage_id?: string | null;
  scene_name?: string;
  scene_mode?: SceneMode;
  theme_id: string;
  mounted_themes: string[];
  stacked_mechanics: string[];
  width: number;
  height: number;
  components: ComponentsSpec;
  regions: Record<string, RegionSpec>;
  visual_layers: VisualLayerSpec[];
  vars: Record<string, number | string | boolean>;
  director: DirectorRule[];
  tiles: EditorTile[];
  surface_overrides?: Partial<Record<SurfaceSlotKey, SurfacePatternRef>>;
  tile_surface_overrides?: Record<string, SurfacePatternRef>; // key = `${row}_${col}`
  brushes: CellBrushPlacement[];
  props: PropPlacement[];
  traps: TrapPlacement[];
  token_cards?: { trap_id: string; initial_cnt: number }[];
  waters: WaterPlacement[];
  lights: LightPlacement[];
  lighting: LightingSettings;
  custom_manifests: string[];
  enemies?: EnemyEntryModel[];
  routes?: (RouteModel | null)[];
  extra_routes?: (RouteModel | null)[];
  branches?: Record<string, BranchModel>;
  waves?: WaveModel[];
  level_options?: LevelGameplayOptions;
  affixes: AffixEntry[];
  options: {
    per_cell_ground_graphics?: boolean;
    void_policy?: string;
    enable_functional_fallbacks?: boolean;
    disable_imported_runes?: boolean;
    disable_imported_camera_plugin?: boolean;
    [k: string]: unknown;
  };
  imported_level_extras?: Record<string, unknown>;
}
