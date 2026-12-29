import React, { useEffect, useMemo, useState } from "react";
import { Eye, EyeOff, Layers, Plus, RotateCcw, Search, Sparkles, Sun, Trash2, Waves } from "lucide-react";
import { brushThumbUrl, propThumbUrl, surfaceThumbUrl, waterThumbUrl } from "../api/client";
import {
  BASE_TERRAINS,
  MOOD_LABELS,
  SHADOW_PROFILE_LABELS,
  SURFACE_SLOTS,
  formatThemeDisplayName,
} from "../engine/labels";
import { useCatalogStore } from "../store/catalogStore";
import { useProjectStore } from "../store/projectStore";
import { useSessionStore } from "../store/sessionStore";
import { useWorkspaceStore } from "../store/workspaceStore";

const PROP_PAGE_SIZE = 36;

export const Layer1Panel: React.FC = () => {
  const project = useProjectStore((s) => s.project);
  const themes = useCatalogStore((s) => s.themes);
  const themeDetails = useCatalogStore((s) => s.themeDetails);
  const ensureThemeDetail = useCatalogStore((s) => s.ensureThemeDetail);
  const waters = useCatalogStore((s) => s.waters);
  const moods = useCatalogStore((s) => s.moods);
  const shadowProfiles = useCatalogStore((s) => s.shadowProfiles);

  const activeTool = useWorkspaceStore((s) => s.activeTool);
  const selectedBaseTileKey = useWorkspaceStore((s) => s.selectedBaseTileKey);
  const setSelectedBaseTileKey = useWorkspaceStore((s) => s.setSelectedBaseTileKey);
  const selectedSurfacePattern = useWorkspaceStore((s) => s.selectedSurfacePattern);
  const openSurfacePicker = useWorkspaceStore((s) => s.openSurfacePicker);
  const setGlobalSurfaceOverride = useProjectStore((s) => s.setGlobalSurfaceOverride);
  const selectedBrush = useWorkspaceStore((s) => s.selectedBrush);
  const setSelectedBrush = useWorkspaceStore((s) => s.setSelectedBrush);
  const selectedWater = useWorkspaceStore((s) => s.selectedWater);
  const setSelectedWater = useWorkspaceStore((s) => s.setSelectedWater);
  const selectedProp = useWorkspaceStore((s) => s.selectedProp);
  const setSelectedProp = useWorkspaceStore((s) => s.setSelectedProp);
  const selectedLightKind = useWorkspaceStore((s) => s.selectedLightKind);
  const setSelectedLightKind = useWorkspaceStore((s) => s.setSelectedLightKind);
  const setSelection = useWorkspaceStore((s) => s.setSelection);
  const showWaters2D = useWorkspaceStore((s) => s.showWaters2D);
  const toggleShowWaters2D = useWorkspaceStore((s) => s.toggleShowWaters2D);
  const toggleWaterItemHidden2D = useProjectStore((s) => s.toggleWaterItemHidden2D);
  const mutateProject = useProjectStore((s) => s.mutateProject);
  const showToast = useSessionStore((s) => s.showToast);

  const [themeQuery, setThemeQuery] = useState("");
  const [showThemePicker, setShowThemePicker] = useState(false);
  const [brushThemeId, setBrushThemeId] = useState<string>("");
  const [brushQuery, setBrushQuery] = useState("");
  const [waterQuery, setWaterQuery] = useState("");
  const [propThemeId, setPropThemeId] = useState<string>("");
  const [propQuery, setPropQuery] = useState("");
  const [propPage, setPropPage] = useState(0);
  const [decorStatusFilter, setDecorStatusFilter] = useState<"all" | "rejected" | "pending">("all");
  const [targetPropLayer, setTargetPropLayer] = useState<string>("");
  const [newLayerName, setNewLayerName] = useState("");

  const activeThemeId = project?.theme_id || "";
  const effectiveBrushTheme = brushThemeId || activeThemeId;
  const effectivePropTheme = propThemeId || activeThemeId;

  useEffect(() => {
    if (effectiveBrushTheme) {
      void ensureThemeDetail(effectiveBrushTheme).catch((err: unknown) => {
        showToast(`主题地砖加载失败：${err instanceof Error ? err.message : String(err)}`, "err");
      });
    }
  }, [effectiveBrushTheme, ensureThemeDetail, showToast]);

  useEffect(() => {
    if (effectivePropTheme) {
      void ensureThemeDetail(effectivePropTheme).catch((err: unknown) => {
        showToast(`主题装饰加载失败：${err instanceof Error ? err.message : String(err)}`, "err");
      });
    }
  }, [effectivePropTheme, ensureThemeDetail, showToast]);

  useEffect(() => {
    if (activeTool === "place_prop") {
      void ensureThemeDetail("_scanned_decor").catch((err: unknown) => {
        showToast(`扫描装饰库加载失败：${err instanceof Error ? err.message : String(err)}`, "err");
      });
    }
  }, [activeTool, ensureThemeDetail, showToast]);

  const themeMap = useMemo(() => {
    const m = new Map<string, (typeof themes)[number]>();
    for (const t of themes) m.set(t.canonical_id, t);
    return m;
  }, [themes]);

  const currentTheme = themeMap.get(activeThemeId);

  const filteredThemes = useMemo(() => {
    const q = themeQuery.trim().toLowerCase();
    if (!q) return themes;
    return themes.filter(
      (t) =>
        (t.activity_name || "").toLowerCase().includes(q) ||
        (t.official_name || "").toLowerCase().includes(q) ||
        (t.official_code || "").toLowerCase().includes(q)
    );
  }, [themes, themeQuery]);

  const brushList = useMemo(() => {
    const detail = themeDetails[effectiveBrushTheme];
    const list = detail?.brushes || [];
    const q = brushQuery.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (b) => (b.name || "").toLowerCase().includes(q) || (b.role || "").toLowerCase().includes(q) || b.brush_id.toLowerCase().includes(q)
    );
  }, [themeDetails, effectiveBrushTheme, brushQuery]);

  const filteredWaters = useMemo(() => {
    const q = waterQuery.trim().toLowerCase();
    if (!q) return waters;
    return waters.filter((w) => {
      const t = themeMap.get(w.canonical_theme_id);
      const hay = `${w.label || ""} ${w.activity_name || ""} ${t?.activity_name || ""} ${t?.official_name || ""}`.toLowerCase();
      return hay.includes(q);
    });
  }, [waters, waterQuery, themeMap]);

  const scannedDecorDetail = themeDetails["_scanned_decor"];
  const scannedDecorCounts = useMemo(() => {
    const all = scannedDecorDetail?.props || [];
    let rejected = 0;
    let pending = 0;
    for (const p of all) {
      if (p.review_status === "rejected") rejected += 1;
      else pending += 1;
    }
    return { total: all.length, rejected, pending };
  }, [scannedDecorDetail]);

  const propList = useMemo(() => {
    const detail = themeDetails[effectivePropTheme];
    let list = detail?.props || [];
    if (effectivePropTheme === "_scanned_decor" && decorStatusFilter !== "all") {
      list = list.filter((p) =>
        decorStatusFilter === "rejected"
          ? p.review_status === "rejected"
          : p.review_status !== "rejected"
      );
    }
    const q = propQuery.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (p) =>
        (p.name || "").toLowerCase().includes(q) ||
        (p.role || "").toLowerCase().includes(q) ||
        (p.source_activity || "").toLowerCase().includes(q) ||
        (p.source_stage_code || "").toLowerCase().includes(q) ||
        (p.source_stage_name || "").toLowerCase().includes(q) ||
        (p.source_go || "").toLowerCase().includes(q) ||
        p.prop_id.toLowerCase().includes(q)
    );
  }, [themeDetails, effectivePropTheme, propQuery, decorStatusFilter]);

  const propPageCount = Math.max(1, Math.ceil(propList.length / PROP_PAGE_SIZE));
  const safePropPage = Math.min(propPage, propPageCount - 1);
  const visibleProps = propList.slice(safePropPage * PROP_PAGE_SIZE, (safePropPage + 1) * PROP_PAGE_SIZE);

  if (!project) return null;

  const toolTitleMap: Record<string, string> = {
    select: "基础地形库",
    paint_base: "基础地形库",
    paint_surface: "地砖花纹库",
    paint_brush: "立体地砖笔刷库",
    paint_water: "官方水面材质库",
    place_prop: "立体装饰摆件与图层",
    place_light: "光源与光影氛围",
    erase: "橡皮擦清理工具",
  };
  const activeToolTitle = toolTitleMap[activeTool] || "表现层工具库";

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Focused Tool Header */}
      <div className="px-3 py-2 border-b border-[#243044] bg-[#0e141f] flex items-center justify-between shrink-0">
        <span className="text-xs font-semibold text-sky-300">{activeToolTitle}</span>
      </div>

      <div className="flex-1 overflow-y-auto p-3 space-y-4">
        {(activeTool === "paint_base" || activeTool === "select") && (
          <>
            {/* Theme Selector */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-300">场景主题风格</h3>
                <button
                  onClick={() => setShowThemePicker((v) => !v)}
                  className="text-[11px] text-sky-400 hover:text-sky-300"
                >
                  {showThemePicker ? "收起列表" : `更换主题（共 ${themes.length} 套）`}
                </button>
              </div>

              <div className="flex items-center gap-2.5 p-2 rounded-lg bg-[#161e2e] border border-[#253247]">
                {currentTheme?.thumbnail_url ? (
                  <img
                    src={currentTheme.thumbnail_url}
                    alt=""
                    className="w-16 h-10 object-cover rounded border border-[#2d3b52] shrink-0"
                  />
                ) : (
                  <div className="w-16 h-10 rounded bg-[#1d273a] shrink-0" />
                )}
                <div className="min-w-0 flex-1">
                  <div className="text-xs font-medium text-slate-100 truncate">
                    {currentTheme ? formatThemeDisplayName(currentTheme) : "默认主题"}
                  </div>
                  <div className="text-[11px] text-slate-400 truncate mt-0.5">
                    {currentTheme?.official_code || "官方场景"} · {currentTheme?.brush_count ?? 0} 地砖 · {currentTheme?.prop_count ?? 0} 摆件
                  </div>
                </div>
              </div>

              {showThemePicker && (
                <div className="p-2 rounded-lg bg-[#0d121b] border border-[#243044] space-y-2">
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
                    <input
                      value={themeQuery}
                      onChange={(e) => setThemeQuery(e.target.value)}
                      placeholder="搜索活动名或关卡代号…"
                      className="w-full pl-8 pr-2 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200 focus:outline-none focus:border-sky-500"
                    />
                  </div>
                  <div className="max-h-52 overflow-y-auto grid grid-cols-2 gap-1.5 pr-0.5">
                    {filteredThemes.slice(0, 60).map((t) => {
                      const active = t.canonical_id === project.theme_id;
                      return (
                        <button
                          key={t.canonical_id}
                          onClick={() => {
                            mutateProject((draft) => {
                              draft.theme_id = t.canonical_id;
                            });
                            void ensureThemeDetail(t.canonical_id).catch((err: unknown) => {
                              showToast(
                                `主题素材加载失败：${err instanceof Error ? err.message : String(err)}`,
                                "err"
                              );
                            });
                            setShowThemePicker(false);
                          }}
                          className={`text-left rounded overflow-hidden border transition-all ${
                            active
                              ? "border-sky-400 bg-sky-500/15"
                              : "border-[#232f42] bg-[#151d2c] hover:border-slate-500"
                          }`}
                        >
                          <img
                            src={t.thumbnail_url}
                            alt=""
                            loading="lazy"
                            className="w-full h-12 object-cover bg-[#0b0f17]"
                          />
                          <div className="p-1.5">
                            <div className="text-[11px] text-slate-200 font-medium truncate">
                              {t.activity_name || t.official_name}
                            </div>
                            <div className="text-[10px] text-slate-400 truncate">{t.official_code}</div>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </section>

            {/* Base Terrain Palette */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-300">基础地形</h3>
                <span className="text-[11px] text-slate-500">点击格子或拖动涂刷</span>
              </div>
              <div className="grid grid-cols-3 gap-1.5">
                {BASE_TERRAINS.map((bt) => {
                  const selected = activeTool === "paint_base" && selectedBaseTileKey === bt.tile_key;
                  return (
                    <button
                      key={bt.tile_key}
                      onClick={() => setSelectedBaseTileKey(bt.tile_key)}
                      className={`flex items-center gap-1.5 px-2 py-1.5 rounded border text-left transition-all ${
                        selected
                          ? "border-sky-400 bg-sky-500/20 text-sky-200"
                          : "border-[#253247] bg-[#161e2e] text-slate-300 hover:border-slate-500"
                      }`}
                    >
                      <span
                        className="w-3.5 h-3.5 rounded-sm border shrink-0"
                        style={{ backgroundColor: bt.color, borderColor: bt.borderColor }}
                      />
                      <span className="text-[11px] truncate">{bt.shortLabel}</span>
                    </button>
                  );
                })}
              </div>
            </section>
          </>
        )}

        {activeTool === "paint_surface" && (
          <>
            {/* Global 6-Slot Surface Overrides */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-300">整图地砖花纹替换</h3>
                <span className="text-[11px] text-slate-500">支持跨主题混搭</span>
              </div>
              <div className="grid grid-cols-2 gap-1.5">
                {SURFACE_SLOTS.slice(0, 6).map((slot) => {
                  const ov = project.surface_overrides?.[slot.key];
                  const thumbTheme = ov?.theme_id || project.theme_id;
                  const thumbSlot = ov?.slot || slot.key;
                  const sourceTheme = ov ? themeMap.get(ov.theme_id) : null;
                  return (
                    <div
                      key={slot.key}
                      className={`rounded-lg border p-1.5 bg-[#151d2b] transition-colors ${
                        ov ? "border-amber-500/50" : "border-[#232f42]"
                      }`}
                    >
                      <div className="flex items-center gap-2">
                        <button
                          onClick={() => openSurfacePicker({ scope: "global", slot: slot.key })}
                          title={`更换${slot.label}花纹`}
                          className="w-10 h-10 rounded border border-[#2f3d56] overflow-hidden shrink-0 bg-[#0c111a] hover:border-sky-400"
                        >
                          <img
                            src={surfaceThumbUrl(thumbTheme, thumbSlot)}
                            alt={slot.label}
                            className="w-full h-full object-cover"
                          />
                        </button>
                        <div className="min-w-0 flex-1">
                          <div className="text-[11px] font-medium text-slate-200 truncate">{slot.label}</div>
                          <div className="text-[10px] text-slate-400 truncate">
                            {ov ? sourceTheme?.activity_name || "自定义花纹" : "跟随当前主题"}
                          </div>
                          <div className="flex items-center gap-1.5 mt-1">
                            <button
                              onClick={() => openSurfacePicker({ scope: "global", slot: slot.key })}
                              className="text-[10px] text-sky-400 hover:text-sky-300"
                            >
                              更换
                            </button>
                            {ov && (
                              <button
                                onClick={() => setGlobalSurfaceOverride(slot.key, null)}
                                className="text-[10px] text-slate-400 hover:text-rose-400 flex items-center gap-0.5"
                              >
                                <RotateCcw className="w-2.5 h-2.5" />
                                还原
                              </button>
                            )}
                          </div>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>

            {/* Per-cell Surface Pattern Brush */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-300">逐格花纹笔刷</h3>
                <button
                  onClick={() => openSurfacePicker({ scope: "brush" })}
                  className="text-[11px] text-sky-400 hover:text-sky-300"
                >
                  浏览全部花纹库
                </button>
              </div>
              <button
                onClick={() => openSurfacePicker({ scope: "brush" })}
                className={`w-full flex items-center gap-2.5 p-2 rounded-lg border text-left transition-all ${
                  activeTool === "paint_surface"
                    ? "border-sky-400 bg-sky-500/15"
                    : "border-[#243044] bg-[#151d2b] hover:border-slate-500"
                }`}
              >
                {selectedSurfacePattern ? (
                  <img
                    src={surfaceThumbUrl(selectedSurfacePattern.theme_id, selectedSurfacePattern.slot)}
                    alt=""
                    className="w-10 h-10 rounded border border-[#2f3d56] object-cover shrink-0"
                  />
                ) : (
                  <div className="w-10 h-10 rounded border border-dashed border-[#34445e] flex items-center justify-center text-[10px] text-slate-500 shrink-0">
                    未选
                  </div>
                )}
                <div className="min-w-0 flex-1">
                  <div className="text-xs text-slate-200 font-medium truncate">
                    {selectedSurfacePattern
                      ? `${themeMap.get(selectedSurfacePattern.theme_id)?.activity_name || "官方主题"}`
                      : "点击选择单格涂刷底纹"}
                  </div>
                  <div className="text-[11px] text-slate-400 truncate">
                    {selectedSurfacePattern ? "已在画布启用逐格涂刷，拖动绘制" : "可在任意单格铺设不同主题的地面或高台花纹"}
                  </div>
                </div>
              </button>
            </section>
          </>
        )}

        {activeTool === "paint_brush" && (
          <>
            {/* 3D Tile Brushes */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-300">立体地砖笔刷</h3>
                <span className="text-[11px] text-slate-500">{brushList.length} 款</span>
              </div>
              <div className="flex gap-1.5">
                <select
                  value={effectiveBrushTheme}
                  onChange={(e) => setBrushThemeId(e.target.value)}
                  className="flex-1 min-w-0 px-2 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200 focus:outline-none focus:border-sky-500"
                >
                  {themes.map((t) => (
                    <option key={t.canonical_id} value={t.canonical_id}>
                      {formatThemeDisplayName(t)} ({t.brush_count})
                    </option>
                  ))}
                </select>
                <input
                  value={brushQuery}
                  onChange={(e) => setBrushQuery(e.target.value)}
                  placeholder="筛选…"
                  className="w-24 px-2 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200 focus:outline-none focus:border-sky-500"
                />
              </div>
              {brushList.length === 0 ? (
                <div className="text-xs text-slate-500 text-center py-4 bg-[#131a27] rounded border border-[#1f2a3c]">
                  当前主题暂无立体地砖笔刷
                </div>
              ) : (
                <div className="grid grid-cols-3 gap-1.5 pr-0.5">
                  {brushList.map((b, idx) => {
                    const isSel =
                      activeTool === "paint_brush" &&
                      selectedBrush?.theme_id === effectiveBrushTheme &&
                      selectedBrush?.brush_id === b.brush_id;
                    return (
                      <button
                        key={b.brush_id}
                        onClick={() => setSelectedBrush({ theme_id: effectiveBrushTheme, brush_id: b.brush_id })}
                        title={b.name || `地砖 ${idx + 1}`}
                        className={`group rounded-lg border p-1 flex flex-col items-center gap-1 transition-all ${
                          isSel
                            ? "border-sky-400 bg-sky-500/20"
                            : "border-[#232f42] bg-[#151d2c] hover:border-slate-500"
                        }`}
                      >
                        <div className="w-full aspect-square rounded bg-[#0c111a] overflow-hidden flex items-center justify-center">
                          <img
                            src={b.thumb_url || brushThumbUrl(effectiveBrushTheme, b.brush_id)}
                            alt=""
                            loading="lazy"
                            className="w-full h-full object-contain"
                          />
                        </div>
                        <span className="text-[10px] text-slate-300 truncate w-full text-center">
                          {b.name || `地砖 ${idx + 1}`}
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}
            </section>
          </>
        )}

        {activeTool === "paint_water" && (
          <>
            {/* 2D Water Layer Visibility Switch */}
            <div className="flex items-center justify-between px-2.5 py-2 rounded-lg bg-[#141d2c] border border-[#23324a]">
              <div className="min-w-0">
                <div className="text-xs font-medium text-slate-200">2D 画布显示水面</div>
                <div className="text-[10px] text-slate-500">仅控制平面视图，不影响立体预览</div>
              </div>
              <button
                type="button"
                onClick={toggleShowWaters2D}
                className={`px-2 py-1 rounded-md border text-[11px] flex items-center gap-1 shrink-0 cursor-pointer transition-colors ${
                  showWaters2D
                    ? "border-cyan-400/60 bg-cyan-500/20 text-cyan-200"
                    : "border-[#2a3850] bg-[#101724] text-slate-400 hover:text-slate-200"
                }`}
              >
                {showWaters2D ? <Eye className="w-3.5 h-3.5" /> : <EyeOff className="w-3.5 h-3.5" />}
                <span>{showWaters2D ? "显示中" : "已隐藏"}</span>
              </button>
            </div>

            {/* Official Waters */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                  <Waves className="w-3.5 h-3.5 text-cyan-400" />
                  官方水面样式（{waters.length}）
                </h3>
                <span className="text-[11px] text-slate-500">画布框选铺设</span>
              </div>
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
                <input
                  value={waterQuery}
                  onChange={(e) => setWaterQuery(e.target.value)}
                  placeholder="搜索活动名或水面风格…"
                  className="w-full pl-8 pr-2 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200 focus:outline-none focus:border-sky-500"
                />
              </div>
              <div className="grid grid-cols-3 gap-1.5 pr-0.5">
                {filteredWaters.map((w, idx) => {
                  const key = w.water_key || `${w.canonical_theme_id}:${w.water_id}`;
                  const themeObj = themeMap.get(w.canonical_theme_id);
                  const displayLabel = w.label || themeObj?.activity_name || `水面 ${idx + 1}`;
                  const isSel = activeTool === "paint_water" && selectedWater?.water_key === key;
                  return (
                    <button
                      key={`${key}_${idx}`}
                      onClick={() =>
                        setSelectedWater({
                          water_key: key,
                          theme_id: w.canonical_theme_id,
                          label: displayLabel,
                        })
                      }
                      title={displayLabel}
                      className={`rounded-lg border p-1 flex flex-col items-center gap-1 transition-all ${
                        isSel
                          ? "border-cyan-400 bg-cyan-500/20"
                          : "border-[#232f42] bg-[#151d2c] hover:border-slate-500"
                      }`}
                    >
                      <div className="w-full aspect-square rounded bg-gradient-to-br from-cyan-900/70 to-blue-950 overflow-hidden">
                        <img
                          src={w.thumb_url || waterThumbUrl(w.canonical_theme_id, w.index ?? 0)}
                          alt=""
                          loading="lazy"
                          className="w-full h-full object-cover"
                        />
                      </div>
                      <span className="text-[10px] text-slate-300 truncate w-full text-center">{displayLabel}</span>
                    </button>
                  );
                })}
              </div>
            </section>

            {/* Existing Waters List */}
            {project.waters.length > 0 && (
              <section className="space-y-1.5 pt-2 border-t border-[#1f2a3c]">
                <h3 className="text-xs font-semibold text-slate-300">当前地图水面（{project.waters.length}）</h3>
                {project.waters.map((w, idx) => (
                  <div
                    key={idx}
                    onClick={() => setSelection({ kind: "water", index: idx })}
                    className={`flex items-center justify-between gap-1 px-2 py-1.5 rounded bg-[#151d2b] border border-[#232f42] hover:border-cyan-400/60 cursor-pointer text-xs ${
                      w.hidden_2d ? "opacity-60" : ""
                    }`}
                  >
                    <span className="truncate text-cyan-200 flex-1 min-w-0">
                      {w.name || `水面 ${idx + 1}`} · ({w.r0},{w.c0})–({w.r1},{w.c1})
                    </span>
                    <div className="flex items-center gap-0.5 shrink-0">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          toggleWaterItemHidden2D(idx);
                        }}
                        title={w.hidden_2d ? "在平面画布中显示该水面" : "在平面画布中隐藏该水面"}
                        className="p-0.5 text-slate-400 hover:text-cyan-300 cursor-pointer"
                      >
                        {w.hidden_2d ? (
                          <EyeOff className="w-3.5 h-3.5 text-slate-500" />
                        ) : (
                          <Eye className="w-3.5 h-3.5 text-cyan-400" />
                        )}
                      </button>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          mutateProject((draft) => {
                            draft.waters.splice(idx, 1);
                          });
                        }}
                        className="p-0.5 text-slate-500 hover:text-rose-400 cursor-pointer"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </section>
            )}
          </>
        )}

        {activeTool === "place_prop" && (
          <>
            {/* Visual Layers */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                  <Layers className="w-3.5 h-3.5 text-amber-400" />
                  装饰视觉图层
                </h3>
                <span className="text-[11px] text-slate-500">可由阶段规则切换显隐</span>
              </div>
              <div className="flex gap-1.5">
                <input
                  value={newLayerName}
                  onChange={(e) => setNewLayerName(e.target.value)}
                  placeholder="新建图层名称（如：二阶段祭坛）"
                  className="flex-1 px-2 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200 focus:outline-none focus:border-sky-500"
                />
                <button
                  onClick={() => {
                    const nm = newLayerName.trim();
                    if (!nm) return;
                    mutateProject((draft) => {
                      if (!draft.visual_layers.some((v) => v.name === nm)) {
                        draft.visual_layers.push({ name: nm, initial_visible: true });
                      }
                    });
                    setTargetPropLayer(nm);
                    setNewLayerName("");
                  }}
                  className="px-2 py-1 rounded bg-sky-600 hover:bg-sky-500 text-white text-xs flex items-center gap-1"
                >
                  <Plus className="w-3.5 h-3.5" />
                  添加
                </button>
              </div>
              {project.visual_layers.length > 0 && (
                <div className="space-y-1">
                  {project.visual_layers.map((vl, idx) => {
                    const count = project.props.filter((p) => p.layer === vl.name).length;
                    return (
                      <div
                        key={vl.name}
                        className="flex items-center justify-between px-2 py-1.5 rounded bg-[#151d2b] border border-[#232f42] text-xs"
                      >
                        <button
                          onClick={() => setTargetPropLayer(targetPropLayer === vl.name ? "" : vl.name)}
                          className={`flex items-center gap-1.5 min-w-0 flex-1 text-left ${
                            targetPropLayer === vl.name ? "text-amber-300 font-medium" : "text-slate-200"
                          }`}
                        >
                          <span className="truncate">{vl.name}</span>
                          <span className="text-[10px] text-slate-500 shrink-0">({count} 件)</span>
                        </button>
                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            onClick={() =>
                              mutateProject((draft) => {
                                draft.visual_layers[idx].initial_visible = !draft.visual_layers[idx].initial_visible;
                              })
                            }
                            title={vl.initial_visible ? "开局默认显示" : "开局默认隐藏"}
                            className="p-1 text-slate-400 hover:text-slate-100"
                          >
                            {vl.initial_visible ? <Eye className="w-3.5 h-3.5 text-emerald-400" /> : <EyeOff className="w-3.5 h-3.5 text-slate-500" />}
                          </button>
                          <button
                            onClick={() =>
                              mutateProject((draft) => {
                                draft.visual_layers.splice(idx, 1);
                              })
                            }
                            className="p-1 text-slate-500 hover:text-rose-400"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* 3D Decorative Props */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-300">立体装饰摆件</h3>
                <span className="text-[11px] text-slate-500">{propList.length} 件</span>
              </div>
              <div className="flex gap-1.5">
                <select
                  value={effectivePropTheme}
                  onChange={(e) => {
                    setPropThemeId(e.target.value);
                    setPropPage(0);
                  }}
                  className="flex-1 min-w-0 px-2 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200 focus:outline-none focus:border-sky-500"
                >
                  <option value="_scanned_decor">
                    全关扫描装饰库 ({scannedDecorCounts.total})
                  </option>
                  {themes.map((t) => (
                    <option key={t.canonical_id} value={t.canonical_id}>
                      {formatThemeDisplayName(t)} ({t.prop_count})
                    </option>
                  ))}
                </select>
                <input
                  value={propQuery}
                  onChange={(e) => {
                    setPropQuery(e.target.value);
                    setPropPage(0);
                  }}
                  placeholder="搜索…"
                  className="w-24 px-2 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200 focus:outline-none focus:border-sky-500"
                />
              </div>

              {effectivePropTheme === "_scanned_decor" && (
                <div className="flex items-center gap-1">
                  {(
                    [
                      { id: "all", label: `全部 (${scannedDecorCounts.total})` },
                      { id: "rejected", label: `非功能装饰 (${scannedDecorCounts.rejected})` },
                      { id: "pending", label: `疑似待定 (${scannedDecorCounts.pending})` },
                    ] as const
                  ).map((f) => (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() => {
                        setDecorStatusFilter(f.id);
                        setPropPage(0);
                      }}
                      className={`flex-1 py-0.5 px-1 rounded text-[10px] cursor-pointer transition-colors ${
                        decorStatusFilter === f.id
                          ? "bg-amber-500/25 text-amber-200 border border-amber-500/45"
                          : "bg-[#121927] text-slate-400 hover:text-slate-200 border border-[#223047]"
                      }`}
                    >
                      {f.label}
                    </button>
                  ))}
                </div>
              )}

              {project.visual_layers.length > 0 && (
                <div className="flex items-center gap-2 text-[11px] text-slate-400">
                  <span>新放摆件归属图层：</span>
                  <select
                    value={targetPropLayer}
                    onChange={(e) => setTargetPropLayer(e.target.value)}
                    className="flex-1 px-1.5 py-0.5 rounded bg-[#151d2b] border border-[#243044] text-slate-200 text-[11px]"
                  >
                    <option value="">默认显示（不分组）</option>
                    {project.visual_layers.map((vl) => (
                      <option key={vl.name} value={vl.name}>
                        {vl.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div className="grid grid-cols-3 gap-1.5">
                {visibleProps.map((p, idx) => {
                  const isSel =
                    activeTool === "place_prop" &&
                    selectedProp?.theme_id === effectivePropTheme &&
                    selectedProp?.prop_id === p.prop_id;
                  const tipLines = [
                    p.name || `摆件 ${safePropPage * PROP_PAGE_SIZE + idx + 1}`,
                    [p.source_activity, p.source_stage_code, p.source_stage_name].filter(Boolean).join(" · "),
                    p.source_go ? `物件：${p.source_go}` : "",
                  ].filter(Boolean);
                  return (
                    <button
                      key={p.prop_id}
                      onClick={() =>
                        setSelectedProp({
                          theme_id: effectivePropTheme,
                          prop_id: p.prop_id,
                          layer: targetPropLayer || null,
                        })
                      }
                      title={tipLines.join("\n")}
                      className={`rounded-lg border p-1 flex flex-col items-center gap-1 transition-all ${
                        isSel
                          ? "border-amber-400 bg-amber-500/20"
                          : "border-[#232f42] bg-[#151d2c] hover:border-slate-500"
                      }`}
                    >
                      <div className="w-full aspect-square rounded bg-[#0c111a] overflow-hidden flex items-center justify-center relative">
                        <img
                          src={p.thumb_url || propThumbUrl(effectivePropTheme, p.prop_id)}
                          alt=""
                          loading="lazy"
                          className="w-full h-full object-contain"
                        />
                        {effectivePropTheme === "_scanned_decor" && p.review_status === "pending" && (
                          <span className="absolute top-0.5 right-0.5 px-1 rounded bg-amber-900/90 text-amber-200 text-[8px]">
                            疑似
                          </span>
                        )}
                      </div>
                      <span className="text-[10px] text-slate-300 truncate w-full text-center">
                        {p.name || `摆件 ${safePropPage * PROP_PAGE_SIZE + idx + 1}`}
                      </span>
                    </button>
                  );
                })}
              </div>

              {propPageCount > 1 && (
                <div className="flex items-center justify-between pt-1 text-[11px] text-slate-400">
                  <button
                    disabled={safePropPage <= 0}
                    onClick={() => setPropPage((p) => Math.max(0, p - 1))}
                    className="px-2 py-0.5 rounded bg-[#182234] hover:bg-[#22304a] disabled:opacity-40"
                  >
                    上一页
                  </button>
                  <span>
                    第 {safePropPage + 1} / {propPageCount} 页
                  </span>
                  <button
                    disabled={safePropPage >= propPageCount - 1}
                    onClick={() => setPropPage((p) => Math.min(propPageCount - 1, p + 1))}
                    className="px-2 py-0.5 rounded bg-[#182234] hover:bg-[#22304a] disabled:opacity-40"
                  >
                    下一页
                  </button>
                </div>
              )}
            </section>
          </>
        )}

        {activeTool === "place_light" && (
          <>
            {/* Mood presets */}
            <section className="space-y-2">
              <h3 className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                <Sparkles className="w-3.5 h-3.5 text-amber-400" />
                氛围光照预设
              </h3>
              <div className="grid grid-cols-2 gap-1.5">
                <button
                  onClick={() =>
                    mutateProject((draft) => {
                      draft.lighting.mood = null;
                    })
                  }
                  className={`px-2 py-1.5 rounded border text-xs ${
                    !project.lighting.mood
                      ? "border-sky-400 bg-sky-500/20 text-sky-200"
                      : "border-[#243044] bg-[#151d2b] text-slate-300 hover:border-slate-500"
                  }`}
                >
                  跟随主题默认
                </button>
                {Object.keys(moods).map((mk) => (
                  <button
                    key={mk}
                    onClick={() =>
                      mutateProject((draft) => {
                        draft.lighting.mood = mk;
                        const preset = moods[mk] as Record<string, unknown>;
                        if (typeof preset?.exposure === "number") draft.lighting.exposure = preset.exposure;
                        if (typeof preset?.sun_intensity === "number") draft.lighting.sun_intensity = preset.sun_intensity;
                      })
                    }
                    className={`px-2 py-1.5 rounded border text-xs truncate ${
                      project.lighting.mood === mk
                        ? "border-amber-400 bg-amber-500/20 text-amber-200"
                        : "border-[#243044] bg-[#151d2b] text-slate-300 hover:border-slate-500"
                    }`}
                  >
                    {MOOD_LABELS[mk] || mk}
                  </button>
                ))}
              </div>
            </section>

            {/* Shadow profiles */}
            <section className="space-y-2">
              <h3 className="text-xs font-semibold text-slate-300">实时阴影风格</h3>
              <div className="grid grid-cols-2 gap-1.5">
                {Object.keys(shadowProfiles).map((sk) => (
                  <button
                    key={sk}
                    onClick={() =>
                      mutateProject((draft) => {
                        draft.lighting.shadow_profile = sk;
                      })
                    }
                    className={`px-2 py-1.5 rounded border text-xs ${
                      project.lighting.shadow_profile === sk
                        ? "border-sky-400 bg-sky-500/20 text-sky-200"
                        : "border-[#243044] bg-[#151d2b] text-slate-300 hover:border-slate-500"
                    }`}
                  >
                    {SHADOW_PROFILE_LABELS[sk] || sk}
                  </button>
                ))}
              </div>
            </section>

            {/* Lighting sliders */}
            <section className="space-y-2.5 p-2.5 rounded-lg bg-[#141c2a] border border-[#232f42]">
              <h3 className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                <Sun className="w-3.5 h-3.5 text-yellow-400" />
                主光与曝光参数
              </h3>
              {(
                [
                  { key: "exposure", label: "整体曝光", value: project.lighting.exposure, min: 0.4, max: 1.8, step: 0.05 },
                  { key: "sun_intensity", label: "日光强度", value: project.lighting.sun_intensity, min: 0, max: 2.5, step: 0.05 },
                  { key: "shadow_strength", label: "阴影浓度", value: project.lighting.shadow_strength, min: 0, max: 1.0, step: 0.05 },
                  { key: "point_scale", label: "点光倍率", value: project.lighting.point_scale, min: 0, max: 2.0, step: 0.05 },
                  { key: "area_scale", label: "面光倍率", value: project.lighting.area_scale, min: 0, max: 2.0, step: 0.05 },
                ] as const
              ).map((item) => (
                <div key={item.key} className="space-y-1">
                  <div className="flex justify-between text-[11px] text-slate-400">
                    <span>{item.label}</span>
                    <span className="font-mono text-slate-200">{item.value.toFixed(2)}</span>
                  </div>
                  <input
                    type="range"
                    min={item.min}
                    max={item.max}
                    step={item.step}
                    value={item.value}
                    onChange={(e) => {
                      const val = Number(e.target.value);
                      mutateProject((draft) => {
                        draft.lighting[item.key] = val;
                      });
                    }}
                    className="w-full accent-sky-400"
                  />
                </div>
              ))}
              <label className="flex items-center justify-between pt-1 text-xs text-slate-300 cursor-pointer">
                <span>远景建筑投射阴影</span>
                <input
                  type="checkbox"
                  checked={project.lighting.cast_from_backdrop}
                  onChange={(e) =>
                    mutateProject((draft) => {
                      draft.lighting.cast_from_backdrop = e.target.checked;
                    })
                  }
                  className="accent-sky-400"
                />
              </label>
            </section>

            {/* Local Lights */}
            <section className="space-y-2">
              <h3 className="text-xs font-semibold text-slate-300">局部光源放置（{project.lights.length}）</h3>
              <div className="grid grid-cols-3 gap-1.5">
                {(
                  [
                    { kind: "point", label: "点光源" },
                    { kind: "spot", label: "聚光灯" },
                    { kind: "area_panel", label: "区域面光" },
                  ] as const
                ).map((lk) => (
                  <button
                    key={lk.kind}
                    onClick={() => setSelectedLightKind(lk.kind)}
                    className={`py-1.5 rounded border text-xs ${
                      activeTool === "place_light" && selectedLightKind === lk.kind
                        ? "border-yellow-400 bg-yellow-500/20 text-yellow-200"
                        : "border-[#243044] bg-[#151d2b] text-slate-300 hover:border-slate-500"
                    }`}
                  >
                    {lk.label}
                  </button>
                ))}
              </div>
              {project.lights.length > 0 && (
                <div className="space-y-1">
                  {project.lights.map((lt, idx) => (
                    <div
                      key={idx}
                      onClick={() => setSelection({ kind: "light", index: idx })}
                      className="flex items-center justify-between px-2 py-1.5 rounded bg-[#151d2b] border border-[#232f42] hover:border-sky-500/50 cursor-pointer text-xs"
                    >
                      <span className="truncate text-slate-200">
                        {lt.name || `光源 ${idx + 1}`} · ({lt.row}, {lt.col})
                      </span>
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          mutateProject((draft) => {
                            draft.lights.splice(idx, 1);
                          });
                        }}
                        className="p-0.5 text-slate-500 hover:text-rose-400"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </>
        )}

        {activeTool === "erase" && (
          <div className="p-3 rounded-lg bg-[#141c2a] border border-[#243248] space-y-2 text-xs text-slate-300">
            <div className="font-semibold text-rose-300">橡皮擦工具已激活</div>
            <p className="text-[11px] text-slate-400 leading-relaxed">
              在画布上点击或拖过格子，将清除该格的逐格花纹覆写、立体地砖笔刷、场内摆件、战场装置与局部光源（不会删除基础地形格子）。
            </p>
          </div>
        )}
      </div>
    </div>
  );
};
