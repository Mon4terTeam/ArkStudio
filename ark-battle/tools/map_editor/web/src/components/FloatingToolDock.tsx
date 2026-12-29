import React from "react";
import {
  Ban,
  Box,
  Cpu,
  Droplets,
  Eraser,
  Eye,
  EyeOff,
  Footprints,
  Grid3X3,
  Highlighter,
  MousePointer2,
  PaintBucket,
  Paintbrush,
  Pencil,
  Plane,
  Sparkles,
  Sun,
} from "lucide-react";
import { ROUTE_PALETTE } from "../engine/labels";
import { useProjectStore } from "../store/projectStore";
import { useSessionStore } from "../store/sessionStore";
import { useWorkspaceStore, type EditorTool } from "../store/workspaceStore";

interface ToolDef {
  id: EditorTool;
  label: string;
  shortcut?: string;
  icon: React.ReactNode;
}

const LAYER1_TOOLS: ToolDef[] = [
  { id: "select", label: "选格", shortcut: "V", icon: <MousePointer2 className="w-3.5 h-3.5" /> },
  { id: "paint_base", label: "地形", icon: <Grid3X3 className="w-3.5 h-3.5" /> },
  { id: "paint_surface", label: "花纹", icon: <PaintBucket className="w-3.5 h-3.5" /> },
  { id: "paint_brush", label: "砖块", icon: <Paintbrush className="w-3.5 h-3.5" /> },
  { id: "paint_water", label: "水面", icon: <Droplets className="w-3.5 h-3.5" /> },
  { id: "place_prop", label: "摆件", icon: <Box className="w-3.5 h-3.5" /> },
  { id: "place_light", label: "光源", icon: <Sun className="w-3.5 h-3.5" /> },
  { id: "erase", label: "擦除", icon: <Eraser className="w-3.5 h-3.5" /> },
];

const LAYER2_TOOLS: ToolDef[] = [
  { id: "select", label: "选格", shortcut: "V", icon: <MousePointer2 className="w-3.5 h-3.5" /> },
  { id: "env_config", label: "全局", icon: <Eye className="w-3.5 h-3.5" /> },
  { id: "paint_func_tile", label: "功能格", icon: <Sparkles className="w-3.5 h-3.5" /> },
  { id: "place_trap", label: "装置", icon: <Cpu className="w-3.5 h-3.5" /> },
  { id: "paint_region", label: "涂区", icon: <Highlighter className="w-3.5 h-3.5" /> },
  { id: "erase_region", label: "擦区", icon: <Eraser className="w-3.5 h-3.5" /> },
];

const LAYER4_TOOLS: ToolDef[] = [
  { id: "select", label: "选择", shortcut: "V", icon: <MousePointer2 className="w-3.5 h-3.5" /> },
  { id: "forbid_tile", label: "禁部署格", icon: <Ban className="w-3.5 h-3.5" /> },
];

