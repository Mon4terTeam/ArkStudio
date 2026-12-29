import { create } from "zustand";
import { editorApi, type PreviewJobSnapshot, type PreviewViewItem } from "../api/client";
import type { EditorProject } from "../types/project";
import { useCatalogStore } from "./catalogStore";
import { subscribeProjectMutation, useProjectStore } from "./projectStore";
import { useWorkspaceStore } from "./workspaceStore";

export type PreviewSyncTier = "clean" | "logic" | "visual" | "topology";

export interface SessionState {
  importLoading: boolean;
  activePreviewJobId: string | null;
  previewJobStage: string;
  previewJobProgress: number;
  previewUrl: string | null;
  previewViews: PreviewViewItem[];
  activePreviewViewId: string | null;
  previewError: string | null;
  previewLoading: boolean;
  warnings: string[];
  validationErrors: string[];
  lastTopologyHash: string | null;
  lastVisualHash: string | null;
  lastRenderedTopologyHash: string | null;
  lastRenderedVisualHash: string | null;
  previewSyncTier: PreviewSyncTier;
  toast: { text: string; tone: "info" | "ok" | "warn" | "err" } | null;

  showToast: (text: string, tone?: "info" | "ok" | "warn" | "err") => void;
  setActivePreviewViewId: (id: string) => void;
  resetPreviewForProjectSwitch: () => void;

  bootstrap: () => Promise<void>;
  loadProjectByName: (nameOrId: string) => Promise<void>;
  createNewProject: (payload: {
    width: number;
    height: number;
    theme_id: string;
    name: string;
    include_mechanics?: boolean;
    camera_type?: string;
    camera_view_level?: number;
    vision_mode?: string;
  }) => Promise<void>;
  importOfficialStage: (
    stageId: string,
    themeId?: string,
    name?: string
  ) => Promise<boolean>;
  saveCurrentProject: (name?: string) => Promise<void>;
  exportCurrentBundle: (name?: string) => Promise<void>;
  validateCurrentProject: () => Promise<PreviewSyncTier>;
  compileCurrentProject: () => Promise<void>;
  renderLivePreview: (forceReload?: boolean) => Promise<void>;
  cancelLivePreview: () => Promise<void>;
  restartPreviewEngine: () => Promise<void>;
}

let toastTimer: number | null = null;
let validateTimer: number | null = null;
let activePreviewPollTimer: number | null = null;

function closeActivePreviewTransport(): void {
  if (activePreviewPollTimer !== null) {
    window.clearTimeout(activePreviewPollTimer);
    activePreviewPollTimer = null;
  }
}

function classifySyncTier(
  curTopo: string,
  curVis: string,
  renderedTopo: string | null,
  renderedVis: string | null
): PreviewSyncTier {
  if (!renderedTopo || !renderedVis) return "topology";
  if (curTopo !== renderedTopo) return "topology";
  if (curVis !== renderedVis) return "visual";
  return useProjectStore.getState().dirty ? "logic" : "clean";
}

