import type {
  AffixCategory,
  AtomicRuneSpec,
  BlackboardPair,
  EnemyApplyWay,
  EnemyImmunityKey,
  EnemyLevelType,
  EnemyMotionType,
  EnemySpData,
  SurfaceSlotKey,
} from "./project";

export type { EnemyApplyWay, EnemyImmunityKey, EnemyLevelType, EnemyMotionType, EnemySpData };

export interface ThemeSummary {
  canonical_id: string;
  official_code: string;
  official_name: string;
  activity_name: string;
  stage_id: string;
  legacy_tag: string;
  tier: number;
  summary: string;
  has_water: boolean;
  water_count: number;
  brush_count: number;
  prop_count: number;
  highlight_camera_mode: string;
  requires_per_cell_ground_graphics: boolean;
  thumbnail_url: string;
}

export interface BrushCatalogItem {
  brush_id: string;
  role?: string;
  kind?: string;
  name?: string;
  theme_id?: string;
  thumb_url?: string;
}

export interface PropCatalogItem {
  prop_id: string;
  role?: string;
  name?: string;
  size?: [number, number, number];
  theme_id?: string;
  thumb_url?: string;
  review_status?: "rejected" | "pending" | string;
  source_activity?: string;
  source_stage_code?: string;
  source_stage_name?: string;
  source_go?: string;
}

export interface WaterCatalogItem {
  water_id: string;
  canonical_theme_id: string;
  water_key?: string;
  label?: string;
  activity_name?: string;
  index?: number;
  thumb_url?: string;
}

export interface ThemeDetail {
  canonical_id: string;
  manifest: Record<string, unknown>;
  defaults: Record<string, unknown>;
  lighting_preset: Record<string, unknown>;
  mechanics_preset: Record<string, unknown>;
  brushes: BrushCatalogItem[];
  props: PropCatalogItem[];
  decals: Record<string, unknown>[];
  waters: WaterCatalogItem[];
}

export interface SurfacePatternItem {
  theme_id: string;
  slot: SurfaceSlotKey;
  slot_label?: string;
  activity_name?: string;
  official_name?: string;
  official_code?: string;
  url: string;
}

export interface TileCatalogItem {
  tile_key: string;
  name: string;
  description?: string;
  category?: string;
  visual_kind?: string;
  visual_summary?: string;
  height_type: number;
  buildable_type: number;
  passable_mask: number;
  is_functional?: boolean;
  default_blackboard?: BlackboardPair[] | null;
  thumb_url?: string;
}

export type { OperatorCatalogEntry as OperatorCatalogItem } from "./squad";

export interface TrapCatalogItem {
  trap_id: string;
  name: string;
  description?: string;
  category?: string;
  summary?: string;
  icon_url?: string | null;
  hidden_controller?: boolean;
}

export interface CustomEnemyStats {
  max_hp: number;
  atk: number;
  def: number;
  magic_resistance: number;
  move_speed: number;
  base_attack_time: number;
  mass_level?: number;
}

export interface EnemyCatalogItem {
  id: string;
  name: string;
  appellation?: string;
  levelType?: string;
  level_type?: number | string;
  level_type_label?: string;
  apply_way?: number;
  maxHp: number;
  atk: number;
  def: number;
  magicResistance: number;
  moveSpeed: number;
  baseAttackTime?: number;
  massLevel?: number;
  rangeRadius?: number;
  lifePointReduce?: number;
  motion?: string; // WALK | FLY
  motion_label?: string;
  description?: string;
  enemy_tags?: string[];
  icon_file?: string | null;
  icon_url?: string | null;
  is_custom?: boolean;
  manifest_path?: string | null;
  source_manifest_name?: string | null;
  stats?: CustomEnemyStats;
}

export interface EnemySkillMeta {
  prefabKey: string;
  priority: number;
  cooldown: number;
  initCooldown: number;
  spCost: number;
  blackboard: Array<{ key: string; value: number; valueStr: string | null }>;
}

