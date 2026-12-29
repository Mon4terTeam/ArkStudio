import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  Box,
  Camera,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Download,
  Droplets,
  Eye,
  EyeOff,
  Footprints,
  Image as ImageIcon,
  Layers,
  Loader2,
  MapPin,
  Maximize2,
  MoreHorizontal,
  Plane,
  Plus,
  RefreshCw,
  Route as RouteIcon,
  Search,
  Shield,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Trash2,
  X,
} from "lucide-react";
import { brushThumbUrl, propThumbUrl, surfaceThumbUrl, tileThumbUrl } from "../api/client";
import type { TileCatalogItem } from "../types/catalog";
import { defaultSlotForTile, tileInRegion } from "../engine/coords";
import {
  CHECKPOINT_TYPE_OPTIONS,
  DIRECTION_LABELS,
  ROUTE_PALETTE,
  SURFACE_SLOT_LABEL,
  formatBuildableLabel,
  formatHeightLabel,
  formatPassableLabel,
  formatThemeDisplayName,
  getCheckpointTypeLabel,
  getWaitCheckpointTimeLabel,
  isPositionalCheckpoint,
  isWaitCheckpoint,
} from "../engine/labels";
import { buildVisualStops, deleteVisualStopInPlace, formatWaitBadge } from "../engine/routeStops";
import { useCatalogStore } from "../store/catalogStore";
import { useProjectStore } from "../store/projectStore";
import { useSessionStore } from "../store/sessionStore";
import { useWorkspaceStore } from "../store/workspaceStore";
import { CHECKPOINT_TYPE, type EditorTile, type RouteModel } from "../types/project";
import { ActionInspector } from "./ActionInspector";
import { AffixInspector } from "./AffixInspector";
import { EnemyInspector } from "./EnemyInspector";
import { TileSkinWidget } from "./TileSkinWidget";

const TILE_CAT_FILTERS = ["全部", "基础地形", "增益与环境", "位移与机关", "水体与流沙", "生态与特殊", "活动机制"];