export const FloatingToolDock: React.FC<{ onFinishDraw: () => void }> = ({ onFinishDraw }) => {
  const activeLayer = useWorkspaceStore((s) => s.activeLayer);
  const activeTool = useWorkspaceStore((s) => s.activeTool);
  const setActiveTool = useWorkspaceStore((s) => s.setActiveTool);
  const activeRouteIsExtra = useWorkspaceStore((s) => s.activeRouteIsExtra);
  const activeRouteIndex = useWorkspaceStore((s) => s.activeRouteIndex);
  const routeDrawing = useWorkspaceStore((s) => s.routeDrawing);
  const startRouteDrawing = useWorkspaceStore((s) => s.startRouteDrawing);
  const updateRouteDrawing = useWorkspaceStore((s) => s.updateRouteDrawing);
  const cancelRouteDrawing = useWorkspaceStore((s) => s.cancelRouteDrawing);
  const pickingRouteFor = useWorkspaceStore((s) => s.pickingRouteFor);
  const setPickingRouteFor = useWorkspaceStore((s) => s.setPickingRouteFor);
  const showRoutesOutsideLayer3 = useWorkspaceStore((s) => s.showRoutesOutsideLayer3);
  const toggleShowRoutesOutsideLayer3 = useWorkspaceStore((s) => s.toggleShowRoutesOutsideLayer3);
  const project = useProjectStore((s) => s.project);
  const showToast = useSessionStore((s) => s.showToast);

  const hasAnyRoute = (project?.routes?.length || 0) + (project?.extra_routes?.length || 0) > 0;
  const activeRouteColor = ROUTE_PALETTE[(activeRouteIndex + (activeRouteIsExtra ? 4 : 0)) % ROUTE_PALETTE.length];

  const handlePopDrawnPoint = () => {
    updateRouteDrawing((cur) => {
      if (cur.checkpoints.length > 0) {
        return { ...cur, checkpoints: cur.checkpoints.slice(0, -1) };
      }
      if (cur.start) {
        return { ...cur, start: null };
      }
      return cur;
    });
  };

  return (
    <>
      <div className="absolute top-3 left-1/2 -translate-x-1/2 z-20 flex items-center gap-1 px-1.5 py-1 rounded-xl bg-[#0e141f]/90 backdrop-blur-md border border-[#324769]/80 shadow-2xl max-w-[calc(100%-160px)] overflow-x-auto">
        {activeLayer === 3 ? (
          <>
            <button
              type="button"
              onClick={() => {
                cancelRouteDrawing();
                setActiveTool("select");
              }}
              className={`h-7 px-2.5 rounded-lg text-[11.5px] font-medium flex items-center gap-1.5 whitespace-nowrap cursor-pointer transition-colors ${
                !routeDrawing
                  ? "bg-sky-500/20 text-sky-100 ring-1 ring-sky-400/60"
                  : "text-slate-300 hover:text-white hover:bg-white/5"
              }`}
            >
              <MousePointer2 className="w-3.5 h-3.5" />
              <span>选择 / 拖拽</span>
              <span className="text-[9.5px] px-1 rounded bg-black/35 text-slate-400 font-mono">V</span>
            </button>

            <button
              type="button"
              onClick={() => startRouteDrawing()}
              className={`h-7 px-2.5 rounded-lg text-[11.5px] font-medium flex items-center gap-1.5 whitespace-nowrap cursor-pointer transition-colors ${
                routeDrawing
                  ? "bg-rose-500/25 text-rose-100 ring-1 ring-rose-400/70"
                  : "text-slate-300 hover:text-white hover:bg-white/5"
              }`}
            >
              <Pencil className="w-3.5 h-3.5" />
              <span>绘制路线</span>
              <span className="text-[9.5px] px-1 rounded bg-black/35 text-slate-400 font-mono">R</span>
            </button>

            {routeDrawing ? (
              <>
                <div className="w-px h-4 bg-[#26354d] mx-0.5 shrink-0" />
                <button
                  type="button"
                  onClick={() => updateRouteDrawing((c) => ({ ...c, motionMode: 0 }))}
                  className={`h-7 px-2 rounded-lg text-[11px] font-medium flex items-center gap-1 whitespace-nowrap cursor-pointer ${
                    routeDrawing.motionMode === 0
                      ? "bg-sky-500/20 text-sky-200 ring-1 ring-sky-400/50"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <Footprints className="w-3 h-3" />
                  地面
                </button>
                <button
                  type="button"
                  onClick={() => updateRouteDrawing((c) => ({ ...c, motionMode: 1 }))}
                  className={`h-7 px-2 rounded-lg text-[11px] font-medium flex items-center gap-1 whitespace-nowrap cursor-pointer ${
                    routeDrawing.motionMode === 1
                      ? "bg-sky-500/20 text-sky-200 ring-1 ring-sky-400/50"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <Plane className="w-3 h-3" />
                  飞行
                </button>
                {!routeDrawing.bindToAction && (
                  <>
                    <div className="w-px h-4 bg-[#26354d] mx-0.5 shrink-0" />
                    <button
                      type="button"
                      onClick={() => updateRouteDrawing((c) => ({ ...c, isExtra: false }))}
                      className={`h-7 px-2 rounded-lg text-[11px] font-medium whitespace-nowrap cursor-pointer ${
                        !routeDrawing.isExtra
                          ? "bg-sky-500/20 text-sky-200 ring-1 ring-sky-400/50"
                          : "text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      主路线
                    </button>
                    <button
                      type="button"
                      onClick={() => updateRouteDrawing((c) => ({ ...c, isExtra: true }))}
                      className={`h-7 px-2 rounded-lg text-[11px] font-medium whitespace-nowrap cursor-pointer ${
                        routeDrawing.isExtra
                          ? "bg-purple-500/25 text-purple-200 ring-1 ring-purple-400/50"
                          : "text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      分支路线
                    </button>
                  </>
                )}
              </>
            ) : (
              hasAnyRoute && (
                <>
                  <div className="w-px h-4 bg-[#26354d] mx-0.5 shrink-0" />
                  <span className="px-2 text-[11px] text-slate-400 whitespace-nowrap flex items-center gap-1.5">
                    <span className="w-2 h-2 rounded-full shrink-0" style={{ backgroundColor: activeRouteColor }} />
                    <span className="text-slate-200 font-medium">
                      {activeRouteIsExtra ? `支#${activeRouteIndex + 1}` : `主#${activeRouteIndex + 1}`}
                    </span>
                  </span>
                </>
              )
            )}
          </>
        ) : (
          <>
            {(activeLayer === 1 ? LAYER1_TOOLS : activeLayer === 2 ? LAYER2_TOOLS : LAYER4_TOOLS).map((t) => {
              const active = activeTool === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setActiveTool(t.id)}
                  className={`h-7 px-2.5 rounded-lg text-[11.5px] font-medium flex items-center gap-1.5 whitespace-nowrap cursor-pointer transition-colors ${
                    active
                      ? activeLayer === 2
                        ? "bg-amber-500/20 text-amber-100 ring-1 ring-amber-400/60"
                        : activeLayer === 4
                        ? "bg-rose-500/25 text-rose-100 ring-1 ring-rose-400/60"
                        : "bg-sky-500/20 text-sky-100 ring-1 ring-sky-400/60"
                      : "text-slate-300 hover:text-white hover:bg-white/5"
                  }`}
                >
                  {t.icon}
                  <span>{t.label}</span>
                  {t.shortcut && (
                    <span className="text-[9.5px] px-1 rounded bg-black/35 text-slate-400 font-mono">
                      {t.shortcut}
                    </span>
                  )}
                </button>
              );
            })}

            {hasAnyRoute && (
              <>
                <div className="w-px h-4 bg-[#26354d] mx-0.5 shrink-0" />
                <button
                  type="button"
                  onClick={toggleShowRoutesOutsideLayer3}
                  title="在当前层显示或隐藏参考路线"
                  className={`h-7 px-2 rounded-lg text-[11px] font-medium flex items-center gap-1 whitespace-nowrap cursor-pointer transition-colors ${
                    showRoutesOutsideLayer3
                      ? "bg-sky-500/20 text-sky-200 ring-1 ring-sky-400/50"
                      : "text-slate-400 hover:text-slate-200 hover:bg-white/5"
                  }`}
                >
                  {showRoutesOutsideLayer3 ? <Eye className="w-3.5 h-3.5" /> : <EyeOff className="w-3.5 h-3.5" />}
                  <span>路线</span>
                </button>
              </>
            )}
          </>
        )}
      </div>

      {/* Contextual Action Banner: Route Drawing or Route Picking */}
      {routeDrawing && (
        <div className="absolute top-[54px] left-1/2 -translate-x-1/2 z-20 flex items-center gap-2.5 px-3 py-1.5 rounded-lg bg-[#180f1a]/95 backdrop-blur-md border border-rose-500/55 shadow-xl text-[11.5px] text-rose-100 whitespace-nowrap">
          <span className="w-2 h-2 rounded-full bg-rose-500 animate-pulse shrink-0" />
          <span>
            {!routeDrawing.start
              ? `点击设起点（${routeDrawing.isExtra ? "分支" : "主"} · ${routeDrawing.motionMode === 1 ? "飞行" : "地面"}）`
              : `已设起点 + ${routeDrawing.checkpoints.length} 路点 · 点蓝门或双击完成 · 右键撤销`}
          </span>
          <button
            type="button"
            onClick={handlePopDrawnPoint}
            disabled={!routeDrawing.start}
            className="px-2 py-0.5 rounded bg-[#1d2638] hover:bg-[#27334a] disabled:opacity-40 text-[11px] text-slate-200 cursor-pointer"
          >
            撤销
          </button>
          <button
            type="button"
            onClick={() => {
              if (!routeDrawing.start) {
                showToast("请先点击格子设置起点", "warn");
                return;
              }
              onFinishDraw();
            }}
            className="px-2 py-0.5 rounded bg-sky-600 hover:bg-sky-500 text-[11px] font-medium text-white cursor-pointer"
          >
            完成
          </button>
          <button
            type="button"
            onClick={cancelRouteDrawing}
            className="px-2 py-0.5 rounded bg-[#1d2638] hover:bg-[#27334a] text-[11px] text-slate-300 cursor-pointer"
          >
            取消
          </button>
        </div>
      )}

      {!routeDrawing && pickingRouteFor && (
        <div className="absolute top-[54px] left-1/2 -translate-x-1/2 z-20 flex items-center gap-2.5 px-3 py-1.5 rounded-lg bg-[#0d1929]/95 backdrop-blur-md border border-sky-400/65 shadow-xl text-[11.5px] text-sky-100 whitespace-nowrap">
          <span className="w-2 h-2 rounded-full bg-sky-400 animate-pulse shrink-0" />
          <span>点击画布上任意路线即可绑定</span>
          <button
            type="button"
            onClick={() => setPickingRouteFor(null)}
            className="px-2 py-0.5 rounded bg-[#1d293e] hover:bg-[#283854] text-[11px] text-slate-200 cursor-pointer"
          >
            取消
          </button>
        </div>
      )}
    </>
  );
};
