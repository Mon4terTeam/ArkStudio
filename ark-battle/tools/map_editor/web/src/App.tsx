import React, { Suspense, lazy, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { editorApi } from "./api/client";
import { BottomWaveDrawer } from "./components/BottomWaveDrawer";
import { LeftSidebar } from "./components/LeftSidebar";
import { LevelSettingsDrawer } from "./components/LevelSettingsDrawer";
import { PlayPrepView } from "./components/PlayPrepView";
import { ProjectModals } from "./components/ProjectModals";
import { PreviewViewport, RightInspector } from "./components/RightInspector";
import { SetupView } from "./components/SetupView";
import { TacticalCanvas } from "./components/TacticalCanvas";
import { TopBar } from "./components/TopBar";
import { HomePage } from "./pages/HomePage";
import { ModesPage } from "./pages/ModesPage";
import { RosterPage } from "./pages/RosterPage";
import { WikiPage } from "./pages/WikiPage";
import { PlatformHeader } from "./shell/PlatformHeader";
import { usePlatformRouter } from "./shell/router";
import { useSkinStore } from "./skins/skin";
import { useCatalogStore } from "./store/catalogStore";
import { useProjectStore } from "./store/projectStore";
import { useSessionStore } from "./store/sessionStore";
import { useWorkspaceStore } from "./store/workspaceStore";

const TacticalSkin = lazy(() => import("./skins/tactical/App"));

export const App: React.FC = () => {
  const section = usePlatformRouter((s) => s.section);
  const navigate = usePlatformRouter((s) => s.navigate);
  const syncFromHash = usePlatformRouter((s) => s.syncFromHash);
  const pendingProjectName = usePlatformRouter((s) => s.pendingProjectName);
  const clearPendingProject = usePlatformRouter((s) => s.clearPendingProject);
  const pendingImportStageId = usePlatformRouter((s) => s.pendingImportStageId);
  const clearPendingImportStage = usePlatformRouter((s) => s.clearPendingImportStage);

  const bootstrap = useSessionStore((s) => s.bootstrap);
  const loadProjectByName = useSessionStore((s) => s.loadProjectByName);
  const importOfficialStage = useSessionStore((s) => s.importOfficialStage);
  const catalogLoading = useCatalogStore((s) => s.catalogLoading);
  const catalogError = useCatalogStore((s) => s.catalogError);
  const project = useProjectStore((s) => s.project);
  const editorMode = useWorkspaceStore((s) => s.editorMode);
  const setEditorMode = useWorkspaceStore((s) => s.setEditorMode);
  const inMapWorkshop = section === "map";
  const tacticalSkin = useSkinStore((s) => s.skin === "tactical");
  const tactical = inMapWorkshop && tacticalSkin && editorMode === "edit";
  const viewMode = useWorkspaceStore((s) => s.viewMode);
  const toast = useSessionStore((s) => s.toast);
  const [setupReady, setSetupReady] = useState<boolean>(true);
  const [setupChecked, setSetupChecked] = useState<boolean>(false);
  const [bootstrapped, setBootstrapped] = useState<boolean>(false);

  // Sync top-level router with browser hash navigation
  useEffect(() => {
    const onHash = () => syncFromHash();
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [syncFromHash]);

  // Probe environment readiness on mount & when returning from setup
  useEffect(() => {
    void editorApi
      .getSetupStatus()
      .then((res) => {
        setSetupReady(Boolean(res.ready));
        setSetupChecked(true);
      })
      .catch(() => {
        /* ignore optional setup probe error */
      });
  }, [section]);

  const effectiveSetupReady = !setupChecked || setupReady;

  // Lazily bootstrap Map Editor catalogs & project only when entering Map Workshop
  useEffect(() => {
    if (!inMapWorkshop) return;
    if (editorMode !== "edit" && editorMode !== "play") {
      setEditorMode("edit");
    }
    if (!bootstrapped) {
      setBootstrapped(true);
      void bootstrap();
    }
  }, [inMapWorkshop, editorMode, setEditorMode, bootstrapped, bootstrap]);

  // Open a specific recent map project chosen from the Home / Co-op page once editor is bootstrapped
  useEffect(() => {
    if (!inMapWorkshop || !pendingProjectName || !bootstrapped || catalogLoading) return;
    const target = pendingProjectName;
    clearPendingProject();
    setEditorMode("edit");
    void loadProjectByName(target);
  }, [inMapWorkshop, pendingProjectName, bootstrapped, catalogLoading, clearPendingProject, loadProjectByName, setEditorMode]);

  // Import an official stage into Map Editor when launched from Co-op ("在地图编辑器中微调")
  useEffect(() => {
    if (!inMapWorkshop || !pendingImportStageId || !bootstrapped || catalogLoading) return;
    const targetStageId = pendingImportStageId;
    clearPendingImportStage();
    setEditorMode("edit");
    void importOfficialStage(targetStageId);
  }, [inMapWorkshop, pendingImportStageId, bootstrapped, catalogLoading, clearPendingImportStage, importOfficialStage, setEditorMode]);

  // Global keyboard shortcuts (map editing shortcuts active in classic map edit mode)
  useEffect(() => {
    if (!inMapWorkshop || tactical) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const inInput =
        target &&
        (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT");
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        void useSessionStore.getState().saveCurrentProject();
      } else if (
        useWorkspaceStore.getState().editorMode === "edit" &&
        !inInput &&
        (e.ctrlKey || e.metaKey) &&
        e.key.toLowerCase() === "z" &&
        !e.shiftKey
      ) {
        e.preventDefault();
        useProjectStore.getState().undo();
      } else if (
        useWorkspaceStore.getState().editorMode === "edit" &&
        !inInput &&
        (e.ctrlKey || e.metaKey) &&
        (e.key.toLowerCase() === "y" || (e.key.toLowerCase() === "z" && e.shiftKey))
      ) {
        e.preventDefault();
        useProjectStore.getState().redo();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [inMapWorkshop, tactical]);

  const toastNode = toast ? (
    <div
      className={`fixed bottom-12 right-5 z-50 px-3.5 py-2 rounded-lg border text-xs shadow-xl backdrop-blur-sm transition-all ${
        toast.tone === "ok"
          ? "bg-emerald-950/90 border-emerald-500/50 text-emerald-100"
          : toast.tone === "warn"
            ? "bg-amber-950/90 border-amber-500/40 text-amber-100"
            : toast.tone === "err"
              ? "bg-rose-950/90 border-rose-500/50 text-rose-100"
              : "bg-slate-900/95 border-sky-500/40 text-slate-100"
      }`}
    >
      {toast.text}
    </div>
  ) : null;

  // Non-Map Platform Sections (Home / Modes / Roster / Wiki / Setup)
  if (!inMapWorkshop) {
    return (
      <div className="h-screen w-screen bg-[#0b0f18] text-slate-200 flex flex-col overflow-hidden select-none">
        <PlatformHeader setupReady={effectiveSetupReady} />
        {section === "home" ? (
          <HomePage setupReady={effectiveSetupReady} />
        ) : section === "modes" ? (
          <ModesPage />
        ) : section === "roster" ? (
          <RosterPage />
        ) : section === "wiki" ? (
          <WikiPage />
        ) : (
          <SetupView
            onReadyChange={(r) => {
              setSetupReady(r);
              setSetupChecked(true);
            }}
          />
        )}
        {toastNode}
      </div>
    );
  }

  // Map Workshop loading gate
  if (catalogLoading && !project) {
    return (
      <div className="h-screen w-screen bg-[#0c1018] text-slate-200 flex flex-col items-center justify-center gap-3">
        <Loader2 className="w-8 h-8 text-sky-400 animate-spin" />
        <div className="text-sm font-medium">正在载入地图与素材…</div>
        <button
          type="button"
          onClick={() => navigate("home")}
          className="mt-1 px-3 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs text-slate-300 cursor-pointer"
        >
          返回 ArkStudio 主页
        </button>
      </div>
    );
  }

  // Map Workshop — Tactical Skin (untouched, isolated inside skins/tactical/)
  if (tactical) {
    return (
      <>
        <Suspense fallback={null}>
          <TacticalSkin />
        </Suspense>
        <button
          type="button"
          onClick={() => navigate("home")}
          title="返回 ArkStudio 主页"
          className="fixed bottom-0 left-0 z-40 h-14 w-[60px] bg-[#232527]/95 border-t border-r border-[#3a3c3f] text-[#a5a9ac] hover:bg-[#3a3c3f] hover:text-white text-xs flex flex-col items-center justify-center gap-1 cursor-pointer"
        >
          <img
            src={`${import.meta.env.BASE_URL}arkstudio-icon.png`}
            alt="ArkStudio"
            className="w-5 h-5 rounded"
          />
          <span>主页</span>
        </button>
        <div className="text-slate-200">
          <ProjectModals />
        </div>
      </>
    );
  }

  // Map Workshop — Classic Editor & Play Prep
  return (
    <div className="h-screen w-screen bg-[#0c1018] text-slate-200 flex flex-col overflow-hidden select-none">
      <TopBar />

      {catalogError && (
        <div className="px-4 py-1.5 bg-rose-950/90 border-b border-rose-500/50 text-rose-100 text-xs flex items-center justify-between gap-2 shrink-0">
          <span>资源加载失败：{catalogError}</span>
          <button
            onClick={() => void bootstrap()}
            className="px-2 py-0.5 rounded bg-rose-800/80 hover:bg-rose-700 text-rose-50 text-[11px] cursor-pointer"
          >
            重试加载
          </button>
        </div>
      )}

      {!effectiveSetupReady && (
        <div className="px-4 py-1.5 bg-amber-950/80 border-b border-amber-500/40 text-amber-100 text-xs flex items-center justify-between gap-2 shrink-0">
          <span>环境尚未配置完成，3D 预览与试玩需先完成配置。</span>
          <button
            type="button"
            onClick={() => navigate("setup")}
            className="px-2.5 py-0.5 rounded bg-amber-600 hover:bg-amber-500 text-slate-950 font-semibold text-[11px] cursor-pointer"
          >
            前往环境配置
          </button>
        </div>
      )}

      {editorMode === "play" ? (
        <PlayPrepView />
      ) : (
        <div className="flex-1 flex min-h-0 overflow-hidden">
          <LeftSidebar />

          <main className="flex-1 flex flex-col min-w-0 min-h-0 overflow-hidden">
            {viewMode === "3d" ? <PreviewViewport full /> : <TacticalCanvas />}
            <BottomWaveDrawer />
          </main>

          <RightInspector />
        </div>
      )}

      <LevelSettingsDrawer />
      <ProjectModals />
      {toastNode}
    </div>
  );
};

export default App;
