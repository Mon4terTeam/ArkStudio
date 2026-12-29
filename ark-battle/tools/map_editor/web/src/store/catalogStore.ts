import { create } from "zustand";
import { editorApi } from "../api/client";
import type {
  AffixCatalogResponse,
  EnemyCatalogItem,
  EnemyDetailResponse,
  SavedProjectSummary,
  StageCatalogItem,
  StarterTemplateSummary,
  SurfacePatternItem,
  ThemeDetail,
  ThemeSummary,
  TileCatalogItem,
  TrapCatalogItem,
  WaterCatalogItem,
} from "../types/catalog";
import type { OperatorCatalogEntry } from "../types/squad";

export interface CatalogState {
  catalogLoading: boolean;
  catalogError: string | null;
  affixCatalog: AffixCatalogResponse | null;
  affixCatalogLoading: boolean;
  affixCatalogError: string | null;
  themes: ThemeSummary[];
  themeDetails: Record<string, ThemeDetail>;
  surfaces: SurfacePatternItem[];
  waters: WaterCatalogItem[];
  tilesCatalog: TileCatalogItem[];
  trapsCatalog: TrapCatalogItem[];
  enemiesCatalog: EnemyCatalogItem[];
  enemyDetails: Record<string, EnemyDetailResponse>;
  enemyDetailLoading: Record<string, boolean>;
  enemyDetailErrors: Record<string, string | null>;
  operatorsCatalog: OperatorCatalogEntry[];
  stagesCatalog: StageCatalogItem[];
  stagesLoading: boolean;
  stagesError: string | null;
  moods: Record<string, Record<string, unknown>>;
  shadowProfiles: Record<string, Record<string, unknown>>;
  savedProjects: SavedProjectSummary[];
  templates: StarterTemplateSummary[];

  loadInitialCatalogs: () => Promise<{
    themes: ThemeSummary[];
    enemiesCatalog: EnemyCatalogItem[];
    operatorsCatalog: OperatorCatalogEntry[];
  }>;
  refreshAffixCatalog: () => Promise<AffixCatalogResponse>;
  ensureStagesCatalog: (force?: boolean) => Promise<void>;
  ensureThemeDetail: (themeId: string) => Promise<ThemeDetail | null>;
  fetchEnemyDetail: (enemyId: string, level?: number, force?: boolean) => Promise<EnemyDetailResponse>;
  refreshProjectList: () => Promise<void>;
}

const enemyDetailInFlight = new Map<string, Promise<EnemyDetailResponse>>();

export function enemyDetailCacheKey(enemyId: string, level = 0): string {
  return `${enemyId}@${level}`;
}

