import type { EditorProject } from "./project";

export interface OperatorSkillInfo {
  slot: number;
  id: string;
  name: string;
  icon_id?: string;
  icon_file?: string;
  icon_url?: string | null;
}

export interface OperatorModuleInfo {
  id: string;
  name: string;
  type?: string;
  type_label?: string;
}

export interface ProfessionInfo {
  id: string;
  code: number;
  cn: string;
}

export interface OperatorCatalogEntry {
  id: string;
  name: string;
  appellation?: string;
  profession: string;
  profession_cn: string;
  sub_profession?: string;
  rarity: number;
  max_evolve: number;
  max_level?: number;
  elite_caps?: number[];
  default_skill_slot?: number;
  skills: OperatorSkillInfo[];
  modules?: OperatorModuleInfo[];
  avatar_file?: string;
  icon_url?: string | null;
  manifest_path?: string;
  source_manifest_name?: string;
  is_standalone_manifest?: boolean;
  is_custom: boolean;
}

export interface OperatorCatalogResponse {
  official: OperatorCatalogEntry[];
  custom: OperatorCatalogEntry[];
  operators?: OperatorCatalogEntry[];
  professions: ProfessionInfo[];
  total: number;
}

export interface SquadSlot {
  id: string;
  name: string;
  profession: string;
  profession_cn: string;
  rarity: number;
  max_evolve: number;
  max_level: number;
  elite_caps?: number[];
  evolve: number;
  level: number;
  skill_slot: number;
  skill_level: number; // 1..7 = Lv.1..7, 8..10 = M1..M3
  skills: OperatorSkillInfo[];
  module_id: string | null;
  module_level: number; // 1..3
  modules?: OperatorModuleInfo[];
  icon_url?: string | null;
  is_custom: boolean;
  manifest_path?: string;
  source_manifest_name?: string;
}

export type PlayLaunchMode = "playable_window" | "validate_dry_run";
export type PlayTargetKind = "project";

export interface SquadMemberConfig {
  id: string;
  skill_slot: number;
  skill_level?: number;
  evolve: number;
  level: number;
  module_id?: string | null;
  module_level?: number;
  is_custom: boolean;
  manifest_path?: string;
}

export interface PlayLaunchRequest {
  target?: PlayTargetKind;
  mode?: PlayLaunchMode;
  project?: EditorProject;
  project_name?: string;
  project_custom_manifests?: string[];
  squad: SquadMemberConfig[];
  difficulty?: "NORMAL" | "FOUR_STAR";
  selected_affix_ids?: string[];
  custom_manifests?: string[];
  initial_cost?: number;
  seed?: number;
  display?: string;
}

export interface PlayManifestSummary {
  project: string[];
  squad: string[];
  all_explicit: string[];
  merged_path: string | null;
  merged_rel_path: string | null;
}

export interface PlayStageSummary {
  name: string;
  stage_id?: string;
  level_id?: string;
  target?: PlayTargetKind;
  width?: number;
  height?: number;
  theme_id?: string;
  scene_name?: string;
}

export interface PlayOperatorsSummary {
  total: number;
  official: Array<{
    id: string;
    name: string;
    phase: number;
    level: number;
    skill_slot: number;
    skill_index: number;
  }>;
  custom: Array<{
    id: string;
    name: string;
    skill_slot: number;
    manifest_path: string;
  }>;
}

export interface PlayLaunchResult {
  ok: boolean;
  mode?: PlayLaunchMode | string;
  target?: PlayTargetKind | string;
  running?: boolean;
  pid?: number | null;
  display_available?: boolean;
  display?: string | null;
  difficulty?: string;
  active_affix_count?: number;
  total_score?: number;
  rune_package_count?: number;
  stage?: PlayStageSummary;
  operators?: PlayOperatorsSummary;
  manifests?: PlayManifestSummary;
  unity_log?: string | null;
  warnings: string[];
  errors: string[];
  error?: string;
}

export interface PlayStatus {
  running: boolean;
  mode: PlayLaunchMode | string | null;
  pid: number | null;
  display: string | null;
  display_available?: boolean;
  env_display?: string | null;
  stage?: PlayStageSummary | null;
  operators?: PlayOperatorsSummary | null;
  manifests?: PlayManifestSummary | null;
  started_at?: number | null;
  exit_code?: number | null;
  error?: string | null;
  unity_log?: string | null;
}
