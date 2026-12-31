import type {
  AffixCatalogResponse,
  AmbiguousTileSkinItem,
  ComponentHint,
  CrossThemeAssetItem,
  EnemyCatalogItem,
  EnemyDetailResponse,
  SavedProjectSummary,
  StageCatalogItem,
  StarterTemplateSummary,
  SurfacePatternItem,
  ThemeDetail,
  ThemeSummary,
  TileCatalogItem,
  TileSkinVariantItem,
  TrapCatalogItem,
  WaterCatalogItem,
} from "../types/catalog";
import type { EditorProject, SurfaceSlotKey } from "../types/project";
import type {
  OperatorCatalogResponse,
  PlayLaunchRequest,
  PlayLaunchResult,
  PlayStatus,
} from "../types/squad";

export class ApiError extends Error {
  status?: number;
  errorCode?: string;
  data?: Record<string, unknown>;

  constructor(
    message: string,
    opts?: { status?: number; errorCode?: string; data?: Record<string, unknown> }
  ) {
    super(message);
    this.name = "ApiError";
    this.status = opts?.status;
    this.errorCode = opts?.errorCode;
    this.data = opts?.data;
  }
}

async function parseJsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = `请求失败 (${res.status})`;
    let errorCode: string | undefined;
    let data: Record<string, unknown> | undefined;
    try {
      const j = await res.json();
      if (j && typeof j === "object") {
        data = j as Record<string, unknown>;
        if (typeof j.error === "string" && j.error) msg = j.error;
        else if (j.error != null) msg = String(j.error);
        if (typeof j.error_code === "string" && j.error_code) {
          errorCode = j.error_code;
        } else if (typeof j.code === "string" && j.code) {
          errorCode = j.code;
        } else if (msg.startsWith("PACK_TRUST_REQUIRED:")) {
          errorCode = "PACK_TRUST_REQUIRED";
          msg = msg.replace(/^PACK_TRUST_REQUIRED:\s*/, "");
        }
      }
    } catch {
      // non-JSON error body; preserve HTTP status message
    }
    throw new ApiError(msg, { status: res.status, errorCode, data });
  }
  return (await res.json()) as T;
}

async function apiGet<T>(url: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, { cache: "no-store" });
  } catch {
    throw new Error("无法连接本地服务，请确认 ArkStudio 仍在运行");
  }
  return parseJsonOrThrow<T>(res);
}

async function apiPost<T>(url: string, body: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("无法连接本地服务，请确认 ArkStudio 仍在运行");
  }
  return parseJsonOrThrow<T>(res);
}

export function surfaceThumbUrl(themeId: string, slot: SurfaceSlotKey): string {
  return `/api/surfaces/${encodeURIComponent(themeId)}/${encodeURIComponent(slot)}.png`;
}

export function brushThumbUrl(themeId: string, brushId: string): string {
  return `/api/thumbs/brush/${encodeURIComponent(themeId)}/${encodeURIComponent(brushId)}.png`;
}

export function propThumbUrl(themeId: string, propId: string): string {
  return `/api/thumbs/prop/${encodeURIComponent(themeId)}/${encodeURIComponent(propId)}.png`;
}

export function waterThumbUrl(themeId: string, idxOrId: number | string): string {
  return `/api/thumbs/water/${encodeURIComponent(themeId)}/${encodeURIComponent(String(idxOrId))}.png`;
}

export function tileThumbUrl(tileKey: string): string {
  return `/api/thumbs/tile/${encodeURIComponent(tileKey)}.png`;
}

