import React, { useEffect, useMemo, useState } from "react";
import {
  Database,
  ExternalLink,
  Loader2,
  Network,
  Search,
  Shield,
  Skull,
  Sparkles,
  Star,
  Swords,
  Users,
} from "lucide-react";
import { editorApi } from "../api/client";
import { usePlatformRouter } from "../shell/router";
import type { EnemyCatalogItem, EnemyDetailResponse } from "../types/catalog";
import type { OperatorCatalogEntry, ProfessionInfo } from "../types/squad";

type RosterMode = "blueprint" | "catalog";
type RosterTab = "operators" | "enemies";
type SourceFilter = "all" | "official" | "custom";

function parseRosterSub(sub?: string): { mode: RosterMode; opId: string | null } {
  if (!sub || sub === "blueprint") return { mode: "blueprint", opId: null };
  if (sub === "catalog") return { mode: "catalog", opId: null };
  if (sub.startsWith("blueprint/")) {
    const opId = sub.slice("blueprint/".length).trim();
    return { mode: "blueprint", opId: opId || null };
  }
  return { mode: "blueprint", opId: null };
}

const LEVEL_TYPE_LABEL: Record<string, string> = {
  NORMAL: "普通",
  ELITE: "精英",
  BOSS: "领袖",
};

const IMMUNITY_LABELS: Record<string, string> = {
  stunImmune: "晕眩",
  silenceImmune: "沉默",
  sleepImmune: "沉睡",
  frozenImmune: "冻结",
  levitateImmune: "浮空",
  disarmedCombatImmune: "战栗",
  fearedImmune: "恐惧",
  palsyImmune: "麻痹",
  attractImmune: "诱导",
};

