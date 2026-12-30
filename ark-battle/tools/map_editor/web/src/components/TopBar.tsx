import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ChevronDown,
  Columns2,
  Download,
  FilePlus2,
  FolderOpen,
  Home,
  Image as ImageIcon,
  Layers,
  Loader2,
  Map as MapIcon,
  Redo2,
  Repeat2,
  Save,
  Settings2,
  ShieldCheck,
  Sliders,
  Sparkles,
  Square,
  Swords,
  Undo2,
  Upload,
  Wrench,
} from "lucide-react";
import { usePlatformRouter } from "../shell/router";
import { useSkinStore } from "../skins/skin";
import { useProjectStore } from "../store/projectStore";
import { useSessionStore } from "../store/sessionStore";
import { useWorkspaceStore, type ViewMode } from "../store/workspaceStore";
import type { EditorLayer } from "../types/project";

export function TopBar() {
  const project = useProjectStore((s) => s.project);
  const dirty = useProjectStore((s) => s.dirty);
  const editorMode = useWorkspaceStore((s) => s.editorMode);
  const setEditorMode = useWorkspaceStore((s) => s.setEditorMode);
  const activeLayer = useWorkspaceStore((s) => s.activeLayer);
  const setActiveLayer = useWorkspaceStore((s) => s.setActiveLayer);
  const viewMode = useWorkspaceStore((s) => s.viewMode);
  const setViewMode = useWorkspaceStore((s) => s.setViewMode);
  const pastLen = useProjectStore((s) => s.past.length);
  const futureLen = useProjectStore((s) => s.future.length);
  const undo = useProjectStore((s) => s.undo);
  const redo = useProjectStore((s) => s.redo);
  const setModal = useWorkspaceStore((s) => s.setModal);
  const saveCurrentProject = useSessionStore((s) => s.saveCurrentProject);
  const exportCurrentBundle = useSessionStore((s) => s.exportCurrentBundle);
  const compileCurrentProject = useSessionStore((s) => s.compileCurrentProject);
  const renderLivePreview = useSessionStore((s) => s.renderLivePreview);
  const previewLoading = useSessionStore((s) => s.previewLoading);
  const validationErrors = useSessionStore((s) => s.validationErrors);
  const warnings = useSessionStore((s) => s.warnings);
  const setSettingsDrawerOpen = useWorkspaceStore((s) => s.setSettingsDrawerOpen);
  const mutateProject = useProjectStore((s) => s.mutateProject);
  const setSceneMode = useProjectStore((s) => s.setSceneMode);
  const resizeMap = useProjectStore((s) => s.resizeMap);

  const setSkin = useSkinStore((s) => s.setSkin);
  const navigate = usePlatformRouter((s) => s.navigate);

  const [fileOpen, setFileOpen] = useState(false);
  const [wDraft, setWDraft] = useState<string>(project ? String(project.width) : "12");
  const [hDraft, setHDraft] = useState<string>(project ? String(project.height) : "8");
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!project) return;
    setWDraft(String(project.width));
    setHDraft(String(project.height));
  }, [project?.width, project?.height]);

  const commitSize = (rawW: string, rawH: string) => {
    if (!project) return;
    const nw = parseInt(rawW, 10);
    const nh = parseInt(rawH, 10);
    const effW = Number.isNaN(nw) ? project.width : Math.max(4, Math.min(64, nw));
    const effH = Number.isNaN(nh) ? project.height : Math.max(4, Math.min(48, nh));
    setWDraft(String(effW));
    setHDraft(String(effH));
    if (effW !== project.width || effH !== project.height) {
      resizeMap(effW, effH);
    }
  };

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setFileOpen(false);
      }
    };
    window.addEventListener("mousedown", onDocClick);
    return () => window.removeEventListener("mousedown", onDocClick);
  }, []);

  const layers: {
    id: EditorLayer;
    num: string;
    label: string;
    icon: React.ReactNode;
    disabled?: boolean;
  }[] = [
    { id: 1, num: "①", label: "表现层", icon: <Layers className="w-3.5 h-3.5" /> },
    { id: 2, num: "②", label: "控制层", icon: <Sliders className="w-3.5 h-3.5" /> },
    { id: 3, num: "③", label: "敌人层", icon: <Swords className="w-3.5 h-3.5" /> },
    { id: 4, num: "④", label: "词条层", icon: <Sparkles className="w-3.5 h-3.5" /> },
  ];

  const viewModes: { id: ViewMode; label: string; icon: React.ReactNode }[] = [
    { id: "2d", label: "平面", icon: <Square className="w-3.5 h-3.5" /> },
    { id: "split", label: "分屏", icon: <Columns2 className="w-3.5 h-3.5" /> },
    { id: "3d", label: "预览", icon: <ImageIcon className="w-3.5 h-3.5" /> },
  ];

  return (
    <header className="h-12 shrink-0 bg-[#111722] border-b border-[#233044] px-3 flex items-center justify-between gap-3 z-30">
      {/* Left: Return Home + Brand + File Dropdown + Project Name */}
      <div className="flex items-center gap-2 min-w-0">
        <button
          type="button"
          onClick={() => navigate("home")}
          title="返回 ArkStudio 主页"
          className="h-8 px-2 rounded-md bg-[#162030] hover:bg-[#1f2e45] border border-[#26354d] text-slate-300 hover:text-white text-xs flex items-center gap-1 cursor-pointer shrink-0"
        >
          <Home className="w-3.5 h-3.5 text-sky-400" />
          <span className="hidden 2xl:inline">主页</span>
        </button>

        <div className="flex items-center gap-1.5 text-sky-400 font-semibold text-sm tracking-tight shrink-0">
          <MapIcon className="w-4 h-4" />
          <span className="hidden xl:inline">地图工坊</span>
        </div>

        <div className="relative" ref={menuRef}>
          <button
            onClick={() => setFileOpen((v) => !v)}
            className="h-8 px-2.5 rounded-md bg-[#182233] hover:bg-[#223048] border border-[#2a3952] text-xs font-medium text-slate-200 flex items-center gap-1.5 cursor-pointer"
          >
            <span>文件</span>
            <ChevronDown className="w-3.5 h-3.5 text-slate-400" />
          </button>

          {fileOpen && (
            <div className="absolute left-0 top-9 w-52 bg-[#141c2a] border border-[#2a3952] rounded-lg shadow-2xl py-1.5 z-50 text-xs">
              <button
                onClick={() => {
                  setFileOpen(false);
                  setModal("new");
                }}
                className="w-full px-3 py-2 text-left hover:bg-[#1f2c42] flex items-center gap-2 text-slate-200 cursor-pointer"
              >
                <FilePlus2 className="w-3.5 h-3.5 text-sky-400" />
                <span>新建自定义地图…</span>
              </button>
              <button
                onClick={() => {
                  setFileOpen(false);
                  setModal("open");
                }}
                className="w-full px-3 py-2 text-left hover:bg-[#1f2c42] flex items-center gap-2 text-slate-200 cursor-pointer"
              >
                <FolderOpen className="w-3.5 h-3.5 text-amber-400" />
                <span>打开项目 / 模板…</span>
              </button>
              <button
                onClick={() => {
                  setFileOpen(false);
                  setModal("import");
                }}
                className="w-full px-3 py-2 text-left hover:bg-[#1f2c42] flex items-center gap-2 text-slate-200 cursor-pointer"
              >
                <Upload className="w-3.5 h-3.5 text-purple-400" />
                <span>导入官方关卡…</span>
              </button>
              <div className="my-1 border-t border-[#233044]" />
              <button
                onClick={() => {
                  setFileOpen(false);
                  void saveCurrentProject();
                }}
                className="w-full px-3 py-2 text-left hover:bg-[#1f2c42] flex items-center gap-2 text-slate-200 cursor-pointer"
              >
                <Save className="w-3.5 h-3.5 text-emerald-400" />
                <span>保存当前项目</span>
              </button>
              <button
                onClick={() => {
                  setFileOpen(false);
                  void compileCurrentProject();
                }}
                className="w-full px-3 py-2 text-left hover:bg-[#1f2c42] flex items-center gap-2 text-slate-200 cursor-pointer"
              >
                <ShieldCheck className="w-3.5 h-3.5 text-cyan-400" />
                <span>校验地图配置</span>
              </button>
              <button
                onClick={() => {
                  setFileOpen(false);
                  void exportCurrentBundle();
                }}
                className="w-full px-3 py-2 text-left hover:bg-[#1f2c42] flex items-center gap-2 text-slate-200 cursor-pointer"
              >
                <Download className="w-3.5 h-3.5 text-sky-400" />
                <span>导出独立地图包</span>
              </button>
              <div className="my-1 border-t border-[#233044]" />
              <button
                onClick={() => {
                  setFileOpen(false);
                  setEditorMode("edit");
                  setSkin("tactical");
                }}
                className="w-full px-3 py-2 text-left hover:bg-[#1f2c42] flex items-center gap-2 text-slate-200 cursor-pointer"
              >
                <Repeat2 className="w-3.5 h-3.5 text-amber-400" />
                <span>切换到新版界面</span>
              </button>
            </div>
          )}
        </div>

        {project && (
          <div className="flex items-center gap-1.5 min-w-0">
            <input
              value={project.name}
              onChange={(e) =>
                mutateProject((d) => {
                  d.name = e.target.value;
                }, false)
              }
              className="hidden md:block bg-transparent hover:bg-[#182233] focus:bg-[#182233] border border-transparent focus:border-sky-500/60 rounded px-2 py-1 text-xs font-medium text-slate-200 w-32 truncate outline-none"
              title="地图名称"
            />
            <div
              className="flex items-center px-1 py-0.5 rounded bg-[#182233] border border-[#26344a] focus-within:border-sky-500/70 text-[11px] text-slate-300 shrink-0 tabular-nums"
              title="地图尺寸（宽 × 高）"
            >
              <input
                type="text"
                inputMode="numeric"
                aria-label="地图宽度"
                value={wDraft}
                onChange={(e) => setWDraft(e.target.value.replace(/[^\d]/g, "").slice(0, 2))}
                onFocus={(e) => e.currentTarget.select()}
                onBlur={() => commitSize(wDraft, hDraft)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.currentTarget.blur();
                  } else if (e.key === "Escape") {
                    setWDraft(String(project.width));
                    e.currentTarget.blur();
                  } else if (e.key === "ArrowUp") {
                    e.preventDefault();
                    commitSize(String((parseInt(wDraft, 10) || project.width) + 1), hDraft);
                  } else if (e.key === "ArrowDown") {
                    e.preventDefault();
                    commitSize(String((parseInt(wDraft, 10) || project.width) - 1), hDraft);
                  }
                }}
                className="w-7 text-center bg-transparent hover:bg-[#213049] focus:bg-[#0d131f] rounded text-slate-200 outline-none"
              />
              <span className="text-slate-500 px-0.5 select-none">×</span>
              <input
                type="text"
                inputMode="numeric"
                aria-label="地图高度"
                value={hDraft}
                onChange={(e) => setHDraft(e.target.value.replace(/[^\d]/g, "").slice(0, 2))}
                onFocus={(e) => e.currentTarget.select()}
                onBlur={() => commitSize(wDraft, hDraft)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.currentTarget.blur();
                  } else if (e.key === "Escape") {
                    setHDraft(String(project.height));
                    e.currentTarget.blur();
                  } else if (e.key === "ArrowUp") {
                    e.preventDefault();
                    commitSize(wDraft, String((parseInt(hDraft, 10) || project.height) + 1));
                  } else if (e.key === "ArrowDown") {
                    e.preventDefault();
                    commitSize(wDraft, String((parseInt(hDraft, 10) || project.height) - 1));
                  }
                }}
                className="w-7 text-center bg-transparent hover:bg-[#213049] focus:bg-[#0d131f] rounded text-slate-200 outline-none"
              />
            </div>
            {project.scene_name && (
              <button
                type="button"
                onClick={() => setSceneMode(project.scene_mode === "native" ? "custom" : "native")}
                className={`h-6 px-2 rounded border text-[11px] font-medium shrink-0 cursor-pointer transition-colors ${
                  project.scene_mode === "native"
                    ? "bg-emerald-500/15 border-emerald-400/45 text-emerald-200 hover:bg-emerald-500/25"
                    : "bg-amber-500/15 border-amber-400/45 text-amber-200 hover:bg-amber-500/25"
                }`}
                title={
                  project.scene_mode === "native"
                    ? `原版官方场景（${project.scene_name}）：修改敌人/波次/词条始终保持原版画质；修改地形/光照将自动切为自定义渲染。点击可手动切换。`
                    : `自定义渲染模式（已覆盖官方场景）：点击可切回原版官方场景（${project.scene_name}）。`
                }
              >
                {project.scene_mode === "native" ? "原版场景" : "自定义渲染"}
              </button>
            )}
            {dirty && <span className="w-1.5 h-1.5 rounded-full bg-amber-400 shrink-0" title="未保存" />}
          </div>
        )}
      </div>

      {/* Center: 4-Layer Tabs (edit mode) or Play Prep Mode Indicator */}
      {editorMode === "edit" ? (
        <nav className="flex items-center bg-[#0c111b] border border-[#233044] rounded-lg p-0.5 gap-0.5 shrink-0">
          {layers.map((ly) => {
            const isActive = activeLayer === ly.id;
            return (
              <button
                key={ly.id}
                disabled={ly.disabled}
                onClick={() => setActiveLayer(ly.id)}
                title={ly.disabled ? "暂未开放" : `切换到${ly.label}`}
                className={`h-8 px-3 rounded-md text-xs font-medium flex items-center gap-1.5 transition-colors ${
                  ly.disabled
                    ? "text-slate-600 cursor-not-allowed"
                    : isActive
                    ? "bg-sky-600 text-white shadow-sm cursor-pointer"
                    : "text-slate-300 hover:text-white hover:bg-[#182233] cursor-pointer"
                }`}
              >
                <span>{ly.num}</span>
                {ly.icon}
                <span>{ly.label}</span>
              </button>
            );
          })}
        </nav>
      ) : editorMode === "setup" ? (
        <div className="hidden md:flex items-center gap-2 px-3 py-1 rounded-full bg-sky-500/12 border border-sky-500/35 text-xs text-sky-200 font-medium">
          <Wrench className="w-3.5 h-3.5 text-sky-400" />
          <span>环境配置与自检</span>
        </div>
      ) : (
        <div className="hidden md:flex items-center gap-2 px-3 py-1 rounded-full bg-emerald-500/12 border border-emerald-500/35 text-xs text-emerald-200 font-medium">
          <Swords className="w-3.5 h-3.5 text-emerald-400" />
          <span>全屏出战整备模式</span>
        </div>
      )}

      {/* Right: Undo/Redo + View Mode + Render / Play Prep Mode Toggle */}
      <div className="flex items-center gap-1.5 shrink-0">
        {editorMode === "edit" && (
          <>
            <div className="flex items-center bg-[#0c111b] border border-[#233044] rounded-md p-0.5">
              <button
                onClick={undo}
                disabled={pastLen === 0}
                title="撤销 (Ctrl+Z)"
                className="h-7 w-7 flex items-center justify-center rounded hover:bg-[#1b2638] disabled:opacity-35 text-slate-200 cursor-pointer disabled:cursor-default"
              >
                <Undo2 className="w-3.5 h-3.5" />
              </button>
              <button
                onClick={redo}
                disabled={futureLen === 0}
                title="重做 (Ctrl+Shift+Z)"
                className="h-7 w-7 flex items-center justify-center rounded hover:bg-[#1b2638] disabled:opacity-35 text-slate-200 cursor-pointer disabled:cursor-default"
              >
                <Redo2 className="w-3.5 h-3.5" />
              </button>
            </div>

            <div className="hidden sm:flex items-center bg-[#0c111b] border border-[#233044] rounded-md p-0.5">
              {viewModes.map((vm) => (
                <button
                  key={vm.id}
                  onClick={() => setViewMode(vm.id)}
                  className={`h-7 px-2 rounded text-[11px] font-medium flex items-center gap-1 cursor-pointer ${
                    viewMode === vm.id
                      ? "bg-[#22324c] text-sky-300"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {vm.icon}
                  <span>{vm.label}</span>
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={() => setSettingsDrawerOpen(true)}
              disabled={!project}
              title="关卡设置与配置校验"
              className="h-8 px-2.5 rounded-md bg-[#182233] hover:bg-[#223048] disabled:opacity-50 border border-[#2a3952] text-slate-200 text-xs font-medium flex items-center gap-1.5 cursor-pointer"
            >
              <Settings2 className="w-3.5 h-3.5 text-slate-300" />
              <span className="hidden lg:inline">设置</span>
              {validationErrors.length > 0 ? (
                <span className="px-1 rounded-full bg-rose-500 text-white text-[10px] font-bold leading-4">
                  {validationErrors.length}
                </span>
              ) : warnings.length > 0 ? (
                <span className="px-1 rounded-full bg-amber-500 text-slate-950 text-[10px] font-bold leading-4">
                  {warnings.length}
                </span>
              ) : null}
            </button>

            <button
              onClick={() => void renderLivePreview(false)}
              disabled={!project}
              className="h-8 px-3 rounded-md bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
            >
              {previewLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <ImageIcon className="w-3.5 h-3.5" />}
              <span>渲染预览</span>
            </button>
          </>
        )}

        {editorMode === "edit" && (
          <button
            type="button"
            onClick={() => setSkin("tactical")}
            title="切换到新版界面，未保存的修改会保留"
            className="hidden 2xl:flex h-8 px-2.5 rounded-md border bg-[#182233] hover:bg-[#223048] border-[#2a3952] text-slate-200 text-xs font-medium items-center gap-1.5 cursor-pointer"
          >
            <Repeat2 className="w-3.5 h-3.5" />
            <span>新版界面</span>
          </button>
        )}

        <button
          type="button"
          onClick={() => navigate("setup")}
          title="运行环境检测与初始化配置"
          className="h-8 px-2.5 rounded-md border text-xs font-medium flex items-center gap-1.5 cursor-pointer bg-[#182233] hover:bg-[#223048] border-[#2a3952] text-slate-200"
        >
          <Wrench className="w-3.5 h-3.5" />
          <span className="hidden xl:inline">环境配置</span>
        </button>

        {editorMode === "play" ? (
          <button
            onClick={() => setEditorMode("edit")}
            className="h-8 px-3 rounded-md bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>返回地图编辑</span>
          </button>
        ) : (
          <button
            onClick={() => setEditorMode("play")}
            disabled={!project}
            className="h-8 px-3 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
          >
            <Swords className="w-3.5 h-3.5" />
            <span>出战整备</span>
          </button>
        )}
      </div>
    </header>
  );
}
