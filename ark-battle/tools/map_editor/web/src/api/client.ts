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

async function parseJsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = `请求失败 (${res.status})`;
    try {
      const j = await res.json();
      if (j?.error) msg = String(j.error);
    } catch {
      // non-JSON error body; preserve HTTP status message
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

async function apiGet<T>(url: string): Promise<T> {
  const res = await fetch(url, { cache: "no-store" });
  return parseJsonOrThrow<T>(res);
}

async function apiPost<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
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
};
