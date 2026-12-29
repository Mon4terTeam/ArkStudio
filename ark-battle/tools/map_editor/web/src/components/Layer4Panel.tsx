import React, { useMemo, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Ban,
  Check,
  Copy,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  Sparkles,
  Swords,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import {
  AFFIX_CATEGORIES,
  AFFIX_CATEGORY_META,
  AFFIX_SCOPE_META,
  findUnsatisfiedEssentialGroups,
} from "../engine/affixes";
import { useCatalogStore } from "../store/catalogStore";
import { useProjectStore } from "../store/projectStore";
import { useSessionStore } from "../store/sessionStore";
import { useWorkspaceStore } from "../store/workspaceStore";
import type { AffixPresetItem } from "../types/catalog";
import type { AffixCategory, AffixEntry, AffixScope } from "../types/project";

function formatScore(score: number): string {
  if (!Number.isFinite(score)) return "0";
  return Number.isInteger(score) ? String(score) : score.toFixed(1).replace(/\.0$/, "");
}

export const Layer4Panel: React.FC = () => {
  const project = useProjectStore((s) => s.project);
  const affixCatalog = useCatalogStore((s) => s.affixCatalog);
  const affixCatalogLoading = useCatalogStore((s) => s.affixCatalogLoading);
  const affixCatalogError = useCatalogStore((s) => s.affixCatalogError);
  const refreshAffixCatalog = useCatalogStore((s) => s.refreshAffixCatalog);

  const layer4Tab = useWorkspaceStore((s) => s.layer4Tab);
  const setLayer4Tab = useWorkspaceStore((s) => s.setLayer4Tab);
  const setEditorMode = useWorkspaceStore((s) => s.setEditorMode);
  const selection = useWorkspaceStore((s) => s.selection);
  const setSelection = useWorkspaceStore((s) => s.setSelection);
  const activeTool = useWorkspaceStore((s) => s.activeTool);
  const setActiveTool = useWorkspaceStore((s) => s.setActiveTool);

  const addAffix = useProjectStore((s) => s.addAffix);
  const addAffixFromPreset = useProjectStore((s) => s.addAffixFromPreset);
  const toggleAffix = useProjectStore((s) => s.toggleAffix);
  const clearOptionalAffixes = useProjectStore((s) => s.clearOptionalAffixes);
  const deleteAffix = useProjectStore((s) => s.deleteAffix);
  const duplicateAffix = useProjectStore((s) => s.duplicateAffix);
  const showToast = useSessionStore((s) => s.showToast);

  // Templates tab filters
  const [tplCategory, setTplCategory] = useState<"all" | AffixCategory>("all");
  const [tplQuery, setTplQuery] = useState("");

  const affixes = project?.affixes || [];

  const summary = useMemo(() => {
    let enabledCount = 0;
    let alwaysCount = 0;
    let challengeCount = 0;
    let optionalCount = 0;
    let optionalEnabledCount = 0;
    let optionalTotalScore = 0;
    for (const a of affixes) {
      if (a.enabled) enabledCount += 1;
      if (a.scope === "always") alwaysCount += 1;
      else if (a.scope === "challenge") challengeCount += 1;
      else if (a.scope === "optional") {
        optionalCount += 1;
        if (a.enabled) {
          optionalEnabledCount += 1;
          optionalTotalScore += Number(a.score) || 0;
        }
      }
    }
    return {
      total: affixes.length,
      enabledCount,
      alwaysCount,
      challengeCount,
      optionalCount,
      optionalEnabledCount,
      optionalTotalScore,
    };
  }, [affixes]);

  const groupedAffixes = useMemo(() => {
    const groups: Record<AffixScope, AffixEntry[]> = {
      always: [],
      challenge: [],
      optional: [],
    };
    for (const a of affixes) {
      const bucket = groups[a.scope] || groups.always;
      bucket.push(a);
    }
    return groups;
  }, [affixes]);

  // SSOT Crisis Contract / Optional pool partitioning & mandatory fork validation
  const enabledOptionalIds = useMemo(
    () => new Set(groupedAffixes.optional.filter((a) => a.enabled).map((a) => a.id)),
    [groupedAffixes.optional]
  );

  const unsatisfiedEssentials = useMemo(
    () => findUnsatisfiedEssentialGroups(groupedAffixes.optional, enabledOptionalIds),
    [groupedAffixes.optional, enabledOptionalIds]
  );

  const unsatisfiedGroupKeys = useMemo(
    () => new Set(unsatisfiedEssentials.map((g) => g.groupKey)),
    [unsatisfiedEssentials]
  );

  const optionalPartitions = useMemo(() => {
    const mutexMap = new Map<string, AffixEntry[]>();
    const standaloneEssential: AffixEntry[] = [];
    const standaloneOptional: AffixEntry[] = [];

    for (const c of groupedAffixes.optional) {
      if (c.mutex_group) {
        const arr = mutexMap.get(c.mutex_group) || [];
        arr.push(c);
        mutexMap.set(c.mutex_group, arr);
      } else if (c.essential) {
        standaloneEssential.push(c);
      } else {
        standaloneOptional.push(c);
      }
    }

    const essentialForks: Array<{ groupKey: string; items: AffixEntry[] }> = [];
    const optionalMutexGroups: Array<{ groupKey: string; items: AffixEntry[] }> = [];

    for (const [groupKey, items] of mutexMap.entries()) {
      const sorted = [...items].sort((a, b) => (Number(a.score) || 0) - (Number(b.score) || 0));
      if (sorted.some((it) => it.essential)) {
        essentialForks.push({ groupKey, items: sorted });
      } else {
        optionalMutexGroups.push({ groupKey, items: sorted });
      }
    }

    return {
      essentialForks,
      standaloneEssential,
      optionalMutexGroups,
      standaloneOptional,
    };
  }, [groupedAffixes.optional]);

  const templates = affixCatalog?.templates || [];
  const filteredTemplates = useMemo(() => {
    const q = tplQuery.trim().toLowerCase();
    return templates.filter((item) => {
      if (tplCategory !== "all" && item.category !== tplCategory) return false;
      if (!q) return true;
      const runeKeys = (item.runes || []).map((r) => r.key).join(" ");
      return (
        item.name.toLowerCase().includes(q) ||
        item.description.toLowerCase().includes(q) ||
        (item.preset_id || "").toLowerCase().includes(q) ||
        runeKeys.toLowerCase().includes(q)
      );
    });
  }, [templates, tplCategory, tplQuery]);

  if (!project) return null;

  const handleImportTemplate = (preset: AffixPresetItem, scope: AffixScope) => {
    addAffixFromPreset(preset, scope);
    showToast(`已添加「${preset.name}」到${AFFIX_SCOPE_META[scope].shortLabel}`, "ok");
  };

  const renderCatalogStatus = () => {
    if (affixCatalogLoading && !affixCatalog) {
      return (
        <div className="py-10 flex items-center justify-center gap-2 text-xs text-slate-400">
          <Loader2 className="w-4 h-4 animate-spin text-violet-400" />
          <span>正在加载通用词条模板与符文目录…</span>
        </div>
      );
    }
    if (affixCatalogError && !affixCatalog) {
      return (
        <div className="p-3 rounded-lg bg-rose-950/50 border border-rose-500/40 text-xs text-rose-200 space-y-2">
          <div className="flex items-start gap-1.5">
            <AlertCircle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
            <div className="min-w-0">
              <div className="font-medium">词条模板接口加载失败</div>
              <div className="text-[11px] text-rose-300/90 mt-0.5 break-words">{affixCatalogError}</div>
            </div>
          </div>
          <button
            type="button"
            onClick={() =>
              void refreshAffixCatalog().catch((err: unknown) => {
                showToast(`词条模板加载失败：${err instanceof Error ? err.message : String(err)}`, "err");
              })
            }
            className="px-2.5 py-1 rounded bg-rose-700/80 hover:bg-rose-600 text-white text-[11px] flex items-center gap-1 cursor-pointer"
          >
            <RefreshCw className="w-3 h-3" />
            <span>重试加载</span>
          </button>
        </div>
      );
    }
    return null;
  };

  const renderAffixRow = (
    affix: AffixEntry,
    opts?: { highlightAmber?: boolean; isMissingEssential?: boolean }
  ) => {
    const isSel = selection?.kind === "affix" && selection.id === affix.id;
    const catMeta = AFFIX_CATEGORY_META[affix.category] || AFFIX_CATEGORY_META.custom;
    const isOptional = affix.scope === "optional";
    const activeBorder = isSel
      ? "border-violet-400 bg-violet-500/15"
      : isOptional && affix.enabled
      ? "border-amber-400/80 bg-amber-500/12"
      : opts?.isMissingEssential
      ? "border-rose-500/50 bg-rose-950/25 hover:border-amber-400/75"
      : opts?.highlightAmber
      ? "border-amber-500/35 bg-[#151d2b] hover:border-amber-400/70"
      : "border-[#232f42] bg-[#151d2b] hover:border-slate-500";

    return (
      <div
        key={affix.id}
        onClick={() => setSelection({ kind: "affix", id: affix.id })}
        className={`p-2 rounded-lg border transition-colors cursor-pointer space-y-1 ${activeBorder} ${
          !isOptional && !affix.enabled ? "opacity-60" : ""
        }`}
      >
        <div className="flex items-start gap-2">
          <button
            type="button"
            role="checkbox"
            aria-checked={affix.enabled}
            onClick={(e) => {
              e.stopPropagation();
              toggleAffix(affix.id);
            }}
            title={
              affix.enabled
                ? "点击取消启用此词条"
                : affix.mutex_group && isOptional
                ? `点击启用此词条（自动替换互斥组「${affix.mutex_group}」内其他档位）`
                : "点击启用此词条"
            }
            className={`mt-0.5 w-4 h-4 rounded-sm border flex items-center justify-center shrink-0 transition-colors cursor-pointer ${
              affix.enabled
                ? isOptional
                  ? "bg-amber-400 border-amber-300 text-slate-950"
                  : "bg-violet-500 border-violet-400 text-white"
                : "border-[#3a4d6d] bg-[#0b1019] text-transparent hover:border-slate-400"
            }`}
          >
            <Check className="w-3 h-3 stroke-[3]" />
          </button>

          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1 flex-wrap">
              <span
                className={`text-xs font-medium truncate max-w-[156px] ${
                  affix.enabled
                    ? isOptional
                      ? "text-amber-100"
                      : "text-slate-100"
                    : isOptional
                    ? "text-slate-200"
                    : "text-slate-400 line-through"
                }`}
              >
                {affix.name || affix.id}
              </span>
              <span className={`px-1 py-0.2 rounded border text-[9px] shrink-0 ${catMeta.badgeClass}`}>
                {catMeta.label}
              </span>
              {(affix.score > 0 || isOptional) && (
                <span
                  className={`px-1 py-0.2 rounded border text-[9px] font-semibold font-mono tabular-nums shrink-0 inline-flex items-center gap-0.5 ${
                    affix.enabled
                      ? "bg-amber-400 text-slate-950 border-amber-300"
                      : "bg-amber-500/15 border-amber-500/35 text-amber-300"
                  }`}
                >
                  +{formatScore(affix.score)}
                </span>
              )}
              {affix.essential && (
                <span className="px-1 py-0.2 rounded bg-rose-500/20 border border-rose-500/40 text-rose-200 text-[9px] font-semibold shrink-0">
                  必选
                </span>
              )}
            </div>

            {affix.description && (
              <div
                className={`text-[10px] leading-snug mt-0.5 line-clamp-2 ${
                  affix.enabled && isOptional ? "text-amber-100/80" : "text-slate-400"
                }`}
                title={affix.description}
              >
                {affix.description}
              </div>
            )}

            <div className="flex items-center justify-between gap-1 mt-1 text-[10px] text-slate-500">
              <span className="tabular-nums truncate">
                {affix.runes.length} 条符文
                {affix.runes[0]?.key ? ` · ${affix.runes[0].key}` : ""}
                {affix.runes.length > 1 ? " 等" : ""}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-0.5 shrink-0">
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                duplicateAffix(affix.id);
              }}
              title="复制词条"
              className="p-1 rounded text-slate-400 hover:text-sky-300 hover:bg-[#1e293d] cursor-pointer"
            >
              <Copy className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                deleteAffix(affix.id);
              }}
              title="删除词条"
              className="p-1 rounded text-slate-400 hover:text-rose-400 hover:bg-[#1e293d] cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Crisp 2-tab bar: Current Affixes + Generic Templates */}
      <div className="grid grid-cols-2 border-b border-[#243044] bg-[#0e141f] p-1 gap-1 shrink-0">
        {(
          [
            { id: "active", label: `当前词条 (${summary.total})` },
            { id: "templates", label: `通用模板 (${templates.length})` },
          ] as const
        ).map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setLayer4Tab(tab.id)}
            className={`py-1.5 text-xs font-medium rounded transition-colors cursor-pointer ${
              layer4Tab === tab.id
                ? "bg-violet-500/25 text-violet-200 border border-violet-500/45"
                : "text-slate-400 hover:text-slate-200 hover:bg-[#1a2232] border border-transparent"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-y-auto p-3 space-y-3">
        {/* TAB 1: Active Affixes (Single Source of Truth for Always / Challenge / Crisis Contracts) */}
        {layer4Tab === "active" && (
          <>
            <section className="p-2.5 rounded-lg bg-[#141c2a] border border-[#243044] space-y-2">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-violet-200">
                  <Sparkles className="w-3.5 h-3.5 text-violet-400" />
                  <span>
                    已启用 {summary.enabledCount}/{summary.total}
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="px-2 py-0.5 rounded bg-amber-500/15 border border-amber-400/45 text-[11px] font-mono font-bold text-amber-200 tabular-nums inline-flex items-center gap-1">
                    <Zap className="w-3 h-3 text-amber-400" />
                    SCORE {formatScore(summary.optionalTotalScore)}
                  </span>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-1 text-[10px] tabular-nums">
                <div className="px-2 py-1 rounded bg-[#0e141f] border border-[#1f2b3f] flex items-center justify-between">
                  <span className="text-sky-300">常驻</span>
                  <span className="text-slate-200 font-semibold">{summary.alwaysCount}</span>
                </div>
                <div className="px-2 py-1 rounded bg-[#0e141f] border border-[#1f2b3f] flex items-center justify-between">
                  <span className="text-rose-300">突袭</span>
                  <span className="text-slate-200 font-semibold">{summary.challengeCount}</span>
                </div>
                <div className="px-2 py-1 rounded bg-[#0e141f] border border-[#1f2b3f] flex items-center justify-between">
                  <span className="text-amber-300">合约</span>
                  <span className="text-slate-200 font-semibold">
                    {summary.optionalEnabledCount}/{summary.optionalCount}
                  </span>
                </div>
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => addAffix()}
                  className="flex-1 py-1.5 px-2.5 rounded-md bg-violet-600 hover:bg-violet-500 text-white text-xs font-medium flex items-center justify-center gap-1 cursor-pointer"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>空白词条</span>
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTool(activeTool === "forbid_tile" ? "select" : "forbid_tile")}
                  title="在 2D 画布上点击地块直接切换禁部署格"
                  className={`py-1.5 px-2.5 rounded-md border text-xs font-medium flex items-center gap-1 cursor-pointer transition-colors ${
                    activeTool === "forbid_tile"
                      ? "bg-rose-600/30 border-rose-400 text-rose-100"
                      : "bg-[#172133] border-[#293852] text-slate-300 hover:text-white hover:border-slate-500"
                  }`}
                >
                  <Ban className="w-3.5 h-3.5" />
                  <span>禁格画笔</span>
                </button>
              </div>
            </section>

            {unsatisfiedEssentials.length > 0 && (
              <div className="p-2.5 rounded-lg bg-amber-950/45 border border-amber-500/50 text-[11px] text-amber-100 flex items-start gap-2">
                <AlertTriangle className="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
                <div className="min-w-0 leading-relaxed">
                  <span className="font-semibold text-amber-200">必选合约分支未选：</span>
                  <span>{unsatisfiedEssentials.map((g) => g.label).join("、")}</span>
                </div>
              </div>
            )}

            {affixCatalogError && (
              <div className="p-2 rounded bg-rose-950/40 border border-rose-500/40 text-[11px] text-rose-200 flex items-center justify-between gap-2">
                <span className="truncate">词条目录异常：{affixCatalogError}</span>
                <button
                  type="button"
                  onClick={() =>
                    void refreshAffixCatalog().catch((err: unknown) => {
                      showToast(`词条目录加载失败：${err instanceof Error ? err.message : String(err)}`, "err");
                    })
                  }
                  className="px-1.5 py-0.5 rounded bg-rose-800/80 hover:bg-rose-700 text-[10px] shrink-0 cursor-pointer"
                >
                  重试
                </button>
              </div>
            )}

            {affixes.length === 0 ? (
              <div className="p-4 rounded-lg bg-[#141c2a] border border-dashed border-[#27354d] text-center space-y-2.5">
                <div className="text-xs text-slate-300 font-medium">当前关卡暂无词条</div>
                <div className="text-[11px] text-slate-500 leading-relaxed">
                  可从「通用模板」快速创建常驻 / 突袭 / 危机合约池词条，或点击「空白词条」自由组合原生符文；也可通过「导入官方关卡…」载入官方危机合约关卡及其原生合约池。
                </div>
                <div className="flex items-center justify-center gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => setLayer4Tab("templates")}
                    className="px-2.5 py-1 rounded bg-violet-600/85 hover:bg-violet-500 text-white text-[11px] cursor-pointer"
                  >
                    浏览通用模板
                  </button>
                  <button
                    type="button"
                    onClick={() => setEditorMode("play")}
                    className="px-2.5 py-1 rounded bg-[#182438] hover:bg-[#223350] border border-[#2f4263] text-emerald-300 text-[11px] inline-flex items-center gap-1 cursor-pointer"
                  >
                    <Swords className="w-3 h-3" />
                    <span>出战整备</span>
                  </button>
                </div>
              </div>
            ) : (
              <>
                {/* Always & Challenge sections */}
                {(["always", "challenge"] as const).map((scope) => {
                  const items = groupedAffixes[scope];
                  const meta = AFFIX_SCOPE_META[scope];
                  return (
                    <section key={scope} className="space-y-1.5">
                      <div className="flex items-center justify-between">
                        <h3 className={`text-xs font-semibold flex items-center gap-1.5 ${meta.accentClass}`}>
                          {scope === "challenge" && <ShieldAlert className="w-3.5 h-3.5" />}
                          <span>
                            {meta.label}（{items.length}）
                          </span>
                        </h3>
                        <span className="text-[10px] text-slate-500">{meta.shortLabel}</span>
                      </div>
                      {items.length === 0 ? (
                        <div className="text-[11px] text-slate-500 py-2 px-2.5 rounded bg-[#121926] border border-dashed border-[#222f43]">
                          暂无{meta.label}
                        </div>
                      ) : (
                        <div className="space-y-1.5">{items.map((item) => renderAffixRow(item))}</div>
                      )}
                    </section>
                  );
                })}

                {/* Optional / Crisis Contract Pool — Single Source of Truth */}
                <section className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-xs font-semibold flex items-center gap-1.5 text-amber-300">
                      <Zap className="w-3.5 h-3.5" />
                      <span>
                        危机合约池（{summary.optionalEnabledCount}/{summary.optionalCount}）
                      </span>
                    </h3>
                    {summary.optionalEnabledCount > 0 && (
                      <button
                        type="button"
                        onClick={() => clearOptionalAffixes()}
                        className="px-1.5 py-0.5 rounded bg-[#182233] hover:bg-[#23324b] border border-[#2b3c58] text-[10px] text-slate-300 hover:text-white cursor-pointer"
                      >
                        清空已选
                      </button>
                    )}
                  </div>

                  {groupedAffixes.optional.length === 0 ? (
                    <div className="text-[11px] text-slate-500 py-2 px-2.5 rounded bg-[#121926] border border-dashed border-[#222f43]">
                      暂无自选合约（勾选后即在出战时生效）
                    </div>
                  ) : (
                    <div className="space-y-2.5">
                      {/* 1. Mandatory A/B Fork Groups */}
                      {optionalPartitions.essentialForks.map(({ groupKey, items }) => {
                        const missing = unsatisfiedGroupKeys.has(groupKey);
                        const forkLabel =
                          items.length === 2 ? "必选分支 (二选一)" : `必选分支 (${items.length}选一)`;
                        return (
                          <div
                            key={groupKey}
                            className={`rounded-lg border p-2 space-y-1.5 ${
                              missing
                                ? "bg-amber-950/20 border-amber-400/60"
                                : "bg-[#111826] border-amber-500/35"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-1.5">
                              <span className="text-[10px] font-semibold text-amber-200 inline-flex items-center gap-1 truncate">
                                <AlertTriangle className="w-3 h-3 text-amber-300 shrink-0" />
                                <span className="truncate">{forkLabel}</span>
                              </span>
                              <span
                                className={`px-1.5 py-0.2 rounded text-[9px] font-semibold shrink-0 ${
                                  missing
                                    ? "bg-rose-500/20 border border-rose-400/50 text-rose-200"
                                    : "bg-emerald-500/20 border border-emerald-400/45 text-emerald-200"
                                }`}
                              >
                                {missing ? "未选择" : "已选定"}
                              </span>
                            </div>
                            <div className="space-y-1.5">
                              {items.map((item) =>
                                renderAffixRow(item, {
                                  highlightAmber: true,
                                  isMissingEssential: missing,
                                })
                              )}
                            </div>
                          </div>
                        );
                      })}

                      {/* 2. Standalone Essential Contracts */}
                      {optionalPartitions.standaloneEssential.length > 0 && (
                        <div className="rounded-lg border border-amber-500/45 bg-amber-950/15 p-2 space-y-1.5">
                          <div className="text-[10px] font-semibold text-amber-200 flex items-center gap-1">
                            <AlertTriangle className="w-3 h-3 text-amber-400" />
                            <span>必选合约</span>
                          </div>
                          <div className="space-y-1.5">
                            {optionalPartitions.standaloneEssential.map((item) =>
                              renderAffixRow(item, {
                                highlightAmber: true,
                                isMissingEssential: !item.enabled,
                              })
                            )}
                          </div>
                        </div>
                      )}

                      {/* 3. Optional Mutex Groups (mutually exclusive tiers) */}
                      {optionalPartitions.optionalMutexGroups.map(({ groupKey, items }) => {
                        const activeInGroup = items.find((c) => c.enabled);
                        return (
                          <div
                            key={groupKey}
                            className={`rounded-lg border p-2 space-y-1.5 ${
                              activeInGroup
                                ? "bg-[#131b2b] border-amber-400/45"
                                : "bg-[#0e1522] border-[#223047]"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-1.5 pb-1 border-b border-[#1c283d]">
                              <span
                                className="text-[10px] font-mono text-fuchsia-200/90 truncate"
                                title={`互斥组：${groupKey}（同组最多选 1 项，点击另一档自动切换）`}
                              >
                                互斥组 · {groupKey}
                              </span>
                              {activeInGroup ? (
                                <span className="px-1.5 py-0.2 rounded bg-amber-500/20 text-amber-200 font-mono text-[9px] font-semibold shrink-0">
                                  +{formatScore(activeInGroup.score)}
                                </span>
                              ) : (
                                <span className="text-[9px] text-slate-500 shrink-0">
                                  {items.length} 档可选
                                </span>
                              )}
                            </div>
                            <div className="space-y-1.5">
                              {items.map((item) => renderAffixRow(item))}
                            </div>
                          </div>
                        );
                      })}

                      {/* 4. Standalone Optional Contracts */}
                      {optionalPartitions.standaloneOptional.length > 0 && (
                        <div className="space-y-1.5">
                          {(optionalPartitions.essentialForks.length > 0 ||
                            optionalPartitions.optionalMutexGroups.length > 0) && (
                            <div className="text-[10px] text-slate-400">
                              独立自选合约（可叠加 · {optionalPartitions.standaloneOptional.length}）
                            </div>
                          )}
                          {optionalPartitions.standaloneOptional.map((item) => renderAffixRow(item))}
                        </div>
                      )}
                    </div>
                  )}
                </section>
              </>
            )}
          </>
        )}

        {/* TAB 2: Generic Templates */}
        {layer4Tab === "templates" && (
          <>
            {renderCatalogStatus()}
            {affixCatalog && (
              <>
                <div className="flex flex-wrap gap-1">
                  <button
                    type="button"
                    onClick={() => setTplCategory("all")}
                    className={`px-2 py-0.5 rounded text-[10px] cursor-pointer border ${
                      tplCategory === "all"
                        ? "bg-violet-500/25 text-violet-200 border-violet-500/45"
                        : "bg-[#151d2b] text-slate-400 hover:text-slate-200 border-transparent"
                    }`}
                  >
                    全部 ({templates.length})
                  </button>
                  {AFFIX_CATEGORIES.filter((c) => c !== "custom" || templates.some((t) => t.category === "custom")).map(
                    (cat) => (
                      <button
                        key={cat}
                        type="button"
                        onClick={() => setTplCategory(cat)}
                        className={`px-2 py-0.5 rounded text-[10px] cursor-pointer border ${
                          tplCategory === cat
                            ? "bg-violet-500/25 text-violet-200 border-violet-500/45"
                            : "bg-[#151d2b] text-slate-400 hover:text-slate-200 border-transparent"
                        }`}
                      >
                        {AFFIX_CATEGORY_META[cat].label}
                      </button>
                    )
                  )}
                </div>

                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
                  <input
                    value={tplQuery}
                    onChange={(e) => setTplQuery(e.target.value)}
                    placeholder="搜索通用模板名称、效果或符文键…"
                    className="w-full pl-8 pr-7 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200 outline-none focus:border-violet-400"
                  />
                  {tplQuery && (
                    <button
                      type="button"
                      onClick={() => setTplQuery("")}
                      className="absolute right-2 top-1.5 text-slate-500 hover:text-slate-200 cursor-pointer"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>

                <div className="text-[10px] text-slate-500 flex items-center justify-between tabular-nums">
                  <span>共匹配 {filteredTemplates.length} 个通用模板</span>
                  <span>支持 {affixCatalog.stats.rune_key_count || affixCatalog.rune_keys.length} 种原生符文</span>
                </div>

                {filteredTemplates.length === 0 ? (
                  <div className="py-8 text-center text-xs text-slate-500">无匹配的通用模板</div>
                ) : (
                  <div className="space-y-2">
                    {filteredTemplates.map((tpl) => {
                      const catMeta = AFFIX_CATEGORY_META[tpl.category] || AFFIX_CATEGORY_META.custom;
                      return (
                        <div
                          key={tpl.preset_id}
                          className="p-2.5 rounded-lg bg-[#151d2b] border border-[#243044] hover:border-slate-500 space-y-1.5"
                        >
                          <div className="flex items-center justify-between gap-1.5">
                            <span className="text-xs font-medium text-slate-100 truncate">{tpl.name}</span>
                            <span className={`px-1.5 py-0.2 rounded border text-[9px] shrink-0 ${catMeta.badgeClass}`}>
                              {catMeta.label}
                            </span>
                          </div>
                          {tpl.description && (
                            <p className="text-[11px] text-slate-400 leading-relaxed">{tpl.description}</p>
                          )}
                          <div className="flex flex-wrap gap-1">
                            {(tpl.runes || []).map((r, i) => (
                              <span
                                key={`${r.key}_${i}`}
                                className="px-1.5 py-0.2 rounded bg-[#0d131f] border border-[#212d42] font-mono text-[9px] text-slate-400"
                              >
                                {r.key}
                              </span>
                            ))}
                          </div>
                          <div className="grid grid-cols-3 gap-1 pt-1">
                            <button
                              type="button"
                              onClick={() => handleImportTemplate(tpl, "always")}
                              className="py-1 rounded bg-sky-600/25 hover:bg-sky-600/45 border border-sky-500/40 text-sky-200 text-[10px] font-medium cursor-pointer"
                            >
                              + 常驻
                            </button>
                            <button
                              type="button"
                              onClick={() => handleImportTemplate(tpl, "challenge")}
                              className="py-1 rounded bg-rose-600/25 hover:bg-rose-600/45 border border-rose-500/40 text-rose-200 text-[10px] font-medium cursor-pointer"
                            >
                              + 突袭
                            </button>
                            <button
                              type="button"
                              onClick={() => handleImportTemplate(tpl, "optional")}
                              className="py-1 rounded bg-amber-600/25 hover:bg-amber-600/45 border border-amber-500/40 text-amber-200 text-[10px] font-medium cursor-pointer"
                            >
                              + 合约池
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
};
