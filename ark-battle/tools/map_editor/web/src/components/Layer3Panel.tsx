import React, { useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FileCode2,
  Filter,
  Footprints,
  GripVertical,
  PenTool,
  Plane,
  Search,
  Skull,
  Trash2,
  X,
} from "lucide-react";
import { setActiveDrag } from "../engine/dndPayload";
import { ROUTE_PALETTE } from "../engine/labels";
import { buildVisualStops, routeGeomSignature } from "../engine/routeStops";
import { solveAllProjectRoutes } from "../engine/waveSim";
import { useCatalogStore } from "../store/catalogStore";
import { useProjectStore } from "../store/projectStore";
import { useWorkspaceStore } from "../store/workspaceStore";
import { WAVE_ACTION_TYPE, type EnemyOverrides } from "../types/project";

function hasMeaningfulEnemyOverride(ov: EnemyOverrides | undefined): boolean {
  if (!ov) return false;
  for (const [, v] of Object.entries(ov)) {
    if (v === null || v === undefined) continue;
    if (Array.isArray(v)) {
      if (v.length > 0) return true;
      continue;
    }
    if (typeof v === "object") {
      if (Object.keys(v).length > 0) return true;
      continue;
    }
    return true;
  }
  return false;
}

const ENEMY_PAGE_SIZE = 30;

const LEVEL_TYPE_LABEL: Record<string, string> = {
  NORMAL: "普通",
  ELITE: "精英",
  BOSS: "领袖",
};

function shortManifestName(path: string): string {
  const parts = path.split("/");
  return parts[parts.length - 1] || path;
}