export const useCatalogStore = create<CatalogState>((set, get) => ({
  catalogLoading: true,
  catalogError: null,
  affixCatalog: null,
  affixCatalogLoading: false,
  affixCatalogError: null,
  themes: [],
  themeDetails: {},
  surfaces: [],
  waters: [],
  tilesCatalog: [],
  trapsCatalog: [],
  enemiesCatalog: [],
  enemyDetails: {},
  enemyDetailLoading: {},
  enemyDetailErrors: {},
  operatorsCatalog: [],
  stagesCatalog: [],
  stagesLoading: false,
  stagesError: null,
  moods: {},
  shadowProfiles: {},
  savedProjects: [],
  templates: [],

  loadInitialCatalogs: async () => {
    set({ catalogLoading: true, catalogError: null, affixCatalogLoading: true, affixCatalogError: null });
    try {
      const corePromise = Promise.all([
        editorApi.fetchThemes(),
        editorApi.fetchPresets(),
        editorApi.fetchSurfaces(),
        editorApi.fetchTiles(),
        editorApi.fetchTraps(),
        editorApi.fetchEnemies(),
        editorApi.fetchOperators(),
        editorApi.listProjects(),
      ]);
      const affixPromise = editorApi.fetchAffixCatalog().then(
        (data) => ({ ok: true as const, data }),
        (err: unknown) => ({
          ok: false as const,
          error: err instanceof Error ? err.message : String(err),
        })
      );

      const [
        [
          themes,
          presets,
          surfaces,
          tilesCatalog,
          trapsCatalog,
          enemiesCatalog,
          operatorsResp,
          projList,
        ],
        affixRes,
      ] = await Promise.all([corePromise, affixPromise]);

      const waters: WaterCatalogItem[] = (presets.waters || []).map((w, i) => ({
        ...w,
        water_key: w.water_key || `${w.canonical_theme_id}:${w.water_id}`,
        index: w.index ?? i,
      }));
      const operatorsCatalog = operatorsResp.operators || [
        ...(operatorsResp.custom || []),
        ...(operatorsResp.official || []),
      ];

      set({
        themes,
        moods: presets.moods || {},
        shadowProfiles: presets.shadow_profiles || {},
        waters,
        surfaces,
        tilesCatalog,
        trapsCatalog,
        enemiesCatalog,
        operatorsCatalog,
        savedProjects: projList.projects || [],
        templates: projList.templates || [],
        affixCatalog: affixRes.ok ? affixRes.data : null,
        affixCatalogLoading: false,
        affixCatalogError: affixRes.ok ? null : affixRes.error,
        catalogLoading: false,
        catalogError: affixRes.ok ? null : `词条目录加载失败：${affixRes.error}`,
      });
      return { themes, enemiesCatalog, operatorsCatalog };
    } catch (err) {
      const msg = (err as Error).message || "素材库加载失败";
      set({ catalogLoading: false, affixCatalogLoading: false, catalogError: msg });
      throw err;
    }
  },

  refreshAffixCatalog: async () => {
    set({ affixCatalogLoading: true, affixCatalogError: null });
    try {
      const data = await editorApi.fetchAffixCatalog();
      set((s) => ({
        affixCatalog: data,
        affixCatalogLoading: false,
        affixCatalogError: null,
        catalogError: s.catalogError?.startsWith("词条目录加载失败：") ? null : s.catalogError,
      }));
      return data;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      set({
        affixCatalogLoading: false,
        affixCatalogError: msg,
        catalogError: `词条目录加载失败：${msg}`,
      });
      throw err;
    }
  },

  ensureStagesCatalog: async (force = false) => {
    if ((!force && get().stagesCatalog.length > 0) || get().stagesLoading) return;
    set({ stagesLoading: true, stagesError: null });
    try {
      const list = await editorApi.fetchStages();
      set({ stagesCatalog: list, stagesLoading: false, stagesError: null });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      set({
        stagesLoading: false,
        stagesError: msg,
        catalogError: `官方关卡列表加载失败：${msg}`,
      });
      throw err;
    }
  },

  ensureThemeDetail: async (themeId) => {
    if (!themeId) return null;
    const existing = get().themeDetails[themeId];
    if (existing) return existing;
    const detail = await editorApi.fetchThemeDetail(themeId);
    set((s) => ({
      themeDetails: { ...s.themeDetails, [themeId]: detail },
    }));
    return detail;
  },

  fetchEnemyDetail: async (enemyId, level = 0, force = false) => {
    const cleanId = enemyId.trim();
    const safeLevel = Math.max(0, Math.floor(level || 0));
    const cacheKey = enemyDetailCacheKey(cleanId, safeLevel);
    if (!force) {
      const cached = get().enemyDetails[cacheKey];
      if (cached) return cached;
      const pending = enemyDetailInFlight.get(cacheKey);
      if (pending) return pending;
    }

    set((s) => ({
      enemyDetailLoading: { ...s.enemyDetailLoading, [cacheKey]: true },
      enemyDetailErrors: { ...s.enemyDetailErrors, [cacheKey]: null },
    }));

    const req = editorApi
      .fetchEnemyDetail(cleanId, safeLevel)
      .then((detail) => {
        set((s) => ({
          enemyDetails: { ...s.enemyDetails, [cacheKey]: detail },
          enemyDetailLoading: { ...s.enemyDetailLoading, [cacheKey]: false },
          enemyDetailErrors: { ...s.enemyDetailErrors, [cacheKey]: null },
        }));
        return detail;
      })
      .catch((err: unknown) => {
        const msg = err instanceof Error ? err.message : String(err);
        set((s) => ({
          enemyDetailLoading: { ...s.enemyDetailLoading, [cacheKey]: false },
          enemyDetailErrors: { ...s.enemyDetailErrors, [cacheKey]: msg },
        }));
        throw err;
      })
      .finally(() => {
        if (enemyDetailInFlight.get(cacheKey) === req) {
          enemyDetailInFlight.delete(cacheKey);
        }
      });

    enemyDetailInFlight.set(cacheKey, req);
    return req;
  },

  refreshProjectList: async () => {
    const list = await editorApi.listProjects();
    set({ savedProjects: list.projects || [], templates: list.templates || [] });
  },
}));