export const useSessionStore = create<SessionState>((set, get) => ({
  importLoading: false,
  activePreviewJobId: null,
  previewJobStage: "",
  previewJobProgress: 0,
  previewUrl: null,
  previewViews: [],
  activePreviewViewId: null,
  previewError: null,
  previewLoading: false,
  warnings: [],
  validationErrors: [],
  lastTopologyHash: null,
  lastVisualHash: null,
  lastRenderedTopologyHash: null,
  lastRenderedVisualHash: null,
  previewSyncTier: "clean",
  toast: null,

  showToast: (text, tone = "info") => {
    set({ toast: { text, tone } });
    if (toastTimer !== null) window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => set({ toast: null }), 3600);
  },

  setActivePreviewViewId: (id) => set({ activePreviewViewId: id }),

  resetPreviewForProjectSwitch: () => {
    const prevJobId = get().activePreviewJobId;
    closeActivePreviewTransport();
    if (validateTimer !== null) {
      window.clearTimeout(validateTimer);
      validateTimer = null;
    }
    if (prevJobId) {
      void editorApi.cancelPreviewJob(prevJobId).catch(() => {});
    }
    set({
      activePreviewJobId: null,
      previewLoading: false,
      previewJobStage: "",
      previewJobProgress: 0,
      previewUrl: null,
      previewViews: [],
      activePreviewViewId: null,
      previewError: null,
      warnings: [],
      validationErrors: [],
      lastTopologyHash: null,
      lastVisualHash: null,
      lastRenderedTopologyHash: null,
      lastRenderedVisualHash: null,
      previewSyncTier: "clean",
    });
  },

  bootstrap: async () => {
    try {
      const { themes, enemiesCatalog } =
        await useCatalogStore.getState().loadInitialCatalogs();

      let initProj: EditorProject;
      try {
        initProj = await editorApi.loadProject("template:skybridge");
      } catch {
        const created = await editorApi.createProject({
          width: 12,
          height: 8,
          theme_id: themes[0]?.canonical_id || "act16side",
          name: "新建关卡",
        });
        initProj = created.project;
      }

      // Seed a starter route & sample wave so Layer 3 & Timeline feel immediately alive
      if (!initProj.routes || initProj.routes.length === 0) {
        const startTile = initProj.tiles.find((t) => t.tile_key === "tile_start") || {
          row: Math.floor(initProj.height / 2),
          col: initProj.width - 2,
        };
        const endTile = initProj.tiles.find((t) => t.tile_key === "tile_end") || {
          row: Math.floor(initProj.height / 2),
          col: 1,
        };
        initProj.routes = [
          {
            motionMode: 0,
            startPosition: { row: startTile.row, col: startTile.col },
            endPosition: { row: endTile.row, col: endTile.col },
            checkpoints: [],
            allowDiagonalMove: true,
          },
        ];
      }
      if (!initProj.enemies || initProj.enemies.length === 0) {
        const defaultEnemy =
          enemiesCatalog.find((e) => e.id === "enemy_1007_slime")?.id ||
          enemiesCatalog[0]?.id ||
          "enemy_1007_slime";
        initProj.enemies = [{ id: defaultEnemy, level: 0 }];
      }
      if (!initProj.waves || initProj.waves.length === 0) {
        const eid = initProj.enemies[0]?.id || "enemy_1007_slime";
        initProj.waves = [
          {
            preDelay: 2,
            postDelay: 0,
            maxTimeWaitingForNextWave: -1,
            fragments: [
              {
                preDelay: 0,
                actions: [
                  {
                    actionType: 0,
                    key: eid,
                    count: 5,
                    preDelay: 0,
                    interval: 2.0,
                    routeIndex: 0,
                    autoPreviewRoute: true,
                    hiddenGroup: null,
                  },
                ],
              },
            ],
          },
        ];
      }

      get().resetPreviewForProjectSwitch();
      useProjectStore.getState().setProjectDirect(initProj);
      await useCatalogStore.getState().ensureThemeDetail(initProj.theme_id);
      void get().validateCurrentProject();
    } catch (err) {
      get().showToast(`资源加载失败：${(err as Error).message}`, "err");
    }
  },

  loadProjectByName: async (nameOrId) => {
    try {
      const proj = await editorApi.loadProject(nameOrId);
      get().resetPreviewForProjectSwitch();
      useProjectStore.getState().setProjectDirect(proj);
      useWorkspaceStore.getState().setModal(null);
      get().showToast(`已载入地图：${proj.name}`, "ok");
      void useCatalogStore.getState().ensureThemeDetail(proj.theme_id).catch((err: unknown) => {
        get().showToast(`主题素材加载失败：${err instanceof Error ? err.message : String(err)}`, "err");
      });
      void get().validateCurrentProject();
    } catch (err) {
      get().showToast(`载入失败：${(err as Error).message}`, "err");
    }
  },

  createNewProject: async (payload) => {
    try {
      const res = await editorApi.createProject(payload);
      get().resetPreviewForProjectSwitch();
      useProjectStore.getState().setProjectDirect(res.project);
      useWorkspaceStore.getState().setModal(null);
      get().showToast(`已创建 ${payload.width}×${payload.height} 新地图`, "ok");
      void useCatalogStore.getState().ensureThemeDetail(res.project.theme_id).catch((err: unknown) => {
        get().showToast(`主题素材加载失败：${err instanceof Error ? err.message : String(err)}`, "err");
      });
      void get().validateCurrentProject();
    } catch (err) {
      get().showToast(`创建失败：${(err as Error).message}`, "err");
    }
  },

  importOfficialStage: async (stageId, themeId, name) => {
    if (get().importLoading) return false;
    set({ importLoading: true });
    try {
      const res = await editorApi.importStage(stageId, themeId, name);
      get().resetPreviewForProjectSwitch();
      useProjectStore.getState().setProjectDirect(res.project);
      useWorkspaceStore.getState().setModal(null);
      set({ importLoading: false });
      get().showToast(`已导入官方关卡 ${res.project.name || stageId}`, "ok");
      void useCatalogStore.getState().ensureThemeDetail(res.project.theme_id).catch((err: unknown) => {
        get().showToast(`主题素材加载失败：${err instanceof Error ? err.message : String(err)}`, "err");
      });
      void get().validateCurrentProject();
      return true;
    } catch (err) {
      set({ importLoading: false });
      get().showToast(`导入失败：${(err as Error).message}`, "err");
      return false;
    }
  },

  saveCurrentProject: async (name) => {
    const proj = useProjectStore.getState().project;
    if (!proj) return;
    try {
      const targetName = name || proj.name || "untitled";
      const res = await editorApi.saveProject(targetName, proj);
      useProjectStore.getState().markClean();
      await useCatalogStore.getState().refreshProjectList();
      get().showToast(`已保存项目「${res.name}」`, "ok");
    } catch (err) {
      get().showToast(`保存失败：${(err as Error).message}`, "err");
    }
  },

  exportCurrentBundle: async (name) => {
    const proj = useProjectStore.getState().project;
    if (!proj) return;
    try {
      const targetName = name || proj.name || "custom_map";
      const res = await editorApi.exportBundle(targetName, proj);
      set({ warnings: res.warnings || [] });
      get().showToast(`已导出便携地图包（共 ${res.files.length} 个资源文件）`, "ok");
    } catch (err) {
      get().showToast(`导出失败：${(err as Error).message}`, "err");
    }
  },

  validateCurrentProject: async () => {
    const proj = useProjectStore.getState().project;
    if (!proj) return "clean";
    const epoch = useProjectStore.getState().projectEpoch;
    try {
      const res = await editorApi.validateProject(proj);
      if (useProjectStore.getState().projectEpoch !== epoch) return get().previewSyncTier;
      const tier = classifySyncTier(
        res.topology_hash,
        res.visual_hash,
        get().lastRenderedTopologyHash,
        get().lastRenderedVisualHash
      );
      set({
        warnings: res.warnings || [],
        validationErrors: res.errors || [],
        lastTopologyHash: res.topology_hash || null,
        lastVisualHash: res.visual_hash || null,
        previewSyncTier: tier,
      });
      return tier;
    } catch (err) {
      const msg = (err as Error).message || "配置校验失败";
      set({ validationErrors: [msg] });
      return get().previewSyncTier;
    }
  },

  compileCurrentProject: async () => {
    const proj = useProjectStore.getState().project;
    if (!proj) return;
    try {
      const res = await editorApi.compileProject(proj);
      const tier = classifySyncTier(
        res.topology_hash,
        res.visual_hash,
        get().lastRenderedTopologyHash,
        get().lastRenderedVisualHash
      );
      set({
        warnings: res.warnings || [],
        validationErrors: [],
        lastTopologyHash: res.topology_hash,
        lastVisualHash: res.visual_hash,
        previewSyncTier: tier,
      });
      if ((res.warnings || []).length === 0) {
        get().showToast("地图配置校验通过，未发现异常", "ok");
      } else {
        get().showToast(`校验完成，共有 ${res.warnings.length} 条提示`, "warn");
      }
    } catch (err) {
      get().showToast(`校验失败：${(err as Error).message}`, "err");
    }
  },

  cancelLivePreview: async () => {
    const jid = get().activePreviewJobId;
    closeActivePreviewTransport();
    set({
      activePreviewJobId: null,
      previewLoading: false,
      previewJobStage: "",
      previewJobProgress: 0,
    });
    if (jid) {
      try {
        await editorApi.cancelPreviewJob(jid);
        get().showToast("已取消当前预览任务", "info");
      } catch (err) {
        get().showToast(`取消预览失败：${(err as Error).message}`, "warn");
      }
    }
  },

  restartPreviewEngine: async () => {
    closeActivePreviewTransport();
    set({
      activePreviewJobId: null,
      previewLoading: false,
      previewJobStage: "",
      previewJobProgress: 0,
      previewError: null,
      lastRenderedTopologyHash: null,
      lastRenderedVisualHash: null,
    });
    try {
      await editorApi.restartPreviewEngine();
      get().showToast("渲染引擎已重置，可重新点击渲染", "ok");
    } catch (err) {
      get().showToast(`重置失败：${(err as Error).message}`, "err");
    }
  },

  renderLivePreview: async (forceReload = false) => {
    const proj = useProjectStore.getState().project;
    if (!proj) return;
    // 3-tier preview triggering: pure-logic edits validate instantaneously (<5ms) without a wasteful 3D render
    if (!forceReload && get().previewUrl && get().lastRenderedTopologyHash && get().lastRenderedVisualHash) {
      const tier = await get().validateCurrentProject();
      if (get().validationErrors.length > 0) {
        get().showToast(`校验未通过：${get().validationErrors[0]}`, "err");
        return;
      }
      if (tier === "clean" || tier === "logic") {
        get().showToast("仅修改了逻辑/波次/词条数值配置，即时校验通过（3D 画面无需重绘）", "ok");
        return;
      }
    }
    await runPreviewJob(set, get, {
      kind: "render",
      project: proj,
      force_reload: forceReload,
    });
  },
}));

