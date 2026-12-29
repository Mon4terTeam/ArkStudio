import React, { useCallback, useEffect, useState } from "react";
import {
  Box,
  Check,
  ChevronDown,
  ChevronRight,
  Expand,
  EyeOff,
  Loader2,
  RotateCcw,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import {
  brushThumbUrl,
  editorApi,
  propThumbUrl,
  tileSkinThumbUrl,
} from "../api/client";
import { formatThemeDisplayName } from "../engine/labels";
import { useCatalogStore } from "../store/catalogStore";
import { useProjectStore } from "../store/projectStore";
import { useSessionStore } from "../store/sessionStore";
import type {
  AmbiguousTileSkinItem,
  CrossThemeAssetItem,
  TileSkinVariantItem,
} from "../types/catalog";
import type { CustomTileSkin, EditorTile } from "../types/project";

type SkinMode = "default" | "variant" | "asset" | "hidden";

const QUICK_ASSET_KEYWORDS = ["阶梯", "门", "柱", "草", "墙", "灯", "桥", "箱"];

function resolveEffectiveMode(tile: EditorTile): SkinMode {
  const cs = tile.custom_skin;
  if (cs) {
    if (cs.kind === "hidden") return "hidden";
    if (cs.kind === "variant") return "variant";
    if (cs.kind === "brush" || cs.kind === "prop") return "asset";
    return "default";
  }
  if (tile.hide_default_overlay) {
    return "hidden";
  }
  return "default";
}

function getSkinThumb(skin: CustomTileSkin | null | undefined): string | null {
  if (!skin || skin.kind === "default" || skin.kind === "hidden") return null;
  if (skin.thumb_url) return skin.thumb_url;
  if (skin.kind === "variant") return tileSkinThumbUrl(skin.variant_id);
  if (skin.kind === "brush") return brushThumbUrl(skin.theme_id, skin.asset_id);
  if (skin.kind === "prop") return propThumbUrl(skin.theme_id, skin.asset_id);
  return null;
}

interface TileSkinWidgetProps {
  tile: EditorTile;
  tileName: string;
}

export const TileSkinWidget: React.FC<TileSkinWidgetProps> = ({ tile, tileName }) => {
  const themes = useCatalogStore((s) => s.themes);
  const mutateProject = useProjectStore((s) => s.mutateProject);
  const showToast = useSessionStore((s) => s.showToast);

  const effectiveMode = resolveEffectiveMode(tile);
  const [activeMode, setActiveMode] = useState<SkinMode>(effectiveMode);

  // Variant catalog state
  const [variants, setVariants] = useState<TileSkinVariantItem[]>([]);
  const [tileAmbiguous, setTileAmbiguous] = useState<AmbiguousTileSkinItem[]>([]);
  const [variantsLoading, setVariantsLoading] = useState(false);
  const [ambiguousExpanded, setAmbiguousExpanded] = useState(false);

  // Cross-theme 3D asset picker state
  const [assetKind, setAssetKind] = useState<"all" | "brush" | "prop">("all");
  const [assetTheme, setAssetTheme] = useState("");
  const [assetQuery, setAssetQuery] = useState("");
  const [assetResults, setAssetResults] = useState<CrossThemeAssetItem[]>([]);
  const [assetLoading, setAssetLoading] = useState(false);
  const [assetModalOpen, setAssetModalOpen] = useState(false);

  // Sync active mode and collapse ambiguous drawer when user clicks a different cell or tile_key changes
  useEffect(() => {
    setActiveMode(resolveEffectiveMode(tile));
    setAmbiguousExpanded(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tile.row, tile.col, tile.tile_key]);

  const loadSkins = useCallback(async () => {
    setVariantsLoading(true);
    try {
      const tkData = await editorApi.fetchTileSkins(tile.tile_key);
      setVariants(tkData.confirmed || []);
      setTileAmbiguous(tkData.ambiguous || []);
    } catch (err) {
      setVariants([]);
      setTileAmbiguous([]);
      showToast(`地块变体加载失败：${err instanceof Error ? err.message : String(err)}`, "err");
    } finally {
      setVariantsLoading(false);
    }
  }, [tile.tile_key, showToast]);

  // Load official variants & ambiguous count whenever tile_key changes or variant mode opens
  useEffect(() => {
    void loadSkins();
  }, [loadSkins]);

  // Debounced cross-theme 3D asset search
  useEffect(() => {
    if (activeMode !== "asset" && !assetModalOpen) return;
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      setAssetLoading(true);
      try {
        const list = await editorApi.searchCrossThemeAssets({
          kind: assetKind,
          q: assetQuery.trim() || undefined,
          theme: assetTheme || undefined,
          limit: assetModalOpen ? 120 : 36,
        });
        if (!cancelled) setAssetResults(list);
      } catch (err) {
        if (!cancelled) {
          setAssetResults([]);
          showToast(`模型搜索失败：${err instanceof Error ? err.message : String(err)}`, "err");
        }
      } finally {
        if (!cancelled) setAssetLoading(false);
      }
    }, 180);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [activeMode, assetModalOpen, assetKind, assetQuery, assetTheme, showToast]);

  // Escape key closes open modal
  useEffect(() => {
    if (!assetModalOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setAssetModalOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [assetModalOpen]);

  const applyCustomSkin = (skin: CustomTileSkin | null) => {
    mutateProject((draft) => {
      const t = draft.tiles.find((x) => x.row === tile.row && x.col === tile.col);
      if (!t) return;
      if (!skin || skin.kind === "default") {
        delete t.custom_skin;
        delete t.hide_default_overlay;
      } else if (skin.kind === "hidden") {
        t.custom_skin = { kind: "hidden" };
        t.hide_default_overlay = true;
      } else {
        t.custom_skin = skin;
        t.hide_default_overlay = true;
        if (
          (skin.kind === "brush" || skin.kind === "prop") &&
          skin.theme_id !== draft.theme_id &&
          skin.theme_id !== "_scanned_decor" &&
          !draft.mounted_themes.includes(skin.theme_id)
        ) {
          draft.mounted_themes.push(skin.theme_id);
        }
      }
    });
  };

  const patchTransform = (patch: {
    rotation_deg?: number;
    z_offset?: number | null;
    hide_base_cell?: boolean;
  }) => {
    const cs = tile.custom_skin;
    if (!cs || cs.kind === "default" || cs.kind === "hidden") return;
    applyCustomSkin({ ...cs, ...patch });
  };

  const handleModeClick = (mode: SkinMode) => {
    setActiveMode(mode);
    if (mode === "default") {
      applyCustomSkin(null);
    } else if (mode === "hidden") {
      applyCustomSkin({ kind: "hidden" });
    }
  };

  const handleSelectVariant = (v: TileSkinVariantItem) => {
    const prev = tile.custom_skin;
    const rot = prev && prev.kind === "variant" ? prev.rotation_deg ?? 0 : 0;
    applyCustomSkin({
      kind: "variant",
      variant_id: v.variant_id,
      label: v.label || v.source_stage_name || v.source_activity || "官方变体",
      thumb_url: v.thumb_url || (v.thumb_file ? tileSkinThumbUrl(v.thumb_file) : tileSkinThumbUrl(v.variant_id)),
      rotation_deg: rot,
      z_offset: null,
      hide_base_cell: Boolean(v.hide_base_cell),
    });
    setActiveMode("variant");
  };

  const handleSelectAmbiguous = (a: AmbiguousTileSkinItem) => {
    const prev = tile.custom_skin;
    const rot = prev && prev.kind === "variant" ? prev.rotation_deg ?? 0 : 0;
    const lbl =
      a.label ||
      [a.source_activity, a.source_stage_name].filter(Boolean).join(" · ") ||
      "疑似外观";
    applyCustomSkin({
      kind: "variant",
      variant_id: a.candidate_id,
      label: `${lbl}（疑似）`,
      thumb_url: a.thumb_url || tileSkinThumbUrl(a.thumb_file || a.candidate_id),
      rotation_deg: rot,
      z_offset: null,
      hide_base_cell: Boolean(a.hide_base_cell),
    });
    setActiveMode("variant");
  };

  const handleSelectAsset = (item: CrossThemeAssetItem) => {
    const prev = tile.custom_skin;
    const rot =
      prev && (prev.kind === "brush" || prev.kind === "prop") ? prev.rotation_deg ?? 0 : 0;
    applyCustomSkin({
      kind: item.kind,
      theme_id: item.theme_id,
      asset_id: item.asset_id,
      label: `${item.theme_label} · ${item.name}`,
      thumb_url: item.thumb_url,
      rotation_deg: rot,
      z_offset: null,
      hide_base_cell: item.kind === "brush",
    });
    setActiveMode("asset");
    setAssetModalOpen(false);
  };

  const cs = tile.custom_skin;
  const hasCustomTransform = Boolean(
    cs && (cs.kind === "variant" || cs.kind === "brush" || cs.kind === "prop")
  );
  const currentSkinThumb = getSkinThumb(cs);

  return (
    <div className="pt-1.5 border-t border-[#223047] space-y-2">
      <div className="flex items-center justify-between gap-1">
        <span className="text-[10px] font-medium text-slate-300 flex items-center gap-1">
          <Sparkles className="w-3 h-3 text-sky-400" />
          外观皮肤
        </span>
      </div>

      {/* 4-Mode Bar */}
      <div className="flex items-center gap-0.5 bg-[#0c111b] p-0.5 rounded-md border border-[#223047]">
        {(
          [
            { id: "default", label: "默认" },
            { id: "variant", label: "官方变体" },
            { id: "asset", label: "自选 3D 模型" },
            { id: "hidden", label: "隐藏默认" },
          ] as const
        ).map((m) => (
          <button
            key={m.id}
            type="button"
            onClick={() => handleModeClick(m.id)}
            className={`flex-1 py-1 px-1 rounded text-[10px] font-medium transition-colors cursor-pointer whitespace-nowrap ${
              activeMode === m.id
                ? "bg-sky-600 text-white"
                : "text-slate-400 hover:text-slate-200 hover:bg-[#172133]"
            }`}
          >
            {m.label}
          </button>
        ))}
      </div>

      {/* Active Custom Skin Summary Chip */}
      {cs && (cs.kind === "variant" || cs.kind === "brush" || cs.kind === "prop") && (
        <div className="p-1.5 rounded bg-[#0e1522] border border-sky-500/40 flex items-center gap-2">
          {currentSkinThumb ? (
            <img
              src={currentSkinThumb}
              alt=""
              className="w-9 h-9 rounded border border-[#2d3d57] object-contain bg-[#090d14] shrink-0"
            />
          ) : (
            <div className="w-9 h-9 rounded border border-[#2d3d57] bg-[#090d14] flex items-center justify-center shrink-0">
              <Box className="w-4 h-4 text-slate-500" />
            </div>
          )}
          <div className="min-w-0 flex-1">
            <div className="text-[11px] font-medium text-sky-200 truncate">
              {cs.label || (cs.kind === "variant" ? "官方变体" : cs.asset_id)}
            </div>
            <div className="text-[10px] text-slate-400">
              {cs.kind === "variant"
                ? "官方场景变体"
                : cs.kind === "brush"
                ? "跨主题立体地砖"
                : "跨主题装饰摆件"}
            </div>
          </div>
          <button
            type="button"
            onClick={() => handleModeClick("default")}
            title="恢复默认外观"
            className="p-1 text-slate-400 hover:text-rose-400 cursor-pointer shrink-0"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Mode: Official Variants */}
      {activeMode === "variant" && (
        <div className="space-y-1.5">
          {variantsLoading ? (
            <div className="py-3 flex items-center justify-center gap-1.5 text-[11px] text-slate-400">
              <Loader2 className="w-3.5 h-3.5 animate-spin text-sky-400" />
              正在加载官方变体…
            </div>
          ) : (
            <>
              {variants.length === 0 ? (
                <div className="p-2 rounded bg-[#0d131e] border border-dashed border-[#26354d] text-[10px] text-slate-400 space-y-1">
                  <div>「{tileName}」暂无已确认变体，可在下方展开疑似项或切换「自选 3D 模型」。</div>
                </div>
              ) : (
                <div className="grid grid-cols-2 gap-1.5 max-h-52 overflow-y-auto pr-0.5">
                  {variants.map((v) => {
                    const selected = cs?.kind === "variant" && cs.variant_id === v.variant_id;
                    const displayTitle =
                      v.label ||
                      [v.source_activity, v.source_stage_name].filter(Boolean).join(" · ") ||
                      "官方变体";
                    const subText = [v.source_stage_code, v.source_stage_name].filter(Boolean).join(" ");
                    return (
                      <button
                        key={v.variant_id}
                        type="button"
                        onClick={() => handleSelectVariant(v)}
                        title={
                          v.also_seen_in && v.also_seen_in.length > 0
                            ? `${displayTitle}\n亦见于：${v.also_seen_in.join("、")}`
                            : displayTitle
                        }
                        className={`rounded-md border p-1 text-left flex flex-col gap-1 transition-all cursor-pointer ${
                          selected
                            ? "border-sky-400 bg-sky-500/20"
                            : "border-[#243248] bg-[#101724] hover:border-slate-500"
                        }`}
                      >
                        <div className="w-full aspect-square rounded bg-[#090d14] overflow-hidden flex items-center justify-center relative">
                          <img
                            src={v.thumb_url || tileSkinThumbUrl(v.thumb_file || v.variant_id)}
                            alt={displayTitle}
                            loading="lazy"
                            className="w-full h-full object-contain"
                          />
                          {selected && (
                            <span className="absolute top-1 right-1 w-4 h-4 rounded-full bg-sky-500 text-white flex items-center justify-center">
                              <Check className="w-2.5 h-2.5" />
                            </span>
                          )}
                        </div>
                        <div className="text-[10px] text-slate-200 font-medium truncate">{displayTitle}</div>
                        {subText && <div className="text-[9px] text-slate-500 truncate">{subText}</div>}
                      </button>
                    );
                  })}
                </div>
              )}

              {/* Default-Collapsed Ambiguous / Suspected Skins Drawer for this Tile Type */}
              {tileAmbiguous.length > 0 && (
                <div className="rounded-md border border-amber-500/30 bg-[#101622] overflow-hidden">
                  <div className="flex items-center justify-between px-2 py-1.5 bg-[#131b2b]">
                    <button
                      type="button"
                      onClick={() => setAmbiguousExpanded((v) => !v)}
                      className="flex items-center gap-1 text-[10px] font-medium text-amber-300 hover:text-amber-200 cursor-pointer flex-1 text-left"
                    >
                      {ambiguousExpanded ? (
                        <ChevronDown className="w-3 h-3 shrink-0" />
                      ) : (
                        <ChevronRight className="w-3 h-3 shrink-0" />
                      )}
                      <span>疑似外观（{tileAmbiguous.length}）</span>
                    </button>
                    <a
                      href="/skin-review/"
                      target="_blank"
                      rel="noreferrer"
                      className="text-[9px] text-slate-400 hover:text-sky-300 shrink-0"
                    >
                      审核页
                    </a>
                  </div>

                  {ambiguousExpanded && (
                    <div className="p-1.5 border-t border-[#223047] grid grid-cols-2 gap-1.5 max-h-48 overflow-y-auto">
                      {tileAmbiguous.map((a) => {
                        const selected = cs?.kind === "variant" && cs.variant_id === a.candidate_id;
                        const displayTitle =
                          a.label ||
                          [a.source_activity, a.source_stage_name].filter(Boolean).join(" · ") ||
                          "疑似外观";
                        const cellsStr =
                          a.verified_cells && a.verified_cells.length > 0
                            ? a.verified_cells.map((rc) => `(${rc[0]},${rc[1]})`).join(" ")
                            : "";
                        const subText = [a.source_stage_code, cellsStr].filter(Boolean).join(" · ");
                        return (
                          <button
                            key={a.candidate_id}
                            type="button"
                            onClick={() => handleSelectAmbiguous(a)}
                            title={`${displayTitle}${subText ? `\n${subText}` : ""}${a.reason ? `\n提示：${a.reason}` : ""}`}
                            className={`rounded-md border p-1 text-left flex flex-col gap-1 transition-all cursor-pointer ${
                              selected
                                ? "border-amber-400 bg-amber-500/20"
                                : "border-[#2a3346] bg-[#0d131e] hover:border-amber-500/60"
                            }`}
                          >
                            <div className="w-full aspect-square rounded bg-[#090d14] overflow-hidden flex items-center justify-center relative">
                              <img
                                src={a.thumb_url || tileSkinThumbUrl(a.thumb_file || a.candidate_id)}
                                alt={displayTitle}
                                loading="lazy"
                                className="w-full h-full object-contain"
                              />
                              {selected && (
                                <span className="absolute top-1 right-1 w-4 h-4 rounded-full bg-amber-500 text-slate-950 flex items-center justify-center">
                                  <Check className="w-2.5 h-2.5" />
                                </span>
                              )}
                            </div>
                            <div className="text-[10px] text-amber-100/90 font-medium truncate">{displayTitle}</div>
                            {subText && <div className="text-[9px] text-slate-500 truncate">{subText}</div>}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* Mode: Custom Cross-Theme 3D Model Picker */}
      {activeMode === "asset" && (
        <div className="space-y-1.5">
          <div className="flex items-center gap-1">
            <div className="relative flex-1 min-w-0">
              <Search className="w-3 h-3 text-slate-500 absolute left-2 top-2" />
              <input
                value={assetQuery}
                onChange={(e) => setAssetQuery(e.target.value)}
                placeholder="搜阶梯、门、草、柱、灯…"
                className="w-full pl-6 pr-2 py-1 rounded bg-[#0c111b] border border-[#243248] text-[11px] text-slate-200 outline-none focus:border-sky-500"
              />
            </div>
            <button
              type="button"
              onClick={() => setAssetModalOpen(true)}
              title="在全屏窗口中浏览全部主题模型"
              className="p-1.5 rounded bg-[#182234] hover:bg-[#23314a] border border-[#26354d] text-slate-300 cursor-pointer shrink-0"
            >
              <Expand className="w-3 h-3" />
            </button>
          </div>

          <div className="flex items-center gap-1 flex-wrap">
            {(
              [
                { id: "all", label: "全部" },
                { id: "brush", label: "地砖" },
                { id: "prop", label: "摆件" },
              ] as const
            ).map((k) => (
              <button
                key={k.id}
                type="button"
                onClick={() => setAssetKind(k.id)}
                className={`px-1.5 py-0.5 rounded text-[10px] cursor-pointer ${
                  assetKind === k.id
                    ? "bg-sky-500/25 text-sky-300 border border-sky-500/40"
                    : "bg-[#101724] text-slate-400 hover:text-slate-200 border border-transparent"
                }`}
              >
                {k.label}
              </button>
            ))}
            <select
              value={assetTheme}
              onChange={(e) => setAssetTheme(e.target.value)}
              className="flex-1 min-w-0 px-1.5 py-0.5 rounded bg-[#0c111b] border border-[#243248] text-[10px] text-slate-200"
            >
              <option value="">全部主题</option>
              <option value="_scanned_decor">全关扫描装饰库</option>
              {themes.map((t) => (
                <option key={t.canonical_id} value={t.canonical_id}>
                  {formatThemeDisplayName(t)}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-1 flex-wrap">
            {QUICK_ASSET_KEYWORDS.map((kw) => (
              <button
                key={kw}
                type="button"
                onClick={() => setAssetQuery(assetQuery === kw ? "" : kw)}
                className={`px-1.5 py-0.5 rounded text-[9px] cursor-pointer ${
                  assetQuery === kw
                    ? "bg-amber-500/25 text-amber-200 border border-amber-500/40"
                    : "bg-[#111927] text-slate-400 hover:text-slate-200 border border-[#1f2b3f]"
                }`}
              >
                {kw}
              </button>
            ))}
          </div>

          {assetLoading ? (
            <div className="py-3 flex items-center justify-center gap-1.5 text-[11px] text-slate-400">
              <Loader2 className="w-3.5 h-3.5 animate-spin text-sky-400" />
              正在搜索模型…
            </div>
          ) : assetResults.length === 0 ? (
            <div className="py-3 text-center text-[10px] text-slate-500 bg-[#0d131e] rounded border border-[#1f2a3d]">
              未找到匹配模型，请更换关键词或主题
            </div>
          ) : (
            <div className="grid grid-cols-3 gap-1 max-h-48 overflow-y-auto pr-0.5">
              {assetResults.map((it) => {
                const selected =
                  cs &&
                  (cs.kind === "brush" || cs.kind === "prop") &&
                  cs.kind === it.kind &&
                  cs.theme_id === it.theme_id &&
                  cs.asset_id === it.asset_id;
                return (
                  <button
                    key={`${it.kind}_${it.theme_id}_${it.asset_id}`}
                    type="button"
                    onClick={() => handleSelectAsset(it)}
                    title={`${it.name}\n来源：${it.theme_label}`}
                    className={`rounded border p-1 flex flex-col items-center gap-0.5 transition-all cursor-pointer ${
                      selected
                        ? "border-sky-400 bg-sky-500/20"
                        : "border-[#223047] bg-[#0f1623] hover:border-slate-500"
                    }`}
                  >
                    <div className="w-full aspect-square rounded bg-[#080c12] overflow-hidden flex items-center justify-center relative">
                      <img
                        src={it.thumb_url}
                        alt=""
                        loading="lazy"
                        className="w-full h-full object-contain"
                      />
                      <span
                        className={`absolute bottom-0.5 right-0.5 px-1 rounded text-[8px] ${
                          it.kind === "brush"
                            ? "bg-sky-900/90 text-sky-200"
                            : "bg-amber-900/90 text-amber-200"
                        }`}
                      >
                        {it.kind === "brush" ? "地砖" : "摆件"}
                      </span>
                    </div>
                    <span className="text-[9px] text-slate-200 truncate w-full text-center">
                      {it.name}
                    </span>
                    <span className="text-[8px] text-slate-500 truncate w-full text-center">
                      {it.theme_label}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Mode: Hidden */}
      {activeMode === "hidden" && (
        <div className="px-2 py-1.5 rounded bg-[#0e141f] border border-[#243248] text-[10px] text-slate-400 flex items-center gap-1.5">
          <EyeOff className="w-3.5 h-3.5 text-slate-400 shrink-0" />
          <span>已隐藏默认外观</span>
        </div>
      )}

      {/* Transform Controls (rotation / z_offset / hide_base_cell) */}
      {hasCustomTransform && cs && (cs.kind === "variant" || cs.kind === "brush" || cs.kind === "prop") && (
        <div className="p-2 rounded bg-[#0d1420] border border-[#223047] space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[10px] text-slate-400 shrink-0">水平旋转</span>
            <div className="grid grid-cols-4 gap-1 flex-1">
              {[0, 90, 180, 270].map((deg) => (
                <button
                  key={deg}
                  type="button"
                  onClick={() => patchTransform({ rotation_deg: deg })}
                  className={`py-0.5 rounded text-[10px] cursor-pointer ${
                    (cs.rotation_deg ?? 0) === deg
                      ? "bg-sky-600 text-white font-medium"
                      : "bg-[#172133] text-slate-300 hover:bg-[#223048]"
                  }`}
                >
                  {deg}°
                </button>
              ))}
            </div>
          </div>

          <div className="flex items-center justify-between gap-2">
            <label className="text-[10px] text-slate-400 shrink-0">高度微调</label>
            <div className="flex items-center gap-1 flex-1">
              <input
                type="number"
                step={0.05}
                placeholder="默认"
                value={cs.z_offset ?? ""}
                onChange={(e) => {
                  const raw = e.target.value.trim();
                  patchTransform({ z_offset: raw === "" ? null : Number(raw) });
                }}
                className="flex-1 min-w-0 px-1.5 py-0.5 rounded bg-[#0a0f18] border border-[#243248] text-[11px] text-slate-200"
              />
              {cs.z_offset !== null && cs.z_offset !== undefined && (
                <button
                  type="button"
                  onClick={() => patchTransform({ z_offset: null })}
                  className="text-[10px] text-slate-400 hover:text-sky-300 cursor-pointer shrink-0"
                >
                  归零
                </button>
              )}
            </div>
          </div>

          <label className="flex items-center gap-1.5 text-[10px] text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={Boolean(cs.hide_base_cell)}
              onChange={(e) => patchTransform({ hide_base_cell: e.target.checked })}
              className="accent-sky-400"
            />
            <span>隐藏底砖</span>
          </label>
        </div>
      )}

      {/* Modal: Full-Size Cross-Theme 3D Asset Picker */}
      {assetModalOpen && (
        <div
          className="fixed inset-0 z-50 bg-black/75 backdrop-blur-[2px] flex items-center justify-center p-4"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setAssetModalOpen(false);
          }}
        >
          <div className="w-full max-w-4xl max-h-[84vh] bg-[#111722] border border-[#26354d] rounded-xl shadow-2xl flex flex-col overflow-hidden">
            <div className="px-4 py-3 border-b border-[#223047] flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Box className="w-4 h-4 text-sky-400" />
                <span className="text-sm font-semibold text-slate-100">
                  自选 3D 模型 · {tileName}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setAssetModalOpen(false)}
                className="p-1 rounded hover:bg-[#1e293d] text-slate-400 hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="px-4 py-2.5 border-b border-[#1d283b] bg-[#0e1420] space-y-2">
              <div className="flex items-center gap-2 flex-wrap">
                <div className="relative flex-1 min-w-[200px]">
                  <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
                  <input
                    value={assetQuery}
                    onChange={(e) => setAssetQuery(e.target.value)}
                    placeholder="搜索关键词…"
                    className="w-full pl-8 pr-2.5 py-1.5 rounded bg-[#141c2b] border border-[#26354d] text-xs text-slate-100 outline-none focus:border-sky-500"
                  />
                </div>
                <div className="flex items-center gap-1 bg-[#141c2b] p-0.5 rounded border border-[#243248]">
                  {(
                    [
                      { id: "all", label: "全部" },
                      { id: "brush", label: "立体地砖" },
                      { id: "prop", label: "装饰摆件" },
                    ] as const
                  ).map((k) => (
                    <button
                      key={k.id}
                      type="button"
                      onClick={() => setAssetKind(k.id)}
                      className={`px-2 py-1 rounded text-xs cursor-pointer ${
                        assetKind === k.id ? "bg-sky-600 text-white" : "text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      {k.label}
                    </button>
                  ))}
                </div>
                <select
                  value={assetTheme}
                  onChange={(e) => setAssetTheme(e.target.value)}
                  className="px-2.5 py-1.5 rounded bg-[#141c2b] border border-[#26354d] text-xs text-slate-200 max-w-[220px]"
                >
                  <option value="">全部主题</option>
                  <option value="_scanned_decor">全关扫描装饰库</option>
                  {themes.map((t) => (
                    <option key={t.canonical_id} value={t.canonical_id}>
                      {formatThemeDisplayName(t)}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex items-center gap-1.5 flex-wrap">
                <span className="text-[11px] text-slate-500">常用关键词：</span>
                {QUICK_ASSET_KEYWORDS.map((kw) => (
                  <button
                    key={kw}
                    type="button"
                    onClick={() => setAssetQuery(assetQuery === kw ? "" : kw)}
                    className={`px-2 py-0.5 rounded text-[11px] cursor-pointer ${
                      assetQuery === kw
                        ? "bg-amber-500/25 text-amber-200 border border-amber-500/40"
                        : "bg-[#151e2e] text-slate-300 hover:bg-[#1f2c42] border border-[#243248]"
                    }`}
                  >
                    {kw}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-4">
              {assetLoading ? (
                <div className="py-12 flex items-center justify-center gap-2 text-xs text-slate-400">
                  <Loader2 className="w-4 h-4 animate-spin text-sky-400" />
                  正在检索全库模型…
                </div>
              ) : assetResults.length === 0 ? (
                <div className="py-12 text-center text-xs text-slate-400">
                  未找到匹配模型，请更换关键词或主题筛选
                </div>
              ) : (
                <div className="grid grid-cols-4 sm:grid-cols-6 gap-2">
                  {assetResults.map((it) => {
                    const selected =
                      cs &&
                      (cs.kind === "brush" || cs.kind === "prop") &&
                      cs.kind === it.kind &&
                      cs.theme_id === it.theme_id &&
                      cs.asset_id === it.asset_id;
                    return (
                      <button
                        key={`${it.kind}_${it.theme_id}_${it.asset_id}`}
                        type="button"
                        onClick={() => handleSelectAsset(it)}
                        className={`rounded-lg border p-1.5 flex flex-col items-center gap-1 transition-all cursor-pointer ${
                          selected
                            ? "border-sky-400 bg-sky-500/20"
                            : "border-[#243248] bg-[#141c2b] hover:border-sky-400/60"
                        }`}
                      >
                        <div className="w-full aspect-square rounded bg-[#090d14] overflow-hidden flex items-center justify-center relative">
                          <img
                            src={it.thumb_url}
                            alt=""
                            loading="lazy"
                            className="w-full h-full object-contain"
                          />
                          <span
                            className={`absolute bottom-1 right-1 px-1 py-0.5 rounded text-[9px] ${
                              it.kind === "brush"
                                ? "bg-sky-900/90 text-sky-200"
                                : "bg-amber-900/90 text-amber-200"
                            }`}
                          >
                            {it.kind === "brush" ? "地砖" : "摆件"}
                          </span>
                        </div>
                        <span className="text-[10px] text-slate-100 font-medium truncate w-full text-center">
                          {it.name}
                        </span>
                        <span className="text-[9px] text-slate-400 truncate w-full text-center">
                          {it.theme_label}
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