export const Layer3Panel: React.FC = () => {
  const project = useProjectStore((s) => s.project);
  const layer3Tab = useWorkspaceStore((s) => s.layer3Tab);
  const setLayer3Tab = useWorkspaceStore((s) => s.setLayer3Tab);
  const enemiesCatalog = useCatalogStore((s) => s.enemiesCatalog);

  const activeRouteIsExtra = useWorkspaceStore((s) => s.activeRouteIsExtra);
  const activeRouteIndex = useWorkspaceStore((s) => s.activeRouteIndex);
  const setActiveRoute = useWorkspaceStore((s) => s.setActiveRoute);
  const startRouteDrawing = useWorkspaceStore((s) => s.startRouteDrawing);
  const selection = useWorkspaceStore((s) => s.selection);
  const setSelection = useWorkspaceStore((s) => s.setSelection);
  const setHoveredEnemyId = useWorkspaceStore((s) => s.setHoveredEnemyId);
  const setHoveredRoute = useWorkspaceStore((s) => s.setHoveredRoute);
  const routeFilterInDeck = useWorkspaceStore((s) => s.routeFilterInDeck);
  const setRouteFilterInDeck = useWorkspaceStore((s) => s.setRouteFilterInDeck);
  const setBottomOpen = useWorkspaceStore((s) => s.setBottomOpen);
  const setDeckScope = useWorkspaceStore((s) => s.setDeckScope);

  const addCustomManifest = useProjectStore((s) => s.addCustomManifest);
  const removeCustomManifest = useProjectStore((s) => s.removeCustomManifest);
  const deleteRoute = useProjectStore((s) => s.deleteRoute);
  const mutateProject = useProjectStore((s) => s.mutateProject);

  const [enemyQuery, setEnemyQuery] = useState("");
  const [sourceFilter, setSourceFilter] = useState<"ALL" | "OFFICIAL" | "CUSTOM">("ALL");
  const [levelFilter, setLevelFilter] = useState<"ALL" | "NORMAL" | "ELITE" | "BOSS">("ALL");
  const [motionFilter, setMotionFilter] = useState<"ALL" | "WALK" | "FLY">("ALL");
  const [enemyPage, setEnemyPage] = useState(0);
  const [manifestsOpen, setManifestsOpen] = useState(false);
  const [routeFilter, setRouteFilter] = useState<"main" | "dedup" | "extra">("main");

  const enemyMap = useMemo(() => {
    const m = new Map<string, (typeof enemiesCatalog)[number]>();
    for (const e of enemiesCatalog) m.set(e.id, e);
    return m;
  }, [enemiesCatalog]);

  const customEnemies = useMemo(() => enemiesCatalog.filter((e) => e.is_custom), [enemiesCatalog]);

  const discoveredManifests = useMemo(() => {
    const set = new Set<string>();
    for (const e of customEnemies) {
      if (e.manifest_path) set.add(e.manifest_path);
    }
    return Array.from(set).sort();
  }, [customEnemies]);

  const filteredEnemies = useMemo(() => {
    const q = enemyQuery.trim().toLowerCase();
    return enemiesCatalog.filter((e) => {
      if (sourceFilter === "CUSTOM" && !e.is_custom) return false;
      if (sourceFilter === "OFFICIAL" && e.is_custom) return false;
      if (levelFilter !== "ALL" && (e.levelType || "NORMAL").toUpperCase() !== levelFilter) return false;
      if (motionFilter !== "ALL" && (e.motion || "WALK").toUpperCase() !== motionFilter) return false;
      if (!q) return true;
      return (
        (e.name || "").toLowerCase().includes(q) ||
        e.id.toLowerCase().includes(q) ||
        (e.appellation || "").toLowerCase().includes(q) ||
        (e.source_manifest_name || "").toLowerCase().includes(q)
      );
    });
  }, [enemiesCatalog, enemyQuery, sourceFilter, levelFilter, motionFilter]);

  const pageCount = Math.max(1, Math.ceil(filteredEnemies.length / ENEMY_PAGE_SIZE));
  const safePage = Math.min(enemyPage, pageCount - 1);
  const pageItems = filteredEnemies.slice(safePage * ENEMY_PAGE_SIZE, (safePage + 1) * ENEMY_PAGE_SIZE);

  const solvedRoutes = useMemo(() => (project ? solveAllProjectRoutes(project) : null), [project]);

  // Spawn totals per enemy across waves & branches
  const enemySpawnStats = useMemo(() => {
    const counts = new Map<string, number>();
    if (!project) return counts;
    for (const w of project.waves || []) {
      for (const f of w.fragments || []) {
        for (const a of f.actions || []) {
          if (a.actionType === WAVE_ACTION_TYPE.SPAWN && a.key) {
            counts.set(a.key, (counts.get(a.key) || 0) + (a.count || 1));
          }
        }
      }
    }
    for (const br of Object.values(project.branches || {})) {
      for (const ph of br.phases || []) {
        for (const a of ph.actions || []) {
          if (a.actionType === WAVE_ACTION_TYPE.SPAWN && a.key) {
            counts.set(a.key, (counts.get(a.key) || 0) + (a.count || 1));
          }
        }
      }
    }
    return counts;
  }, [project]);

  // Reference counts per route across waves & branches
  const routeRefCounts = useMemo(() => {
    const counts = new Map<string, number>();
    if (!project) return counts;
    for (const w of project.waves || []) {
      for (const f of w.fragments || []) {
        for (const a of f.actions || []) {
          if (a.actionType !== WAVE_ACTION_TYPE.SPAWN && a.actionType !== WAVE_ACTION_TYPE.PREVIEW_CURSOR) {
            continue;
          }
          const k = `${a.useExtraRoute ? "extra" : "main"}:${a.routeIndex}`;
          counts.set(k, (counts.get(k) || 0) + 1);
        }
      }
    }
    for (const br of Object.values(project.branches || {})) {
      for (const ph of br.phases || []) {
        for (const a of ph.actions || []) {
          if (a.actionType !== WAVE_ACTION_TYPE.SPAWN && a.actionType !== WAVE_ACTION_TYPE.PREVIEW_CURSOR) {
            continue;
          }
          const k = `extra:${a.routeIndex}`;
          counts.set(k, (counts.get(k) || 0) + 1);
        }
      }
    }
    return counts;
  }, [project]);

  // Deduplicated main routes grouped by geometric path
  const dedupMainGroups = useMemo(() => {
    const groups: Array<{
      sig: string;
      primaryIdx: number;
      indices: number[];
      totalRefs: number;
    }> = [];
    if (!project || !solvedRoutes) return groups;
    const bySig = new Map<string, (typeof groups)[number]>();
    (project.routes || []).forEach((rt, idx) => {
      if (!rt) return;
      const sig = routeGeomSignature(solvedRoutes.main.get(idx)) || `raw:${idx}`;
      const refs = routeRefCounts.get(`main:${idx}`) || 0;
      const existing = bySig.get(sig);
      if (existing) {
        existing.indices.push(idx);
        existing.totalRefs += refs;
      } else {
        const entry = { sig, primaryIdx: idx, indices: [idx], totalRefs: refs };
        bySig.set(sig, entry);
        groups.push(entry);
      }
    });
    return groups;
  }, [project, solvedRoutes, routeRefCounts]);

  if (!project) return null;

  const stageEnemies = project.enemies || [];
  const customManifests = project.custom_manifests || [];
  const availableExtraManifests = discoveredManifests.filter((m) => !customManifests.includes(m));
  const mainRoutes = project.routes || [];
  const extraRoutes = project.extra_routes || [];
  const mainValidCount = mainRoutes.filter(Boolean).length;
  const extraValidCount = extraRoutes.filter(Boolean).length;

  const startEnemyDrag = (e: React.DragEvent, enemyId: string) => {
    setActiveDrag({ kind: "enemy", enemyId });
    e.dataTransfer.setData("text/plain", enemyId);
    e.dataTransfer.effectAllowed = "copy";
  };

  const renderRouteCard = (isExtra: boolean, idx: number, sameShapeCount = 1, totalRefsOverride?: number) => {
    const list = isExtra ? extraRoutes : mainRoutes;
    const rt = list[idx];
    if (!rt) return null;
    const active = activeRouteIsExtra === isExtra && activeRouteIndex === idx;
    const solved = isExtra ? solvedRoutes?.extra.get(idx) : solvedRoutes?.main.get(idx);
    const reachable = solved?.reachable ?? true;
    const col = ROUTE_PALETTE[(idx + (isExtra ? 4 : 0)) % ROUTE_PALETTE.length];
    const filterKey = `${isExtra ? "extra" : "main"}:${idx}`;
    const refs = totalRefsOverride ?? (routeRefCounts.get(filterKey) || 0);
    const isFiltering = routeFilterInDeck === filterKey;
    const stopCount = buildVisualStops(rt).stops.length;

    return (
      <div
        key={`${isExtra ? "e" : "m"}_${idx}`}
        onMouseEnter={() => setHoveredRoute({ isExtra, index: idx })}
        onMouseLeave={() => setHoveredRoute(null)}
        onClick={() => setActiveRoute(isExtra, idx, true)}
        className={`p-2 rounded-lg border cursor-pointer transition-all space-y-1 ${
          active
            ? isExtra
              ? "border-purple-400 bg-purple-500/15"
              : "border-sky-400 bg-sky-500/15"
            : "border-[#232f42] bg-[#151d2b] hover:border-slate-500"
        }`}
      >
        <div className="flex items-center justify-between gap-1">
          <div className="flex items-center gap-1.5 min-w-0">
            <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: col }} />
            <span className="text-xs font-medium text-slate-100 truncate">
              {isExtra ? `支#${idx + 1}` : `主#${idx + 1}`}
            </span>
            {sameShapeCount > 1 && (
              <span className="px-1 rounded bg-slate-700/70 text-[9px] text-slate-300 shrink-0 tabular-nums">
                ×{sameShapeCount}同形
              </span>
            )}
            {reachable ? (
              <CheckCircle2 className="w-3 h-3 text-emerald-400 shrink-0" />
            ) : (
              <span className="inline-flex items-center gap-0.5 text-[10px] text-rose-400 shrink-0">
                <AlertCircle className="w-3 h-3" />
                受阻
              </span>
            )}
            {refs > 0 && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  if (isFiltering) {
                    setRouteFilterInDeck(null);
                  } else {
                    setRouteFilterInDeck(filterKey);
                    setDeckScope(isExtra ? "branches" : "main");
                    setBottomOpen(true);
                  }
                }}
                title={isFiltering ? "取消筛选" : "在底部编排区仅看此路线"}
                className={`inline-flex items-center gap-0.5 px-1.5 py-0.2 rounded text-[10px] shrink-0 cursor-pointer transition-colors ${
                  isFiltering
                    ? "bg-sky-500 text-white"
                    : "bg-[#0d131f] text-slate-400 hover:text-sky-300 hover:bg-[#172338]"
                }`}
              >
                <Filter className="w-2.5 h-2.5" />
                {refs}组
              </button>
            )}
          </div>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              deleteRoute(isExtra, idx);
            }}
            className="p-0.5 text-slate-500 hover:text-rose-400 cursor-pointer"
            title="删除路线"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>

        <div className="flex items-center justify-between text-[11px] text-slate-400">
          <span className="tabular-nums truncate">
            ({rt.startPosition.row},{rt.startPosition.col}) → ({rt.endPosition.row},{rt.endPosition.col})
            {stopCount > 0 ? ` · ${stopCount}站` : ""}
          </span>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              mutateProject((draft) => {
                const arr = isExtra ? draft.extra_routes : draft.routes;
                if (arr?.[idx]) arr[idx].motionMode = arr[idx].motionMode === 1 ? 0 : 1;
              });
            }}
            className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] cursor-pointer shrink-0 ${
              rt.motionMode === 1 ? "bg-sky-500/20 text-sky-300" : "bg-slate-700/60 text-slate-300"
            }`}
          >
            {rt.motionMode === 1 ? <Plane className="w-3 h-3" /> : <Footprints className="w-3 h-3" />}
            {rt.motionMode === 1 ? "飞行" : "地面"}
          </button>
        </div>
      </div>
    );
  };

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Strictly 2 domain tabs: Enemies | Routes */}
      <div className="grid grid-cols-2 border-b border-[#243044] bg-[#0e141f] p-1 gap-1 shrink-0">
        {(
          [
            { id: "enemies", label: `敌人 (${stageEnemies.length})` },
            { id: "routes", label: `路线 (${mainValidCount + extraValidCount})` },
          ] as const
        ).map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setLayer3Tab(tab.id)}
            className={`py-1.5 text-xs font-medium rounded transition-colors cursor-pointer ${
              layer3Tab === tab.id
                ? "bg-rose-500/20 text-rose-300 border border-rose-500/40"
                : "text-slate-400 hover:text-slate-200 hover:bg-[#1a2232] border border-transparent"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-y-auto p-2.5 space-y-3.5">
        {layer3Tab === "enemies" && (
          <>
            {/* Compact Collapsible Custom Manifests */}
            {(customManifests.length > 0 || availableExtraManifests.length > 0) && (
              <section className="rounded-lg bg-[#141c2a] border border-[#243044] overflow-hidden">
                <button
                  type="button"
                  onClick={() => setManifestsOpen((v) => !v)}
                  className="w-full px-2 py-1.5 flex items-center justify-between text-[11px] font-medium text-cyan-300 hover:bg-[#182336] cursor-pointer"
                >
                  <span className="inline-flex items-center gap-1.5">
                    {manifestsOpen ? (
                      <ChevronDown className="w-3 h-3 text-slate-400" />
                    ) : (
                      <ChevronRight className="w-3 h-3 text-slate-400" />
                    )}
                    <FileCode2 className="w-3.5 h-3.5" />
                    自定义清单（{customManifests.length}）
                  </span>
                </button>
                {manifestsOpen && (
                  <div className="p-2 pt-1 space-y-1.5 border-t border-[#1f2b3f]">
                    {customManifests.map((mp) => (
                      <div
                        key={mp}
                        title={mp}
                        className="flex items-center justify-between gap-1.5 px-2 py-1 rounded bg-[#0e1420] border border-cyan-500/30 text-[11px]"
                      >
                        <span className="text-slate-200 truncate font-mono">{shortManifestName(mp)}</span>
                        <button
                          type="button"
                          onClick={() => removeCustomManifest(mp)}
                          title="移除清单引用"
                          className="text-slate-500 hover:text-rose-400 shrink-0 cursor-pointer"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    ))}
                    {availableExtraManifests.length > 0 && (
                      <select
                        value=""
                        onChange={(e) => {
                          if (e.target.value) addCustomManifest(e.target.value);
                        }}
                        className="w-full px-1.5 py-1 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-300"
                      >
                        <option value="">+ 引用自定义清单…</option>
                        {availableExtraManifests.map((mp) => (
                          <option key={mp} value={mp}>
                            {shortManifestName(mp)}
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                )}
              </section>
            )}

            {/* Stage Enemy Roster */}
            <section className="space-y-1.5">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                  <Skull className="w-3.5 h-3.5 text-rose-400" />
                  本关登场（{stageEnemies.length}）
                </h3>
                <span className="text-[10px] text-slate-500">拖入底部出怪</span>
              </div>

              {stageEnemies.length === 0 ? (
                <div className="text-[11px] text-slate-500 text-center py-3 bg-[#141c2a] rounded border border-dashed border-[#27354d]">
                  暂无登场敌人
                </div>
              ) : (
                <div className="space-y-1">
                  {stageEnemies.map((entry, idx) => {
                    const info = enemyMap.get(entry.id);
                    const hasOv = hasMeaningfulEnemyOverride(entry.overrides);
                    const totalSpawns = enemySpawnStats.get(entry.id) || 0;
                    const selected = selection?.kind === "enemy" && selection.id === entry.id;
                    return (
                      <div
                        key={entry.id}
                        draggable
                        onDragStart={(e) => startEnemyDrag(e, entry.id)}
                        onDragEnd={() => setActiveDrag(null)}
                        onMouseEnter={() => setHoveredEnemyId(entry.id)}
                        onMouseLeave={() => setHoveredEnemyId(null)}
                        onClick={() => setSelection({ kind: "enemy", id: entry.id })}
                        className={`group flex items-center gap-1.5 p-1.5 rounded-lg border cursor-pointer transition-colors ${
                          selected
                            ? "bg-rose-500/15 border-rose-400/70"
                            : "bg-[#151d2b] border-[#243044] hover:border-slate-500"
                        }`}
                      >
                        <GripVertical className="w-3 h-3 text-slate-600 group-hover:text-slate-400 shrink-0 cursor-grab" />
                        {info?.icon_url ? (
                          <img
                            src={info.icon_url}
                            alt=""
                            draggable={false}
                            className="w-9 h-9 rounded border border-[#2f3d56] object-cover bg-[#0b0f17] shrink-0"
                          />
                        ) : (
                          <div className="w-9 h-9 rounded border border-[#2f3d56] bg-[#0b0f17] shrink-0 flex items-center justify-center text-xs font-semibold text-rose-300">
                            {(info?.name || "敌").slice(0, 1)}
                          </div>
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1 flex-wrap">
                            <span className="text-xs font-medium text-slate-100 truncate">
                              {info?.name || entry.id}
                            </span>
                            {(entry.level ?? 0) > 0 && (
                              <span className="text-[9px] px-1 rounded bg-sky-500/20 text-sky-300 shrink-0 font-mono">
                                Lv{entry.level}
                              </span>
                            )}
                            {info?.is_custom && (
                              <span className="text-[9px] px-1 rounded bg-cyan-500/20 text-cyan-300 shrink-0">
                                自定义
                              </span>
                            )}
                            {info?.is_custom && info.appellation && (
                              <span className="text-[9px] text-slate-400 truncate max-w-[84px]">
                                {info.appellation}
                              </span>
                            )}
                            {hasOv && (
                              <span className="text-[9px] px-1 rounded bg-amber-500/20 text-amber-300 shrink-0">
                                覆写
                              </span>
                            )}
                          </div>
                          <div className="text-[10px] text-slate-400 mt-0.5 tabular-nums truncate">
                            血 {entry.overrides?.maxHp ?? info?.maxHp ?? "-"} · 攻{" "}
                            {entry.overrides?.atk ?? info?.atk ?? "-"} · 防 {entry.overrides?.def ?? info?.def ?? "-"}
                          </div>
                        </div>
                        {totalSpawns > 0 && (
                          <span
                            title={`本关共出怪 ${totalSpawns} 只`}
                            className="px-1.5 py-0.5 rounded bg-[#0d131f] text-[10px] text-slate-300 font-mono shrink-0"
                          >
                            ×{totalSpawns}
                          </span>
                        )}
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            mutateProject((draft) => {
                              draft.enemies?.splice(idx, 1);
                            });
                          }}
                          title="移出本关列表"
                          className="p-0.5 text-slate-600 hover:text-rose-400 opacity-0 group-hover:opacity-100 shrink-0 cursor-pointer"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* Enemy Catalog (Click = Inspect, Drag = Add to Wave) */}
            <section className="space-y-2 pt-1 border-t border-[#1e293d]">
              <div className="flex items-center justify-between gap-1">
                <h3 className="text-xs font-semibold text-slate-300">敌人图鉴（{filteredEnemies.length}）</h3>
                <div className="flex gap-0.5">
                  {(
                    [
                      { id: "ALL", label: "全部" },
                      { id: "OFFICIAL", label: "官方" },
                      { id: "CUSTOM", label: `自定义(${customEnemies.length})` },
                    ] as const
                  ).map((sf) => (
                    <button
                      key={sf.id}
                      type="button"
                      onClick={() => {
                        setSourceFilter(sf.id);
                        setEnemyPage(0);
                      }}
                      className={`px-1.5 py-0.5 rounded text-[10px] cursor-pointer ${
                        sourceFilter === sf.id
                          ? sf.id === "CUSTOM"
                            ? "bg-cyan-500/25 text-cyan-200"
                            : "bg-sky-500/25 text-sky-200"
                          : "text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      {sf.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex items-center justify-between gap-1">
                <div className="flex gap-0.5">
                  {(["ALL", "NORMAL", "ELITE", "BOSS"] as const).map((lv) => (
                    <button
                      key={lv}
                      type="button"
                      onClick={() => {
                        setLevelFilter(lv);
                        setEnemyPage(0);
                      }}
                      className={`px-1.5 py-0.5 rounded text-[10px] cursor-pointer ${
                        levelFilter === lv ? "bg-rose-500/25 text-rose-300" : "text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      {lv === "ALL" ? "全部" : LEVEL_TYPE_LABEL[lv]}
                    </button>
                  ))}
                </div>
                <select
                  value={motionFilter}
                  onChange={(e) => {
                    setMotionFilter(e.target.value as "ALL" | "WALK" | "FLY");
                    setEnemyPage(0);
                  }}
                  className="px-1.5 py-0.5 text-[10px] rounded bg-[#151d2b] border border-[#243044] text-slate-200"
                >
                  <option value="ALL">全部行动</option>
                  <option value="WALK">地面</option>
                  <option value="FLY">飞行</option>
                </select>
              </div>

              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
                <input
                  value={enemyQuery}
                  onChange={(e) => {
                    setEnemyQuery(e.target.value);
                    setEnemyPage(0);
                  }}
                  placeholder="搜索名称 / ID…"
                  className="w-full pl-8 pr-2 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200 focus:outline-none focus:border-rose-400"
                />
              </div>

              <div className="text-[10px] text-slate-500">点击查看详情 · 拖入底部编排区出怪</div>

              <div className="grid grid-cols-3 gap-1.5">
                {pageItems.map((e) => {
                  const inStage = stageEnemies.some((se) => se.id === e.id);
                  const selected = selection?.kind === "enemy" && selection.id === e.id;
                  return (
                    <div
                      key={e.id}
                      role="button"
                      tabIndex={0}
                      draggable
                      onDragStart={(ev) => startEnemyDrag(ev, e.id)}
                      onDragEnd={() => setActiveDrag(null)}
                      onClick={() => setSelection({ kind: "enemy", id: e.id })}
                      onKeyDown={(ev) => {
                        if (ev.key === "Enter" || ev.key === " ") {
                          ev.preventDefault();
                          setSelection({ kind: "enemy", id: e.id });
                        }
                      }}
                      title={`${e.name}${e.appellation ? ` (${e.appellation})` : ""}\n生命 ${e.maxHp} · 攻击 ${e.atk} · 防御 ${e.def} · 法抗 ${e.magicResistance}`}
                      className={`rounded-lg border p-1 flex flex-col items-center gap-0.5 transition-all cursor-grab active:cursor-grabbing ${
                        selected
                          ? "border-sky-400 bg-sky-500/20"
                          : inStage
                          ? "border-rose-400/60 bg-rose-500/10 hover:border-rose-400"
                          : e.is_custom
                          ? "border-cyan-500/40 bg-[#131e2c] hover:border-cyan-400"
                          : "border-[#232f42] bg-[#151d2c] hover:border-slate-500"
                      }`}
                    >
                      <div className="w-12 h-12 rounded bg-[#0b0f17] overflow-hidden relative flex items-center justify-center pointer-events-none">
                        {e.icon_url ? (
                          <img src={e.icon_url} alt="" loading="lazy" className="w-full h-full object-cover" />
                        ) : (
                          <span
                            className={`text-xs font-semibold ${e.is_custom ? "text-cyan-300" : "text-rose-300/80"}`}
                          >
                            {(e.name || "敌").slice(0, 2)}
                          </span>
                        )}
                        {e.is_custom && (
                          <span className="absolute top-0 left-0 px-1 text-[8px] bg-cyan-600 text-white font-bold">
                            自定义
                          </span>
                        )}
                        {e.levelType === "BOSS" && (
                          <span className="absolute top-0 right-0 px-1 text-[8px] bg-rose-600 text-white font-bold">
                            领袖
                          </span>
                        )}
                        {e.levelType === "ELITE" && (
                          <span className="absolute top-0 right-0 px-1 text-[8px] bg-amber-500 text-slate-950 font-bold">
                            精英
                          </span>
                        )}
                      </div>
                      <span className="text-[10px] text-slate-200 truncate w-full text-center pointer-events-none">
                        {e.name}
                      </span>
                      {e.is_custom && e.appellation && (
                        <span className="text-[9px] text-cyan-300/80 truncate w-full text-center pointer-events-none">
                          {e.appellation}
                        </span>
                      )}
                    </div>
                  );
                })}
              </div>

              {pageCount > 1 && (
                <div className="flex items-center justify-between pt-1 text-[11px] text-slate-400">
                  <button
                    type="button"
                    disabled={safePage <= 0}
                    onClick={() => setEnemyPage((p) => Math.max(0, p - 1))}
                    className="px-2 py-0.5 rounded bg-[#182234] hover:bg-[#22304a] disabled:opacity-40 cursor-pointer"
                  >
                    上一页
                  </button>
                  <span>
                    {safePage + 1} / {pageCount}
                  </span>
                  <button
                    type="button"
                    disabled={safePage >= pageCount - 1}
                    onClick={() => setEnemyPage((p) => Math.min(pageCount - 1, p + 1))}
                    className="px-2 py-0.5 rounded bg-[#182234] hover:bg-[#22304a] disabled:opacity-40 cursor-pointer"
                  >
                    下一页
                  </button>
                </div>
              )}
            </section>
          </>
        )}

        {layer3Tab === "routes" && (
          <div className="space-y-2.5">
            {/* Primary Draw CTA */}
            <button
              type="button"
              onClick={() => startRouteDrawing({ isExtra: routeFilter === "extra" })}
              className="w-full py-2 px-3 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-medium flex items-center justify-center gap-1.5 cursor-pointer transition-colors"
            >
              <PenTool className="w-3.5 h-3.5" />
              <span>{routeFilter === "extra" ? "绘制分支路线 (R)" : "绘制新路线 (R)"}</span>
            </button>

            {/* Filter Pills: Main / Dedup / Extra */}
            <div className="grid grid-cols-3 gap-1 p-0.5 rounded-lg bg-[#0d131f] border border-[#233044]">
              {(
                [
                  { id: "main", label: `主路 ${mainValidCount}` },
                  { id: "dedup", label: `去重 ${dedupMainGroups.length}` },
                  { id: "extra", label: `分支 ${extraValidCount}` },
                ] as const
              ).map((pill) => (
                <button
                  key={pill.id}
                  type="button"
                  onClick={() => setRouteFilter(pill.id)}
                  className={`py-1 rounded text-[11px] font-medium cursor-pointer transition-colors ${
                    routeFilter === pill.id
                      ? pill.id === "extra"
                        ? "bg-purple-500/25 text-purple-200"
                        : "bg-sky-500/25 text-sky-200"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {pill.label}
                </button>
              ))}
            </div>

            {routeFilterInDeck && (
              <div className="flex items-center justify-between px-2 py-1 rounded bg-sky-500/15 border border-sky-500/35 text-[11px] text-sky-200">
                <span className="truncate">
                  编排区已筛选：{routeFilterInDeck.startsWith("extra:") ? "支#" : "主#"}
                  {Number(routeFilterInDeck.split(":")[1]) + 1}
                </span>
                <button
                  type="button"
                  onClick={() => setRouteFilterInDeck(null)}
                  className="text-sky-300 hover:text-white cursor-pointer shrink-0 ml-1"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            )}

            {/* Route Cards */}
            <div className="space-y-1.5">
              {routeFilter === "main" &&
                (mainValidCount === 0 ? (
                  <div className="text-[11px] text-slate-500 text-center py-4 bg-[#141c2a] rounded border border-dashed border-[#27354d]">
                    暂无主路线
                  </div>
                ) : (
                  mainRoutes.map((_, idx) => renderRouteCard(false, idx))
                ))}

              {routeFilter === "dedup" &&
                (dedupMainGroups.length === 0 ? (
                  <div className="text-[11px] text-slate-500 text-center py-4 bg-[#141c2a] rounded border border-dashed border-[#27354d]">
                    暂无主路线
                  </div>
                ) : (
                  dedupMainGroups.map((g) =>
                    renderRouteCard(false, g.primaryIdx, g.indices.length, g.totalRefs)
                  )
                ))}

              {routeFilter === "extra" &&
                (extraValidCount === 0 ? (
                  <div className="text-[11px] text-slate-500 text-center py-4 bg-[#141c2a] rounded border border-dashed border-[#27354d]">
                    暂无分支路线
                  </div>
                ) : (
                  extraRoutes.map((_, idx) => renderRouteCard(true, idx))
                ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