const TileTypeCombobox: React.FC<{
  value: string;
  catalog: TileCatalogItem[];
  onChange: (nextKey: string) => void;
}> = ({ value, catalog, onChange }) => {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [cat, setCat] = useState("全部");
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    inputRef.current?.focus();
    const onDocDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDocDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const current = useMemo(() => catalog.find((t) => t.tile_key === value), [catalog, value]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return catalog.filter((t) => {
      if (cat !== "全部" && t.category !== cat) return false;
      if (!q) return true;
      return (
        t.name.toLowerCase().includes(q) ||
        t.tile_key.toLowerCase().includes(q) ||
        (t.description || "").toLowerCase().includes(q)
      );
    });
  }, [catalog, query, cat]);

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => {
          setOpen((v) => !v);
          setQuery("");
        }}
        className="w-full px-2 py-1.5 rounded bg-[#0e141f] hover:bg-[#131b2b] border border-[#26354d] text-xs text-slate-100 flex items-center justify-between gap-2 cursor-pointer"
      >
        <div className="flex items-center gap-2 min-w-0">
          <img
            src={current?.thumb_url || tileThumbUrl(value)}
            alt=""
            className="w-5 h-5 rounded object-contain bg-[#090d14] shrink-0"
          />
          <span className="truncate">{current?.name || value}</span>
        </div>
        <ChevronDown className={`w-3.5 h-3.5 text-slate-400 shrink-0 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

      {open && (
        <div className="absolute left-0 right-0 mt-1 z-40 rounded-lg bg-[#101724] border border-[#2f4260] shadow-2xl overflow-hidden">
          <div className="p-2 border-b border-[#1f2b3f] space-y-1.5">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2 top-2" />
              <input
                ref={inputRef}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索地块名称或效果…"
                className="w-full pl-7 pr-6 py-1 rounded bg-[#0a0f18] border border-[#26354d] text-xs text-slate-100 outline-none focus:border-sky-500"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => setQuery("")}
                  className="absolute right-1.5 top-1.5 text-slate-400 hover:text-white cursor-pointer"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
            <div className="flex flex-wrap gap-1">
              {TILE_CAT_FILTERS.map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => setCat(c)}
                  className={`px-1.5 py-0.5 rounded text-[10px] cursor-pointer ${
                    cat === c
                      ? "bg-sky-600 text-white"
                      : "bg-[#172133] text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {c}
                </button>
              ))}
            </div>
          </div>

          <div className="max-h-56 overflow-y-auto divide-y divide-[#1a2436]">
            {filtered.length === 0 ? (
              <div className="py-4 text-center text-[11px] text-slate-500">未找到匹配地块</div>
            ) : (
              filtered.map((it) => {
                const active = it.tile_key === value;
                return (
                  <button
                    key={it.tile_key}
                    type="button"
                    onClick={() => {
                      onChange(it.tile_key);
                      setOpen(false);
                    }}
                    className={`w-full px-2 py-1.5 text-left flex items-center gap-2 cursor-pointer ${
                      active ? "bg-sky-500/20 text-sky-200" : "hover:bg-[#182235] text-slate-200"
                    }`}
                  >
                    <img
                      src={it.thumb_url || tileThumbUrl(it.tile_key)}
                      alt=""
                      loading="lazy"
                      className="w-6 h-6 rounded object-contain bg-[#090d14] border border-[#25334a] shrink-0"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-1">
                        <span className="text-xs font-medium truncate">{it.name}</span>
                        <span className="text-[9px] text-slate-500 shrink-0">{it.category}</span>
                      </div>
                      {it.description && (
                        <div className="text-[10px] text-slate-400 truncate">{it.description}</div>
                      )}
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export const PreviewViewport: React.FC<{ full?: boolean }> = ({ full = false }) => {
  const previewUrl = useSessionStore((s) => s.previewUrl);
  const previewViews = useSessionStore((s) => s.previewViews);
  const activePreviewViewId = useSessionStore((s) => s.activePreviewViewId);
  const setActivePreviewViewId = useSessionStore((s) => s.setActivePreviewViewId);
  const previewError = useSessionStore((s) => s.previewError);
  const previewLoading = useSessionStore((s) => s.previewLoading);
  const previewJobStage = useSessionStore((s) => s.previewJobStage);
  const previewJobProgress = useSessionStore((s) => s.previewJobProgress);
  const previewSyncTier = useSessionStore((s) => s.previewSyncTier);
  const renderLivePreview = useSessionStore((s) => s.renderLivePreview);
  const cancelLivePreview = useSessionStore((s) => s.cancelLivePreview);
  const restartPreviewEngine = useSessionStore((s) => s.restartPreviewEngine);
  const [imgBroken, setImgBroken] = useState(false);
  const [lightboxOpen, setLightboxOpen] = useState(false);
  const [showThumbStrip, setShowThumbStrip] = useState(false);

  const hasMultiViews = previewViews.length > 1;
  const activeViewIdx = useMemo(() => {
    if (previewViews.length === 0) return -1;
    const idx = previewViews.findIndex((v) => v.id === activePreviewViewId);
    return idx >= 0 ? idx : 0;
  }, [previewViews, activePreviewViewId]);
  const activeView = activeViewIdx >= 0 ? previewViews[activeViewIdx] : null;
  const displayUrl = activeView?.png_url || previewUrl;

  const stepView = (delta: number) => {
    if (previewViews.length <= 1) return;
    const nextIdx = (activeViewIdx + delta + previewViews.length) % previewViews.length;
    setActivePreviewViewId(previewViews[nextIdx].id);
  };

  useEffect(() => {
    setImgBroken(false);
  }, [displayUrl]);

  useEffect(() => {
    if (!lightboxOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setLightboxOpen(false);
      } else if (e.key === "ArrowLeft" && previewViews.length > 1) {
        e.preventDefault();
        const prevIdx = (activeViewIdx - 1 + previewViews.length) % previewViews.length;
        setActivePreviewViewId(previewViews[prevIdx].id);
      } else if (e.key === "ArrowRight" && previewViews.length > 1) {
        e.preventDefault();
        const nextIdx = (activeViewIdx + 1) % previewViews.length;
        setActivePreviewViewId(previewViews[nextIdx].id);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [lightboxOpen, previewViews, activeViewIdx, setActivePreviewViewId]);

  const formatViewTab = (idx: number, label: string) => `镜头 ${idx + 1} · ${label}`;

  return (
    <div className={`flex flex-col bg-[#0c1018] ${full ? "flex-1 h-full" : "border-b border-[#243044]"}`}>
      <div className="flex items-center justify-between px-3 py-2 border-b border-[#1f293b] bg-[#111722] shrink-0 gap-2">
        <div className="flex items-center gap-1.5 text-xs font-medium text-slate-200">
          <ImageIcon className="w-3.5 h-3.5 text-sky-400" />
          <span>立体画面预览</span>
          {hasMultiViews && (
            <span className="px-1.5 py-0.2 rounded bg-sky-500/20 border border-sky-500/40 text-[10px] text-sky-300 tabular-nums">
              {previewViews.length} 镜头
            </span>
          )}
          {previewUrl && !previewLoading && previewSyncTier !== "clean" && (
            <span
              title={
                previewSyncTier === "logic"
                  ? "仅逻辑/波次变动，已通过即时校验，无需 3D 重绘"
                  : previewSyncTier === "visual"
                  ? "视觉材质/装饰有改动，点击刷新将热更新 3D 画面"
                  : "地形/机制结构有改动，点击刷新将重载 3D 场景"
              }
              className={`px-1.5 py-0.2 rounded border text-[10px] ${
                previewSyncTier === "logic"
                  ? "bg-emerald-500/15 border-emerald-500/35 text-emerald-300"
                  : previewSyncTier === "visual"
                  ? "bg-amber-500/15 border-amber-500/40 text-amber-300"
                  : "bg-orange-500/15 border-orange-500/40 text-orange-300"
              }`}
            >
              {previewSyncTier === "logic"
                ? "逻辑已校验"
                : previewSyncTier === "visual"
                ? "待热更"
                : "待重载"}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            disabled={previewLoading}
            onClick={() => void renderLivePreview(false)}
            className="px-2 py-0.5 rounded bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-white text-[11px] flex items-center gap-1 cursor-pointer"
          >
            <RefreshCw className={`w-3 h-3 ${previewLoading ? "animate-spin" : ""}`} />
            刷新预览
          </button>
          {!full && displayUrl && !imgBroken && (
            <button
              type="button"
              onClick={() => setLightboxOpen(true)}
              title="放大查看高清预览"
              className="p-1 rounded bg-[#161f30] hover:bg-[#223048] border border-[#26354d] text-slate-300 hover:text-white cursor-pointer"
            >
              <Maximize2 className="w-3 h-3" />
            </button>
          )}
        </div>
      </div>

      {/* Multi-Camera Viewpoint Selector Bar */}
      {hasMultiViews && (
        <div className="px-2.5 py-1.5 border-b border-[#1c2638] bg-[#0f1520] shrink-0 space-y-1.5">
          <div className="flex items-center gap-1 overflow-x-auto">
            <Camera className="w-3.5 h-3.5 text-sky-400 shrink-0 mr-0.5" />
            <div className="flex items-center gap-1 flex-1 min-w-0 overflow-x-auto">
              {previewViews.map((v, idx) => {
                const isAct = idx === activeViewIdx;
                return (
                  <button
                    key={v.id}
                    type="button"
                    onClick={() => setActivePreviewViewId(v.id)}
                    title={`${formatViewTab(idx, v.label)}（偏移 ${v.offset.map((n) => n.toFixed(2)).join(", ")}）`}
                    className={`px-2 py-0.5 rounded text-[11px] whitespace-nowrap shrink-0 cursor-pointer transition-colors border ${
                      isAct
                        ? "bg-sky-600/25 border-sky-400/70 text-sky-200 font-medium"
                        : "bg-[#151e2e] border-[#243248] text-slate-400 hover:text-slate-200 hover:border-slate-500"
                    }`}
                  >
                    {formatViewTab(idx, v.label)}
                  </button>
                );
              })}
            </div>
            {!full && (
              <button
                type="button"
                onClick={() => setShowThumbStrip((s) => !s)}
                title={showThumbStrip ? "收起镜头缩略图条" : "展开镜头缩略图条"}
                className="px-1.5 py-0.5 rounded text-[10px] bg-[#151e2e] border border-[#243248] text-slate-400 hover:text-slate-200 shrink-0 cursor-pointer"
              >
                {showThumbStrip ? "收起缩略图" : "缩略图"}
              </button>
            )}
          </div>
          {(full || showThumbStrip) && (
            <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5">
              {previewViews.map((v, idx) => {
                const isAct = idx === activeViewIdx;
                return (
                  <button
                    key={v.id}
                    type="button"
                    onClick={() => setActivePreviewViewId(v.id)}
                    className={`relative rounded overflow-hidden border shrink-0 cursor-pointer transition-all ${
                      full ? "w-28 h-16" : "w-20 h-12"
                    } ${
                      isAct
                        ? "border-sky-400 ring-1 ring-sky-400/60"
                        : "border-[#25334a] opacity-75 hover:opacity-100"
                    }`}
                  >
                    <img
                      src={v.jpg_url || v.png_url}
                      alt={v.label}
                      className="w-full h-full object-cover bg-[#090d14]"
                    />
                    <span className="absolute left-0.5 bottom-0.5 px-1 rounded bg-black/75 text-[9px] text-slate-100 max-w-[95%] truncate">
                      镜头 {idx + 1}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}

      <div
        className={`relative flex items-center justify-center overflow-hidden bg-[#090d14] ${
          full ? "flex-1 p-4" : "h-52 p-2"
        }`}
      >
        {displayUrl && !imgBroken ? (
          <div className="relative group max-w-full max-h-full flex items-center justify-center">
            <img
              key={displayUrl}
              src={displayUrl}
              alt={activeView ? formatViewTab(activeViewIdx, activeView.label) : "立体地图预览"}
              onLoad={() => setImgBroken(false)}
              onError={() => setImgBroken(true)}
              onClick={() => {
                if (!full) setLightboxOpen(true);
              }}
              title={full ? undefined : "点击放大查看高清预览"}
              className={`max-w-full max-h-full object-contain rounded border border-[#223047] ${
                full ? "" : "cursor-zoom-in transition-transform duration-150 group-hover:border-sky-400/70"
              }`}
            />
            {hasMultiViews && (
              <>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    stepView(-1);
                  }}
                  title="上一镜头"
                  className="absolute left-1.5 top-1/2 -translate-y-1/2 w-7 h-7 rounded-full bg-[#0b1019]/80 hover:bg-sky-600/90 border border-white/15 text-slate-100 flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity cursor-pointer"
                >
                  <ChevronLeft className="w-4 h-4" />
                </button>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    stepView(1);
                  }}
                  title="下一镜头"
                  className="absolute right-1.5 top-1/2 -translate-y-1/2 w-7 h-7 rounded-full bg-[#0b1019]/80 hover:bg-sky-600/90 border border-white/15 text-slate-100 flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity cursor-pointer"
                >
                  <ChevronRight className="w-4 h-4" />
                </button>
              </>
            )}
            {!full && (
              <button
                type="button"
                onClick={() => setLightboxOpen(true)}
                className="absolute right-2 bottom-2 px-2 py-1 rounded-md bg-[#0b1019]/85 hover:bg-sky-600/90 border border-white/15 text-[10px] text-slate-100 flex items-center gap-1 opacity-85 group-hover:opacity-100 transition-opacity cursor-pointer"
                title="点击放大查看"
              >
                <Maximize2 className="w-3 h-3" />
                放大
              </button>
            )}
          </div>
        ) : previewError || imgBroken ? (
          <div className="text-center space-y-2 px-4 max-w-xs">
            <div className="flex items-center justify-center gap-1.5 text-xs text-rose-300 font-medium">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>立体预览加载失败</span>
            </div>
            {previewError && (
              <div className="text-[11px] text-slate-400 break-words line-clamp-3">{previewError}</div>
            )}
            <div className="flex items-center justify-center gap-2">
              <button
                onClick={() => {
                  setImgBroken(false);
                  void renderLivePreview(true);
                }}
                className="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-medium cursor-pointer"
              >
                重试渲染
              </button>
              <button
                onClick={() => void restartPreviewEngine()}
                className="px-2.5 py-1.5 rounded-lg bg-[#1a2438] hover:bg-[#24324d] border border-[#2d3e5e] text-slate-200 text-xs cursor-pointer"
              >
                重置引擎
              </button>
            </div>
          </div>
        ) : (
          <div className="text-center space-y-2 px-4">
            <div className="text-xs text-slate-400">尚未生成立体预览画面</div>
            <button
              onClick={() => {
                setImgBroken(false);
                void renderLivePreview(false);
              }}
              className="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-medium cursor-pointer"
            >
              立即渲染预览
            </button>
          </div>
        )}
        {previewLoading && (
          <div className="absolute inset-0 bg-[#090d14]/82 backdrop-blur-[2px] flex flex-col items-center justify-center gap-2 px-6">
            <div className="flex items-center gap-2 text-xs text-sky-300 font-medium">
              <Loader2 className="w-4 h-4 animate-spin shrink-0" />
              <span>{previewJobStage || "正在生成画面…"}</span>
            </div>
            <div className="w-48 h-1.5 rounded-full bg-[#1a2436] overflow-hidden">
              <div
                className="h-full bg-sky-400 transition-all duration-300"
                style={{ width: `${Math.max(6, Math.min(100, previewJobProgress || 10))}%` }}
              />
            </div>
            <button
              type="button"
              onClick={() => void cancelLivePreview()}
              className="px-2.5 py-0.5 rounded bg-[#182234] hover:bg-rose-500/25 border border-[#2c3b57] hover:border-rose-400/50 text-[11px] text-slate-300 hover:text-rose-200 cursor-pointer"
            >
              取消
            </button>
          </div>
        )}
      </div>

      {/* Fullscreen Lightbox Modal when clicking split preview thumbnail */}
      {lightboxOpen && displayUrl && (
        <div
          className="fixed inset-0 z-50 bg-black/85 backdrop-blur-sm flex flex-col p-4 sm:p-6"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setLightboxOpen(false);
          }}
        >
          <div className="flex items-center justify-between gap-3 pb-3 max-w-6xl w-full mx-auto flex-wrap">
            <div className="flex items-center gap-2 text-sm font-semibold text-white">
              <ImageIcon className="w-4 h-4 text-sky-400" />
              <span>立体画面大图预览</span>
              {activeView && hasMultiViews && (
                <span className="text-xs font-normal text-sky-300">
                  {formatViewTab(activeViewIdx, activeView.label)}
                </span>
              )}
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={previewLoading}
                onClick={() => void renderLivePreview(false)}
                className="px-2.5 py-1 rounded-md bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-white text-xs flex items-center gap-1 cursor-pointer"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${previewLoading ? "animate-spin" : ""}`} />
                刷新预览
              </button>
              <a
                href={displayUrl}
                download={`map_preview_${activeView?.id || "view_0"}.png`}
                className="px-2.5 py-1 rounded-md bg-[#182336] hover:bg-[#23324d] border border-[#2c3e5e] text-slate-200 text-xs flex items-center gap-1"
              >
                <Download className="w-3.5 h-3.5" />
                保存图片
              </a>
              <button
                type="button"
                onClick={() => setLightboxOpen(false)}
                className="p-1.5 rounded-md bg-[#182336] hover:bg-[#243450] text-slate-300 hover:text-white cursor-pointer"
                title="关闭 (Esc)"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {hasMultiViews && (
            <div className="flex items-center justify-center gap-1.5 pb-3 max-w-6xl w-full mx-auto flex-wrap">
              {previewViews.map((v, idx) => {
                const isAct = idx === activeViewIdx;
                return (
                  <button
                    key={v.id}
                    type="button"
                    onClick={() => setActivePreviewViewId(v.id)}
                    className={`px-2.5 py-1 rounded-md text-xs cursor-pointer transition-colors border ${
                      isAct
                        ? "bg-sky-600/30 border-sky-400 text-sky-100 font-medium"
                        : "bg-[#141d2c] border-[#2a3b57] text-slate-300 hover:text-white hover:border-slate-400"
                    }`}
                  >
                    {formatViewTab(idx, v.label)}
                  </button>
                );
              })}
              <span className="text-[11px] text-slate-400 ml-2">支持 ← / → 方向键切换</span>
            </div>
          )}

          <div
            className="flex-1 min-h-0 flex items-center justify-center relative"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) setLightboxOpen(false);
            }}
          >
            {hasMultiViews && (
              <button
                type="button"
                onClick={() => stepView(-1)}
                title="上一镜头 (←)"
                className="absolute left-3 top-1/2 -translate-y-1/2 z-10 w-10 h-10 rounded-full bg-[#111927]/85 hover:bg-sky-600 border border-[#304466] text-white flex items-center justify-center cursor-pointer shadow-lg"
              >
                <ChevronLeft className="w-5 h-5" />
              </button>
            )}
            <img
              key={displayUrl}
              src={displayUrl}
              alt="立体地图高清预览"
              className="max-w-full max-h-full object-contain rounded-lg border border-[#2d3e5e] shadow-2xl"
            />
            {hasMultiViews && (
              <button
                type="button"
                onClick={() => stepView(1)}
                title="下一镜头 (→)"
                className="absolute right-3 top-1/2 -translate-y-1/2 z-10 w-10 h-10 rounded-full bg-[#111927]/85 hover:bg-sky-600 border border-[#304466] text-white flex items-center justify-center cursor-pointer shadow-lg"
              >
                <ChevronRight className="w-5 h-5" />
              </button>
            )}
            {previewLoading && (
              <div className="absolute inset-0 bg-black/60 flex items-center justify-center gap-2 text-sm text-sky-300">
                <Loader2 className="w-5 h-5 animate-spin" />
                正在更新画面…
              </div>
            )}
          </div>

          {hasMultiViews && (
            <div className="flex items-center justify-center gap-2 pt-3 max-w-6xl w-full mx-auto overflow-x-auto">
              {previewViews.map((v, idx) => {
                const isAct = idx === activeViewIdx;
                return (
                  <button
                    key={v.id}
                    type="button"
                    onClick={() => setActivePreviewViewId(v.id)}
                    className={`relative rounded-md overflow-hidden border shrink-0 w-32 h-18 cursor-pointer transition-all ${
                      isAct
                        ? "border-sky-400 ring-2 ring-sky-400/50 scale-[1.02]"
                        : "border-[#2a3b57] opacity-70 hover:opacity-100"
                    }`}
                  >
                    <img
                      src={v.jpg_url || v.png_url}
                      alt={v.label}
                      className="w-full h-full object-cover bg-[#090d14]"
                    />
                    <span className="absolute left-1 bottom-1 px-1.5 py-0.2 rounded bg-black/80 text-[10px] text-slate-100 max-w-[92%] truncate">
                      {formatViewTab(idx, v.label)}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
};

const RouteInspector: React.FC<{ isExtra: boolean; index: number }> = ({ isExtra, index }) => {
  const project = useProjectStore((s) => s.project);
  const mutateProject = useProjectStore((s) => s.mutateProject);
  const setPopoverStop = useWorkspaceStore((s) => s.setPopoverStop);

  const list = isExtra ? project?.extra_routes || [] : project?.routes || [];
  const rt = list[index];

  const hasPrecisionOverrides = Boolean(
    rt &&
      (rt.visitEveryTileCenter ||
        rt.visitEveryNodeCenter ||
        rt.visitEveryCheckPoint ||
        (rt.spawnOffset && (rt.spawnOffset.x !== 0 || rt.spawnOffset.y !== 0)) ||
        (rt.spawnRandomRange && (rt.spawnRandomRange.x !== 0 || rt.spawnRandomRange.y !== 0)))
  );
  const [precisionOpen, setPrecisionOpen] = useState(hasPrecisionOverrides);
  const [rawCpOpen, setRawCpOpen] = useState(false);
  const [expandedCpIdx, setExpandedCpIdx] = useState<Record<number, boolean>>({});

  if (!project || !rt) return null;

  const visualStops = buildVisualStops(rt);

  const updateRt = (fn: (r: RouteModel) => void) =>
    mutateProject((draft) => {
      const arr = isExtra ? draft.extra_routes : draft.routes;
      const cur = arr?.[index];
      if (cur) fn(cur);
    });

  const centeringMode: "default" | "tile" | "node" = rt.visitEveryTileCenter
    ? "tile"
    : rt.visitEveryNodeCenter
    ? "node"
    : "default";

  const firstCp = rt.checkpoints[0];
  const hasFirstCpNreRisk = Boolean(
    firstCp &&
      firstCp.type !== CHECKPOINT_TYPE.MOVE &&
      firstCp.type !== CHECKPOINT_TYPE.PATROL_MOVE &&
      firstCp.type !== CHECKPOINT_TYPE.MAP_OFFSET_MOVE
  );

  return (
    <div className="p-3 space-y-3 text-xs">
      {/* Route Header: Title + motionMode + allowDiagonalMove */}
      <div className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <span className="font-semibold text-sky-300">
            {isExtra ? `分支路线 #${index + 1}` : `主路线 #${index + 1}`}
          </span>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => updateRt((r) => (r.motionMode = 0))}
              className={`px-1.5 py-0.5 rounded border text-[10px] inline-flex items-center gap-1 cursor-pointer ${
                rt.motionMode !== 1
                  ? "border-sky-400 bg-sky-500/20 text-sky-200 font-medium"
                  : "border-[#243044] bg-[#141c2a] text-slate-400 hover:text-slate-200"
              }`}
            >
              <Footprints className="w-3 h-3" />
              地面 WALK
            </button>
            <button
              type="button"
              onClick={() => updateRt((r) => (r.motionMode = 1))}
              className={`px-1.5 py-0.5 rounded border text-[10px] inline-flex items-center gap-1 cursor-pointer ${
                rt.motionMode === 1
                  ? "border-sky-400 bg-sky-500/20 text-sky-200 font-medium"
                  : "border-[#243044] bg-[#141c2a] text-slate-400 hover:text-slate-200"
              }`}
            >
              <Plane className="w-3 h-3" />
              飞行 FLY
            </button>
          </div>
        </div>

        <label className="flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer">
          <input
            type="checkbox"
            checked={rt.allowDiagonalMove}
            onChange={(e) => updateRt((r) => (r.allowDiagonalMove = e.target.checked))}
            className="accent-sky-400"
          />
          <span>允许斜向通行 (allowDiagonalMove)</span>
        </label>
      </div>

      {/* Start / End Positions */}
      <div className="grid grid-cols-2 gap-2 text-[11px]">
        <div className="p-2 rounded bg-[#141c2a] border border-[#232f42] space-y-1">
          <div className="text-rose-300">起点</div>
          <div className="grid grid-cols-2 gap-1">
            <input
              type="number"
              min={0}
              max={project.height - 1}
              value={rt.startPosition.row}
              onChange={(e) =>
                updateRt((r) => {
                  r.startPosition.row = Math.max(0, Math.min(project.height - 1, Number(e.target.value)));
                })
              }
              title="起点行"
              className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
            />
            <input
              type="number"
              min={0}
              max={project.width - 1}
              value={rt.startPosition.col}
              onChange={(e) =>
                updateRt((r) => {
                  r.startPosition.col = Math.max(0, Math.min(project.width - 1, Number(e.target.value)));
                })
              }
              title="起点列"
              className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
            />
          </div>
        </div>
        <div className="p-2 rounded bg-[#141c2a] border border-[#232f42] space-y-1">
          <div className="text-sky-300">终点</div>
          <div className="grid grid-cols-2 gap-1">
            <input
              type="number"
              min={0}
              max={project.height - 1}
              value={rt.endPosition.row}
              onChange={(e) =>
                updateRt((r) => {
                  r.endPosition.row = Math.max(0, Math.min(project.height - 1, Number(e.target.value)));
                })
              }
              title="终点行"
              className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
            />
            <input
              type="number"
              min={0}
              max={project.width - 1}
              value={rt.endPosition.col}
              onChange={(e) =>
                updateRt((r) => {
                  r.endPosition.col = Math.max(0, Math.min(project.width - 1, Number(e.target.value)));
                })
              }
              title="终点列"
              className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
            />
          </div>
        </div>
      </div>

      {/* Collapsible Precision & Spawn Offset Section */}
      <div className="rounded-lg border border-[#232f42] bg-[#131b29] overflow-hidden">
        <button
          type="button"
          onClick={() => setPrecisionOpen((v) => !v)}
          className="w-full px-2.5 py-1.5 bg-[#162032] hover:bg-[#1b273d] flex items-center justify-between text-[11px] font-medium text-slate-200 cursor-pointer"
        >
          <span className="inline-flex items-center gap-1.5">
            {precisionOpen ? (
              <ChevronDown className="w-3.5 h-3.5 text-slate-400" />
            ) : (
              <ChevronRight className="w-3.5 h-3.5 text-slate-400" />
            )}
            路径精度与出生偏移
          </span>
          {hasPrecisionOverrides && (
            <span className="w-1.5 h-1.5 rounded-full bg-amber-400" />
          )}
        </button>

        {precisionOpen && (
          <div className="p-2.5 space-y-2 border-t border-[#223047] text-[11px]">
            <div>
              <label className="text-[10px] text-slate-400 block mb-0.5">路径贴中模式</label>
              <select
                value={centeringMode}
                onChange={(e) => {
                  const m = e.target.value as "default" | "tile" | "node";
                  updateRt((r) => {
                    r.visitEveryTileCenter = m === "tile";
                    r.visitEveryNodeCenter = m === "node";
                  });
                }}
                className="w-full px-1.5 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-200 text-[11px]"
              >
                <option value="default">默认平滑</option>
                <option value="tile">经过每格中心 (visitEveryTileCenter)</option>
                <option value="node">经过拐点中心 (visitEveryNodeCenter)</option>
              </select>
            </div>

            <label className="flex items-center gap-1.5 text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={Boolean(rt.visitEveryCheckPoint)}
                onChange={(e) => updateRt((r) => (r.visitEveryCheckPoint = e.target.checked))}
                className="accent-sky-400"
              />
              <span>强制经过每个路径点 (visitEveryCheckPoint)</span>
            </label>

            <div className="grid grid-cols-2 gap-2">
              <div className="space-y-1">
                <div className="text-[10px] text-slate-400">出生偏移 (spawnOffset)</div>
                <div className="grid grid-cols-2 gap-1">
                  <input
                    type="number"
                    step={0.1}
                    placeholder="x"
                    title="spawnOffset.x"
                    value={rt.spawnOffset?.x ?? 0}
                    onChange={(e) =>
                      updateRt((r) => {
                        r.spawnOffset = { x: Number(e.target.value), y: r.spawnOffset?.y ?? 0 };
                      })
                    }
                    className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                  />
                  <input
                    type="number"
                    step={0.1}
                    placeholder="y"
                    title="spawnOffset.y"
                    value={rt.spawnOffset?.y ?? 0}
                    onChange={(e) =>
                      updateRt((r) => {
                        r.spawnOffset = { x: r.spawnOffset?.x ?? 0, y: Number(e.target.value) };
                      })
                    }
                    className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                  />
                </div>
              </div>
              <div className="space-y-1">
                <div className="text-[10px] text-slate-400">随机范围 (spawnRandomRange)</div>
                <div className="grid grid-cols-2 gap-1">
                  <input
                    type="number"
                    step={0.1}
                    min={0}
                    placeholder="x"
                    title="spawnRandomRange.x"
                    value={rt.spawnRandomRange?.x ?? 0}
                    onChange={(e) =>
                      updateRt((r) => {
                        r.spawnRandomRange = {
                          x: Math.max(0, Number(e.target.value)),
                          y: r.spawnRandomRange?.y ?? 0,
                        };
                      })
                    }
                    className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                  />
                  <input
                    type="number"
                    step={0.1}
                    min={0}
                    placeholder="y"
                    title="spawnRandomRange.y"
                    value={rt.spawnRandomRange?.y ?? 0}
                    onChange={(e) =>
                      updateRt((r) => {
                        r.spawnRandomRange = {
                          x: r.spawnRandomRange?.x ?? 0,
                          y: Math.max(0, Number(e.target.value)),
                        };
                      })
                    }
                    className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                  />
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Unified Spatial Stops List (click to open canvas popover) */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-[11px]">
          <span className="font-medium text-slate-300">途经停靠站（{visualStops.stops.length}）</span>
          <span className="text-[10px] text-slate-500">画布上可直接拖拽</span>
        </div>
        {visualStops.stops.length === 0 ? (
          <div className="text-[11px] text-slate-500">直达终点 · 悬停画布线段中点「+」可插站</div>
        ) : (
          <div className="space-y-1">
            {visualStops.stops.map((st, si) => (
              <div
                key={si}
                onClick={() => setPopoverStop({ isExtra, index, stopIdx: si })}
                className="px-2 py-1.5 rounded bg-[#141c2a] hover:bg-[#1a2538] border border-[#232f42] flex items-center justify-between gap-1.5 cursor-pointer"
              >
                <div className="flex items-center gap-1.5 min-w-0">
                  <span className="w-4 h-4 rounded-full bg-sky-500/20 text-sky-300 text-[10px] font-semibold flex items-center justify-center shrink-0">
                    {si + 1}
                  </span>
                  <span className="text-[11px] text-slate-200 font-mono">
                    ({st.position.row},{st.position.col})
                  </span>
                  {st.type === CHECKPOINT_TYPE.PATROL_MOVE && (
                    <span className="px-1 rounded bg-emerald-500/20 text-emerald-300 text-[9px]">巡逻</span>
                  )}
                  {st.type === CHECKPOINT_TYPE.APPEAR_AT_POS && (
                    <span className="px-1 rounded bg-pink-500/20 text-pink-300 text-[9px]">传送</span>
                  )}
                  {st.waitIdx !== null && st.waitTime > 0 && (
                    <span className="px-1 rounded bg-amber-500/20 text-amber-300 text-[9px] font-mono">
                      {formatWaitBadge(st.waitType, st.waitTime)}
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    updateRt((r) => deleteVisualStopInPlace(r, si));
                  }}
                  title="删除此站"
                  className="p-0.5 text-slate-500 hover:text-rose-400 cursor-pointer shrink-0"
                >
                  <Trash2 className="w-3 h-3" />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Collapsible Raw Checkpoints (2.8.01 lossless editor) */}
      <div className="rounded-lg border border-[#232f42] bg-[#131b29] overflow-hidden">
        <button
          type="button"
          onClick={() => setRawCpOpen((v) => !v)}
          className="w-full px-2.5 py-1.5 bg-[#162032] hover:bg-[#1b273d] flex items-center justify-between text-[11px] font-medium text-slate-300 cursor-pointer"
        >
          <span className="inline-flex items-center gap-1.5">
            {rawCpOpen ? (
              <ChevronDown className="w-3.5 h-3.5 text-slate-400" />
            ) : (
              <ChevronRight className="w-3.5 h-3.5 text-slate-400" />
            )}
            原始路径点列表（{rt.checkpoints.length}）
          </span>
          {hasFirstCpNreRisk && <AlertTriangle className="w-3.5 h-3.5 text-amber-400" />}
        </button>

        {rawCpOpen && (
          <div className="p-2 space-y-1.5 border-t border-[#223047]">
        {hasFirstCpNreRisk && (
          <div className="p-2 rounded-md bg-amber-500/15 border border-amber-500/45 text-amber-200 text-[10px] leading-relaxed flex items-start gap-1.5">
            <AlertTriangle className="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
            <span>
              首个路径点为非移动类型，在 2.8.01 中可能触发空引用，建议将「移动经过」置于首位。
            </span>
          </div>
        )}

        {rt.checkpoints.length === 0 ? (
          <div className="text-[11px] text-slate-500">无路径点</div>
        ) : (
          rt.checkpoints.map((cp, ci) => {
            const positional = isPositionalCheckpoint(cp.type);
            const waitCp = isWaitCheckpoint(cp.type);
            const isMoveLike =
              cp.type === CHECKPOINT_TYPE.MOVE || cp.type === CHECKPOINT_TYPE.PATROL_MOVE;
            const isPassthroughCp = !CHECKPOINT_TYPE_OPTIONS.some((o) => o.value === cp.type);
            const cpAdvOpen = Boolean(expandedCpIdx[ci]);
            const hasCpAdvValues = Boolean(
              cp.randomizeReachOffset ||
                (cp.reachDistance && cp.reachDistance !== 0) ||
                (cp.reachOffset && (cp.reachOffset.x !== 0 || cp.reachOffset.y !== 0))
            );

            return (
              <div key={ci} className="p-1.5 rounded bg-[#141c2a] border border-[#232f42] space-y-1.5">
                <div className="flex items-center justify-between gap-1">
                  <span className="text-[11px] text-slate-200 font-medium">
                    #{ci + 1}
                    {positional ? ` (${cp.position.row},${cp.position.col})` : ""}
                  </span>
                  <div className="flex items-center gap-0.5">
                    {isMoveLike && (
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedCpIdx((prev) => ({ ...prev, [ci]: !prev[ci] }))
                        }
                        title="到达偏移与判定半径"
                        className={`p-0.5 rounded cursor-pointer ${
                          cpAdvOpen || hasCpAdvValues
                            ? "text-amber-300 bg-amber-500/15"
                            : "text-slate-400 hover:text-white"
                        }`}
                      >
                        <MoreHorizontal className="w-3.5 h-3.5" />
                      </button>
                    )}
                    <button
                      disabled={ci === 0}
                      onClick={() =>
                        updateRt((r) => {
                          const [item] = r.checkpoints.splice(ci, 1);
                          r.checkpoints.splice(ci - 1, 0, item);
                        })
                      }
                      className="p-0.5 text-slate-400 hover:text-white disabled:opacity-30 cursor-pointer"
                    >
                      <ArrowUp className="w-3 h-3" />
                    </button>
                    <button
                      disabled={ci === rt.checkpoints.length - 1}
                      onClick={() =>
                        updateRt((r) => {
                          const [item] = r.checkpoints.splice(ci, 1);
                          r.checkpoints.splice(ci + 1, 0, item);
                        })
                      }
                      className="p-0.5 text-slate-400 hover:text-white disabled:opacity-30 cursor-pointer"
                    >
                      <ArrowDown className="w-3 h-3" />
                    </button>
                    <button
                      onClick={() =>
                        updateRt((r) => {
                          r.checkpoints.splice(ci, 1);
                        })
                      }
                      className="p-0.5 text-slate-500 hover:text-rose-400 cursor-pointer"
                    >
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </div>
                </div>

                {/* Checkpoint Type Selector */}
                <select
                  value={cp.type}
                  onChange={(e) => {
                    const nextType = Number(e.target.value);
                    updateRt((r) => {
                      r.checkpoints[ci].type = nextType;
                      if (isWaitCheckpoint(nextType) && (!r.checkpoints[ci].time || r.checkpoints[ci].time <= 0)) {
                        r.checkpoints[ci].time = nextType === CHECKPOINT_TYPE.WAIT_FOR_SECONDS ? 3.0 : 10.0;
                      }
                    });
                  }}
                  className="w-full px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200"
                >
                  {isPassthroughCp && (
                    <option value={cp.type} disabled>
                      {getCheckpointTypeLabel(cp.type)}
                    </option>
                  )}
                  {CHECKPOINT_TYPE_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>

                {/* Wait Time input for types 1, 2, 3, 4 */}
                {waitCp && (
                  <div className="flex items-center justify-between gap-2 text-[10px]">
                    <span className="text-amber-300/90">{getWaitCheckpointTimeLabel(cp.type)}</span>
                    <input
                      type="number"
                      step={0.5}
                      min={0}
                      value={cp.time}
                      onChange={(e) =>
                        updateRt((r) => {
                          r.checkpoints[ci].time = Math.max(0, Number(e.target.value));
                        })
                      }
                      className="w-24 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-amber-200 font-mono"
                    />
                  </div>
                )}

                {/* Positional (row, col) inputs ONLY for positional checkpoints (0, 6, 8, 10) */}
                {positional && (
                  <div className="grid grid-cols-2 gap-1.5 text-[10px]">
                    <label className="flex items-center gap-1 text-slate-400">
                      <span>行</span>
                      <input
                        type="number"
                        min={0}
                        max={project.height - 1}
                        value={cp.position.row}
                        onChange={(e) =>
                          updateRt((r) => {
                            r.checkpoints[ci].position.row = Math.max(
                              0,
                              Math.min(project.height - 1, Number(e.target.value))
                            );
                          })
                        }
                        className="flex-1 min-w-0 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200"
                      />
                    </label>
                    <label className="flex items-center gap-1 text-slate-400">
                      <span>列</span>
                      <input
                        type="number"
                        min={0}
                        max={project.width - 1}
                        value={cp.position.col}
                        onChange={(e) =>
                          updateRt((r) => {
                            r.checkpoints[ci].position.col = Math.max(
                              0,
                              Math.min(project.width - 1, Number(e.target.value))
                            );
                          })
                        }
                        className="flex-1 min-w-0 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200"
                      />
                    </label>
                  </div>
                )}

                {/* Collapsible ⋯ row for MOVE(0) / PATROL_MOVE(8) */}
                {isMoveLike && cpAdvOpen && (
                  <div className="pt-1.5 border-t border-[#223047] space-y-1.5 text-[10px]">
                    <div className="grid grid-cols-2 gap-1.5">
                      <label className="space-y-0.5">
                        <span className="text-slate-400 block">reachOffset.x</span>
                        <input
                          type="number"
                          step={0.1}
                          value={cp.reachOffset?.x ?? 0}
                          onChange={(e) =>
                            updateRt((r) => {
                              r.checkpoints[ci].reachOffset = {
                                x: Number(e.target.value),
                                y: r.checkpoints[ci].reachOffset?.y ?? 0,
                              };
                            })
                          }
                          className="w-full px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                        />
                      </label>
                      <label className="space-y-0.5">
                        <span className="text-slate-400 block">reachOffset.y</span>
                        <input
                          type="number"
                          step={0.1}
                          value={cp.reachOffset?.y ?? 0}
                          onChange={(e) =>
                            updateRt((r) => {
                              r.checkpoints[ci].reachOffset = {
                                x: r.checkpoints[ci].reachOffset?.x ?? 0,
                                y: Number(e.target.value),
                              };
                            })
                          }
                          className="w-full px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                        />
                      </label>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <label className="inline-flex items-center gap-1 text-slate-300 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={Boolean(cp.randomizeReachOffset)}
                          onChange={(e) =>
                            updateRt((r) => {
                              r.checkpoints[ci].randomizeReachOffset = e.target.checked;
                            })
                          }
                          className="accent-sky-400"
                        />
                        <span>随机偏移</span>
                      </label>
                      <label className="inline-flex items-center gap-1 text-slate-400" title="0 = 默认 0.05">
                        <span>判定半径</span>
                        <input
                          type="number"
                          step={0.05}
                          min={0}
                          placeholder="0 = 0.05"
                          value={cp.reachDistance ?? 0}
                          onChange={(e) =>
                            updateRt((r) => {
                              r.checkpoints[ci].reachDistance = Math.max(0, Number(e.target.value));
                            })
                          }
                          className="w-16 px-1 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200 font-mono"
                        />
                      </label>
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
          </div>
        )}
      </div>
    </div>
  );
};

export const InspectorContent: React.FC = () => {
  const project = useProjectStore((s) => s.project);
  const selection = useWorkspaceStore((s) => s.selection);
  const setSelection = useWorkspaceStore((s) => s.setSelection);
  const themes = useCatalogStore((s) => s.themes);
  const watersCatalog = useCatalogStore((s) => s.waters);
  const trapsCatalog = useCatalogStore((s) => s.trapsCatalog);
  const tilesCatalog = useCatalogStore((s) => s.tilesCatalog);
  const paintCellSurface = useProjectStore((s) => s.paintCellSurface);
  const openSurfacePicker = useWorkspaceStore((s) => s.openSurfacePicker);
  const toggleWaterItemHidden2D = useProjectStore((s) => s.toggleWaterItemHidden2D);
  const showRegions2D = useWorkspaceStore((s) => s.showRegions2D);
  const hiddenRegions2D = useWorkspaceStore((s) => s.hiddenRegions2D);
  const toggleShowRegions2D = useWorkspaceStore((s) => s.toggleShowRegions2D);
  const toggleRegionHidden2D = useWorkspaceStore((s) => s.toggleRegionHidden2D);
  const mutateProject = useProjectStore((s) => s.mutateProject);

  const themeMap = useMemo(() => {
    const m = new Map<string, (typeof themes)[number]>();
    for (const t of themes) m.set(t.canonical_id, t);
    return m;
  }, [themes]);

  const waterCatalogMap = useMemo(() => {
    const m = new Map<string, (typeof watersCatalog)[number]>();
    for (const w of watersCatalog) {
      if (w.water_key) m.set(w.water_key, w);
    }
    return m;
  }, [watersCatalog]);

  const trapMap = useMemo(() => {
    const m = new Map<string, (typeof trapsCatalog)[number]>();
    for (const t of trapsCatalog) m.set(t.trap_id, t);
    return m;
  }, [trapsCatalog]);

  const tileMap = useMemo(() => {
    const m = new Map<string, (typeof tilesCatalog)[number]>();
    for (const t of tilesCatalog) m.set(t.tile_key, t);
    return m;
  }, [tilesCatalog]);

  const [newBbKey, setNewBbKey] = useState("");
  const [newBbVal, setNewBbVal] = useState("0");

  if (!project) return null;

  const renderInspectorBody = () => {
    if (!selection) {
      return (
        <div className="p-4 text-xs text-slate-400 space-y-2">
          <div className="font-medium text-slate-300">当前未选中对象</div>
          <p className="text-[11px] leading-relaxed text-slate-500">
            点击画布地块或左侧条目查看属性。
          </p>
          <div className="pt-2 border-t border-[#1f293b] grid grid-cols-2 gap-1.5 text-[11px]">
            <div className="p-2 rounded bg-[#141c2a]">
              <div className="text-slate-500">地图尺寸</div>
              <div className="text-slate-200 font-medium mt-0.5">
                {project.width} × {project.height}
              </div>
            </div>
            <div className="p-2 rounded bg-[#141c2a]">
              <div className="text-slate-500">装饰与装置</div>
              <div className="text-slate-200 font-medium mt-0.5">
                {project.props.length} 摆件 / {project.traps.length} 装置
              </div>
            </div>
            <div className="p-2 rounded bg-[#141c2a]">
              <div className="text-slate-500">阶段规则</div>
              <div className="text-slate-200 font-medium mt-0.5">{project.director.length} 条</div>
            </div>
            <div className="p-2 rounded bg-[#141c2a]">
              <div className="text-slate-500">路线与波次</div>
              <div className="text-slate-200 font-medium mt-0.5">
                {(project.routes || []).length} 路线 / {(project.waves || []).length} 波
              </div>
            </div>
            <div className="p-2 rounded bg-[#141c2a] col-span-2">
              <div className="text-slate-500">关卡词条</div>
              <div className="text-slate-200 font-medium mt-0.5">
                {(project.affixes || []).filter((a) => a.enabled).length} 启用 / {(project.affixes || []).length} 条
              </div>
            </div>
          </div>
        </div>
      );
    }

    if (selection.kind === "affix") {
      return <AffixInspector affixId={selection.id} />;
    }

    if (selection.kind === "tile") {
      const tile = project.tiles.find((t) => t.row === selection.row && t.col === selection.col);
      if (!tile) {
        return <div className="p-3 text-xs text-slate-400">该坐标暂无地块数据</div>;
      }
      const cellKey = `${selection.row}_${selection.col}`;
      const cellSurf = project.tile_surface_overrides?.[cellKey];
      const slot = defaultSlotForTile(tile);
      const globalSurf = project.surface_overrides?.[slot];
      const effectiveSurf = cellSurf || globalSurf || { theme_id: project.theme_id, slot };
      const surfSourceLabel = cellSurf ? "单格专属纹路" : globalSurf ? "整图部位纹路" : "主题默认底纹";
      const surfTheme = themeMap.get(effectiveSurf.theme_id);
      const surfUrl = effectiveSurf.texture_url || surfaceThumbUrl(effectiveSurf.theme_id, effectiveSurf.slot);

      const brush = project.brushes.find((b) => b.row === selection.row && b.col === selection.col);
      const brushThumb = brush
        ? brush.thumb_url || brushThumbUrl(brush.theme || project.theme_id, brush.brush_id)
        : null;
      const cellTraps = (project.traps || [])
        .map((tr, idx) => ({ tr, idx }))
        .filter(({ tr }) => tr.row === selection.row && tr.col === selection.col);
      const cellProps = (project.props || [])
        .map((pr, idx) => ({ pr, idx }))
        .filter(({ pr }) => pr.row === selection.row && pr.col === selection.col && pr.layer !== "原关外围景物");
      const cellWaters = (project.waters || [])
        .map((w, idx) => ({ w, idx }))
        .filter(
          ({ w }) =>
            selection.row >= Math.min(w.r0, w.r1) - 0.1 &&
            selection.row <= Math.max(w.r0, w.r1) + 0.1 &&
            selection.col >= Math.min(w.c0, w.c1) - 0.1 &&
            selection.col <= Math.max(w.c0, w.c1) + 0.1
        );
      const cellLights = (project.lights || [])
        .map((lt, idx) => ({ lt, idx }))
        .filter(({ lt }) => Math.round(lt.row) === selection.row && Math.round(lt.col) === selection.col);
      const cellRegions = Object.entries(project.regions || {})
        .filter(([, reg]) => tileInRegion(selection.row, selection.col, reg))
        .map(([rn]) => rn);
      const cellRoutes: { index: number; isExtra: boolean; role: string }[] = [];
      const portalLinks: {
        routeIndex: number;
        isExtra: boolean;
        kind: "in" | "out";
        pairPos: { row: number; col: number } | null;
      }[] = [];

      const scanRouteList = (list: typeof project.routes, isExtra: boolean) => {
        (list || []).forEach((rt, idx) => {
          if (!rt) return;
          const roles: string[] = [];
          if (rt.startPosition.row === selection.row && rt.startPosition.col === selection.col) roles.push("起点");
          if (rt.endPosition.row === selection.row && rt.endPosition.col === selection.col) roles.push("终点");
          const cps = rt.checkpoints || [];
          let hasNormalCp = false;
          cps.forEach((cp, ci) => {
            if (cp.position.row !== selection.row || cp.position.col !== selection.col) return;
            if (cp.type === 5) {
              roles.push("通道入口");
              // Find matching subsequent APPEAR_AT_POS (type === 6)
              let pair: { row: number; col: number } | null = null;
              for (let nj = ci + 1; nj < cps.length; nj++) {
                if (cps[nj].type === 6) {
                  pair = cps[nj].position;
                  break;
                }
              }
              portalLinks.push({ routeIndex: idx, isExtra, kind: "in", pairPos: pair });
            } else if (cp.type === 6) {
              roles.push("通道出口");
              let pair: { row: number; col: number } | null = null;
              for (let pj = ci - 1; pj >= 0; pj--) {
                if (cps[pj].type === 5) {
                  pair = cps[pj].position;
                  break;
                }
              }
              portalLinks.push({ routeIndex: idx, isExtra, kind: "out", pairPos: pair });
            } else {
              hasNormalCp = true;
            }
          });
          if (hasNormalCp) roles.push("途径点");
          if (roles.length > 0) cellRoutes.push({ index: idx, isExtra, role: Array.from(new Set(roles)).join("/") });
        });
      };
      scanRouteList(project.routes, false);
      scanRouteList(project.extra_routes, true);

      // Tile-level portal (`tile_telin` / `tile_telout`) metadata
      const isTelIn = tile.tile_key === "tile_telin";
      const isTelOut = tile.tile_key === "tile_telout";
      const allTelOuts = project.tiles.filter((t) => t.tile_key === "tile_telout");
      const allTelIns = project.tiles.filter((t) => t.tile_key === "tile_telin");
      const getBbNum = (t: EditorTile, key: string): number | null => {
        const hit = (t.blackboard || []).find((b) => b.key === key);
        return hit && hit.value !== undefined ? Number(hit.value) : null;
      };
      const telTargetRow = getBbNum(tile, "target_row");
      const telTargetCol = getBbNum(tile, "target_col");
      const telWaitTime = getBbNum(tile, "wait_time") ?? 0.5;
      const incomingTelIns = isTelOut
        ? allTelIns.filter(
            (ti) => getBbNum(ti, "target_row") === tile.row && getBbNum(ti, "target_col") === tile.col
          )
        : [];

      const setTileBlackboardNum = (key: string, val: number) => {
        mutateProject((draft) => {
          const t = draft.tiles.find((x) => x.row === tile.row && x.col === tile.col);
          if (!t) return;
          if (!t.blackboard) t.blackboard = [];
          const existing = t.blackboard.find((b) => b.key === key);
          if (existing) existing.value = val;
          else t.blackboard.push({ key, value: val, valueStr: null });
        });
      };

      const catTile = tileMap.get(tile.tile_key);
      const isPortalOrStair =
        tile.tile_key === "tile_telin" ||
        tile.tile_key === "tile_telout" ||
        tile.tile_key === "tile_stairs" ||
        tile.tile_key === "tile_hole";
      const isFunctionalTile = Boolean(catTile?.is_functional || isPortalOrStair || tile.custom_skin);

      const handleChangeTileType = (nextKey: string) => {
        const nextCat = tileMap.get(nextKey);
        mutateProject((draft) => {
          const t = draft.tiles.find((x) => x.row === tile.row && x.col === tile.col);
          if (!t) return;
          t.tile_key = nextKey;
          if (nextCat) {
            t.height_type = nextCat.height_type;
            t.buildable_type = nextCat.buildable_type;
            t.passable_mask = nextCat.passable_mask;
            t.blackboard = nextCat.default_blackboard
              ? nextCat.default_blackboard.map((b) => ({ ...b }))
              : undefined;
          }
          delete t.hide_default_overlay;
          delete t.custom_skin;
        });
      };

      const addBlackboardParam = () => {
        const k = newBbKey.trim();
        if (!k) return;
        const rawV = newBbVal.trim();
        const num = Number(rawV);
        const isNum = rawV !== "" && !Number.isNaN(num);
        mutateProject((draft) => {
          const t = draft.tiles.find((x) => x.row === tile.row && x.col === tile.col);
          if (!t) return;
          if (!t.blackboard) t.blackboard = [];
          const existing = t.blackboard.find((b) => b.key === k);
          if (existing) {
            if (isNum) {
              existing.value = num;
              existing.valueStr = null;
            } else {
              existing.value = 0;
              existing.valueStr = rawV;
            }
          } else {
            t.blackboard.push(
              isNum ? { key: k, value: num, valueStr: null } : { key: k, value: 0, valueStr: rawV }
            );
          }
        });
        setNewBbKey("");
        setNewBbVal("0");
      };

      return (
        <div className="p-3 space-y-3 text-xs">
          {/* Header */}
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-slate-100">
              地块（第 {tile.row} 行，第 {tile.col} 列）
            </span>
            <span className="px-1.5 py-0.5 rounded bg-sky-500/15 text-[10px] text-sky-300 shrink-0">
              {catTile?.category || "地形地块"}
            </span>
          </div>

          {/* Tile Type, Properties, Mechanism Params & Skin Card */}
          <div className="p-2.5 rounded-lg bg-[#141c2a] border border-sky-500/35 space-y-2.5">
            <div className="flex items-start gap-2.5">
              <img
                src={catTile?.thumb_url || tileThumbUrl(tile.tile_key)}
                alt=""
                className="w-11 h-11 rounded border border-[#2f3d56] object-contain bg-[#0b0f17] shrink-0"
              />
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex items-center gap-1.5 flex-wrap">
                  <span className="text-xs font-semibold text-slate-100">
                    {catTile?.name || tile.tile_key}
                  </span>
                  {catTile?.is_functional && (
                    <span className="px-1.5 py-0.5 rounded bg-amber-500/15 text-[10px] text-amber-300">
                      功能地块
                    </span>
                  )}
                </div>
                {catTile?.description && (
                  <p className="text-[11px] text-slate-400 leading-relaxed">{catTile.description}</p>
                )}
              </div>
            </div>

            {/* Searchable Tile Type Combobox */}
            <div className="space-y-1">
              <label className="text-[10px] text-slate-400">地块类型</label>
              <TileTypeCombobox
                value={tile.tile_key}
                catalog={tilesCatalog}
                onChange={handleChangeTileType}
              />
            </div>

            {/* Visual form & Skin override for functional/portal tiles */}
            {catTile?.visual_summary && (
              <div className="text-[10px] text-slate-400 flex items-center gap-1">
                <Sparkles className="w-3 h-3 text-sky-400 shrink-0" />
                <span>外观类型：{catTile.visual_summary}</span>
              </div>
            )}

            {isFunctionalTile && (
              <TileSkinWidget tile={tile} tileName={catTile?.name || tile.tile_key} />
            )}

            {/* Generic Editable Mechanism Parameters (Blackboard) */}
            {(isFunctionalTile || (tile.blackboard && tile.blackboard.length > 0)) && (
              <div className="pt-1.5 border-t border-[#223047] space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-medium text-slate-300">机制参数配置</span>
                  {(!tile.blackboard || tile.blackboard.length === 0) &&
                    catTile?.default_blackboard &&
                    catTile.default_blackboard.length > 0 && (
                      <button
                        type="button"
                        onClick={() =>
                          mutateProject((draft) => {
                            const t = draft.tiles.find((x) => x.row === tile.row && x.col === tile.col);
                            if (t && catTile.default_blackboard) {
                              t.blackboard = catTile.default_blackboard.map((b) => ({ ...b }));
                            }
                          })
                        }
                        className="text-[10px] text-sky-400 hover:text-sky-300 cursor-pointer"
                      >
                        载入默认参数
                      </button>
                    )}
                </div>

                {tile.blackboard && tile.blackboard.length > 0 ? (
                  <div className="space-y-1">
                    {tile.blackboard.map((bb, bi) => {
                      const isStr = bb.valueStr !== undefined && bb.valueStr !== null && bb.valueStr !== "";
                      return (
                        <div key={`${bb.key}_${bi}`} className="flex items-center gap-1">
                          <span
                            title={bb.key}
                            className="text-[10px] text-slate-300 truncate w-28 shrink-0 px-1.5 py-0.5 rounded bg-[#0c111b] border border-[#223047]"
                          >
                            {bb.key}
                          </span>
                          <input
                            type={isStr ? "text" : "number"}
                            step="any"
                            value={isStr ? bb.valueStr ?? "" : bb.value ?? 0}
                            onChange={(e) => {
                              const v = e.target.value;
                              mutateProject((draft) => {
                                const t = draft.tiles.find((x) => x.row === tile.row && x.col === tile.col);
                                if (!t?.blackboard?.[bi]) return;
                                if (isStr) {
                                  t.blackboard[bi].valueStr = v;
                                } else {
                                  t.blackboard[bi].value = Number(v);
                                }
                              });
                            }}
                            className="flex-1 min-w-0 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200"
                          />
                          <button
                            type="button"
                            onClick={() =>
                              mutateProject((draft) => {
                                const t = draft.tiles.find((x) => x.row === tile.row && x.col === tile.col);
                                if (t?.blackboard) t.blackboard.splice(bi, 1);
                              })
                            }
                            className="p-0.5 text-slate-500 hover:text-rose-400 cursor-pointer"
                            title="移除参数"
                          >
                            <Trash2 className="w-3 h-3" />
                          </button>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  catTile?.default_blackboard &&
                  catTile.default_blackboard.length > 0 && (
                    <div className="text-[10px] text-slate-500">
                      默认生效：{catTile.default_blackboard.map((b) => `${b.key}=${b.valueStr ?? b.value ?? 0}`).join("，")}
                    </div>
                  )
                )}

                <div className="flex items-center gap-1">
                  <input
                    value={newBbKey}
                    onChange={(e) => setNewBbKey(e.target.value)}
                    placeholder="参数名"
                    className="w-24 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[10px] text-slate-200"
                  />
                  <input
                    value={newBbVal}
                    onChange={(e) => setNewBbVal(e.target.value)}
                    placeholder="值"
                    className="flex-1 min-w-0 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[10px] text-slate-200"
                  />
                  <button
                    type="button"
                    onClick={addBlackboardParam}
                    className="px-1.5 py-0.5 rounded bg-[#1b273b] hover:bg-[#263652] text-[10px] text-sky-200 flex items-center gap-0.5 shrink-0 cursor-pointer"
                  >
                    <Plus className="w-3 h-3" />
                    添加
                  </button>
                </div>
              </div>
            )}

            {tile.effects && tile.effects.length > 0 && (
              <div className="pt-1 border-t border-[#223047] text-[10px] text-emerald-300">
                附带地块特效：{tile.effects.length} 项
              </div>
            )}
          </div>

          <div className="grid grid-cols-3 gap-1.5 text-[11px]">
            <div className="p-1.5 rounded bg-[#141c2a] border border-[#232f42]">
              <div className="text-slate-500">高度</div>
              <select
                value={tile.height_type}
                onChange={(e) =>
                  mutateProject((draft) => {
                    const t = draft.tiles.find((x) => x.row === tile.row && x.col === tile.col);
                    if (t) t.height_type = Number(e.target.value);
                  })
                }
                className="w-full mt-1 bg-[#0e141f] text-slate-200 rounded px-1 py-0.5 border border-[#243044]"
              >
                <option value={0}>低地</option>
                <option value={1}>高台</option>
              </select>
            </div>
            <div className="p-1.5 rounded bg-[#141c2a] border border-[#232f42]">
              <div className="text-slate-500">部署位</div>
              <select
                value={tile.buildable_type}
                onChange={(e) =>
                  mutateProject((draft) => {
                    const t = draft.tiles.find((x) => x.row === tile.row && x.col === tile.col);
                    if (t) t.buildable_type = Number(e.target.value);
                  })
                }
                className="w-full mt-1 bg-[#0e141f] text-slate-200 rounded px-1 py-0.5 border border-[#243044]"
              >
                <option value={0}>不可部署</option>
                <option value={1}>近战</option>
                <option value={2}>远程</option>
                <option value={3}>全部</option>
              </select>
            </div>
            <div className="p-1.5 rounded bg-[#141c2a] border border-[#232f42]">
              <div className="text-slate-500">通行</div>
              <select
                value={tile.passable_mask}
                onChange={(e) =>
                  mutateProject((draft) => {
                    const t = draft.tiles.find((x) => x.row === tile.row && x.col === tile.col);
                    if (t) t.passable_mask = Number(e.target.value);
                  })
                }
                className="w-full mt-1 bg-[#0e141f] text-slate-200 rounded px-1 py-0.5 border border-[#243044]"
              >
                <option value={3}>全通行</option>
                <option value={2}>仅飞行</option>
                <option value={1}>仅地面</option>
                <option value={0}>禁止</option>
              </select>
            </div>
          </div>

          <div className="text-[11px] text-slate-400">
            属性概览：{formatHeightLabel(tile.height_type)} · {formatBuildableLabel(tile.buildable_type)} ·{" "}
            {formatPassableLabel(tile.passable_mask)}
          </div>

          {/* Portal / Tunnel Entrance & Exit Card */}
          {(isTelIn || isTelOut || portalLinks.length > 0) && (
            <div className="p-2.5 rounded-lg bg-[#141c2a] border border-fuchsia-500/40 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-medium text-fuchsia-200 flex items-center gap-1.5">
                  <RouteIcon className="w-3.5 h-3.5 text-fuchsia-400" />
                  通道出入口与传送配对
                </span>
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-fuchsia-500/20 text-fuchsia-200">
                  {isTelIn ? "通道入口" : isTelOut ? "通道出口" : portalLinks[0]?.kind === "in" ? "路线入口" : "路线出口"}
                </span>
              </div>

              {isTelIn && (
                <div className="space-y-1.5 text-[11px]">
                  <div className="grid grid-cols-3 gap-1.5">
                    <div>
                      <label className="text-[10px] text-slate-400">目标出口行</label>
                      <input
                        type="number"
                        value={telTargetRow ?? ""}
                        placeholder="自动"
                        onChange={(e) => setTileBlackboardNum("target_row", Number(e.target.value))}
                        className="w-full mt-0.5 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] text-slate-400">目标出口列</label>
                      <input
                        type="number"
                        value={telTargetCol ?? ""}
                        placeholder="自动"
                        onChange={(e) => setTileBlackboardNum("target_col", Number(e.target.value))}
                        className="w-full mt-0.5 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] text-slate-400">传送耗时(秒)</label>
                      <input
                        type="number"
                        step={0.1}
                        min={0}
                        value={telWaitTime}
                        onChange={(e) => setTileBlackboardNum("wait_time", Math.max(0, Number(e.target.value)))}
                        className="w-full mt-0.5 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                      />
                    </div>
                  </div>
                  {allTelOuts.length > 0 && (
                    <div className="flex items-center gap-1.5">
                      <select
                        value={
                          telTargetRow !== null && telTargetCol !== null ? `${telTargetRow}_${telTargetCol}` : ""
                        }
                        onChange={(e) => {
                          const [rr, cc] = e.target.value.split("_").map(Number);
                          if (!Number.isNaN(rr) && !Number.isNaN(cc)) {
                            setTileBlackboardNum("target_row", rr);
                            setTileBlackboardNum("target_col", cc);
                          }
                        }}
                        className="flex-1 px-1.5 py-1 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200"
                      >
                        <option value="">快速绑定场上通道出口…</option>
                        {allTelOuts.map((to) => (
                          <option key={`${to.row}_${to.col}`} value={`${to.row}_${to.col}`}>
                            通道出口（第 {to.row} 行，第 {to.col} 列）
                          </option>
                        ))}
                      </select>
                      {telTargetRow !== null && telTargetCol !== null && (
                        <button
                          onClick={() => setSelection({ kind: "tile", row: telTargetRow, col: telTargetCol })}
                          className="px-2 py-1 rounded bg-fuchsia-500/20 hover:bg-fuchsia-500/35 text-fuchsia-200 text-[10px] shrink-0 cursor-pointer"
                        >
                          跳至出口
                        </button>
                      )}
                    </div>
                  )}
                </div>
              )}

              {isTelOut && (
                <div className="space-y-1 text-[11px] text-slate-300">
                  {incomingTelIns.length > 0 ? (
                    <div className="flex flex-wrap gap-1">
                      {incomingTelIns.map((ti) => (
                        <button
                          key={`${ti.row}_${ti.col}`}
                          onClick={() => setSelection({ kind: "tile", row: ti.row, col: ti.col })}
                          className="px-2 py-0.5 rounded bg-fuchsia-500/15 hover:bg-fuchsia-500/30 border border-fuchsia-500/40 text-[10px] text-fuchsia-200 cursor-pointer"
                        >
                          ← 来自入口（第 {ti.row} 行，第 {ti.col} 列）
                        </button>
                      ))}
                    </div>
                  ) : (
                    <div className="text-[10px] text-slate-400">
                      此格为通道出口（可在路线中使用「现身/出口」路点或绑定通道入口指向此格）
                    </div>
                  )}
                </div>
              )}

              {portalLinks.length > 0 && (
                <div className="space-y-1">
                  <div className="text-[10px] text-slate-400">路线传送点（共 {portalLinks.length} 处）</div>
                  <div className="space-y-1 max-h-28 overflow-y-auto pr-0.5">
                    {portalLinks.map((pl, pi) => (
                      <div
                        key={pi}
                        className="px-2 py-1 rounded bg-[#0e1420] border border-[#25334a] flex items-center justify-between gap-1.5 text-[10px]"
                      >
                        <div className="min-w-0 truncate text-slate-200">
                          <span className={pl.kind === "in" ? "text-amber-300 font-medium" : "text-cyan-300 font-medium"}>
                            {pl.kind === "in" ? "入口" : "出口"}
                          </span>
                          <span className="mx-1 text-slate-500">·</span>
                          <span>
                            {pl.isExtra ? `分支#${pl.routeIndex + 1}` : `路线#${pl.routeIndex + 1}`}
                          </span>
                          {pl.pairPos && (
                            <span className="text-slate-400 ml-1">
                              {pl.kind === "in" ? "→" : "←"} ({pl.pairPos.row},{pl.pairPos.col})
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-1 shrink-0">
                          {pl.pairPos && (
                            <button
                              onClick={() => setSelection({ kind: "tile", row: pl.pairPos!.row, col: pl.pairPos!.col })}
                              className="px-1.5 py-0.5 rounded bg-fuchsia-500/20 hover:bg-fuchsia-500/35 text-fuchsia-200 cursor-pointer"
                            >
                              {pl.kind === "in" ? "去出口" : "去入口"}
                            </button>
                          )}
                          <button
                            onClick={() =>
                              setSelection({ kind: "route", isExtra: pl.isExtra, index: pl.routeIndex })
                            }
                            className="px-1.5 py-0.5 rounded bg-[#1b273b] hover:bg-[#263652] text-sky-200 cursor-pointer"
                          >
                            路线
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Surface Texture Pattern Card */}
          <div className="p-2.5 rounded-lg bg-[#141c2a] border border-[#243248] space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-medium text-slate-200 flex items-center gap-1.5">
                <Layers className="w-3.5 h-3.5 text-amber-400" />
                地表纹路
              </span>
              <span
                className={`text-[10px] px-1.5 py-0.5 rounded ${
                  cellSurf
                    ? "bg-amber-500/20 text-amber-300"
                    : globalSurf
                    ? "bg-sky-500/20 text-sky-300"
                    : "bg-slate-700/60 text-slate-300"
                }`}
              >
                {surfSourceLabel}
              </span>
            </div>
            <div className="flex items-center gap-2.5">
              <img
                src={surfUrl}
                alt="地表纹路"
                className="w-11 h-11 rounded border border-[#2f3d56] object-cover bg-[#0b0f17] shrink-0"
              />
              <div className="min-w-0 flex-1">
                <div className="text-xs text-slate-100 truncate">
                  {surfTheme ? formatThemeDisplayName(surfTheme) : "主题底纹"}
                </div>
                <div className="text-[10px] text-slate-400 mt-0.5">
                  部位：{SURFACE_SLOT_LABEL[effectiveSurf.slot] || "地面"}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-1.5">
              <button
                onClick={() => openSurfacePicker({ scope: "cell", row: tile.row, col: tile.col })}
                className="flex-1 py-1 rounded bg-[#1b273b] hover:bg-[#24344f] border border-[#2d4060] text-[11px] text-sky-200 cursor-pointer"
              >
                更换单格纹路
              </button>
              {cellSurf && (
                <button
                  onClick={() => paintCellSurface(tile.row, tile.col, null)}
                  className="px-2.5 py-1 rounded bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/35 text-[11px] text-rose-300 cursor-pointer"
                >
                  恢复默认
                </button>
              )}
            </div>
          </div>

          {/* 3D Tile Brush Art Asset Card */}
          <div className="p-2.5 rounded-lg bg-[#141c2a] border border-[#243248] space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-medium text-slate-200 flex items-center gap-1.5">
                <Box className="w-3.5 h-3.5 text-sky-400" />
                立体地砖美术资源
              </span>
              {brush && (
                <button
                  onClick={() =>
                    mutateProject((draft) => {
                      draft.brushes = draft.brushes.filter((b) => !(b.row === tile.row && b.col === tile.col));
                    })
                  }
                  className="text-[10px] text-rose-400 hover:text-rose-300 cursor-pointer"
                >
                  移除模型
                </button>
              )}
            </div>
            {brush ? (
              <>
                <div className="flex items-center gap-2.5">
                  {brushThumb && (
                    <img
                      src={brushThumb}
                      alt=""
                      className="w-11 h-11 rounded border border-[#2f3d56] object-contain bg-[#0b0f17] shrink-0"
                    />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="text-xs text-slate-100 truncate">
                      {brush.source_cache ? "原关解包立体地砖" : brush.name || "主题立体地砖"}
                    </div>
                    <div className="text-[10px] text-slate-400 truncate mt-0.5">
                      {brush.theme && themeMap.get(brush.theme)
                        ? formatThemeDisplayName(themeMap.get(brush.theme)!)
                        : "当前场景资源"}
                    </div>
                  </div>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] text-slate-400">水平旋转</span>
                  <div className="flex items-center gap-1">
                    {[0, 90, 180, 270].map((deg) => (
                      <button
                        key={deg}
                        onClick={() =>
                          mutateProject((draft) => {
                            const b = draft.brushes.find((x) => x.row === tile.row && x.col === tile.col);
                            if (b) b.rotation_deg = deg;
                          })
                        }
                        className={`px-1.5 py-0.5 rounded text-[10px] cursor-pointer ${
                          (brush.rotation_deg || 0) === deg
                            ? "bg-sky-500 text-white"
                            : "bg-[#1b2638] text-slate-300 hover:bg-[#25344d]"
                        }`}
                      >
                        {deg}°
                      </button>
                    ))}
                  </div>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] text-slate-400">高度微调</span>
                  <input
                    type="number"
                    step={0.02}
                    value={brush.z_offset ?? 0}
                    onChange={(e) =>
                      mutateProject((draft) => {
                        const b = draft.brushes.find((x) => x.row === tile.row && x.col === tile.col);
                        if (b) b.z_offset = Number(e.target.value);
                      })
                    }
                    className="w-24 px-2 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200 text-[11px]"
                  />
                </div>
              </>
            ) : (
              <div className="text-[11px] text-slate-500">
                {isFunctionalTile && !tile.hide_default_overlay
                  ? `当前使用「${catTile?.name || "功能地块"}」默认样式`
                  : "使用主题默认地砖"}
              </div>
            )}
          </div>

          {/* Traps on this Tile */}
          {cellTraps.length > 0 && (
            <div className="p-2.5 rounded-lg bg-[#141c2a] border border-amber-500/35 space-y-2">
              <div className="text-[11px] font-medium text-amber-200 flex items-center gap-1.5">
                <Shield className="w-3.5 h-3.5 text-amber-400" />
                此格战场装置（{cellTraps.length}）
              </div>
              <div className="space-y-1.5">
                {cellTraps.map(({ tr, idx }) => {
                  const info = trapMap.get(tr.trap_id);
                  return (
                    <div
                      key={idx}
                      className="p-1.5 rounded bg-[#0e1420] border border-[#25334a] flex items-center gap-2"
                    >
                      {info?.icon_url ? (
                        <img
                          src={info.icon_url}
                          alt=""
                          className="w-8 h-8 rounded object-cover border border-[#2f3d56] bg-[#0a0e16] shrink-0"
                        />
                      ) : (
                        <div className="w-8 h-8 rounded border border-[#2f3d56] bg-[#162032] flex items-center justify-center text-[10px] font-semibold text-amber-300 shrink-0">
                          {(info?.name || "装").slice(0, 2)}
                        </div>
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="text-xs text-slate-100 truncate">
                          {info?.name || "战场装置"}
                          {tr.hidden && <span className="ml-1 text-[10px] text-slate-400">（初始隐藏）</span>}
                        </div>
                        <div className="text-[10px] text-slate-400 truncate">
                          朝向：{DIRECTION_LABELS[tr.direction]}
                          {tr.skill_index ? ` · 技能 ${tr.skill_index}` : ""}
                          {tr.alias ? ` · ${tr.alias}` : ""}
                        </div>
                      </div>
                      <button
                        onClick={() => setSelection({ kind: "trap", index: idx })}
                        className="px-1.5 py-1 rounded bg-[#1b273b] hover:bg-amber-500/25 text-amber-200 text-[10px] flex items-center gap-0.5 shrink-0 cursor-pointer"
                      >
                        编辑
                        <ChevronRight className="w-3 h-3" />
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Props on this Tile */}
          {cellProps.length > 0 && (
            <div className="p-2.5 rounded-lg bg-[#141c2a] border border-purple-500/35 space-y-2">
              <div className="text-[11px] font-medium text-purple-200 flex items-center gap-1.5">
                <Box className="w-3.5 h-3.5 text-purple-400" />
                此格立体摆件（{cellProps.length}）
              </div>
              <div className="space-y-1.5 max-h-40 overflow-y-auto pr-0.5">
                {cellProps.map(({ pr, idx }) => {
                  const pUrl = pr.thumb_url || propThumbUrl(pr.theme || project.theme_id, pr.prop_id);
                  return (
                    <div
                      key={idx}
                      className="p-1.5 rounded bg-[#0e1420] border border-[#25334a] flex items-center gap-2"
                    >
                      <img
                        src={pUrl}
                        alt=""
                        className="w-8 h-8 rounded object-contain border border-[#2f3d56] bg-[#0a0e16] shrink-0"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="text-xs text-slate-100 truncate">{pr.name || "立体摆件"}</div>
                        <div className="text-[10px] text-slate-400 truncate">
                          {pr.layer ? `图层：${pr.layer}` : pr.source_cache ? "原关场景摆件" : "自定义摆件"}
                        </div>
                      </div>
                      <button
                        onClick={() => setSelection({ kind: "prop", index: idx })}
                        className="px-1.5 py-1 rounded bg-[#1b273b] hover:bg-purple-500/25 text-purple-200 text-[10px] flex items-center gap-0.5 shrink-0 cursor-pointer"
                      >
                        编辑
                        <ChevronRight className="w-3 h-3" />
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Waters Covering this Tile */}
          {cellWaters.length > 0 && (
            <div className="p-2.5 rounded-lg bg-[#141c2a] border border-cyan-500/35 space-y-1.5">
              <div className="text-[11px] font-medium text-cyan-200 flex items-center gap-1.5">
                <Droplets className="w-3.5 h-3.5 text-cyan-400" />
                覆盖此格的水面（{cellWaters.length}）
              </div>
              {cellWaters.map(({ w, idx }) => {
                const wInfo = w.water ? waterCatalogMap.get(w.water) : undefined;
                return (
                  <button
                    key={idx}
                    onClick={() => setSelection({ kind: "water", index: idx })}
                    className="w-full p-1.5 rounded bg-[#0e1420] hover:bg-[#172235] border border-[#25334a] flex items-center gap-2 text-left cursor-pointer"
                  >
                    {wInfo?.thumb_url && (
                      <img
                        src={wInfo.thumb_url}
                        alt=""
                        className="w-7 h-7 rounded object-cover border border-cyan-500/40 shrink-0"
                      />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="text-xs text-cyan-200 truncate">{wInfo?.label || w.name || `水面 ${idx + 1}`}</div>
                      <div className="text-[10px] text-slate-400">
                        范围 ({w.r0},{w.c0})–({w.r1},{w.c1})
                      </div>
                    </div>
                    <ChevronRight className="w-3.5 h-3.5 text-cyan-400 shrink-0" />
                  </button>
                );
              })}
            </div>
          )}

          {/* Lights on this Tile */}
          {cellLights.length > 0 && (
            <div className="p-2.5 rounded-lg bg-[#141c2a] border border-yellow-500/35 space-y-1.5">
              <div className="text-[11px] font-medium text-yellow-200 flex items-center gap-1.5">
                <Sun className="w-3.5 h-3.5 text-yellow-400" />
                此格光源（{cellLights.length}）
              </div>
              {cellLights.map(({ lt, idx }) => (
                <button
                  key={idx}
                  onClick={() => setSelection({ kind: "light", index: idx })}
                  className="w-full p-1.5 rounded bg-[#0e1420] hover:bg-[#172235] border border-[#25334a] flex items-center justify-between text-left cursor-pointer"
                >
                  <span className="text-xs text-yellow-200">{lt.name || `光源 ${idx + 1}`}</span>
                  <span className="text-[10px] text-slate-400">
                    强度 {lt.intensity} · 半径 {lt.range}
                  </span>
                </button>
              ))}
            </div>
          )}

          {/* Regions & Routes touching this Tile */}
          {(cellRegions.length > 0 || cellRoutes.length > 0) && (
            <div className="p-2.5 rounded-lg bg-[#141c2a] border border-[#243248] space-y-2">
              {cellRegions.length > 0 && (
                <div className="space-y-1">
                  <div className="text-[10px] text-slate-400 flex items-center gap-1">
                    <MapPin className="w-3 h-3 text-sky-400" />
                    所属命名区域
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {cellRegions.map((rn) => (
                      <button
                        key={rn}
                        onClick={() => setSelection({ kind: "region", name: rn })}
                        className="px-2 py-0.5 rounded-full bg-sky-500/15 hover:bg-sky-500/25 border border-sky-500/40 text-[10px] text-sky-200 cursor-pointer"
                      >
                        {rn}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {cellRoutes.length > 0 && (
                <div className="space-y-1">
                  <div className="text-[10px] text-slate-400 flex items-center gap-1">
                    <RouteIcon className="w-3 h-3 text-rose-400" />
                    关联行进路线
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {cellRoutes.map((cr) => (
                      <button
                        key={`${cr.isExtra}_${cr.index}`}
                        onClick={() => setSelection({ kind: "route", isExtra: cr.isExtra, index: cr.index })}
                        className="px-2 py-0.5 rounded bg-[#0e1420] hover:bg-[#1a2538] border border-[#2a3952] text-[10px] text-slate-200 flex items-center gap-1 cursor-pointer"
                      >
                        <span
                          className="w-2 h-2 rounded-full"
                          style={{
                            backgroundColor:
                              ROUTE_PALETTE[(cr.index + (cr.isExtra ? 4 : 0)) % ROUTE_PALETTE.length],
                          }}
                        />
                        {cr.isExtra ? `支#${cr.index + 1}` : `主#${cr.index + 1}`}（{cr.role}）
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      );
    }

    if (selection.kind === "prop") {
      const prop = project.props[selection.index];
      if (!prop) return null;
      const off = prop.offset || [0, 0, 0];
      const rot = prop.rotation_deg || [0, 0, 0];
      const sc = prop.scale || [1, 1, 1];
      const pThumb = prop.thumb_url || propThumbUrl(prop.theme || project.theme_id, prop.prop_id);
      return (
        <div className="p-3 space-y-3 text-xs">
          <button
            onClick={() => setSelection({ kind: "tile", row: prop.row, col: prop.col })}
            className="text-[11px] text-sky-400 hover:text-sky-300 cursor-pointer"
          >
            ← 返回地块（第 {prop.row} 行，第 {prop.col} 列）
          </button>
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <img
                src={pThumb}
                alt=""
                className="w-10 h-10 rounded border border-[#2f3d56] object-contain bg-[#0b0f17] shrink-0"
              />
              <div className="min-w-0">
                <div className="font-semibold text-slate-100 truncate">{prop.name || "立体摆件"}</div>
                <div className="text-[10px] text-slate-400 truncate">
                  {prop.source_cache
                    ? "原关场景摆件"
                    : prop.theme === "_scanned_decor"
                      ? "全关扫描装饰"
                      : "主题摆件"}
                </div>
              </div>
            </div>
            <button
              onClick={() => {
                mutateProject((draft) => {
                  draft.props.splice(selection.index, 1);
                });
                setSelection(null);
              }}
              className="text-rose-400 hover:text-rose-300 flex items-center gap-1 text-[11px] shrink-0 cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5" />
              删除
            </button>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="text-[11px] text-slate-400">行坐标</label>
              <input
                type="number"
                value={prop.row}
                onChange={(e) => {
                  const nextR = Number(e.target.value);
                  mutateProject((draft) => {
                    const p = draft.props[selection.index];
                    const dr = nextR - p.row;
                    p.row = nextR;
                    if (p.use_world_pos && dr !== 0) {
                      const o: [number, number, number] = [...(p.offset || [0, 0, 0])];
                      o[1] = Number((o[1] + dr).toFixed(4));
                      p.offset = o;
                    }
                  });
                }}
                className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
              />
            </div>
            <div>
              <label className="text-[11px] text-slate-400">列坐标</label>
              <input
                type="number"
                value={prop.col}
                onChange={(e) => {
                  const nextC = Number(e.target.value);
                  mutateProject((draft) => {
                    const p = draft.props[selection.index];
                    const dc = nextC - p.col;
                    p.col = nextC;
                    if (p.use_world_pos && dc !== 0) {
                      const o: [number, number, number] = [...(p.offset || [0, 0, 0])];
                      o[0] = Number((o[0] + dc).toFixed(4));
                      p.offset = o;
                    }
                  });
                }}
                className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
              />
            </div>
          </div>

          <div>
            <label className="text-[11px] text-slate-400">归属装饰图层</label>
            <select
              value={prop.layer || ""}
              onChange={(e) =>
                mutateProject((draft) => {
                  draft.props[selection.index].layer = e.target.value || null;
                })
              }
              className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
            >
              <option value="">默认显示（不分组）</option>
              {project.visual_layers.map((vl) => (
                <option key={vl.name} value={vl.name}>
                  {vl.name}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <div className="text-[11px] text-slate-400">微调偏移（X / Y / 高度）</div>
            <div className="grid grid-cols-3 gap-1.5">
              {[0, 1, 2].map((axis) => (
                <input
                  key={axis}
                  type="number"
                  step={0.1}
                  value={off[axis]}
                  onChange={(e) =>
                    mutateProject((draft) => {
                      const o: [number, number, number] = [...(draft.props[selection.index].offset || [0, 0, 0])];
                      o[axis] = Number(e.target.value);
                      draft.props[selection.index].offset = o;
                    })
                  }
                  className="px-1.5 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
                />
              ))}
            </div>
          </div>

          <div className="space-y-1.5">
            <div className="text-[11px] text-slate-400">旋转角度（度）</div>
            <div className="grid grid-cols-3 gap-1.5">
              {[0, 1, 2].map((axis) => (
                <input
                  key={axis}
                  type="number"
                  step={15}
                  value={rot[axis]}
                  onChange={(e) =>
                    mutateProject((draft) => {
                      const r: [number, number, number] = [...(draft.props[selection.index].rotation_deg || [0, 0, 0])];
                      r[axis] = Number(e.target.value);
                      draft.props[selection.index].rotation_deg = r;
                    })
                  }
                  className="px-1.5 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
                />
              ))}
            </div>
          </div>

          <div className="space-y-1.5">
            <div className="text-[11px] text-slate-400">缩放比例</div>
            <div className="grid grid-cols-3 gap-1.5">
              {[0, 1, 2].map((axis) => (
                <input
                  key={axis}
                  type="number"
                  step={0.1}
                  value={sc[axis]}
                  onChange={(e) =>
                    mutateProject((draft) => {
                      const s: [number, number, number] = [...(draft.props[selection.index].scale || [1, 1, 1])];
                      s[axis] = Number(e.target.value);
                      draft.props[selection.index].scale = s;
                    })
                  }
                  className="px-1.5 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
                />
              ))}
            </div>
          </div>
        </div>
      );
    }

    if (selection.kind === "trap") {
      const tr = project.traps[selection.index];
      if (!tr) return null;
      const info = trapMap.get(tr.trap_id);
      return (
        <div className="p-3 space-y-3 text-xs">
          <button
            onClick={() => setSelection({ kind: "tile", row: tr.row, col: tr.col })}
            className="text-[11px] text-sky-400 hover:text-sky-300 cursor-pointer"
          >
            ← 返回地块（第 {tr.row} 行，第 {tr.col} 列）
          </button>
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              {info?.icon_url ? (
                <img
                  src={info.icon_url}
                  alt=""
                  className="w-10 h-10 rounded border border-[#2f3d56] object-cover bg-[#0b0f17] shrink-0"
                />
              ) : (
                <div className="w-10 h-10 rounded border border-[#2f3d56] bg-[#162032] flex items-center justify-center text-xs font-semibold text-amber-300 shrink-0">
                  {(info?.name || "装").slice(0, 2)}
                </div>
              )}
              <div className="min-w-0">
                <div className="font-semibold text-slate-100 truncate">{info?.name || "战场装置"}</div>
                <div className="text-[10px] text-slate-400">{info?.category || "战场装置"}</div>
              </div>
            </div>
            <button
              onClick={() => {
                mutateProject((draft) => {
                  draft.traps.splice(selection.index, 1);
                });
                setSelection(null);
              }}
              className="text-rose-400 hover:text-rose-300 flex items-center gap-1 text-[11px] shrink-0 cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5" />
              删除
            </button>
          </div>
          {info?.description && <p className="text-[11px] text-slate-400 leading-relaxed">{info.description}</p>}
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="text-[11px] text-slate-400">所在行</label>
              <input
                type="number"
                value={tr.row}
                onChange={(e) =>
                  mutateProject((draft) => {
                    draft.traps[selection.index].row = Number(e.target.value);
                  })
                }
                className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
              />
            </div>
            <div>
              <label className="text-[11px] text-slate-400">所在列</label>
              <input
                type="number"
                value={tr.col}
                onChange={(e) =>
                  mutateProject((draft) => {
                    draft.traps[selection.index].col = Number(e.target.value);
                  })
                }
                className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="text-[11px] text-slate-400">携带技能槽位</label>
              <input
                type="number"
                min={0}
                max={3}
                value={tr.skill_index ?? 0}
                onChange={(e) =>
                  mutateProject((draft) => {
                    draft.traps[selection.index].skill_index = Math.max(0, Number(e.target.value));
                  })
                }
                className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
              />
            </div>
            <div>
              <label className="text-[11px] text-slate-400">技能等级</label>
              <input
                type="number"
                min={1}
                max={10}
                value={tr.main_skill_lvl ?? 1}
                onChange={(e) =>
                  mutateProject((draft) => {
                    draft.traps[selection.index].main_skill_lvl = Math.max(1, Number(e.target.value));
                  })
                }
                className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
              />
            </div>
          </div>
          {tr.extra_bb && tr.extra_bb.length > 0 && (
            <div className="p-2 rounded bg-[#141c2a] border border-[#232f42] space-y-1">
              <div className="text-[10px] text-slate-400">装置附加参数</div>
              <div className="flex flex-wrap gap-1">
                {tr.extra_bb.map((bb, bi) => (
                  <span
                    key={bi}
                    className="px-1.5 py-0.5 rounded bg-[#0c111b] border border-[#243248] text-[10px] text-slate-300"
                  >
                    {bb.key}: {bb.valueStr ?? bb.value ?? 0}
                  </span>
                ))}
              </div>
            </div>
          )}
          <div>
            <label className="text-[11px] text-slate-400">朝向</label>
            <div className="grid grid-cols-4 gap-1 mt-1">
              {(["UP", "RIGHT", "DOWN", "LEFT"] as const).map((d) => (
                <button
                  key={d}
                  onClick={() =>
                    mutateProject((draft) => {
                      draft.traps[selection.index].direction = d;
                    })
                  }
                  className={`py-1 rounded border text-[11px] ${
                    tr.direction === d
                      ? "border-amber-400 bg-amber-500/20 text-amber-200"
                      : "border-[#243044] bg-[#141c2a] text-slate-300"
                  }`}
                >
                  {DIRECTION_LABELS[d]}
                </button>
              ))}
            </div>
          </div>
          <div>
            <label className="text-[11px] text-slate-400">装置别名（供阶段规则激活/撤除）</label>
            <input
              value={tr.alias || ""}
              onChange={(e) =>
                mutateProject((draft) => {
                  draft.traps[selection.index].alias = e.target.value || null;
                })
              }
              placeholder="例如：北侧供能塔"
              className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
            />
          </div>
          <label className="flex items-center gap-2 text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={Boolean(tr.hidden)}
              onChange={(e) =>
                mutateProject((draft) => {
                  draft.traps[selection.index].hidden = e.target.checked;
                })
              }
              className="accent-amber-400"
            />
            开局初始隐藏（由阶段规则激活）
          </label>
        </div>
      );
    }

    if (selection.kind === "water") {
      const w = project.waters[selection.index];
      if (!w) return null;
      const isShallowPreset = (w.surface_z ?? -0.025) <= 0.0 && (w.basin_depth ?? 0.0) <= 0.05;
      return (
        <div className="p-3 space-y-3 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-cyan-300 truncate">{w.name || `水面 ${selection.index + 1}`}</span>
            <div className="flex items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={() => toggleWaterItemHidden2D(selection.index)}
                title={w.hidden_2d ? "在平面画布中显示该水面" : "在平面画布中隐藏该水面（不影响立体预览）"}
                className={`px-1.5 py-0.5 rounded border text-[10px] flex items-center gap-1 cursor-pointer ${
                  w.hidden_2d
                    ? "border-[#2a3850] bg-[#141c2a] text-slate-400 hover:text-slate-200"
                    : "border-cyan-500/45 bg-cyan-500/15 text-cyan-200"
                }`}
              >
                {w.hidden_2d ? <EyeOff className="w-3 h-3" /> : <Eye className="w-3 h-3" />}
                <span>{w.hidden_2d ? "平面已隐藏" : "平面可见"}</span>
              </button>
              <button
                onClick={() => {
                  mutateProject((draft) => {
                    draft.waters.splice(selection.index, 1);
                  });
                  setSelection(null);
                }}
                className="text-rose-400 hover:text-rose-300 flex items-center gap-1 text-[11px] cursor-pointer"
              >
                <Trash2 className="w-3.5 h-3.5" />
                删除
              </button>
            </div>
          </div>
          <div className="space-y-1">
            <div className="text-[11px] text-slate-400">水面形态预设</div>
            <div className="grid grid-cols-2 gap-1.5">
              <button
                onClick={() =>
                  mutateProject((draft) => {
                    draft.waters[selection.index].surface_z = -0.025;
                    draft.waters[selection.index].basin_depth = 0.0;
                  })
                }
                className={`py-1.5 px-2 rounded border text-[11px] transition-colors ${
                  isShallowPreset
                    ? "border-cyan-400 bg-cyan-500/20 text-cyan-200 font-medium"
                    : "border-[#243044] bg-[#141c2a] text-slate-300 hover:border-slate-500"
                }`}
              >
                浅水漫过地面
              </button>
              <button
                onClick={() =>
                  mutateProject((draft) => {
                    draft.waters[selection.index].surface_z = 0.12;
                    draft.waters[selection.index].basin_depth = 0.5;
                  })
                }
                className={`py-1.5 px-2 rounded border text-[11px] transition-colors ${
                  !isShallowPreset
                    ? "border-cyan-400 bg-cyan-500/20 text-cyan-200 font-medium"
                    : "border-[#243044] bg-[#141c2a] text-slate-300 hover:border-slate-500"
                }`}
              >
                深水凹槽池
              </button>
            </div>
            <div className="text-[10px] text-slate-500">
              普通地面推荐「浅水漫过地面」；深水区/地穴凹槽推荐「深水凹槽池」。
            </div>
          </div>
          <div className="grid grid-cols-2 gap-2">
            {(
              [
                { label: "起始行", field: "r0", val: w.r0 },
                { label: "结束行", field: "r1", val: w.r1 },
                { label: "起始列", field: "c0", val: w.c0 },
                { label: "结束列", field: "c1", val: w.c1 },
              ] as const
            ).map((it) => (
              <div key={it.field}>
                <label className="text-[11px] text-slate-400">{it.label}</label>
                <input
                  type="number"
                  value={it.val}
                  onChange={(e) =>
                    mutateProject((draft) => {
                      draft.waters[selection.index][it.field] = Number(e.target.value);
                    })
                  }
                  className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
                />
              </div>
            ))}
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="text-[11px] text-slate-400">水面高度偏移</label>
              <input
                type="number"
                step={0.01}
                value={w.surface_z ?? -0.025}
                onChange={(e) =>
                  mutateProject((draft) => {
                    draft.waters[selection.index].surface_z = Number(e.target.value);
                  })
                }
                className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
              />
            </div>
            <div>
              <label className="text-[11px] text-slate-400">水池深度</label>
              <input
                type="number"
                step={0.05}
                value={w.basin_depth ?? 0.0}
                onChange={(e) =>
                  mutateProject((draft) => {
                    draft.waters[selection.index].basin_depth = Number(e.target.value);
                  })
                }
                className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
              />
            </div>
          </div>
        </div>
      );
    }

    if (selection.kind === "light") {
      const lt = project.lights[selection.index];
      if (!lt) return null;
      return (
        <div className="p-3 space-y-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-yellow-300">{lt.name || `光源 ${selection.index + 1}`}</span>
            <button
              onClick={() => {
                mutateProject((draft) => {
                  draft.lights.splice(selection.index, 1);
                });
                setSelection(null);
              }}
              className="text-rose-400 hover:text-rose-300 flex items-center gap-1 text-[11px]"
            >
              <Trash2 className="w-3.5 h-3.5" />
              删除
            </button>
          </div>
          <div className="grid grid-cols-3 gap-1.5">
            <div>
              <label className="text-[11px] text-slate-400">强度</label>
              <input
                type="number"
                step={0.2}
                value={lt.intensity}
                onChange={(e) =>
                  mutateProject((draft) => {
                    draft.lights[selection.index].intensity = Number(e.target.value);
                  })
                }
                className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
              />
            </div>
            <div>
              <label className="text-[11px] text-slate-400">半径</label>
              <input
                type="number"
                step={0.5}
                value={lt.range}
                onChange={(e) =>
                  mutateProject((draft) => {
                    draft.lights[selection.index].range = Number(e.target.value);
                  })
                }
                className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
              />
            </div>
            <div>
              <label className="text-[11px] text-slate-400">悬高</label>
              <input
                type="number"
                step={0.2}
                value={lt.height}
                onChange={(e) =>
                  mutateProject((draft) => {
                    draft.lights[selection.index].height = Number(e.target.value);
                  })
                }
                className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
              />
            </div>
          </div>
        </div>
      );
    }

    if (selection.kind === "region") {
      const reg = project.regions[selection.name];
      if (!reg) return null;
      const isHidden = !showRegions2D || Boolean(hiddenRegions2D[selection.name]);
      return (
        <div className="p-3 space-y-3 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-sky-300 truncate">命名区域：{selection.name}</span>
            <div className="flex items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={() => {
                  if (!showRegions2D) {
                    toggleShowRegions2D();
                    if (hiddenRegions2D[selection.name]) toggleRegionHidden2D(selection.name);
                  } else {
                    toggleRegionHidden2D(selection.name);
                  }
                }}
                className="px-2 py-0.5 rounded bg-[#182336] hover:bg-[#23324d] border border-[#2b3c59] text-slate-200 text-[11px] flex items-center gap-1 cursor-pointer"
              >
                {isHidden ? <EyeOff className="w-3 h-3 text-slate-400" /> : <Eye className="w-3 h-3 text-amber-400" />}
                <span>{isHidden ? "显示" : "隐藏"}</span>
              </button>
              <button
                onClick={() => {
                  mutateProject((draft) => {
                    delete draft.regions[selection.name];
                  });
                  setSelection(null);
                }}
                className="text-rose-400 hover:text-rose-300 text-[11px] cursor-pointer"
              >
                删除区域
              </button>
            </div>
          </div>
          <div className="text-[11px] text-slate-400">
            包含 {reg.tiles.length} 个涂刷格子、{reg.rects.length} 个矩形范围。使用左侧区域画笔或橡皮擦可在画布上直接增减范围。
          </div>
          <button
            onClick={() =>
              mutateProject((draft) => {
                if (draft.regions[selection.name]) {
                  draft.regions[selection.name].tiles = [];
                  draft.regions[selection.name].rects = [];
                }
              })
            }
            className="px-2.5 py-1 rounded bg-[#1a2436] hover:bg-[#23314a] text-slate-300 text-[11px]"
          >
            清空全部范围格子
          </button>
        </div>
      );
    }

    if (selection.kind === "route") {
      return (
        <RouteInspector
          key={`${selection.isExtra ? "e" : "m"}_${selection.index}`}
          isExtra={selection.isExtra}
          index={selection.index}
        />
      );
    }

    if (selection.kind === "enemy") {
      return <EnemyInspector enemyId={selection.id} />;
    }

    if (selection.kind === "action") {
      const r = selection.ref;
      const k =
        r.scope === "main"
          ? `m_${r.waveIdx}_${r.fragIdx}_${r.actIdx}`
          : `b_${r.branchName}_${r.phaseIdx}_${r.actIdx}`;
      return <ActionInspector key={k} refTarget={r} />;
    }

    return null;
  };

  return <>{renderInspectorBody()}</>;
};

export const RightInspector: React.FC = () => {
  const project = useProjectStore((s) => s.project);
  const viewMode = useWorkspaceStore((s) => s.viewMode);
  const selection = useWorkspaceStore((s) => s.selection);
  const rightCollapsed = useWorkspaceStore((s) => s.rightCollapsed);
  const setRightCollapsed = useWorkspaceStore((s) => s.setRightCollapsed);

  if (!project) return null;
  if (rightCollapsed) return null;
  if (!selection && viewMode !== "split") return null;

  return (
    <aside className="w-[310px] shrink-0 bg-[#111722] border-l border-[#243044] flex flex-col h-full overflow-hidden">
      {viewMode === "split" && <PreviewViewport />}
      <div className="px-3 py-2 border-b border-[#1f293b] flex items-center justify-between gap-2 text-xs font-semibold text-slate-300 shrink-0">
        <div className="flex items-center gap-1.5">
          <SlidersHorizontal className="w-3.5 h-3.5 text-slate-400" />
          <span>属性检查器</span>
        </div>
        <button
          type="button"
          onClick={() => setRightCollapsed(true)}
          title="收起右侧栏"
          className="p-0.5 rounded text-slate-500 hover:text-slate-200 hover:bg-[#1a2436] cursor-pointer"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      </div>
      <div className="flex-1 overflow-y-auto">
        <InspectorContent />
      </div>
    </aside>
  );
};