// Debounced instant validation (<5ms backend) on every project edit
subscribeProjectMutation(() => {
  if (validateTimer !== null) window.clearTimeout(validateTimer);
  validateTimer = window.setTimeout(() => {
    validateTimer = null;
    void useSessionStore.getState().validateCurrentProject();
  }, 220);
});

async function runPreviewJob(
  set: (partial: Partial<SessionState>) => void,
  get: () => SessionState,
  req: {
    kind: "render";
    project: EditorProject;
    force_reload?: boolean;
  }
): Promise<void> {
  const myEpoch = useProjectStore.getState().projectEpoch;
  closeActivePreviewTransport();
  set({
    previewLoading: true,
    previewError: null,
    previewJobStage: "提交渲染任务…",
    previewJobProgress: 4,
  });

  const handleSnapshot = (snap: PreviewJobSnapshot): boolean => {
    if (useProjectStore.getState().projectEpoch !== myEpoch || get().activePreviewJobId !== snap.job_id) {
      return true;
    }
    if (snap.state === "queued" || snap.state === "running") {
      set({
        previewLoading: true,
        previewJobStage: snap.stage_label || "渲染中…",
        previewJobProgress: snap.progress ?? 10,
      });
      return false;
    }
    closeActivePreviewTransport();
    if (snap.state === "done" && (snap.png_url || (snap.views && snap.views.length > 0))) {
      const views = Array.isArray(snap.views) ? snap.views : [];
      const prevActiveId = get().activePreviewViewId;
      const nextActiveId =
        views.length > 0
          ? views.some((v) => v.id === prevActiveId)
            ? prevActiveId
            : views[0].id
          : null;
      const primaryUrl = snap.png_url || views[0]?.png_url || null;
      const elapsed = snap.total_ms ? `（${(snap.total_ms / 1000).toFixed(1)}s）` : "";
      const viewNote = views.length > 1 ? ` · 共 ${views.length} 个镜头` : "";
      set({
        previewUrl: primaryUrl,
        previewViews: views,
        activePreviewViewId: nextActiveId,
        previewError: null,
        warnings: snap.warnings || [],
        previewLoading: false,
        activePreviewJobId: null,
        previewJobStage: "",
        previewJobProgress: 100,
        lastRenderedTopologyHash: snap.topology_hash || get().lastTopologyHash,
        lastRenderedVisualHash: snap.visual_hash || get().lastVisualHash,
        previewSyncTier: "clean",
      });
      if (useWorkspaceStore.getState().viewMode === "2d") {
        useWorkspaceStore.getState().setViewMode("split");
      }
      get().showToast(`立体预览已更新${viewNote}${elapsed}`, "ok");
    } else if (snap.state === "cancelled") {
      set({
        previewLoading: false,
        activePreviewJobId: null,
        previewJobStage: "",
        previewJobProgress: 0,
      });
    } else {
      const msg = snap.error || (snap.errors && snap.errors[0]) || "渲染异常";
      set({
        previewLoading: false,
        activePreviewJobId: null,
        previewJobStage: "",
        previewJobProgress: 0,
        previewError: msg,
      });
      get().showToast(`渲染预览失败：${msg}`, "err");
    }
    return true;
  };

  const startPolling = (jobId: string) => {
    let consecutiveNetErrs = 0;
    const tick = async () => {
      if (useProjectStore.getState().projectEpoch !== myEpoch || get().activePreviewJobId !== jobId) return;
      try {
        const snap = await editorApi.getPreviewJob(jobId);
        consecutiveNetErrs = 0;
        if (!handleSnapshot(snap)) {
          activePreviewPollTimer = window.setTimeout(() => void tick(), 220);
        }
      } catch (err) {
        consecutiveNetErrs += 1;
        if (consecutiveNetErrs >= 6) {
          closeActivePreviewTransport();
          const msg = (err as Error).message || "与预览服务通信中断";
          set({
            previewLoading: false,
            activePreviewJobId: null,
            previewJobStage: "",
            previewJobProgress: 0,
            previewError: msg,
          });
          get().showToast(`预览连接失败：${msg}`, "err");
        } else {
          activePreviewPollTimer = window.setTimeout(() => void tick(), 600);
        }
      }
    };
    activePreviewPollTimer = window.setTimeout(() => void tick(), 120);
  };

  try {
    const job = await editorApi.submitPreviewJob({
      ...req,
      project_token: String(myEpoch),
    });
    if (useProjectStore.getState().projectEpoch !== myEpoch) {
      void editorApi.cancelPreviewJob(job.job_id).catch(() => {});
      return;
    }
    set({
      activePreviewJobId: job.job_id,
      previewJobStage: job.stage_label || "排队中…",
      previewJobProgress: job.progress ?? 5,
    });
    if (!handleSnapshot(job)) startPolling(job.job_id);
  } catch (err) {
    const msg = (err as Error).message || "提交渲染任务失败";
    if (useProjectStore.getState().projectEpoch === myEpoch) {
      set({
        previewLoading: false,
        activePreviewJobId: null,
        previewJobStage: "",
        previewJobProgress: 0,
        previewError: msg,
      });
      get().showToast(`渲染预览失败：${msg}`, "err");
    }
  }
}