export const RosterPage: React.FC = () => {
  const sub = usePlatformRouter((s) => s.sub);
  const navigate = usePlatformRouter((s) => s.navigate);
  const { mode, opId } = useMemo(() => parseRosterSub(sub), [sub]);

  // Blueprint viewer availability & index
  const [bpStatus, setBpStatus] = useState<{ checked: boolean; available: boolean; error?: string }>({
    checked: false,
    available: true,
  });
  const [blueprintIds, setBlueprintIds] = useState<Set<string>>(new Set());

  const [tab, setTab] = useState<RosterTab>("operators");
  const [sourceFilter, setSourceFilter] = useState<SourceFilter>("all");
  const [search, setSearch] = useState("");
  const [visibleCount, setVisibleCount] = useState<number>(120);

  // Operators state (loaded lazily when catalog tab is opened)
  const [operators, setOperators] = useState<OperatorCatalogEntry[]>([]);
  const [professions, setProfessions] = useState<ProfessionInfo[]>([]);
  const [profFilter, setProfFilter] = useState("");
  const [rarityFilter, setRarityFilter] = useState<number>(0);
  const [opLoading, setOpLoading] = useState(false);
  const [opLoaded, setOpLoaded] = useState(false);
  const [opError, setOpError] = useState<string | null>(null);
  const [selectedOp, setSelectedOp] = useState<OperatorCatalogEntry | null>(null);

  // Enemies state
  const [enemies, setEnemies] = useState<EnemyCatalogItem[]>([]);
  const [enemyLevelFilter, setEnemyLevelFilter] = useState("");
  const [enemyMotionFilter, setEnemyMotionFilter] = useState("");
  const [enemyLoading, setEnemyLoading] = useState(false);
  const [enemyLoaded, setEnemyLoaded] = useState(false);
  const [enemyError, setEnemyError] = useState<string | null>(null);
  const [selectedEnemy, setSelectedEnemy] = useState<EnemyCatalogItem | null>(null);
  const [enemyDetail, setEnemyDetail] = useState<EnemyDetailResponse | null>(null);
  const [enemyDetailLevel, setEnemyDetailLevel] = useState<number>(0);
  const [enemyDetailLoading, setEnemyDetailLoading] = useState(false);

  // Probe /api/blueprint/status & load blueprint ID index
  useEffect(() => {
    let cancelled = false;
    void fetch("/api/blueprint/status", { cache: "no-store" })
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((data: { available?: boolean }) => {
        if (cancelled) return;
        const avail = Boolean(data?.available);
        setBpStatus({ checked: true, available: avail });
        if (avail) {
          void fetch("/blueprint/data/index.json")
            .then((r) => (r.ok ? r.json() : null))
            .then((idx: { operators?: { id: string }[] } | null) => {
              if (cancelled || !idx?.operators) return;
              setBlueprintIds(new Set(idx.operators.map((o) => o.id)));
            })
            .catch(() => {
              /* ignore optional index probe */
            });
        }
      })
      .catch((e) => {
        if (!cancelled) {
          setBpStatus({
            checked: true,
            available: false,
            error: e instanceof Error ? e.message : String(e),
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Receive in-app Wiki jump messages from embedded Blueprint iframe
  useEffect(() => {
    const onMsg = (ev: MessageEvent) => {
      const payload = ev.data;
      if (payload && typeof payload === "object" && payload.type === "arkstudio:open-wiki" && typeof payload.path === "string") {
        navigate("wiki", payload.path);
      }
    };
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  }, [navigate]);

  // Load operators lazily when switching to catalog mode
  useEffect(() => {
    if (mode !== "catalog" || opLoaded) return;
    let cancelled = false;
    setOpLoading(true);
    void editorApi
      .fetchOperators()
      .then((res) => {
        if (cancelled) return;
        const combined = [...(res.custom || []), ...(res.official || [])];
        setOperators(combined);
        setProfessions(res.professions || []);
        setSelectedOp((prev) => prev ?? combined[0] ?? null);
        setOpLoaded(true);
        setOpError(null);
      })
      .catch((e) => {
        if (!cancelled) setOpError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!cancelled) setOpLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [mode, opLoaded]);

  // Load enemies lazily when switching to catalog -> enemies tab
  useEffect(() => {
    if (mode !== "catalog" || tab !== "enemies" || enemyLoaded) return;
    let cancelled = false;
    setEnemyLoading(true);
    void editorApi
      .fetchEnemies()
      .then((list) => {
        if (cancelled) return;
        const sorted = [...list].sort((a, b) => {
          if (Boolean(a.is_custom) !== Boolean(b.is_custom)) return a.is_custom ? -1 : 1;
          const rank = (lt?: string) => (lt === "BOSS" ? 0 : lt === "ELITE" ? 1 : 2);
          return rank(a.levelType) - rank(b.levelType) || a.name.localeCompare(b.name, "zh-Hans-CN");
        });
        setEnemies(sorted);
        setSelectedEnemy((prev) => prev ?? sorted[0] ?? null);
        setEnemyLoaded(true);
        setEnemyError(null);
      })
      .catch((e) => {
        if (!cancelled) setEnemyError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!cancelled) setEnemyLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [mode, tab, enemyLoaded]);

  // Fetch enemy detail when selection or level changes
  useEffect(() => {
    if (!selectedEnemy) {
      setEnemyDetail(null);
      return;
    }
    let cancelled = false;
    setEnemyDetailLoading(true);
    void editorApi
      .fetchEnemyDetail(selectedEnemy.id, enemyDetailLevel)
      .then((det) => {
        if (!cancelled) setEnemyDetail(det);
      })
      .catch(() => {
        if (!cancelled) setEnemyDetail(null);
      })
      .finally(() => {
        if (!cancelled) setEnemyDetailLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedEnemy, enemyDetailLevel]);

  // Reset pagination whenever tab, filter, or search changes
  useEffect(() => {
    setVisibleCount(120);
  }, [tab, sourceFilter, search, profFilter, rarityFilter, enemyLevelFilter, enemyMotionFilter]);

  const filteredOps = useMemo(() => {
    const q = search.trim().toLowerCase();
    return operators.filter((op) => {
      if (sourceFilter === "custom" && !op.is_custom) return false;
      if (sourceFilter === "official" && op.is_custom) return false;
      if (profFilter && op.profession !== profFilter) return false;
      if (rarityFilter > 0 && op.rarity !== rarityFilter) return false;
      if (!q) return true;
      return (
        op.name.toLowerCase().includes(q) ||
        op.id.toLowerCase().includes(q) ||
        (op.appellation || "").toLowerCase().includes(q) ||
        (op.source_manifest_name || "").toLowerCase().includes(q)
      );
    });
  }, [operators, sourceFilter, profFilter, rarityFilter, search]);

  const filteredEnemies = useMemo(() => {
    const q = search.trim().toLowerCase();
    return enemies.filter((en) => {
      if (sourceFilter === "custom" && !en.is_custom) return false;
      if (sourceFilter === "official" && en.is_custom) return false;
      if (enemyLevelFilter && en.levelType !== enemyLevelFilter) return false;
      if (enemyMotionFilter && en.motion !== enemyMotionFilter) return false;
      if (!q) return true;
      return (
        en.name.toLowerCase().includes(q) ||
        en.id.toLowerCase().includes(q) ||
        (en.appellation || "").toLowerCase().includes(q) ||
        (en.source_manifest_name || "").toLowerCase().includes(q)
      );
    });
  }, [enemies, sourceFilter, enemyLevelFilter, enemyMotionFilter, search]);

  const customOpCount = useMemo(() => operators.filter((o) => o.is_custom).length, [operators]);
  const customEnemyCount = useMemo(() => enemies.filter((e) => e.is_custom).length, [enemies]);

  const blueprintSrc = useMemo(
    () => (opId ? `/blueprint/?op=${encodeURIComponent(opId)}` : "/blueprint/"),
    [opId]
  );

  const openInBlueprint = (unitId: string) => {
    navigate("roster", `blueprint/${unitId}`);
  };

  return (
    <div className="flex-1 flex flex-col min-h-0 overflow-hidden bg-[#0b0f18] text-slate-200 select-text">
      {/* Top Sub-Mode Strip: Unit Blueprint vs Local Catalog */}
      <div className="h-10 shrink-0 bg-[#0d121d] border-b border-[#1d283b] px-5 flex items-center justify-between gap-4">
        <div className="flex items-center gap-1.5 text-xs">
          <button
            type="button"
            onClick={() => navigate("roster", "blueprint")}
            className={`h-7 px-3 rounded-md font-medium flex items-center gap-1.5 cursor-pointer transition-colors ${
              mode === "blueprint"
                ? "bg-emerald-500/20 border border-emerald-500/45 text-emerald-200"
                : "text-slate-400 hover:text-slate-200 hover:bg-[#151e2f]"
            }`}
          >
            <Network className="w-3.5 h-3.5 text-emerald-400" />
            <span>单位节点蓝图</span>
            {blueprintIds.size > 0 && (
              <span className="text-[10px] px-1.5 rounded bg-emerald-500/20 text-emerald-200">
                {blueprintIds.size}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={() => navigate("roster", "catalog")}
            className={`h-7 px-3 rounded-md font-medium flex items-center gap-1.5 cursor-pointer transition-colors ${
              mode === "catalog"
                ? "bg-sky-500/20 border border-sky-500/45 text-sky-200"
                : "text-slate-400 hover:text-slate-200 hover:bg-[#151e2f]"
            }`}
          >
            <Database className="w-3.5 h-3.5 text-sky-400" />
            <span>本地图鉴与自定义清单</span>
          </button>
        </div>

        <div className="flex items-center gap-3 text-[11px] text-slate-400">
          {mode === "blueprint" && bpStatus.available && (
            <a
              href={blueprintSrc}
              target="_blank"
              rel="noreferrer"
              className="flex items-center gap-1 text-slate-400 hover:text-sky-300 transition-colors"
            >
              <ExternalLink className="w-3.5 h-3.5" />
              <span>新标签打开</span>
            </a>
          )}
        </div>
      </div>

      {mode === "blueprint" ? (
        bpStatus.checked && !bpStatus.available ? (
          <div className="flex-1 flex items-center justify-center p-8">
            <div className="max-w-lg rounded-xl bg-[#111826] border border-[#24334c] p-6 space-y-3 text-xs">
              <div className="text-sm font-semibold text-slate-100">单位蓝图模块未安装</div>
              <p className="text-slate-400 leading-relaxed">
                单位蓝图模块未安装，可先使用本地图鉴查看干员与敌人信息。
              </p>
              <div className="flex items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => navigate("roster", "catalog")}
                  className="h-8 px-3 rounded-md bg-sky-600 hover:bg-sky-500 text-white font-medium cursor-pointer"
                >
                  切换到本地图鉴
                </button>
              </div>
            </div>
          </div>
        ) : (
          <iframe
            key={opId || "__default__"}
            src={blueprintSrc}
            title="明日方舟单位蓝图查看器"
            className="flex-1 w-full h-full border-0 bg-[#0b0f18]"
          />
        )
      ) : (
      <>
      {/* Catalog Toolbar */}
      <div className="shrink-0 bg-[#0e1421] border-b border-[#1f2c40] px-5 py-2.5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <div className="flex items-center bg-[#090d16] border border-[#1f2c40] rounded-lg p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setTab("operators")}
              className={`h-7 px-3 rounded-md font-medium flex items-center gap-1.5 cursor-pointer ${
                tab === "operators" ? "bg-sky-600 text-white" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Users className="w-3.5 h-3.5" />
              <span>干员 ({operators.length})</span>
              {customOpCount > 0 && (
                <span className="text-[10px] px-1 rounded bg-amber-500/25 text-amber-200">
                  +{customOpCount}自定义
                </span>
              )}
            </button>
            <button
              type="button"
              onClick={() => setTab("enemies")}
              className={`h-7 px-3 rounded-md font-medium flex items-center gap-1.5 cursor-pointer ${
                tab === "enemies" ? "bg-rose-600 text-white" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Skull className="w-3.5 h-3.5" />
              <span>敌人与 Boss {enemyLoaded ? `(${enemies.length})` : ""}</span>
              {customEnemyCount > 0 && (
                <span className="text-[10px] px-1 rounded bg-amber-500/25 text-amber-200">
                  +{customEnemyCount}自定义
                </span>
              )}
            </button>
          </div>

          <div className="flex items-center bg-[#090d16] border border-[#1f2c40] rounded-lg p-0.5 text-xs">
            {(
              [
                ["all", "全部"],
                ["official", "官方"],
                ["custom", "自定义"],
              ] as const
            ).map(([k, label]) => (
              <button
                key={k}
                type="button"
                onClick={() => setSourceFilter(k)}
                className={`h-7 px-2.5 rounded-md cursor-pointer ${
                  sourceFilter === k
                    ? "bg-[#1d2b42] text-slate-100 font-medium"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {tab === "operators" ? (
            <>
              <select
                value={profFilter}
                onChange={(e) => setProfFilter(e.target.value)}
                className="h-8 px-2 rounded-md bg-[#0b101a] border border-[#26354d] text-slate-200"
              >
                <option value="">全部职业</option>
                {professions.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.cn}
                  </option>
                ))}
              </select>
              <select
                value={rarityFilter}
                onChange={(e) => setRarityFilter(parseInt(e.target.value, 10))}
                className="h-8 px-2 rounded-md bg-[#0b101a] border border-[#26354d] text-slate-200"
              >
                <option value={0}>全部星级</option>
                {[6, 5, 4, 3, 2, 1].map((r) => (
                  <option key={r} value={r}>
                    {r}★
                  </option>
                ))}
              </select>
            </>
          ) : (
            <>
              <select
                value={enemyLevelFilter}
                onChange={(e) => setEnemyLevelFilter(e.target.value)}
                className="h-8 px-2 rounded-md bg-[#0b101a] border border-[#26354d] text-slate-200"
              >
                <option value="">全部级别</option>
                <option value="BOSS">领袖</option>
                <option value="ELITE">精英</option>
                <option value="NORMAL">普通</option>
              </select>
              <select
                value={enemyMotionFilter}
                onChange={(e) => setEnemyMotionFilter(e.target.value)}
                className="h-8 px-2 rounded-md bg-[#0b101a] border border-[#26354d] text-slate-200"
              >
                <option value="">全部移动</option>
                <option value="WALK">地面</option>
                <option value="FLY">飞行</option>
              </select>
            </>
          )}

          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={tab === "operators" ? "搜索干员名或 ID…" : "搜索敌人名或 ID…"}
              className="h-8 pl-8 pr-3 rounded-md bg-[#0b101a] border border-[#26354d] text-slate-100 w-52 outline-none focus:border-sky-500/60"
            />
          </div>
        </div>
      </div>

      {/* Main Split: Grid + Detail Inspector */}
      <div className="flex-1 flex min-h-0 overflow-hidden">
        {/* Left List / Grid */}
        <div className="flex-1 overflow-y-auto p-4">
          {tab === "operators" ? (
            opLoading ? (
              <div className="h-full flex items-center justify-center gap-2 text-xs text-slate-400">
                <Loader2 className="w-5 h-5 animate-spin text-sky-400" />
                <span>正在载入干员目录…</span>
              </div>
            ) : opError ? (
              <div className="p-4 rounded-lg bg-rose-950/40 border border-rose-500/40 text-xs text-rose-200">
                干员目录加载失败：{opError}
              </div>
            ) : (
              <div className="space-y-3">
                <div className="text-[11px] text-slate-400">
                  显示 {Math.min(filteredOps.length, visibleCount)} / {filteredOps.length} 名干员
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-2">
                  {filteredOps.slice(0, visibleCount).map((op) => {
                    const active = selectedOp?.id === op.id;
                    return (
                      <button
                        key={op.id}
                        type="button"
                        onClick={() => setSelectedOp(op)}
                        className={`text-left p-2 rounded-lg border flex items-center gap-2.5 transition-colors cursor-pointer ${
                          active
                            ? "bg-sky-500/15 border-sky-400/70"
                            : "bg-[#111826] border-[#202d42] hover:border-[#324768]"
                        }`}
                      >
                        <div className="w-10 h-10 rounded-md bg-[#0a0f18] border border-[#24334a] overflow-hidden shrink-0 flex items-center justify-center">
                          {op.icon_url ? (
                            <img src={op.icon_url} alt={op.name} className="w-full h-full object-cover" loading="lazy" />
                          ) : (
                            <Users className="w-4 h-4 text-slate-600" />
                          )}
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1">
                            <span className="text-xs font-medium text-slate-100 truncate">{op.name}</span>
                            {op.is_custom && (
                              <span className="text-[9px] px-1 rounded bg-amber-500/20 text-amber-200 shrink-0">
                                自制
                              </span>
                            )}
                          </div>
                          <div className="text-[10px] text-slate-400 flex items-center gap-1.5">
                            <span>{op.profession_cn || op.profession}</span>
                            <span className="text-amber-300">{op.rarity}★</span>
                          </div>
                        </div>
                      </button>
                    );
                  })}
                </div>
                {filteredOps.length > visibleCount && (
                  <div className="pt-2 flex justify-center">
                    <button
                      type="button"
                      onClick={() => setVisibleCount((n) => n + 120)}
                      className="px-4 py-1.5 rounded-md bg-[#182235] hover:bg-[#22314a] border border-[#2a3952] text-xs text-sky-300 cursor-pointer"
                    >
                      加载更多（剩余 {filteredOps.length - visibleCount} 名）
                    </button>
                  </div>
                )}
              </div>
            )
          ) : enemyLoading ? (
            <div className="h-full flex items-center justify-center gap-2 text-xs text-slate-400">
              <Loader2 className="w-5 h-5 animate-spin text-rose-400" />
              <span>正在载入敌人目录…</span>
            </div>
          ) : enemyError ? (
            <div className="p-4 rounded-lg bg-rose-950/40 border border-rose-500/40 text-xs text-rose-200">
              敌人目录加载失败：{enemyError}
            </div>
          ) : (
            <div className="space-y-3">
              <div className="text-[11px] text-slate-400">
                显示 {Math.min(filteredEnemies.length, visibleCount)} / {filteredEnemies.length} 个敌人
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-2">
                {filteredEnemies.slice(0, visibleCount).map((en) => {
                  const active = selectedEnemy?.id === en.id;
                  return (
                    <button
                      key={en.id}
                      type="button"
                      onClick={() => {
                        setSelectedEnemy(en);
                        setEnemyDetailLevel(0);
                      }}
                      className={`text-left p-2 rounded-lg border flex items-center gap-2.5 transition-colors cursor-pointer ${
                        active
                          ? "bg-rose-500/15 border-rose-400/70"
                          : "bg-[#111826] border-[#202d42] hover:border-[#324768]"
                      }`}
                    >
                      <div className="w-10 h-10 rounded-md bg-[#0a0f18] border border-[#24334a] overflow-hidden shrink-0 flex items-center justify-center">
                        {en.icon_url ? (
                          <img src={en.icon_url} alt={en.name} className="w-full h-full object-cover" loading="lazy" />
                        ) : (
                          <Skull className="w-4 h-4 text-slate-600" />
                        )}
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1">
                          <span className="text-xs font-medium text-slate-100 truncate">{en.name}</span>
                          {en.is_custom && (
                            <span className="text-[9px] px-1 rounded bg-amber-500/20 text-amber-200 shrink-0">
                              自制
                            </span>
                          )}
                        </div>
                        <div className="text-[10px] text-slate-400 flex items-center gap-1.5">
                          <span
                            className={
                              en.levelType === "BOSS"
                                ? "text-rose-300"
                                : en.levelType === "ELITE"
                                  ? "text-amber-300"
                                  : ""
                            }
                          >
                            {LEVEL_TYPE_LABEL[en.levelType || "NORMAL"] || en.levelType}
                          </span>
                          <span>HP {en.maxHp}</span>
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
              {filteredEnemies.length > visibleCount && (
                <div className="pt-2 flex justify-center">
                  <button
                    type="button"
                    onClick={() => setVisibleCount((n) => n + 120)}
                    className="px-4 py-1.5 rounded-md bg-[#182235] hover:bg-[#22314a] border border-[#2a3952] text-xs text-sky-300 cursor-pointer"
                  >
                    加载更多（剩余 {filteredEnemies.length - visibleCount} 个）
                  </button>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Right Detail Panel */}
        <aside className="w-80 xl:w-96 shrink-0 border-l border-[#1f2c40] bg-[#0e1421] overflow-y-auto p-4">
          {tab === "operators" ? (
            selectedOp ? (
              <div className="space-y-4">
                <div className="flex items-start gap-3">
                  <div className="w-14 h-14 rounded-lg bg-[#090d16] border border-[#263650] overflow-hidden shrink-0 flex items-center justify-center">
                    {selectedOp.icon_url ? (
                      <img src={selectedOp.icon_url} alt={selectedOp.name} className="w-full h-full object-cover" />
                    ) : (
                      <Users className="w-6 h-6 text-slate-600" />
                    )}
                  </div>
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <h2 className="text-base font-semibold text-slate-100">{selectedOp.name}</h2>
                      {selectedOp.is_custom && (
                        <span className="px-1.5 py-0.5 rounded bg-amber-500/20 border border-amber-500/40 text-amber-200 text-[10px]">
                          自定义蓝图
                        </span>
                      )}
                    </div>
                    <div className="text-[11px] font-mono text-slate-400 break-all">{selectedOp.id}</div>
                    <div className="flex items-center gap-2 text-xs text-slate-300">
                      <span>{selectedOp.profession_cn || selectedOp.profession}</span>
                      <span className="flex items-center gap-0.5 text-amber-300">
                        <Star className="w-3 h-3 fill-amber-300" />
                        {selectedOp.rarity}
                      </span>
                      <span>精{selectedOp.max_evolve} Lv.{selectedOp.max_level ?? 90}</span>
                    </div>
                  </div>
                </div>

                {blueprintIds.has(selectedOp.id) && (
                  <button
                    type="button"
                    onClick={() => openInBlueprint(selectedOp.id)}
                    className="w-full h-8 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium flex items-center justify-center gap-1.5 cursor-pointer transition-colors"
                  >
                    <Network className="w-3.5 h-3.5" />
                    <span>查看该干员节点蓝图</span>
                  </button>
                )}

                {selectedOp.is_custom && selectedOp.source_manifest_name && (
                  <div className="p-2.5 rounded-lg bg-[#0a0f18] border border-amber-500/30 text-[11px] flex items-center justify-between gap-2">
                    <span className="text-amber-300 font-medium shrink-0">自制来源</span>
                    <span className="text-slate-300 truncate">{selectedOp.source_manifest_name}</span>
                  </div>
                )}

                {/* Skills */}
                <div className="space-y-1.5">
                  <div className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                    <Swords className="w-3.5 h-3.5 text-sky-400" />
                    <span>技能 ({selectedOp.skills.length})</span>
                  </div>
                  <div className="space-y-1">
                    {selectedOp.skills.map((sk) => (
                      <div
                        key={sk.id}
                        className="px-2.5 py-1.5 rounded-md bg-[#0b101b] border border-[#1f2d43] text-xs flex items-center justify-between gap-2"
                      >
                        <span className="text-slate-100">
                          {sk.slot}技能 · {sk.name}
                        </span>
                        <span className="text-[10px] font-mono text-slate-500 truncate">{sk.id}</span>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Modules */}
                {selectedOp.modules && selectedOp.modules.length > 0 && (
                  <div className="space-y-1.5">
                    <div className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                      <Sparkles className="w-3.5 h-3.5 text-purple-400" />
                      <span>模组 ({selectedOp.modules.length})</span>
                    </div>
                    <div className="space-y-2">
                      {selectedOp.modules.map((mod) => (
                        <div
                          key={mod.id}
                          className="p-2.5 rounded-lg bg-[#0b101b] border border-[#1f2d43] space-y-1 text-xs"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-medium text-slate-100">
                              {mod.type_label ? `[${mod.type_label}] ` : ""}
                              {mod.name}
                            </span>
                            <span className="text-[10px] font-mono text-slate-500">{mod.id}</span>
                          </div>
                          {mod.levels && mod.levels.length > 0 && (
                            <div className="text-[11px] text-slate-400 leading-relaxed">
                              {mod.levels[mod.levels.length - 1]?.attrs && (
                                <div className="text-emerald-300/90">
                                  Lv.{mod.levels[mod.levels.length - 1].level}：{mod.levels[mod.levels.length - 1].attrs}
                                </div>
                              )}
                              <div>{mod.levels[mod.levels.length - 1]?.desc}</div>
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Battle Masters */}
                {selectedOp.battle_masters && selectedOp.battle_masters.length > 0 && (
                  <div className="space-y-1.5">
                    <div className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                      <Shield className="w-3.5 h-3.5 text-amber-400" />
                      <span>集成战略精通 ({selectedOp.battle_masters.length})</span>
                    </div>
                    <div className="space-y-1.5">
                      {selectedOp.battle_masters.map((bm) => (
                        <div
                          key={bm.id}
                          className="p-2 rounded-md bg-[#0b101b] border border-[#1f2d43] text-[11px] space-y-0.5"
                        >
                          <div className="font-medium text-amber-200">{bm.name}</div>
                          <div className="text-slate-400">
                            {bm.levels[bm.levels.length - 1]?.description}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="text-xs text-slate-500">选择左侧干员查看详情</div>
            )
          ) : selectedEnemy ? (
            <div className="space-y-4">
              <div className="flex items-start gap-3">
                <div className="w-14 h-14 rounded-lg bg-[#090d16] border border-[#263650] overflow-hidden shrink-0 flex items-center justify-center">
                  {selectedEnemy.icon_url ? (
                    <img
                      src={selectedEnemy.icon_url}
                      alt={selectedEnemy.name}
                      className="w-full h-full object-cover"
                    />
                  ) : (
                    <Skull className="w-6 h-6 text-slate-600" />
                  )}
                </div>
                <div className="min-w-0 space-y-1">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <h2 className="text-base font-semibold text-slate-100">{selectedEnemy.name}</h2>
                    {selectedEnemy.is_custom && (
                      <span className="px-1.5 py-0.5 rounded bg-amber-500/20 border border-amber-500/40 text-amber-200 text-[10px]">
                        自定义敌人
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] font-mono text-slate-400 break-all">{selectedEnemy.id}</div>
                  <div className="flex items-center gap-2 text-xs text-slate-300">
                    <span>{LEVEL_TYPE_LABEL[selectedEnemy.levelType || "NORMAL"] || selectedEnemy.levelType}</span>
                    <span>{selectedEnemy.motion === "FLY" ? "飞行" : "地面"}</span>
                  </div>
                </div>
              </div>

              {blueprintIds.has(selectedEnemy.id) && (
                <button
                  type="button"
                  onClick={() => openInBlueprint(selectedEnemy.id)}
                  className="w-full h-8 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium flex items-center justify-center gap-1.5 cursor-pointer transition-colors"
                >
                  <Network className="w-3.5 h-3.5" />
                  <span>查看该领袖节点蓝图</span>
                </button>
              )}

              {selectedEnemy.is_custom && selectedEnemy.source_manifest_name && (
                <div className="p-2.5 rounded-lg bg-[#0a0f18] border border-amber-500/30 text-[11px] flex items-center justify-between gap-2">
                  <span className="text-amber-300 font-medium shrink-0">自制来源</span>
                  <span className="text-slate-300 truncate">{selectedEnemy.source_manifest_name}</span>
                </div>
              )}

              {selectedEnemy.description && (
                <p className="text-xs text-slate-400 leading-relaxed">{selectedEnemy.description}</p>
              )}

              {enemyDetailLoading ? (
                <div className="flex items-center gap-2 text-xs text-slate-400 py-4">
                  <Loader2 className="w-4 h-4 animate-spin text-rose-400" />
                  <span>载入详细属性…</span>
                </div>
              ) : enemyDetail ? (
                <div className="space-y-3">
                  {enemyDetail.levels.length > 1 && (
                    <div className="flex items-center gap-1.5 text-xs">
                      <span className="text-slate-400">数值等级：</span>
                      {enemyDetail.levels.map((lv) => (
                        <button
                          key={lv}
                          type="button"
                          onClick={() => setEnemyDetailLevel(lv)}
                          className={`px-2 py-0.5 rounded border cursor-pointer ${
                            enemyDetailLevel === lv
                              ? "bg-rose-500/20 border-rose-400 text-rose-200"
                              : "bg-[#0b101b] border-[#24324a] text-slate-400"
                          }`}
                        >
                          Lv.{lv}
                        </button>
                      ))}
                    </div>
                  )}

                  <div className="grid grid-cols-2 gap-1.5 text-xs">
                    {(
                      [
                        ["生命上限", enemyDetail.attributes.maxHp],
                        ["攻击力", enemyDetail.attributes.atk],
                        ["防御力", enemyDetail.attributes.def],
                        ["法术抗性", enemyDetail.attributes.magicResistance],
                        ["移动速度", enemyDetail.attributes.moveSpeed],
                        ["攻击间隔", `${enemyDetail.attributes.baseAttackTime}s`],
                        ["重量等级", enemyDetail.attributes.massLevel],
                        ["目标价值", enemyDetail.lifePointReduce],
                      ] as const
                    ).map(([label, val]) => (
                      <div
                        key={label}
                        className="px-2.5 py-1.5 rounded bg-[#0b101b] border border-[#1f2d43] flex items-center justify-between"
                      >
                        <span className="text-slate-400">{label}</span>
                        <span className="font-mono text-slate-100">{val}</span>
                      </div>
                    ))}
                  </div>

                  {/* Immunities */}
                  {(() => {
                    const activeImm = Object.entries(enemyDetail.immunities || {})
                      .filter(([, v]) => Boolean(v))
                      .map(([k]) => IMMUNITY_LABELS[k] || k);
                    return activeImm.length > 0 ? (
                      <div className="space-y-1">
                        <div className="text-xs font-semibold text-slate-300">异常抗性</div>
                        <div className="flex flex-wrap gap-1">
                          {activeImm.map((nm) => (
                            <span
                              key={nm}
                              className="px-2 py-0.5 rounded bg-rose-950/40 border border-rose-500/35 text-[11px] text-rose-200"
                            >
                              免疫{nm}
                            </span>
                          ))}
                        </div>
                      </div>
                    ) : null;
                  })()}

                  {/* Skills */}
                  {enemyDetail.skills.length > 0 && (
                    <div className="space-y-1.5">
                      <div className="text-xs font-semibold text-slate-300">
                        技能 ({enemyDetail.skills.length})
                      </div>
                      <div className="space-y-1.5">
                        {enemyDetail.skills.map((sk, idx) => (
                          <div
                            key={`${sk.prefabKey}_${idx}`}
                            className="p-2 rounded bg-[#0b101b] border border-[#1f2d43] text-[11px] space-y-0.5"
                          >
                            <div className="font-mono text-sky-300">{sk.prefabKey}</div>
                            <div className="text-slate-400">
                              初动 {sk.initCooldown}s · 冷却 {sk.cooldown}s · SP {sk.spCost}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              ) : null}
            </div>
          ) : (
            <div className="text-xs text-slate-500">选择左侧敌人查看详情</div>
          )}
        </aside>
      </div>
      </>
      )}
    </div>
  );
};