export interface EnemyDetailResponse {
  id: string;
  name: string;
  is_custom: boolean;
  level: number;
  level_count: number;
  levels: number[];
  attributes: {
    maxHp: number;
    atk: number;
    def: number;
    magicResistance: number;
    moveSpeed: number;
    baseAttackTime: number;
    attackSpeed: number;
    massLevel: number;
    hpRecoveryPerSec: number;
    epDamageResistance: number;
    epResistance: number;
    blockVolume: number;
    tauntLevel: number;
  };
  immunities: Record<EnemyImmunityKey, boolean>;
  lifePointReduce: number;
  rangeRadius: number;
  notCountInTotal: boolean;
  levelType: EnemyLevelType;
  motion: EnemyMotionType;
  applyWay: EnemyApplyWay;
  enemyTags: string[];
  skills: EnemySkillMeta[];
  spData: EnemySpData | null;
  talentBlackboard: Array<{ key: string; value: number; valueStr: string | null }>;
}

export interface StageCatalogItem {
  stage_id: string;
  code: string;
  name: string;
  activity_name: string;
  category: string;
}

export interface ComponentHint {
  id: string;
  kind: "camera" | "vision";
  message: string;
  action_label: string;
  patch: Record<string, unknown>;
}

export interface SavedProjectSummary {
  name: string;
  theme_id: string;
  theme_name?: string;
  width: number;
  height: number;
  stacked_mechanics?: string[];
  custom_manifests?: string[];
  pack_ids?: string[];
  mtime?: number;
}

export interface StarterTemplateSummary {
  id: string;
  name: string;
  theme_id: string;
}

export interface TileSkinVariantItem {
  variant_id: string;
  tile_key: string;
  label: string;
  source_activity?: string;
  source_stage_id?: string;
  source_stage_code?: string;
  source_stage_name?: string;
  source_go?: string;
  kind?: "mesh" | "overlay_mesh" | string;
  hide_base_cell?: boolean;
  thumb_url?: string;
  thumb_file?: string;
  also_seen_in?: string[];
}

export interface AmbiguousTileSkinItem {
  candidate_id: string;
  tile_key: string;
  reason: string;
  label?: string;
  source_activity?: string;
  source_stage_id?: string;
  source_stage_code?: string;
  source_stage_name?: string;
  source_go?: string;
  size_xyz?: [number, number, number];
  kind?: "mesh" | "overlay_mesh" | string;
  hide_base_cell?: boolean;
  thumb_url?: string;
  thumb_file?: string;
  verified_cells?: [number, number][];
}

export interface CrossThemeAssetItem {
  kind: "brush" | "prop";
  theme_id: string;
  theme_label: string;
  asset_id: string;
  name: string;
  size?: [number, number, number] | null;
  thumb_url: string;
}

export interface RuneKeyParamMeta {
  key: string;
  label: string;
  type: "number" | "string" | "locations" | "enemy_ids" | "char_ids";
  default?: number | string;
  hint?: string;
}

export interface RuneKeyMeta {
  key: string;
  label: string;
  category: AffixCategory;
  description: string;
  affects_map: boolean;
  params: RuneKeyParamMeta[];
}

export interface AffixPresetItem {
  preset_id: string;
  id?: string;
  name: string;
  description: string;
  category: AffixCategory;
  source: "official_crisis" | "official_sixstar" | "official_activity" | "template";
  source_group?: string;
  source_ref?: string | null;
  score: number;
  mutex_group: string | null;
  essential: boolean;
  runes: AtomicRuneSpec[];
}

export interface AffixCatalogResponse {
  templates: AffixPresetItem[];
  rune_keys: RuneKeyMeta[];
  stats: {
    template_count?: number;
    rune_key_count: number;
    crisis_stage_count?: number;
    total_presets?: number;
    by_source?: Record<string, number>;
  };
}