export function tileSkinThumbUrl(fileOrName: string): string {
  const clean = fileOrName.replace(/^thumbs\//, "");
  const name = clean.endsWith(".png") ? clean : `${clean}.png`;
  return `/api/thumbs/tile_skin/${encodeURIComponent(name)}`;
}

export interface SetupCheckItem {
  id: string;
  title: string;
  required: boolean;
  ok: boolean;
  running?: boolean;
  failed?: boolean;
  path: string;
  detail: string;
  action: string;
}

export interface SetupJobState {
  state: "idle" | "running" | "done" | "error";
  action: string;
  step: string;
  active_check_id?: string;
  failed_check_id?: string;
  logs: string[];
  error: string | null;
  started_at: number | null;
  finished_at: number | null;
}

export interface SetupStatusResponse {
  ok: boolean;
  platform: "windows" | "macos" | "linux";
  ready: boolean;
  client_dir: string;
  client_valid: boolean;
  tools: { python: string; rustc: string; node: string };
  checks: SetupCheckItem[];
  job: SetupJobState;
}

export interface PreviewViewItem {
  id: string;
  label: string;
  offset: [number, number, number];
  rule_id?: string | null;
  png_url: string;
  jpg_url?: string | null;
  width: number;
  height: number;
}

export interface PreviewJobSnapshot {
  job_id: string;
  seq: number;
  kind: "render" | string;
  state: "queued" | "running" | "done" | "error" | "cancelled";
  stage: string;
  stage_label: string;
  progress: number;
  project_token?: string | null;
  png_url?: string | null;
  jpg_url?: string | null;
  views?: PreviewViewItem[];
  version?: number | null;
  mode?: string | null;
  topology_hash?: string;
  visual_hash?: string;
  total_ms?: number | null;
  build_ms?: number | null;
  warnings?: string[];
  errors?: string[];
  error?: string | null;
}

export interface ProjectValidationResult {
  ok: boolean;
  warnings: string[];
  errors: string[];
  topology_hash: string;
  visual_hash: string;
  hints: ComponentHint[];
  active_affix_count?: number;
  total_score?: number;
}

export const editorApi = {
  // Catalogs & assets
  async fetchThemes(): Promise<ThemeSummary[]> {
    const data = await apiGet<{ themes: ThemeSummary[] }>("/api/themes");
    return data.themes;
  },

  async fetchThemeDetail(themeId: string): Promise<ThemeDetail> {
    return apiGet<ThemeDetail>(`/api/themes/${encodeURIComponent(themeId)}`);
  },

  async fetchPresets(): Promise<{
    moods: Record<string, Record<string, unknown>>;
    shadow_profiles: Record<string, Record<string, unknown>>;
    waters: WaterCatalogItem[];
  }> {
    return apiGet("/api/presets");
  },

  async fetchSurfaces(): Promise<SurfacePatternItem[]> {
    const data = await apiGet<{ surfaces: SurfacePatternItem[] }>("/api/surfaces");
    return data.surfaces.map((s) => ({
      ...s,
      url: s.url || surfaceThumbUrl(s.theme_id, s.slot),
    }));
  },

  async fetchTiles(): Promise<TileCatalogItem[]> {
    const data = await apiGet<{ tiles: TileCatalogItem[] }>("/api/tiles");
    return data.tiles.map((t) => ({
      ...t,
      thumb_url: t.thumb_url || tileThumbUrl(t.tile_key),
    }));
  },

  async fetchTraps(): Promise<TrapCatalogItem[]> {
    const data = await apiGet<{ traps: TrapCatalogItem[] }>("/api/traps");
    return data.traps.map((t) => ({
      ...t,
      icon_url: t.icon_url ?? null,
    }));
  },

  async fetchEnemies(): Promise<EnemyCatalogItem[]> {
    const data = await apiGet<{ enemies: EnemyCatalogItem[] }>("/api/enemies");
    return data.enemies.map((e) => ({
      ...e,
      icon_url: e.icon_url ?? null,
    }));
  },

  async fetchEnemyDetail(enemyId: string, level = 0): Promise<EnemyDetailResponse> {
    const qs = new URLSearchParams({ level: String(level) }).toString();
    return apiGet<EnemyDetailResponse>(
      `/api/catalog/enemies/${encodeURIComponent(enemyId)}/detail?${qs}`
    );
  },

  async fetchOperators(params?: {
    q?: string;
    profession?: string;
    source?: "all" | "official" | "custom";
    rarity?: number | null;
    limit?: number;
  }): Promise<OperatorCatalogResponse> {
    const sp = new URLSearchParams();
    if (params?.q) sp.set("q", params.q);
    if (params?.profession) sp.set("profession", params.profession);
    if (params?.source && params.source !== "all") sp.set("source", params.source);
    if (params?.rarity != null) sp.set("rarity", String(params.rarity));
    if (params?.limit != null && params.limit > 0) sp.set("limit", String(params.limit));
    const qs = sp.toString();
    return apiGet<OperatorCatalogResponse>(`/api/operators${qs ? `?${qs}` : ""}`);
  },

  async fetchStages(): Promise<StageCatalogItem[]> {
    const data = await apiGet<{ stages: StageCatalogItem[] }>("/api/stages");
    return data.stages;
  },

  async fetchAffixCatalog(): Promise<AffixCatalogResponse> {
    const raw = await apiGet<AffixCatalogResponse>("/api/affixes/catalog");
    return {
      ...raw,
      templates: (raw.templates || []).map((t, idx) => ({
        ...t,
        preset_id: t.preset_id || t.id || t.source_ref || `template_${idx}`,
      })),
      rune_keys: raw.rune_keys || [],
      stats: raw.stats || { rune_key_count: (raw.rune_keys || []).length },
    };
  },

  async fetchTileSkins(tileKey?: string): Promise<{
    confirmed: TileSkinVariantItem[];
    ambiguous: AmbiguousTileSkinItem[];
    total_ambiguous?: number;
  }> {
    const qs = tileKey ? `?tile_key=${encodeURIComponent(tileKey)}` : "";
    const data = await apiGet<{
      confirmed: TileSkinVariantItem[];
      ambiguous: AmbiguousTileSkinItem[];
      total_ambiguous?: number;
    }>(`/api/tile_skins${qs}`);
    return {
      confirmed: data.confirmed.map((v) => ({
        ...v,
        thumb_url:
          v.thumb_url || (v.thumb_file ? tileSkinThumbUrl(v.thumb_file) : tileSkinThumbUrl(v.variant_id)),
      })),
      ambiguous: data.ambiguous.map((a) => ({
        ...a,
        thumb_url:
          a.thumb_url || (a.thumb_file ? tileSkinThumbUrl(a.thumb_file) : tileSkinThumbUrl(a.candidate_id)),
      })),
      total_ambiguous: data.total_ambiguous,
    };
  },

  async searchCrossThemeAssets(params?: {
    kind?: "all" | "brush" | "prop";
    q?: string;
    theme?: string;
    limit?: number;
  }): Promise<CrossThemeAssetItem[]> {
    const sp = new URLSearchParams();
    if (params?.kind) sp.set("kind", params.kind);
    if (params?.q) sp.set("q", params.q);
    if (params?.theme) sp.set("theme", params.theme);
    if (params?.limit) sp.set("limit", String(params.limit));
    const qs = sp.toString();
    const data = await apiGet<{ assets: CrossThemeAssetItem[] }>(
      `/api/assets/search${qs ? `?${qs}` : ""}`
    );
    return data.assets.map((it) => ({
      ...it,
      thumb_url:
        it.thumb_url ||
        (it.kind === "brush" ? brushThumbUrl(it.theme_id, it.asset_id) : propThumbUrl(it.theme_id, it.asset_id)),
    }));
  },

  // Projects
  async listProjects(): Promise<{ projects: SavedProjectSummary[]; templates: StarterTemplateSummary[] }> {
    return apiGet("/api/projects");
  },

  async loadProject(nameOrId: string): Promise<EditorProject> {
    const data = await apiGet<{ ok: boolean; project: EditorProject }>(
      `/api/projects/${encodeURIComponent(nameOrId)}`
    );
    return data.project;
  },

  async createProject(payload: {
    width: number;
    height: number;
    theme_id: string;
    name: string;
    include_mechanics?: boolean;
    camera_type?: string;
    camera_view_level?: number;
    vision_mode?: string;
  }): Promise<{ project: EditorProject; hints?: ComponentHint[] }> {
    return apiPost("/api/projects/new", payload);
  },

  async importStage(stageId: string, themeId?: string, name?: string): Promise<{ project: EditorProject }> {
    return apiPost("/api/projects/import_stage", {
      stage_id: stageId,
      theme_id: themeId || undefined,
      name: name || undefined,
    });
  },

  async saveProject(name: string, project: EditorProject): Promise<{ ok: boolean; name: string }> {
    return apiPost("/api/projects/save", { name, project });
  },

  async validateProject(project: EditorProject): Promise<ProjectValidationResult> {
    return apiPost<ProjectValidationResult>("/api/projects/validate", { project });
  },

  async compileProject(project: EditorProject): Promise<{
    ok: boolean;
    topology_hash: string;
    visual_hash: string;
    warnings: string[];
    hints?: ComponentHint[];
  }> {
    return apiPost("/api/projects/compile", { project });
  },

  async exportBundle(name: string, project: EditorProject): Promise<{
    ok: boolean;
    name: string;
    bundle_dir: string;
    files: string[];
    warnings: string[];
  }> {
    return apiPost("/api/projects/export_bundle", { name, project });
  },

  // 3D Preview Jobs
  async submitPreviewJob(payload: {
    kind: "render";
    project: EditorProject;
    force_reload?: boolean;
    project_token?: string;
  }): Promise<PreviewJobSnapshot> {
    const data = await apiPost<{ ok: boolean; job: PreviewJobSnapshot }>("/api/preview/jobs", payload);
    return data.job;
  },

  async getPreviewJob(jobId: string): Promise<PreviewJobSnapshot> {
    const data = await apiGet<{ ok: boolean; job: PreviewJobSnapshot }>(
      `/api/preview/jobs/${encodeURIComponent(jobId)}`
    );
    return data.job;
  },

  async cancelPreviewJob(jobId?: string | null): Promise<void> {
    await apiPost("/api/preview/jobs/cancel", jobId ? { job_id: jobId } : {});
  },

  async restartPreviewEngine(): Promise<{ ok: boolean; warm_active: boolean }> {
    return apiPost("/api/preview/restart", {});
  },

  // Interactive Play Launcher
  async launchPlay(payload: PlayLaunchRequest): Promise<PlayLaunchResult> {
    return apiPost<PlayLaunchResult>("/api/play/launch", payload);
  },

  async fetchPlayStatus(): Promise<PlayStatus> {
    return apiGet<PlayStatus>("/api/play/status");
  },

  async stopPlay(): Promise<PlayStatus> {
    return apiPost<PlayStatus>("/api/play/stop", {});
  },

  // Environment Setup & Diagnostics
  async getSetupStatus(): Promise<SetupStatusResponse> {
    return apiGet<SetupStatusResponse>("/api/setup/status");
  },

  async browseClientDir(
    initial_dir?: string
  ): Promise<{
    ok: boolean;
    cancelled?: boolean;
    path?: string;
    valid?: boolean;
    error?: string;
    status?: SetupStatusResponse;
  }> {
    return apiPost("/api/setup/browse-client", { initial_dir: initial_dir ?? "" });
  },

  async runSetupAction(
    action: string,
    client_dir?: string
  ): Promise<{ ok: boolean; status?: SetupStatusResponse; job?: SetupJobState; error?: string }> {
    return apiPost("/api/setup/run", { action, client_dir: client_dir ?? "" });
  },

  // Local AutoChess (卫戍协议) Launcher
  async fetchAutoChessCatalog(versionId?: string, packIds?: string[]): Promise<AutoChessCatalogResponse> {
    const q = new URLSearchParams();
    if (versionId) q.set("version_id", versionId);
    if (packIds && packIds.length > 0) q.set("pack_ids", packIds.join(","));
    const qs = q.toString();
    return apiGet<AutoChessCatalogResponse>(`/api/autochess/catalog${qs ? `?${qs}` : ""}`);
  },

  async fetchAutoChessBanPlan(params: {
    mode_id: string;
    seed: number;
    group_choice?: number;
    version_id?: string | null;
  }): Promise<AutoChessBanPlanResponse> {
    const q = new URLSearchParams({
      mode_id: params.mode_id,
      seed: String(params.seed),
      group_choice: String(params.group_choice ?? 0),
    });
    if (params.version_id) q.set("version_id", params.version_id);
    return apiGet<AutoChessBanPlanResponse>(`/api/autochess/ban-plan?${q.toString()}`);
  },

  async fetchAutoChessStatus(): Promise<AutoChessStatusResponse> {
    return apiGet<AutoChessStatusResponse>("/api/autochess/status");
  },

  async launchAutoChess(payload: AutoChessLaunchRequest): Promise<AutoChessStatusResponse> {
    return apiPost<AutoChessStatusResponse>("/api/autochess/launch", payload);
  },

  async openAutoChessLobby(payload: AutoChessLaunchRequest): Promise<AutoChessStatusResponse> {
    return apiPost<AutoChessStatusResponse>("/api/autochess/lobby/open", payload);
  },

  async updateAutoChessLobby(payload: AutoChessLaunchRequest): Promise<AutoChessStatusResponse> {
    return apiPost<AutoChessStatusResponse>("/api/autochess/lobby/update", payload);
  },

  async startAutoChessLobby(payload: AutoChessLaunchRequest): Promise<AutoChessStatusResponse> {
    return apiPost<AutoChessStatusResponse>("/api/autochess/lobby/start", payload);
  },

  async kickAutoChessLobbyMember(uid: string): Promise<AutoChessStatusResponse> {
    return apiPost<AutoChessStatusResponse>("/api/autochess/lobby/kick", { uid });
  },

  async inspectRemoteAutoChessRoom(address: string): Promise<AutoChessRemoteInspectResponse> {
    return apiPost<AutoChessRemoteInspectResponse>("/api/autochess/remote/inspect", { address });
  },

  async joinRemoteAutoChessRoom(payload: {
    address: string;
    nick_name?: string;
    band_id?: string;
    diy_selections?: AutoChessDiySelection[];
    squad_overrides?: Record<string, { skill_index?: number; current_equip?: string; potential_rank?: number }>;
    trust_remote_packs?: boolean;
    trusted_pack_fingerprint?: string;
  }): Promise<AutoChessStatusResponse> {
    return apiPost<AutoChessStatusResponse>("/api/autochess/remote/join", payload);
  },

  async confirmRemoteAutoChessPacks(payload: {
    trusted_pack_fingerprint?: string;
  }): Promise<AutoChessStatusResponse> {
    return apiPost<AutoChessStatusResponse>("/api/autochess/remote/confirm-packs", payload);
  },

  async updateRemoteAutoChessLoadout(payload: {
    nick_name?: string;
    band_id?: string;
    diy_selections?: AutoChessDiySelection[];
    squad_overrides?: Record<string, { skill_index?: number; current_equip?: string; potential_rank?: number }>;
  }): Promise<AutoChessStatusResponse> {
    return apiPost<AutoChessStatusResponse>("/api/autochess/remote/update", payload);
  },

  async leaveRemoteAutoChessRoom(): Promise<AutoChessStatusResponse> {
    return apiPost<AutoChessStatusResponse>("/api/autochess/remote/leave", {});
  },

  async stopAutoChess(): Promise<AutoChessStatusResponse> {
    return apiPost<AutoChessStatusResponse>("/api/autochess/stop", {});
  },

  // Dual-Player Co-op (双人协作)
  async fetchCooperateCatalog(): Promise<CooperateCatalogResponse> {
    return apiGet<CooperateCatalogResponse>("/api/cooperate/catalog");
  },

  async searchCooperateStages(params?: {
    q?: string;
    limit?: number;
  }): Promise<CooperateStagesSearchResponse> {
    const sp = new URLSearchParams();
    if (params?.q) sp.set("q", params.q);
    if (params?.limit != null && params.limit > 0) sp.set("limit", String(params.limit));
    const qs = sp.toString();
    return apiGet<CooperateStagesSearchResponse>(`/api/cooperate/stages${qs ? `?${qs}` : ""}`);
  },

  async fetchCooperateStatus(): Promise<CooperateStatusResponse> {
    return apiGet<CooperateStatusResponse>("/api/cooperate/status");
  },

  async openCooperateLobby(payload: CooperateLobbyRequest): Promise<CooperateStatusResponse> {
    return apiPost<CooperateStatusResponse>("/api/cooperate/lobby/open", payload);
  },

  async updateCooperateLobby(payload: CooperateLobbyRequest): Promise<CooperateStatusResponse> {
    return apiPost<CooperateStatusResponse>("/api/cooperate/lobby/update", payload);
  },

  async kickCooperateLobbyMember(uid: string): Promise<CooperateStatusResponse> {
    return apiPost<CooperateStatusResponse>("/api/cooperate/lobby/kick", { uid });
  },

  async startCooperateLobby(
    payload?: Partial<CooperateLobbyRequest>
  ): Promise<CooperateStatusResponse> {
    return apiPost<CooperateStatusResponse>("/api/cooperate/lobby/start", payload ?? {});
  },

  async inspectRemoteCooperateRoom(address: string): Promise<CooperateRemoteInspectResponse> {
    return apiPost<CooperateRemoteInspectResponse>("/api/cooperate/remote/inspect", { address });
  },

  async joinRemoteCooperateRoom(
    payload: CooperateRemoteJoinRequest
  ): Promise<CooperateStatusResponse> {
    return apiPost<CooperateStatusResponse>("/api/cooperate/remote/join", payload);
  },

  async updateRemoteCooperate(
    payload: CooperateRemoteUpdateRequest
  ): Promise<CooperateStatusResponse> {
    return apiPost<CooperateStatusResponse>("/api/cooperate/remote/update", payload);
  },

  async confirmRemoteCooperatePacks(payload: {
    trusted_pack_fingerprint: string;
  }): Promise<CooperateStatusResponse> {
    return apiPost<CooperateStatusResponse>("/api/cooperate/remote/confirm-packs", payload);
  },

  async leaveRemoteCooperateRoom(): Promise<CooperateStatusResponse> {
    return apiPost<CooperateStatusResponse>("/api/cooperate/remote/leave", {});
  },

  async stopCooperate(): Promise<CooperateStatusResponse> {
    return apiPost<CooperateStatusResponse>("/api/cooperate/stop", {});
  },

  // Unified Packs (`ark-pack-v1`)
  async fetchPacks(params?: {
    mode?: string;
    kind?: string;
    tag?: string;
    exclude_kinds?: string[];
  }): Promise<PackListResponse> {
    const q = new URLSearchParams();
    if (params?.mode) q.set("mode", params.mode);
    if (params?.kind) q.set("kind", params.kind);
    if (params?.tag) q.set("tag", params.tag);
    if (params?.exclude_kinds && params.exclude_kinds.length > 0) {
      const cleaned = params.exclude_kinds.map((k) => k.trim()).filter(Boolean);
      if (cleaned.length > 0) q.set("exclude_kinds", cleaned.join(","));
    }
    const qs = q.toString();
    return apiGet<PackListResponse>(`/api/packs${qs ? `?${qs}` : ""}`);
  },

  async resolvePacks(payload: {
    mode: string;
    pack_ids?: string[];
    manifest_paths?: string[];
    operator_ids?: string[];
    strict_modes?: boolean;
  }): Promise<MountPlanResponse> {
    return apiPost<MountPlanResponse>("/api/packs/resolve", payload);
  },

  // Mechanics Wiki (docs/mechanics)
  async fetchWikiTree(): Promise<WikiTreeResponse> {
    return apiGet<WikiTreeResponse>("/api/wiki/tree");
  },

  async fetchWikiDoc(path: string): Promise<WikiDocResponse> {
    return apiGet<WikiDocResponse>(`/api/wiki/doc?path=${encodeURIComponent(path)}`);
  },

  async searchWiki(q: string): Promise<WikiSearchResponse> {
    return apiGet<WikiSearchResponse>(`/api/wiki/search?q=${encodeURIComponent(q)}`);
  },
};

export interface AutoChessModeItem {
  mode_id: string;
  name: string;
  code: string;
  mode_type?: number;
  is_multi?: boolean;
  difficulty: number;
  max_rounds: number;
  active_bond_count: number;
  inactive_bonds: string[];
}

export interface AutoChessStagePreview {
  feature_tags: string[];
  feature_summary: string;
  counts: {
    road: number;
    fence: number;
    wall: number;
    special: number;
  };
}

export interface AutoChessStageItem {
  stage_id: string;
  name: string;
  level_id: string;
  modes: string[];
  preview?: AutoChessStagePreview | null;
}

export interface AutoChessBandItem {
  band_id: string;
  name: string;
  desc: string;
  total_hp: number;
  effect_id: string;
  skill_type: number;
  skill_cost: number;
  skill_desc: string;
  inactive_mode_ids: string[];
}

export interface AutoChessBondItem {
  bond_id: string;
  name: string;
  desc: string;
  active_count: number;
  max_layer: number;
  is_power: boolean;
  weight: number;
  no_select: boolean;
  bannable: boolean;
  power_id_list: string[];
  effect_id: string;
  chess_count: number;
}

export interface AutoChessBossItem {
  boss_id: string;
  name: string;
  enemy_id: string;
  is_hidden: boolean;
  blood_by_mode: Record<string, number>;
}

export interface AutoChessEnemyTypeItem {
  type: string;
  name: string;
  description: string;
  involve_random: boolean;
  sort_id: number;
}

export interface AutoChessOperatorSkillItem {
  skill_index: number;
  skill_id: string;
  name: string;
}

export interface AutoChessOperatorModuleItem {
  equip_id: string;
  name: string;
  type_icon: string;
  type_label: string;
}

export interface AutoChessDiyCandidateItem {
  char_id: string;
  name: string;
  profession: string;
  is_system_custom: boolean;
  is_custom_unit?: boolean;
  pack_id?: string;
  requires?: string[];
  avatar_asset_key?: string;
  avatar_url?: string;
  bond_ids: string[];
  skills: AutoChessOperatorSkillItem[];
  modules: AutoChessOperatorModuleItem[];
  default_skill_index: number;
  default_uni_equip_id: string;
  custom_garrison_desc?: string;
  custom_golden_garrison_desc?: string;
}

export interface AutoChessPresetOperatorItem {
  chess_id: string;
  identifier: number;
  char_id: string;
  name: string;
  chess_level: number;
  bond_ids: string[];
  default_skill_index: number;
  default_uni_equip_id: string;
  skills: AutoChessOperatorSkillItem[];
  modules: AutoChessOperatorModuleItem[];
}

export interface AutoChessDiySelection {
  tier: 5 | 6;
  char_id: string;
  skill_index: number;
  current_equip: string;
  potential_rank?: number;
}

export interface AutoChessBanPlanResponse {
  ok: boolean;
  mode_id: string;
  seed: number;
  has_random_ban?: boolean;
  group_a: string[];
  group_b: string[];
  chosen_group: number;
  banned_core: string[];
  banned_sub: string[];
  mode_inactive: string[];
  banned_bonds: string[];
  active_bonds: string[];
}

export interface AutoChessPresetItem {
  id: string;
  name: string;
  description: string;
  mode_id: string;
  stage_id: string;
  band_id: string;
  sandbox_overrides: Record<string, unknown>;
  rule_overrides: Record<string, unknown>[];
  client_overrides: Record<string, unknown>;
}

export interface AutoChessVersionItem {
  version_id: string;
  client_version_id?: string;
  label: string;
  season_name: string;
  enroll_id: string | null;
  sort_id: number;
  is_latest: boolean;
}

export interface AutoChessRoundDifficultyEntry {
  hp: number;
  atk: number;
  aspd: number;
  mspd: number;
}

export interface AutoChessRoundWaveSlotInfo {
  is_boss: boolean;
  slots: number;
  total_template_units: number;
  fixed_groups: number;
  default_score?: number;
  avg_slot_score?: number;
}

export interface AutoChessCatalogResponse {
  ok: boolean;
  version_id: string;
  versions: AutoChessVersionItem[];
  counts: Record<string, number>;
  modes: AutoChessModeItem[];
  stages: AutoChessStageItem[];
  bands: AutoChessBandItem[];
  bonds: AutoChessBondItem[];
  bosses: AutoChessBossItem[];
  enemy_types: AutoChessEnemyTypeItem[];
  diy_limits: Record<string, number>;
  diy_candidates: AutoChessDiyCandidateItem[];
  preset_operators: AutoChessPresetOperatorItem[];
  default_balance?: Record<string, unknown>;
  default_round_gold?: number[];
  default_difficulty_curve?: Record<string, AutoChessRoundDifficultyEntry>;
  default_round_wave_slots?: Record<string, AutoChessRoundWaveSlotInfo>;
  presets: AutoChessPresetItem[];
}

export interface AutoChessLaunchRequest {
  version_id?: string | null;
  mode_id: string;
  stage_id: string;
  band_id: string;
  boss_id?: string | null;
  hidden_boss_id?: string | null;
  enemy_types?: string[] | null;
  seed?: number;
  nick_name?: string;
  nick_names?: string[];
  player_count?: number;
  host_lan?: boolean;
  dedicated_only?: boolean;
  lan_port?: number;
  lan_http_port?: number;
  default_potential_rank?: number;
  banned_bond_ids?: string[] | null;
  ban_mode?: "standard" | "custom" | "none";
  ban_seed?: number;
  ban_group_choice?: number;
  diy_selections?: AutoChessDiySelection[];
  squad_overrides?: Record<string, { skill_index?: number; current_equip?: string; potential_rank?: number }>;
  sandbox_overrides?: Record<string, unknown>;
  rule_overrides?: Record<string, unknown>[];
  client_overrides?: Record<string, unknown>;
  pack_ids?: string[];
  ep_rules?: { scope?: "enemies" | "all" | "allies" | "none" };
  dry_run?: boolean;
}

export interface AutoChessPlayerStatusItem {
  index: number;
  wire_index: number;
  uid: string;
  nick_name: string;
  online: boolean;
  loading_ready: boolean;
  ready: boolean;
  alive: boolean;
  hp: number;
  max_hp: number;
  gold: number;
  shop_level: number;
  deployed: number;
  max_deploy: number;
  hand: number;
  win_streak: number;
  active_bonds: { bond_id: string; count: number; layer: number }[];
}

export interface AutoChessLanInfo {
  enabled: boolean;
  dedicated_only: boolean;
  advertise_host: string;
  room_address?: string | null;
  tcp_address: string;
  tcp_port: number;
  http_port: number | null;
  join_url: string | null;
  status_url: string | null;
  player_count: number;
  online_count: number;
  loading_ready_count: number;
}

export interface RemotePackSummary {
  id: string;
  name: string;
  version?: string;
  description?: string;
  kind?: string;
  origin?: "explicit" | "implicit_unit" | "dependency" | string;
}

export interface PackTrustChallenge {
  roomAddress: string;
  packFingerprint: string;
  packSummaries: RemotePackSummary[];
  isMidLobbyChange?: boolean;
  hasCustomMap?: boolean;
}

export type AutoChessRemotePackSummary = RemotePackSummary;

export interface AutoChessRemoteRoomConfig {
  version_id?: string;
  mode_id?: string;
  stage_id?: string;
  boss_id?: string | null;
  hidden_boss_id?: string | null;
  enemy_types?: string[];
  seed?: number;
  default_potential_rank?: number;
  ban_mode?: "standard" | "custom" | "none";
  ban_seed?: number;
  ban_group_choice?: number;
  banned_bond_ids?: string[];
  pack_ids?: string[];
  pack_summaries?: AutoChessRemotePackSummary[];
  sandbox_overrides?: Record<string, unknown>;
  ep_rules?: { scope?: "enemies" | "all" | "allies" | "none" };
}

export interface AutoChessLobbyMemberItem {
  index: number;
  wire_index: number;
  uid: string;
  nick_name: string;
  band_id: string;
  diy_count?: number;
  diy_selections?: AutoChessDiySelection[];
  squad_overrides?: Record<string, { skill_index?: number; current_equip?: string; potential_rank?: number }>;
  is_host: boolean;
  remote_ip: string;
  joined_at: number;
}

export interface AutoChessLobbyInfo {
  ok: boolean;
  phase: string;
  advertise_host: string;
  http_port: number | null;
  room_address?: string | null;
  join_url: string | null;
  status_url: string | null;
  mode_id: string;
  stage_id: string;
  room_config?: AutoChessRemoteRoomConfig;
  max_players: number;
  member_count: number;
  include_host_seat: boolean;
  members: AutoChessLobbyMemberItem[];
}

export interface AutoChessRemoteInspectResponse {
  ok: boolean;
  base_url: string;
  room_address: string;
  phase: string;
  room_config: AutoChessRemoteRoomConfig;
  mode_id: string;
  stage_id: string;
  version_id: string | null;
  members: AutoChessLobbyMemberItem[];
  max_players: number;
  pack_summaries: AutoChessRemotePackSummary[];
  requires_pack_trust: boolean;
  pack_fingerprint: string;
  diy_candidates_overlay?: AutoChessDiyCandidateItem[] | null;
}

export interface AutoChessRemoteClientState {
  state: "waiting" | "awaiting_pack_trust" | "syncing" | "launching" | "playing" | "error";
  base_url: string;
  room_address: string;
  uid: string;
  wire_index: number;
  nick_name: string;
  band_id: string;
  diy_selections?: AutoChessDiySelection[];
  squad_overrides?: Record<string, { skill_index?: number; current_equip?: string; potential_rank?: number }>;
  tcp_address: string | null;
  synced_packs: AutoChessRemotePackSummary[];
  synced_asset_count: number;
  requires_pack_trust?: boolean;
  pack_fingerprint?: string;
  room_config: AutoChessRemoteRoomConfig;
  members: AutoChessLobbyMemberItem[];
  max_players: number;
  error: string | null;
}

export type AutoChessRemoteStatus = AutoChessRemoteClientState;

export interface AutoChessStatusResponse {
  ok: boolean;
  phase?: "idle" | "lobby" | "remote_lobby" | "running";
  running: boolean;
  pid: number | null;
  exit_code: number | null;
  server_address: string | null;
  lobby?: AutoChessLobbyInfo | null;
  lan?: AutoChessLanInfo | null;
  remote?: AutoChessRemoteClientState | null;
  meta: Record<string, unknown>;
  match: {
    version_id?: string;
    state: string;
    round: number;
    max_rounds: number;
    mode_id: string;
    stage_id: string;
    boss_id: string | null;
    player_count?: number;
    online_count?: number;
    loading_ready_count?: number;
    players?: AutoChessPlayerStatusItem[];
    player: {
      hp: number;
      max_hp: number;
      gold: number;
      shop_level: number;
      deployed: number;
      max_deploy: number;
      hand: number;
      win_streak: number;
      active_bonds: { bond_id: string; count: number; layer: number }[];
    } | null;
    boss_lockstep: {
      boss_id: string;
      cur_hp: number;
      max_hp: number;
      team_hp?: number;
      frame_seq: number;
      boss_dead: boolean;
    } | null;
  } | null;
  audit_tail: { ts: number; dir: string; msg_id: number; state: string; round: number; summary: string }[];
  error?: string;
}

export interface WikiDocMeta {
  path: string;
  title: string;
  excerpt: string;
  size: number;
}

export interface WikiCategoryGroup {
  key: string;
  label: string;
  docs: WikiDocMeta[];
}

export interface WikiTreeResponse {
  ok: boolean;
  total: number;
  categories: WikiCategoryGroup[];
}

export interface WikiHeadingItem {
  level: number;
  text: string;
  id: string;
}

export interface WikiDocResponse {
  ok: boolean;
  path: string;
  title: string;
  category: string;
  category_label: string;
  content: string;
  headings: WikiHeadingItem[];
}

export interface WikiSearchHit {
  path: string;
  title: string;
  category_label: string;
  snippet: string;
  title_hit: boolean;
}

export interface WikiSearchResponse {
  ok: boolean;
  query: string;
  results: WikiSearchHit[];
}

export interface PackDependencyRef {
  target: string;
  optional?: boolean;
  reason?: string;
}

export interface PackSummaryItem {
  id: string;
  schema: string;
  version: string;
  name: string;
  description: string;
  kind: string;
  tags: string[];
  modes: string[];
  requires: PackDependencyRef[];
  conflicts: string[];
  overrides: string[];
  provides: string[];
  priority: number;
  source_format: string;
  source_path: string | null;
  contribution_keys: string[];
  extensions: Record<string, unknown>;
}

export interface PackListResponse {
  ok: boolean;
  packs: PackSummaryItem[];
  load_errors: { path: string; error: string }[];
}

export interface ResolutionDiagnosticItem {
  severity: "error" | "warning";
  code: string;
  message: string;
  pack_ids: string[];
}

export interface MountPlanResponse {
  ok: boolean;
  mode: string;
  plan_hash: string;
  root_pack_ids: string[];
  pack_ids: string[];
  auto_dependency_ids: string[];
  implicit_unit_pack_ids?: string[];
  packs: PackSummaryItem[];
  dependency_edges: Record<string, string[]>;
  provided_capabilities: Record<string, string[]>;
  warnings: ResolutionDiagnosticItem[];
  errors: ResolutionDiagnosticItem[];
}

// Dual-Player Co-op (双人协作) types
export interface CooperateStageItem {
  stage_id: string;
  code: string;
  name: string;
  level_id: string;
  zone_name?: string;
  has_challenge?: boolean;
}

export interface CooperateSquadEntry {
  id: string;
  name?: string;
  skill_index?: number;
  skill_level?: number;
  module_id?: string | null;
  module_level?: number;
  potential_rank?: number;
  favor_battle_phase?: number;
  level?: number;
  phase?: number;
  skin_id?: string;
  is_custom?: boolean;
  manifest_path?: string | null;
}

export interface CooperateRoomCustomOperator {
  id: string;
  name: string;
  profession?: string;
  rarity?: number;
  is_custom: true;
  pack_id?: string;
  skills?: Array<{ index: number; id?: string; name?: string }>;
  avatar_url?: string | null;
}

export interface CooperateCatalogResponse {
  ok: boolean;
  featured_stages: CooperateStageItem[];
  projects: SavedProjectSummary[];
  packs: PackSummaryItem[];
  default_p1_operators: string[];
  default_p2_operators: string[];
  lan_ip: string;
  default_tcp_port: number;
  default_http_port: number;
}

export interface CooperateStagesSearchResponse {
  ok: boolean;
  total: number;
  stages: CooperateStageItem[];
}

export interface CooperateMemberInfo {
  uid: string;
  side: number;
  nick_name: string;
  is_host: boolean;
  ready: boolean;
  online: boolean;
  operators: CooperateSquadEntry[];
}

export interface CooperateRoomConfig {
  stage_source: "official" | "project";
  stage_id: string;
  stage_code?: string;
  stage_name?: string;
  project_name?: string | null;
  challenge: boolean;
  seed: number;
  shared_cost: boolean;
  shared_deploy_limit: boolean;
  character_limit?: number | null;
  pack_ids: string[];
  pack_summaries?: AutoChessRemotePackSummary[];
  room_custom_operators?: CooperateRoomCustomOperator[];
}

export interface CooperateServerTelemetry {
  address?: string;
  stage_id?: string;
  connected_uids?: string[];
  ready_uids?: string[];
  started?: boolean;
  ended?: boolean;
  step_index?: number;
  total_ops_relayed?: number;
  checks_total?: number;
  checks_matched?: number;
  checks_mismatched?: number;
  last_check?: Record<string, unknown> | null;
}

export interface CooperatePackTrustPending {
  room_address: string;
  pack_fingerprint: string;
  pack_summaries: AutoChessRemotePackSummary[];
  message?: string;
}

export interface CooperateStatusResponse {
  ok: boolean;
  phase: "idle" | "lobby" | "remote_lobby" | "running";
  role: "host" | "join" | null;
  running: boolean;
  error?: string | null;
  room_config?: CooperateRoomConfig | null;
  lobby?: {
    http_url?: string;
    join_address?: string;
    tcp_address?: string;
    started?: boolean;
    members?: CooperateMemberInfo[];
  } | null;
  remote?: {
    room_address?: string;
    uid?: string;
    side?: number;
    nick_name?: string;
    connected?: boolean;
    started?: boolean;
    pack_trust_pending?: CooperatePackTrustPending | null;
    members?: CooperateMemberInfo[];
    room_config?: CooperateRoomConfig | null;
    last_error?: string | null;
  } | null;
  server?: CooperateServerTelemetry | null;
  players?: Record<string, { alive?: boolean; slot?: string }> | null;
}

export interface CooperateRemoteInspectResponse {
  ok: boolean;
  room_address: string;
  started: boolean;
  members: CooperateMemberInfo[];
  room_config: CooperateRoomConfig;
  requires_pack_trust: boolean;
  pack_fingerprint: string;
  pack_summaries: AutoChessRemotePackSummary[];
  has_custom_map?: boolean;
  room_custom_operators?: CooperateRoomCustomOperator[];
}

export interface CooperateLobbyRequest {
  stage_source: "official" | "project" | "editor";
  stage_id?: string;
  project_name?: string | null;
  project?: Record<string, unknown> | null;
  project_custom_manifests?: string[];
  ep_rules?: Record<string, unknown> | null;
  challenge?: boolean;
  seed?: number;
  shared_cost?: boolean;
  shared_deploy_limit?: boolean;
  character_limit?: number | null;
  pack_ids?: string[];
  operators?: CooperateSquadEntry[];
  nick_name?: string;
  http_port?: number;
  tcp_port?: number;
  advertise_host?: string;
}

export interface CooperateRemoteJoinRequest {
  address: string;
  nick_name?: string;
  operators?: CooperateSquadEntry[];
  ready?: boolean;
  trust_remote_packs?: boolean;
  trusted_pack_fingerprint?: string;
}

export interface CooperateRemoteUpdateRequest {
  nick_name?: string;
  operators?: CooperateSquadEntry[];
  ready?: boolean;
}
