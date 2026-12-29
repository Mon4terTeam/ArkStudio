import React, { useEffect, useState } from "react";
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
import { useCatalogStore } from "./store/catalogStore";
import { useProjectStore } from "./store/projectStore";
import { useSessionStore } from "./store/sessionStore";
import { useWorkspaceStore } from "./store/workspaceStore";

export const App: React.FC = () => {
  const bootstrap = useSessionStore((s) => s.bootstrap);
  const catalogLoading = useCatalogStore((s) => s.catalogLoading);
  const catalogError = useCatalogStore((s) => s.catalogError);
  const project = useProjectStore((s) => s.project);
  const editorMode = useWorkspaceStore((s) => s.editorMode);
  const setEditorMode = useWorkspaceStore((s) => s.setEditorMode);
  const viewMode = useWorkspaceStore((s) => s.viewMode);
  const toast = useSessionStore((s) => s.toast);
  const [setupReady, setSetupReady] = useState<boolean>(true);
  const [bootstrapped, setBootstrapped] = useState<boolean>(false);

  useEffect(() => {
    const wantSetup = window.location.search.includes("setup=1");
    if (wantSetup) {
      setEditorMode("setup");
    }
    void editorApi
      .getSetupStatus()
      .then((res) => {
        const ready = Boolean(res.ready);
        setSetupReady(ready);
        if (!ready && wantSetup) {
          setEditorMode("setup");
        }
      })
      .catch(() => {
        /* ignore optional setup probe error */
      });
  }, [setEditorMode]);

  useEffect(() => {
    void editorApi
      .getSetupStatus()
      .then((res) => setSetupReady(Boolean(res.ready)))
      .catch(() => {});
    if (editorMode !== "setup" && !bootstrapped) {
      setBootstrapped(true);
      void bootstrap();
    }
  }, [editorMode, bootstrapped, bootstrap]);

  // Global keyboard shortcuts (map editing shortcuts active in edit mode)
  useEffect(() => {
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
  }, []);

  if (editorMode !== "setup" && catalogLoading && !project) {
    return (
      <div className="h-screen w-screen bg-[#0c1018] text-slate-200 flex flex-col items-center justify-center gap-3">
        <Loader2 className="w-8 h-8 text-sky-400 animate-spin" />
        <div className="text-sm font-medium">正在载入地图与素材…</div>
      </div>
    );
  }

  return (
    <div className="h-screen w-screen bg-[#0c1018] text-slate-200 flex flex-col overflow-hidden select-none">
      {editorMode !== "setup" && <TopBar />}

      {editorMode !== "setup" && catalogError && (
        <div className="px-4 py-1.5 bg-rose-950/90 border-b border-rose-500/50 text-rose-100 text-xs flex items-center justify-between gap-2 shrink-0">
          <span>素材/目录接口异常：{catalogError}</span>
          <button
            onClick={() => void bootstrap()}
            className="px-2 py-0.5 rounded bg-rose-800/80 hover:bg-rose-700 text-rose-50 text-[11px] cursor-pointer"
          >
            重试加载
          </button>
        </div>
      )}

      {!setupReady && editorMode !== "setup" && (
        <div className="px-4 py-1.5 bg-amber-950/80 border-b border-amber-500/40 text-amber-100 text-xs flex items-center justify-between gap-2 shrink-0">
          <span>本地运行环境尚未完全就绪（3D 预览与试玩需先完成客户端与引擎配置）。</span>
          <button
            type="button"
            onClick={() => setEditorMode("setup")}
            className="px-2.5 py-0.5 rounded bg-amber-600 hover:bg-amber-500 text-slate-950 font-semibold text-[11px] cursor-pointer"
          >
            前往环境配置
          </button>
        </div>
      )}

      {editorMode === "setup" ? (
        <SetupView />
      ) : editorMode === "play" ? (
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

      {toast && (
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
      )}
    </div>
  );
};

export default App;
