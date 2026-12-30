import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  Layers,
  Loader2,
  Package,
  Play,
  Plus,
  RefreshCw,
  Repeat2,
  Search,
  ShieldAlert,
  ShieldCheck,
  Square,
  Swords,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { editorApi, type MountPlanResponse, type PackSummaryItem } from "../api/client";
import { findUnsatisfiedEssentialGroups } from "../engine/affixes";
import {
  MAX_SQUAD_SLOTS,
  eliteCapsForOperator,
  maxLevelForSlot,
  usePlayStore,
} from "../store/playStore";
import { useProjectStore } from "../store/projectStore";
import { useWorkspaceStore } from "../store/workspaceStore";
import type {
  OperatorCatalogEntry,
  PlayLaunchMode,
  PlayLaunchResult,
  PlayStatus,
  ProfessionInfo,
  SquadSlot,
} from "../types/squad";

const DEFAULT_PROFESSIONS: ProfessionInfo[] = [
  { id: "PIONEER", code: 512, cn: "先锋" },
  { id: "WARRIOR", code: 1, cn: "近卫" },
  { id: "TANK", code: 4, cn: "重装" },
  { id: "SNIPER", code: 2, cn: "狙击" },
  { id: "CASTER", code: 32, cn: "术师" },
  { id: "MEDIC", code: 8, cn: "医疗" },
  { id: "SUPPORT", code: 16, cn: "辅助" },
  { id: "SPECIAL", code: 64, cn: "特种" },
];

function formatSkillLevelBadge(lv: number): string {
  if (lv >= 10) return "M3";
  if (lv === 9) return "M2";
  if (lv === 8) return "M1";
  return `Lv${Math.max(1, lv)}`;
}

function OperatorAvatar({
  name,
  iconUrl,
  className = "w-10 h-10",
  textClass = "text-xs",
}: {
  name: string;
  iconUrl?: string | null;
  className?: string;
  textClass?: string;
}) {
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setFailed(false);
  }, [iconUrl]);

  if (!iconUrl || failed) {
    return (
      <div
        className={`${className} flex items-center justify-center bg-[#0c121e] text-slate-300 font-semibold select-none shrink-0 ${textClass}`}
      >
        {(name || "?").slice(0, 2)}
      </div>
    );
  }

  return (
    <img
      src={iconUrl}
      alt={name}
      loading="lazy"
      onError={() => setFailed(true)}
      className={`${className} object-cover object-top bg-[#0c121e] shrink-0`}
    />
  );
}

export const PlayPrepView: React.FC = () => {
  const project = useProjectStore((s) => s.project);
  const projectEpoch = useProjectStore((s) => s.projectEpoch);
  const setEditorMode = useWorkspaceStore((s) => s.setEditorMode);
  const setActiveLayer = useWorkspaceStore((s) => s.setActiveLayer);
  const setLayer4Tab = useWorkspaceStore((s) => s.setLayer4Tab);
  const setModal = useWorkspaceStore((s) => s.setModal);

  const difficulty = usePlayStore((s) => s.difficulty);
  const setDifficulty = usePlayStore((s) => s.setDifficulty);
  const squadSlots = usePlayStore((s) => s.squadSlots);
  const selectedSlotIndex = usePlayStore((s) => s.selectedSlotIndex);
  const setSelectedSlotIndex = usePlayStore((s) => s.setSelectedSlotIndex);
  const assignOperatorToSlot = usePlayStore((s) => s.assignOperatorToSlot);
  const removeSlotAt = usePlayStore((s) => s.removeSlotAt);
  const clearSquad = usePlayStore((s) => s.clearSquad);
  const updateSlotAt = usePlayStore((s) => s.updateSlotAt);
  const selectedPackIds = usePlayStore((s) => s.selectedPackIds);
  const togglePackId = usePlayStore((s) => s.togglePackId);
  const concurrentEpScope = usePlayStore((s) => s.concurrentEpScope);
  const setConcurrentEpScope = usePlayStore((s) => s.setConcurrentEpScope);

  // Unified Pack Picker (`ark-pack-v1`)
  const [availablePacks, setAvailablePacks] = useState<PackSummaryItem[]>([]);
  const [packMountPlan, setPackMountPlan] = useState<MountPlanResponse | null>(null);

  // Operator catalog (loaded fresh on entering PlayPrep so newly synthesized custom ops appear immediately)
  const [officialOps, setOfficialOps] = useState<OperatorCatalogEntry[]>([]);
  const [customOps, setCustomOps] = useState<OperatorCatalogEntry[]>([]);
  const [professions, setProfessions] = useState<ProfessionInfo[]>(DEFAULT_PROFESSIONS);
  const [opCatalogLoading, setOpCatalogLoading] = useState(false);
  const [opCatalogError, setOpCatalogError] = useState<string | null>(null);

  // Roster Slide-Over Drawer state
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTargetSlot, setDrawerTargetSlot] = useState<number | null>(null);
  const [drawerReplacing, setDrawerReplacing] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [sourceFilter, setSourceFilter] = useState<"all" | "official" | "custom">("all");
  const [professionFilter, setProfessionFilter] = useState<string>("all");
  const [rarityFilter, setRarityFilter] = useState<number | null>(null);
  const [visibleLimit, setVisibleLimit] = useState(120);
  const drawerSearchRef = useRef<HTMLInputElement>(null);

  // Play process status & launch feedback
  const [playStatus, setPlayStatus] = useState<PlayStatus | null>(null);
  const [launching, setLaunching] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [launchResult, setLaunchResult] = useState<PlayLaunchResult | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const goToAffixLayer = () => {
    setActiveLayer(4);
    setLayer4Tab("active");
    setEditorMode("edit");
  };

  const loadAvailablePacks = useCallback(async () => {
    try {
      const res = await editorApi.fetchPacks({ mode: "standard" });
      const list = (res.packs || []).filter(
        (p) => p.kind === "mechanic" || p.kind === "mode_mod"
      );
      setAvailablePacks(list);
    } catch {
      /* optional pack discovery */
    }
  }, []);

  // Bootstrap operators, packs and live play status when entering PlayPrepView
  useEffect(() => {
    let cancelled = false;
    setOpCatalogLoading(true);
    setOpCatalogError(null);
    void loadAvailablePacks();
    editorApi
      .fetchOperators()
      .then((res) => {
        if (cancelled) return;
        setOfficialOps(res.official || []);
        setCustomOps(res.custom || []);
        if (res.professions && res.professions.length > 0) {
          setProfessions(res.professions);
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setOpCatalogError(err instanceof Error ? err.message : "干员目录加载失败");
      })
      .finally(() => {
        if (!cancelled) setOpCatalogLoading(false);
      });

    editorApi
      .fetchPlayStatus()
      .then((st) => {
        if (!cancelled) setPlayStatus(st);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setActionError(err instanceof Error ? err.message : "运行状态查询失败");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [loadAvailablePacks]);

  // Clear stale launch feedback when switching maps
  useEffect(() => {
    setActionError(null);
    setLaunchResult(null);
  }, [projectEpoch, project?.name]);

  // Poll play status while running
  useEffect(() => {
    if (!playStatus?.running) return;
    const timer = window.setInterval(() => {
      void editorApi
        .fetchPlayStatus()
        .then((st) => setPlayStatus(st))
        .catch((err: unknown) => {
          setActionError(err instanceof Error ? err.message : "运行状态刷新失败");
        });
    }, 3000);
    return () => window.clearInterval(timer);
  }, [playStatus?.running]);

  // Escape closes Operator Roster Slide-Over Drawer
  useEffect(() => {
    if (!drawerOpen) return;
    const id = window.setTimeout(() => drawerSearchRef.current?.focus(), 40);
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setDrawerOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.clearTimeout(id);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [drawerOpen]);

  // Launch-blocking check only; ALL affix authoring and selection lives strictly in ④ 词条层 (SSOT).
  const unsatisfiedEssentials = useMemo(() => {
    const optional = (project?.affixes || []).filter((a) => a.scope === "optional");
    if (optional.length === 0) return [];
    const enabledIds = new Set(optional.filter((a) => a.enabled).map((a) => a.id));
    return findUnsatisfiedEssentialGroups(optional, enabledIds);
  }, [project?.affixes]);

  // Squad computed values
  const filledSquad = useMemo(
    () => squadSlots.filter((s): s is SquadSlot => s !== null),
    [squadSlots]
  );
  const filledCount = filledSquad.length;
  const selectedSlot =
    selectedSlotIndex !== null && selectedSlotIndex >= 0 && selectedSlotIndex < MAX_SQUAD_SLOTS
      ? squadSlots[selectedSlotIndex]
      : null;

  const squadSlotByOpId = useMemo(() => {
    const m = new Map<string, { index: number; slot: SquadSlot }>();
    squadSlots.forEach((slot, index) => {
      if (slot) m.set(slot.id, { index, slot });
    });
    return m;
  }, [squadSlots]);

  // Filtered operator roster for slide-over drawer
  const sourceOperators = useMemo(() => {
    if (sourceFilter === "official") return officialOps;
    if (sourceFilter === "custom") return customOps;
    return [...customOps, ...officialOps];
  }, [officialOps, customOps, sourceFilter]);

  const filteredOperators = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return sourceOperators.filter((op) => {
      if (professionFilter !== "all" && op.profession !== professionFilter) return false;
      if (rarityFilter !== null && op.rarity !== rarityFilter) return false;
      if (!q) return true;
      const hay = `${op.name} ${op.id} ${op.appellation || ""} ${op.profession_cn} ${op.source_manifest_name || ""}`.toLowerCase();
      return hay.includes(q);
    });
  }, [sourceOperators, searchQuery, professionFilter, rarityFilter]);

  const normalizedProjectManifests = useMemo(() => {
    const out: string[] = [];
    for (const m of project?.custom_manifests || []) {
      const cleaned = String(m || "").trim();
      if (cleaned && !out.includes(cleaned)) out.push(cleaned);
    }
    return out;
  }, [project?.custom_manifests]);

  const projectManifestNames = useMemo(
    () =>
      normalizedProjectManifests.map((raw) => {
        const parts = raw.replace(/\\/g, "/").split("/").filter(Boolean);
        const last = parts[parts.length - 1] || raw;
        if (/^manifest\.json$/i.test(last) && parts.length >= 2) {
          return parts[parts.length - 2];
        }
        return last.replace(/\.json$/i, "");
      }),
    [normalizedProjectManifests]
  );

  const allActiveManifestPaths = useMemo(() => {
    const out = [...normalizedProjectManifests];
    for (const slot of filledSquad) {
      if (slot.is_custom && slot.manifest_path && !out.includes(slot.manifest_path)) {
        out.push(slot.manifest_path);
      }
    }
    return out;
  }, [normalizedProjectManifests, filledSquad]);

  useEffect(() => {
    if (selectedPackIds.length === 0 && allActiveManifestPaths.length === 0) {
      setPackMountPlan(null);
      return;
    }
    let cancelled = false;
    void editorApi
      .resolvePacks({
        mode: "standard",
        pack_ids: selectedPackIds,
        manifest_paths: allActiveManifestPaths,
      })
      .then((res) => {
        if (!cancelled) setPackMountPlan(res);
      })
      .catch(() => {
        if (!cancelled) setPackMountPlan(null);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedPackIds, allActiveManifestPaths]);

  const openRosterDrawer = (slotIndex: number | null, replacing = false) => {
    setDrawerTargetSlot(slotIndex);
    setDrawerReplacing(replacing);
    setDrawerOpen(true);
  };

  const handlePickOperator = (entry: OperatorCatalogEntry) => {
    setActionError(null);
    const result = assignOperatorToSlot(entry, drawerTargetSlot);
    if (result.status === "full") {
      setActionError(`编队已满（上限 ${MAX_SQUAD_SLOTS} 人）`);
      return;
    }
    if (drawerReplacing && (result.status === "replaced" || result.status === "swapped")) {
      setDrawerOpen(false);
      return;
    }
    if (result.status === "added") {
      const updated = usePlayStore.getState().squadSlots;
      const nextEmpty = updated.findIndex((s) => s === null);
      if (nextEmpty < 0) {
        setDrawerOpen(false);
      } else {
        setDrawerTargetSlot(nextEmpty);
      }
    }
  };

  const launchBlockedReason = useMemo(() => {
    if (filledCount === 0) return "请至少编入 1 名干员";
    if (!project) return "当前没有可出战的地图";
    if (unsatisfiedEssentials.length > 0) {
      return `必选分支未选择：${unsatisfiedEssentials.map((g) => g.label).join("、")}`;
    }
    if (packMountPlan && !packMountPlan.ok) {
      return packMountPlan.errors[0]?.message || "机制包存在依赖或冲突问题";
    }
    return null;
  }, [filledCount, project, unsatisfiedEssentials, packMountPlan]);

  const handleLaunch = async (mode: PlayLaunchMode) => {
    if (launchBlockedReason) {
      setActionError(launchBlockedReason);
      return;
    }
    setLaunching(true);
    setActionError(null);
    try {
      const latestProj = useProjectStore.getState().project;
      if (!latestProj) throw new Error("当前没有可出战的地图");

      const squadPayload = filledSquad.map((s) => {
        const activeMasters = Object.entries(s.battle_masters || {})
          .filter(([, lv]) => Number(lv) > 0)
          .map(([id, lv]) => ({ id, level: Number(lv) }));
        return {
          id: s.id,
          skill_slot: s.skill_slot,
          skill_level: s.skill_level,
          evolve: s.evolve,
          level: s.level,
          potential: s.is_custom ? undefined : s.potential,
          favor_percent: s.is_custom ? undefined : s.favor_percent,
          module_id: s.is_custom ? null : s.module_id,
          module_level: !s.is_custom && s.module_id ? s.module_level : undefined,
          battle_masters: !s.is_custom && activeMasters.length > 0 ? activeMasters : undefined,
          is_custom: s.is_custom,
          manifest_path: s.is_custom ? s.manifest_path : undefined,
        };
      });

      const selectedOptionalIds = (latestProj.affixes || [])
        .filter((a) => a.scope === "optional" && a.enabled)
        .map((a) => a.id);

      const hasConcurrentEp = selectedPackIds.includes("mech.concurrent_ep");
      const payload: Parameters<typeof editorApi.launchPlay>[0] = {
        target: "project",
        mode,
        project: latestProj,
        project_name: latestProj.name,
        difficulty,
        selected_affix_ids: selectedOptionalIds,
        squad: squadPayload,
        custom_manifests: normalizedProjectManifests,
        project_custom_manifests: normalizedProjectManifests,
        pack_ids: selectedPackIds.length > 0 ? selectedPackIds : undefined,
        ep_rules: hasConcurrentEp ? { scope: concurrentEpScope } : undefined,
      };

      const res = await editorApi.launchPlay(payload);
      setLaunchResult(res);
      if (!res.ok) {
        const firstErr = res.error || (res.errors && res.errors[0]);
        if (firstErr) setActionError(firstErr);
      }
      const st = await editorApi.fetchPlayStatus();
      setPlayStatus(st);
    } catch (err: unknown) {
      setActionError(err instanceof Error ? err.message : "启动战斗失败");
    } finally {
      setLaunching(false);
    }
  };

  const handleStop = async () => {
    setStopping(true);
    setActionError(null);
    try {
      const st = await editorApi.stopPlay();
      setPlayStatus(st);
    } catch (err: unknown) {
      setActionError(err instanceof Error ? err.message : "停止战斗进程失败");
    } finally {
      setStopping(false);
    }
  };

  const renderSlotCard = (slot: SquadSlot | null, index: number) => {
    const slotNum = String(index + 1).padStart(2, "0");

    if (!slot) {
      return (
        <button
          key={`empty_${index}`}
          type="button"
          onClick={() => openRosterDrawer(index, false)}
          aria-label={`为 ${slotNum} 号位编入干员`}
          className="group relative h-[184px] rounded-lg border border-dashed border-[#2b3b55] hover:border-sky-400/80 bg-[#0d1422]/85 hover:bg-[#131d31] transition-all flex flex-col items-center justify-center gap-2 cursor-pointer overflow-hidden"
          style={{
            backgroundImage:
              "repeating-linear-gradient(135deg, rgba(148,163,184,0.035) 0 1px, transparent 1px 10px)",
          }}
        >
          <span className="absolute top-2 left-2.5 text-[10px] font-mono text-slate-500 group-hover:text-sky-300 tracking-wider">
            {slotNum}
          </span>
          <span className="w-9 h-9 rounded-full border border-[#2d3e5b] group-hover:border-sky-400/70 bg-[#111a2c] group-hover:bg-sky-500/15 flex items-center justify-center text-slate-500 group-hover:text-sky-300 transition-transform group-hover:scale-110">
            <Plus className="w-5 h-5" />
          </span>
          <span className="text-[11px] text-slate-500 group-hover:text-slate-300">
            空位
          </span>
        </button>
      );
    }

    const isSelected = selectedSlotIndex === index;
    const skills =
      slot.skills.length > 0
        ? slot.skills
        : [
            { slot: 1, id: "s1", name: "技能 1" },
            { slot: 2, id: "s2", name: "技能 2" },
            { slot: 3, id: "s3", name: "技能 3" },
          ];
    const activeSkillObj = skills.find((sk) => sk.slot === slot.skill_slot) || skills[0];
    const activeModuleObj = slot.modules?.find((m) => m.id === slot.module_id) || null;

    return (
      <article
        key={`${slot.id}_${index}`}
        role="button"
        tabIndex={0}
        onClick={() => setSelectedSlotIndex(index)}
        onDoubleClick={() => openRosterDrawer(index, true)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            setSelectedSlotIndex(index);
          }
        }}
        className={`group relative h-[184px] rounded-lg border overflow-hidden cursor-pointer transition-all select-none ${
          isSelected
            ? "border-sky-400 ring-1 ring-sky-400/50 shadow-[0_10px_28px_rgba(14,165,233,0.22)] -translate-y-0.5"
            : "border-[#2c3c57] hover:border-slate-400/70 hover:-translate-y-0.5 shadow-lg"
        }`}
      >
        {/* Full-bleed operator portrait/avatar */}
        <div className="absolute inset-0 bg-[#0d1421]">
          <OperatorAvatar
            name={slot.name}
            iconUrl={slot.icon_url}
            className="w-full h-full"
            textClass="text-2xl tracking-wider text-slate-400"
          />
        </div>

        {/* Tactical gradient shade */}
        <div
          className="absolute inset-0 pointer-events-none"
          style={{
            background:
              "linear-gradient(180deg, rgba(6,10,18,0.74) 0%, rgba(6,10,18,0.12) 28%, rgba(6,10,18,0.28) 54%, rgba(6,10,18,0.95) 100%)",
          }}
        />

        {/* Top bar: slot index + profession/rarity + hover remove button */}
        <div className="absolute top-1.5 left-2 right-1.5 z-10 flex items-center justify-between gap-1">
          <div className="flex items-center gap-1 min-w-0">
            <span className="text-[10px] font-mono text-slate-300/90 drop-shadow">{slotNum}</span>
            {slot.is_custom && (
              <span className="px-1 py-0.2 rounded bg-amber-500/85 text-slate-950 text-[8.5px] font-bold leading-tight">
                自定义
              </span>
            )}
          </div>
          <div className="flex items-center gap-1">
            <span className="px-1.5 py-0.5 rounded bg-black/60 border border-white/15 text-[9px] text-slate-200 leading-none backdrop-blur-xs group-hover:opacity-0 transition-opacity">
              {slot.profession_cn} · <span className="text-amber-300">{slot.rarity}★</span>
            </span>
          </div>
        </div>

        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            removeSlotAt(index);
          }}
          title={`移出 ${slot.name}`}
          aria-label={`移出 ${slot.name}`}
          className={`absolute top-1.5 right-1.5 z-20 w-5 h-5 rounded bg-black/75 border border-white/25 hover:border-rose-400 text-slate-200 hover:text-rose-300 flex items-center justify-center transition-opacity cursor-pointer ${
            isSelected ? "opacity-100" : "opacity-0 group-hover:opacity-100"
          }`}
        >
          <X className="w-3 h-3" />
        </button>

        {/* Right vertical skill quick-rail */}
        <div
          className="absolute right-1.5 top-8 z-10 flex flex-col gap-1"
          onClick={(e) => e.stopPropagation()}
        >
          {skills.slice(0, 3).map((sk) => {
            const active = slot.skill_slot === sk.slot;
            return (
              <button
                key={sk.slot}
                type="button"
                onClick={() => updateSlotAt(index, { skill_slot: sk.slot })}
                title={`S${sk.slot} · ${sk.name}`}
                className={`w-7 h-6 rounded border text-[10px] font-mono font-semibold flex items-center justify-center transition-colors cursor-pointer backdrop-blur-xs ${
                  active
                    ? "border-amber-400 bg-amber-500/25 text-amber-200 shadow-sm"
                    : "border-white/20 bg-black/60 text-slate-300 hover:border-white/50 hover:text-white"
                }`}
              >
                S{sk.slot}
              </button>
            );
          })}
        </div>

        {/* Bottom tactical info overlay */}
        <div className="absolute left-2 right-2 bottom-2 z-10 space-y-1">
          <div className="flex items-baseline justify-between gap-1">
            <strong className="text-[13px] font-semibold text-white truncate drop-shadow">
              {slot.name}
            </strong>
          </div>
          <div className="flex items-center justify-between gap-1 text-[10px] font-mono">
            <span className="px-1.5 py-0.5 rounded bg-black/65 border border-white/15 text-slate-200 tabular-nums">
              E{slot.evolve} Lv{slot.level}
              {!slot.is_custom && slot.potential > 1 ? ` · 潜${slot.potential}` : ""}
            </span>
            <span
              title={activeSkillObj?.name || `技能 ${slot.skill_slot}`}
              className="px-1.5 py-0.5 rounded bg-amber-500/20 border border-amber-400/45 text-amber-200 tabular-nums"
            >
              S{slot.skill_slot} {formatSkillLevelBadge(slot.skill_level)}
            </span>
          </div>
          {(activeModuleObj || Object.values(slot.battle_masters || {}).some((v) => v > 0)) && (
            <div className="flex items-center gap-1 flex-wrap">
              {activeModuleObj && (
                <span
                  title={`${activeModuleObj.name} (${activeModuleObj.type || "MOD"}) Lv${slot.module_level}`}
                  className={`text-[9px] font-mono truncate px-1.5 py-0.2 rounded border ${
                    activeModuleObj.is_special
                      ? "text-purple-200 bg-purple-950/70 border-purple-400/45"
                      : "text-sky-200 bg-black/65 border-sky-400/40"
                  }`}
                >
                  {activeModuleObj.type_label || activeModuleObj.type || "MOD"} Lv{slot.module_level}
                </span>
              )}
              {Object.values(slot.battle_masters || {}).some((v) => v > 0) && (
                <span className="text-[9px] font-mono px-1.5 py-0.2 rounded bg-emerald-950/75 border border-emerald-400/45 text-emerald-200">
                  精通{" "}
                  {(slot.available_battle_masters || [])
                    .map((m) => slot.battle_masters?.[m.id] || 0)
                    .filter((lv) => lv > 0)
                    .map((lv) => `Lv${lv}`)
                    .join("/")}
                </span>
              )}
            </div>
          )}
        </div>
      </article>
    );
  };

  const targetSummaryText = useMemo(() => {
    if (!project) return "尚未载入地图";
    return `当前地图：「${project.name}」 · ${project.width}×${project.height}`;
  }, [project]);

  const selectedSlotCaps = selectedSlot ? eliteCapsForOperator(selectedSlot) : [50, 80, 90];
  const selectedSlotCap = selectedSlot ? maxLevelForSlot(selectedSlot, selectedSlot.evolve) : 90;
  const selectedSlotSkills = selectedSlot
    ? selectedSlot.skills.length > 0
      ? selectedSlot.skills
      : [
          { slot: 1, id: "s1", name: "技能 1" },
          { slot: 2, id: "s2", name: "技能 2" },
          { slot: 3, id: "s3", name: "技能 3" },
        ]
    : [];
  const selectedSlotActiveSkill = selectedSlot
    ? selectedSlotSkills.find((sk) => sk.slot === selectedSlot.skill_slot) || selectedSlotSkills[0]
    : null;
  const selectedSlotActiveModule = selectedSlot?.module_id
    ? (selectedSlot.modules || []).find((m) => m.id === selectedSlot.module_id) || null
    : null;
  const selectedSlotActiveModuleLevel = selectedSlotActiveModule?.levels?.find(
    (lv) => lv.level === selectedSlot?.module_level
  );
  const selectedSlotModuleUnderUnlocked = Boolean(
    selectedSlot &&
      selectedSlotActiveModule &&
      (selectedSlot.evolve < (selectedSlotActiveModule.unlock_phase ?? 2) ||
        (selectedSlot.evolve === (selectedSlotActiveModule.unlock_phase ?? 2) &&
          selectedSlot.level < (selectedSlotActiveModule.unlock_level ?? 0)))
  );
  const canMasterySelected = selectedSlot ? selectedSlot.evolve >= 2 || selectedSlot.is_custom : false;

  return (
    <div className="flex-1 flex flex-col min-h-0 overflow-hidden bg-[#0b0f18] text-slate-200">
      {/* Page Header Bar */}
      <header className="px-5 py-3 border-b border-[#223047] bg-[#101624] flex flex-wrap items-center justify-between gap-3 shrink-0">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={() => setEditorMode("edit")}
            className="h-8 px-2.5 rounded-md bg-[#182235] hover:bg-[#22314b] border border-[#2c3d59] text-xs font-medium text-slate-200 flex items-center gap-1.5 cursor-pointer shrink-0"
          >
            <ArrowLeft className="w-3.5 h-3.5 text-sky-400" />
            <span>返回编辑</span>
          </button>
          <div className="min-w-0">
            <h1 className="text-sm sm:text-base font-semibold text-white tracking-tight flex items-center gap-2">
              <Swords className="w-4 h-4 text-emerald-400 shrink-0" />
              <span className="truncate">出战整备 · 编队</span>
            </h1>
            <p className="text-[11px] text-slate-400 truncate mt-0.5">{targetSummaryText}</p>
          </div>
        </div>

        <div className="flex items-center gap-3 sm:gap-4 flex-wrap">
          {/* Live Running Status + Stop */}
          {playStatus?.running && (
            <div className="flex items-center gap-2 px-2.5 py-1 rounded-md bg-emerald-950/60 border border-emerald-500/45 text-xs">
              <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse shrink-0" />
              <span className="text-emerald-200 text-[11px]">
                战斗运行中
              </span>
              <button
                type="button"
                onClick={() => void handleStop()}
                disabled={stopping}
                className="px-2 py-0.5 rounded bg-rose-600 hover:bg-rose-500 disabled:opacity-50 text-white text-[11px] font-medium flex items-center gap-1 cursor-pointer"
              >
                {stopping ? <Loader2 className="w-3 h-3 animate-spin" /> : <Square className="w-2.5 h-2.5" />}
                <span>停止</span>
              </button>
            </div>
          )}

          {/* Squad Count Block */}
          <div className="grid justify-items-end leading-none">
            <strong className="text-base font-mono font-semibold text-white tabular-nums">
              {filledCount} / {MAX_SQUAD_SLOTS}
            </strong>
            <span className="text-[9px] font-mono tracking-[0.12em] text-slate-400 mt-0.5">
              已编入
            </span>
          </div>

          {/* Dry-run Validate */}
          <button
            type="button"
            onClick={() => void handleLaunch("validate_dry_run")}
            disabled={launching || launchBlockedReason !== null}
            title={launchBlockedReason || "仅校验编队与当前地图配置（不打开战斗窗口）"}
            className="h-9 px-3 rounded-md bg-[#182235] hover:bg-[#22314b] disabled:opacity-40 border border-[#2c3d59] text-xs font-medium text-sky-200 flex items-center gap-1.5 cursor-pointer disabled:cursor-not-allowed"
          >
            <ShieldCheck className="w-3.5 h-3.5" />
            <span>校验</span>
          </button>

          {/* Primary Enter Battle Button */}
          <button
            type="button"
            onClick={() => void handleLaunch("playable_window")}
            disabled={launching || launchBlockedReason !== null}
            title={launchBlockedReason || "启动战斗窗口"}
            className="h-9 px-4 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white text-xs font-semibold shadow-lg shadow-emerald-950/60 flex items-center gap-1.5 cursor-pointer disabled:cursor-not-allowed transition-colors"
          >
            {launching ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Play className="w-3.5 h-3.5 fill-current" />
            )}
            <span>进入战斗</span>
          </button>
        </div>
      </header>

      {/* Single-Target SSOT Map Banner + Difficulty Toggle */}
      <div className="px-5 py-2.5 border-b border-[#1f2b3f] bg-[#0e1421] flex flex-wrap items-center gap-2.5 shrink-0">
        {/* Current Map Banner */}
        <div className="flex items-center gap-2 flex-wrap min-w-0">
          <div className="h-8 px-3 rounded-md bg-[#141d2e] border border-[#2b3c58] text-xs text-slate-100 inline-flex items-center gap-2 min-w-0 max-w-full">
            <Layers className="w-3.5 h-3.5 text-sky-400 shrink-0" />
            <span className="font-semibold text-white truncate max-w-[280px]">
              当前地图：「{project?.name || "未载入地图"}」
            </span>
            {project && (
              <span className="text-[11px] font-mono text-slate-400 tabular-nums shrink-0">
                {project.width}×{project.height}
              </span>
            )}
          </div>

          {normalizedProjectManifests.length > 0 && (
            <span
              title={projectManifestNames.join("\n")}
              className="px-2 py-1 rounded bg-cyan-500/15 border border-cyan-500/35 text-[11px] text-cyan-200 shrink-0"
            >
              自制单位包 ×{normalizedProjectManifests.length}
            </span>
          )}

          <button
            type="button"
            onClick={() => setModal("import")}
            className="h-8 px-2.5 rounded-md bg-[#182336] hover:bg-[#23334e] border border-[#2f4260] hover:border-purple-400/60 text-xs font-medium text-slate-100 inline-flex items-center gap-1.5 cursor-pointer shrink-0 transition-colors"
          >
            <Upload className="w-3.5 h-3.5 text-purple-400" />
            <span>导入官方关卡…</span>
          </button>
        </div>

        {/* Normal / Challenge Difficulty Toggle */}
        <div className="flex items-center bg-[#090d16] border border-[#243249] rounded-md p-0.5 gap-0.5 shrink-0">
          <button
            type="button"
            onClick={() => setDifficulty("NORMAL")}
            title="以普通难度出战"
            className={`h-7 px-2.5 rounded text-xs font-medium transition-colors cursor-pointer ${
              difficulty === "NORMAL"
                ? "bg-sky-600/30 border border-sky-400/60 text-sky-100"
                : "text-slate-400 hover:text-slate-200 border border-transparent"
            }`}
          >
            普通
          </button>
          <button
            type="button"
            onClick={() => setDifficulty("FOUR_STAR")}
            title="以突袭难度出战"
            className={`h-7 px-2.5 rounded text-xs font-medium flex items-center gap-1 transition-colors cursor-pointer ${
              difficulty === "FOUR_STAR"
                ? "bg-rose-600/30 border border-rose-400/65 text-rose-100"
                : "text-slate-400 hover:text-slate-200 border border-transparent"
            }`}
          >
            <ShieldAlert className="w-3 h-3" />
            <span>突袭</span>
          </button>
        </div>

        {/* Clear Squad */}
        <button
          type="button"
          onClick={() => clearSquad()}
          disabled={filledCount === 0}
          className="ml-auto h-8 px-2.5 rounded-md bg-[#161f30] hover:bg-[#202d46] disabled:opacity-35 border border-[#273650] text-xs text-slate-300 flex items-center gap-1.5 cursor-pointer disabled:cursor-not-allowed shrink-0"
        >
          <Trash2 className="w-3.5 h-3.5" />
          <span>清空编队</span>
        </button>
      </div>

      {/* Inline Feedback Banners (Essential Fork Warning / Launch Result / Error) */}
      {(unsatisfiedEssentials.length > 0 || actionError || launchResult) && (
        <div className="px-5 py-2 border-b border-[#1f2b3f] bg-[#0d131f] space-y-1.5 shrink-0">
          {unsatisfiedEssentials.length > 0 && (
            <div className="px-3 py-1.5 rounded-md bg-amber-950/55 border border-amber-500/45 text-xs text-amber-100 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
                <span className="truncate">
                  尚有必选合约分支未选择（需先选定后才可进入战斗）：
                  <strong className="ml-1 text-amber-200">
                    {unsatisfiedEssentials.map((g) => g.label).join("、")}
                  </strong>
                </span>
              </div>
              <button
                type="button"
                onClick={goToAffixLayer}
                className="px-2.5 py-0.5 rounded bg-amber-500/25 hover:bg-amber-500/35 border border-amber-400/50 text-amber-100 text-[11px] shrink-0 cursor-pointer"
              >
                前往 ④ 词条层选择
              </button>
            </div>
          )}

          {(actionError || launchResult) && (
            <div
              className={`px-3 py-1.5 rounded-md border text-xs flex items-start justify-between gap-2 ${
                actionError || (launchResult && !launchResult.ok)
                  ? "bg-rose-950/55 border-rose-500/45 text-rose-100"
                  : "bg-emerald-950/45 border-emerald-500/40 text-emerald-100"
              }`}
            >
              <div className="space-y-0.5 min-w-0">
                <div className="font-medium flex items-center gap-2 flex-wrap">
                  <span>
                    {actionError
                      ? actionError
                      : launchResult?.ok
                      ? launchResult.mode === "validate_dry_run"
                        ? "编队与关卡配置校验通过"
                        : "战斗窗口已启动"
                      : launchResult?.error || "启动失败"}
                  </span>
                </div>
                {launchResult?.errors && launchResult.errors.length > 0 && !actionError && (
                  <div className="text-[11px] text-rose-200">{launchResult.errors.join("；")}</div>
                )}
                {launchResult?.warnings && launchResult.warnings.length > 0 && (
                  <div className="text-[11px] text-amber-200">
                    提示：{launchResult.warnings.join("；")}
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={() => {
                  setActionError(null);
                  setLaunchResult(null);
                }}
                className="text-slate-400 hover:text-white shrink-0 cursor-pointer"
                aria-label="关闭提示"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          )}
        </div>
      )}

      {/* Main Scrollable Area: 12-Slot Squad Board */}
      <div className="flex-1 overflow-y-auto px-5 py-5">
        {/* 12-Slot Squad Board (Top 6 + Center Axis + Bottom 6) */}
        <section
          aria-label="编队槽位"
          className="max-w-[1160px] mx-auto w-full space-y-3"
        >
          {/* Top row: Slots 0–5 */}
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-2.5">
            {squadSlots.slice(0, 6).map((slot, i) => renderSlotCard(slot, i))}
          </div>

          {/* Center Horizontal Axis with 「+ 添加干员」 */}
          <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 py-0.5">
            <span className="h-px bg-gradient-to-r from-transparent via-[#2c3f5e] to-sky-500/50" />
            <button
              type="button"
              disabled={filledCount >= MAX_SQUAD_SLOTS}
              onClick={() => {
                const nextEmpty = squadSlots.findIndex((s) => s === null);
                openRosterDrawer(nextEmpty >= 0 ? nextEmpty : null, false);
              }}
              className="px-4 py-1.5 rounded-full bg-[#131d2f] hover:bg-sky-600/20 disabled:opacity-40 border border-[#2e4366] hover:border-sky-400 text-xs font-medium text-sky-200 flex items-center gap-1.5 transition-all cursor-pointer disabled:cursor-not-allowed shadow-sm"
            >
              <Plus className="w-4 h-4 text-sky-400" />
              <span>添加干员</span>
            </button>
            <span className="h-px bg-gradient-to-l from-transparent via-[#2c3f5e] to-sky-500/50" />
          </div>

          {/* Bottom row: Slots 6–11 */}
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-2.5">
            {squadSlots.slice(6, 12).map((slot, i) => renderSlotCard(slot, i + 6))}
          </div>
        </section>

        {/* Compact Pack Picker ("机制包 / 规则模组") */}
        <section
          aria-label="机制包与规则模组"
          className="max-w-[1160px] mx-auto w-full mt-5 p-3.5 rounded-xl bg-[#111827] border border-[#223047] space-y-2.5"
        >
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-200">
              <Package className="w-3.5 h-3.5 text-sky-400" />
              <span>机制包 / 规则模组</span>
              {selectedPackIds.length > 0 && (
                <span className="text-[10px] px-1.5 py-0.2 rounded bg-sky-500/20 text-sky-200 font-mono">
                  已选 {selectedPackIds.length}
                </span>
              )}
              {packMountPlan && packMountPlan.auto_dependency_ids.length > 0 && (
                <span className="text-[10px] px-1.5 py-0.2 rounded bg-emerald-500/15 border border-emerald-500/35 text-emerald-200">
                  自动挂载依赖：
                  {packMountPlan.auto_dependency_ids
                    .map((id) => packMountPlan.packs.find((p) => p.id === id)?.name || id)
                    .join("、")}
                </span>
              )}
            </div>
            <button
              type="button"
              title="刷新扩展包列表"
              onClick={() => void loadAvailablePacks()}
              className="text-[11px] text-slate-400 hover:text-slate-200 flex items-center gap-1 cursor-pointer"
            >
              <RefreshCw className="w-3 h-3" />
              <span>刷新</span>
            </button>
          </div>

          {availablePacks.length === 0 ? (
            <div className="text-[11px] text-slate-500">
              当前模式未发现可选机制包。
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
              {availablePacks.map((pk) => {
                const checked = selectedPackIds.includes(pk.id);
                const isAutoDep =
                  !checked && Boolean(packMountPlan?.auto_dependency_ids.includes(pk.id));
                return (
                  <div
                    key={pk.id}
                    className={`p-2.5 rounded-lg border text-xs transition-colors space-y-2 ${
                      checked
                        ? "bg-sky-500/12 border-sky-400/55"
                        : isAutoDep
                          ? "bg-emerald-950/25 border-emerald-500/35"
                          : "bg-[#0c111b] border-[#223047] hover:border-[#324666]"
                    }`}
                  >
                    <label className="flex items-start gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => togglePackId(pk.id)}
                        className="mt-0.5 accent-sky-500"
                      />
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span className="font-medium text-slate-100">{pk.name}</span>
                          <span className="text-[10px] px-1 rounded bg-slate-800 text-slate-400">
                            {pk.kind === "mechanic" ? "共享机制" : "规则模组"}
                          </span>
                          {isAutoDep && (
                            <span className="text-[10px] px-1 rounded bg-emerald-500/20 text-emerald-200">
                              自动依赖
                            </span>
                          )}
                        </div>
                        {pk.description && (
                          <div className="text-[11px] text-slate-400 leading-snug">{pk.description}</div>
                        )}
                      </div>
                    </label>
                    {pk.id === "mech.concurrent_ep" && checked && (
                      <div className="pl-5 pt-1.5 border-t border-sky-500/20 flex items-center justify-between gap-2">
                        <span className="text-[11px] text-slate-300">生效范围</span>
                        <div className="flex items-center bg-[#090d16] border border-[#243249] rounded-md p-0.5 gap-0.5">
                          <button
                            type="button"
                            onClick={() => setConcurrentEpScope("enemies")}
                            className={`px-2 py-0.5 rounded text-[11px] transition-colors cursor-pointer ${
                              concurrentEpScope === "enemies"
                                ? "bg-sky-500/25 border border-sky-400/60 text-sky-100 font-medium"
                                : "text-slate-400 hover:text-slate-200 border border-transparent"
                            }`}
                          >
                            仅敌方（默认）
                          </button>
                          <button
                            type="button"
                            onClick={() => setConcurrentEpScope("all")}
                            className={`px-2 py-0.5 rounded text-[11px] transition-colors cursor-pointer ${
                              concurrentEpScope === "all"
                                ? "bg-amber-500/25 border border-amber-400/60 text-amber-100 font-medium"
                                : "text-slate-400 hover:text-slate-200 border border-transparent"
                            }`}
                          >
                            敌我双方
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {packMountPlan && !packMountPlan.ok && (
            <div className="p-2 rounded-md bg-rose-950/40 border border-rose-500/45 text-[11px] text-rose-200 space-y-1">
              {packMountPlan.errors.map((err, i) => (
                <div key={i} className="flex items-start gap-1.5">
                  <AlertTriangle className="w-3.5 h-3.5 text-rose-400 shrink-0 mt-0.5" />
                  <span>{err.message}</span>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      {/* Sticky Bottom Selection Bar */}
      <footer
        aria-live="polite"
        className="px-5 py-2.5 border-t border-[#26354d] bg-[#101725] shrink-0"
      >
        {!selectedSlot || selectedSlotIndex === null ? (
          <div className="max-w-[1160px] mx-auto flex items-center gap-3 min-h-[44px] text-xs text-slate-400">
            <span className="text-[11px] text-sky-400/90 font-semibold">
              当前选中
            </span>
            <strong className="text-slate-200 font-semibold">未选择干员</strong>
            <span className="w-px h-3.5 bg-[#2a3952]" />
            <span className="truncate">
              点击上方已编入干员卡槽可原地调整技能、专精、精英化与等级；点击空位或「+ 添加干员」打开干员目录。
            </span>
          </div>
        ) : (
          <div className="max-w-[1160px] mx-auto flex flex-wrap items-center justify-between gap-3">
            {/* Selected Operator Summary */}
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="text-[11px] text-sky-400 font-semibold shrink-0">
                当前选中
              </span>
              <span className="px-1.5 py-0.5 rounded bg-[#182336] border border-[#2c3f5e] font-mono text-[10px] text-sky-300 shrink-0">
                {String(selectedSlotIndex + 1).padStart(2, "0")}
              </span>
              <OperatorAvatar
                name={selectedSlot.name}
                iconUrl={selectedSlot.icon_url}
                className="w-9 h-9 rounded border border-[#2f4260]"
              />
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <strong className="text-sm font-semibold text-white truncate max-w-[140px]">
                    {selectedSlot.name}
                  </strong>
                  <span className="text-[10px] text-amber-300 font-mono shrink-0">
                    {selectedSlot.rarity}★
                  </span>
                  <span className="text-[10px] text-slate-400 shrink-0">
                    {selectedSlot.profession_cn}
                  </span>
                  {selectedSlot.is_custom && (
                    <span className="px-1 py-0.2 rounded bg-amber-500/20 border border-amber-500/40 text-amber-200 text-[9px] shrink-0">
                      自定义
                    </span>
                  )}
                </div>
                <div className="text-[10px] text-slate-400 truncate max-w-[210px]">
                  当前技能：{selectedSlotActiveSkill?.name || `技能 ${selectedSlot.skill_slot}`}
                </div>
              </div>
            </div>

            {/* In-Place Tactical Controls: Skill / Mastery / Elite / Level / Module */}
            <div className="flex flex-wrap items-center gap-3 text-xs">
              {/* Skill Slot Switch */}
              <div className="flex items-center gap-1.5">
                <span className="text-[10px] font-mono text-slate-400">技能</span>
                <div className="flex items-center bg-[#0a0f18] border border-[#26354d] rounded-md p-0.5 gap-0.5">
                  {selectedSlotSkills.slice(0, 3).map((sk) => {
                    const active = selectedSlot.skill_slot === sk.slot;
                    return (
                      <button
                        key={sk.slot}
                        type="button"
                        onClick={() => updateSlotAt(selectedSlotIndex, { skill_slot: sk.slot })}
                        title={sk.name}
                        className={`h-7 px-2 rounded text-[11px] font-mono font-semibold transition-colors cursor-pointer ${
                          active
                            ? "bg-amber-500/25 border border-amber-400 text-amber-200"
                            : "text-slate-400 hover:text-slate-200 border border-transparent"
                        }`}
                      >
                        S{sk.slot}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Skill Mastery / Level */}
              <div className="flex items-center gap-1.5">
                <span className="text-[10px] font-mono text-slate-400">专精/等级</span>
                <div className="flex items-center bg-[#0a0f18] border border-[#26354d] rounded-md p-0.5 gap-0.5">
                  {[
                    { lv: 7, label: "Lv7", needsE2: false },
                    { lv: 8, label: "M1", needsE2: true },
                    { lv: 9, label: "M2", needsE2: true },
                    { lv: 10, label: "M3", needsE2: true },
                  ].map((item) => {
                    const disabled = item.needsE2 && !canMasterySelected;
                    const active = selectedSlot.skill_level === item.lv;
                    return (
                      <button
                        key={item.lv}
                        type="button"
                        disabled={disabled}
                        onClick={() => updateSlotAt(selectedSlotIndex, { skill_level: item.lv })}
                        className={`h-7 px-2 rounded text-[11px] font-mono transition-colors cursor-pointer disabled:opacity-35 disabled:cursor-not-allowed ${
                          active
                            ? "bg-amber-500/25 border border-amber-400 text-amber-200 font-semibold"
                            : "text-slate-400 hover:text-slate-200 border border-transparent"
                        }`}
                      >
                        {item.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Elite Phase */}
              <div className="flex items-center gap-1.5">
                <span className="text-[10px] font-mono text-slate-400">精英</span>
                <div className="flex items-center bg-[#0a0f18] border border-[#26354d] rounded-md p-0.5 gap-0.5">
                  {selectedSlotCaps.map((cap, ev) => {
                    const active = selectedSlot.evolve === ev;
                    return (
                      <button
                        key={ev}
                        type="button"
                        onClick={() =>
                          updateSlotAt(selectedSlotIndex, {
                            evolve: ev,
                            level: Math.min(selectedSlot.level, cap),
                          })
                        }
                        title={`精英 ${ev}（等级上限 ${cap}）`}
                        className={`h-7 px-2 rounded text-[11px] font-mono transition-colors cursor-pointer ${
                          active
                            ? "bg-sky-500/25 border border-sky-400 text-sky-200 font-semibold"
                            : "text-slate-400 hover:text-slate-200 border border-transparent"
                        }`}
                      >
                        E{ev}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Level */}
              <div className="flex items-center gap-1.5">
                <span className="text-[10px] font-mono text-slate-400">等级</span>
                <div className="flex items-center bg-[#0a0f18] border border-[#26354d] rounded-md overflow-hidden">
                  <input
                    type="number"
                    min={1}
                    max={selectedSlotCap}
                    value={selectedSlot.level}
                    onChange={(e) => {
                      const n = parseInt(e.target.value, 10);
                      if (!Number.isNaN(n)) {
                        updateSlotAt(selectedSlotIndex, { level: n });
                      }
                    }}
                    aria-label="干员等级"
                    className="w-12 h-7 px-1.5 bg-transparent text-center font-mono text-xs text-slate-100 outline-none"
                  />
                  <button
                    type="button"
                    onClick={() => updateSlotAt(selectedSlotIndex, { level: selectedSlotCap })}
                    title={`设为当前精英阶段满级 (${selectedSlotCap})`}
                    className="h-7 px-1.5 border-l border-[#223047] bg-[#131d2f] hover:bg-[#1c2b46] text-[10px] font-mono text-slate-400 hover:text-sky-300 cursor-pointer"
                  >
                    /{selectedSlotCap}
                  </button>
                </div>
              </div>

              {/* Potential (Official Operators) */}
              {!selectedSlot.is_custom && (
                <div className="flex items-center gap-1.5">
                  <span className="text-[10px] font-mono text-slate-400">潜能</span>
                  <div className="flex items-center bg-[#0a0f18] border border-[#26354d] rounded-md p-0.5 gap-0.5">
                    {Array.from({ length: selectedSlot.max_potential || 6 }, (_, i) => i + 1).map(
                      (pot) => {
                        const active = selectedSlot.potential === pot;
                        return (
                          <button
                            key={pot}
                            type="button"
                            onClick={() => updateSlotAt(selectedSlotIndex, { potential: pot })}
                            title={`潜能 ${pot}`}
                            className={`h-7 w-6 rounded text-[11px] font-mono transition-colors cursor-pointer ${
                              active
                                ? "bg-indigo-500/30 border border-indigo-400 text-indigo-100 font-semibold"
                                : "text-slate-400 hover:text-slate-200 border border-transparent"
                            }`}
                          >
                            {pot}
                          </button>
                        );
                      }
                    )}
                  </div>
                </div>
              )}

              {/* Trust / Favor (Official Operators) */}
              {!selectedSlot.is_custom && (
                <div className="flex items-center gap-1.5">
                  <span className="text-[10px] font-mono text-slate-400">信赖</span>
                  <div className="flex items-center bg-[#0a0f18] border border-[#26354d] rounded-md p-0.5 gap-0.5">
                    {[0, 100, 200].map((pct) => {
                      const active = selectedSlot.favor_percent === pct;
                      return (
                        <button
                          key={pct}
                          type="button"
                          onClick={() => updateSlotAt(selectedSlotIndex, { favor_percent: pct })}
                          title={
                            pct === 100
                              ? "满信赖战斗加成（100%）"
                              : pct === 200
                              ? "200% 信赖"
                              : "无信赖加成（0%）"
                          }
                          className={`h-7 px-1.5 rounded text-[10px] font-mono transition-colors cursor-pointer ${
                            active
                              ? "bg-teal-500/25 border border-teal-400 text-teal-100 font-semibold"
                              : "text-slate-400 hover:text-slate-200 border border-transparent"
                          }`}
                        >
                          {pct}%
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>

            {/* Replace & Remove Buttons */}
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={() => openRosterDrawer(selectedSlotIndex, true)}
                className="h-8 px-2.5 rounded-md bg-[#182336] hover:bg-[#23334e] border border-[#2c3f5e] text-xs text-sky-200 flex items-center gap-1 cursor-pointer"
              >
                <Repeat2 className="w-3.5 h-3.5" />
                <span>更换干员</span>
              </button>
              <button
                type="button"
                onClick={() => removeSlotAt(selectedSlotIndex)}
                className="h-8 px-2.5 rounded-md bg-rose-950/50 hover:bg-rose-900/60 border border-rose-500/40 text-xs text-rose-200 flex items-center gap-1 cursor-pointer"
              >
                <Trash2 className="w-3.5 h-3.5" />
                <span>移出编队</span>
              </button>
            </div>

            {/* Secondary Row: Module Selector + IS Battle Mastery Selector */}
            {!selectedSlot.is_custom &&
              ((selectedSlot.modules && selectedSlot.modules.length > 0) ||
                (selectedSlot.available_battle_masters &&
                  selectedSlot.available_battle_masters.length > 0)) && (
                <div className="w-full pt-2 mt-0.5 border-t border-[#1e2b40] flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
                  {/* Module Controls */}
                  {selectedSlot.modules && selectedSlot.modules.length > 0 && (
                    <div className="flex flex-wrap items-center gap-2 min-w-0">
                      <span className="text-[10px] font-mono text-slate-400 shrink-0">模组</span>
                      <div className="flex items-center bg-[#0a0f18] border border-[#26354d] rounded-md p-0.5 gap-0.5">
                        <button
                          type="button"
                          onClick={() => updateSlotAt(selectedSlotIndex, { module_id: null })}
                          title="不携带模组"
                          className={`h-7 px-2 rounded text-[11px] font-mono cursor-pointer ${
                            !selectedSlot.module_id
                              ? "bg-slate-600/40 border border-slate-400/70 text-slate-100 font-semibold"
                              : "text-slate-400 hover:text-slate-200 border border-transparent"
                          }`}
                        >
                          无
                        </button>
                        {selectedSlot.modules.map((mod) => {
                          const active = selectedSlot.module_id === mod.id;
                          const lv3 = mod.levels?.[mod.levels.length - 1];
                          const tip = [
                            `${mod.name} (${mod.type || "MOD"})`,
                            `解锁：E${mod.unlock_phase ?? 2} Lv${mod.unlock_level ?? 0}`,
                            lv3?.attrs ? `满级属性：${lv3.attrs}` : "",
                            lv3?.desc ? `效果：${lv3.desc}` : "",
                          ]
                            .filter(Boolean)
                            .join("\n");
                          return (
                            <button
                              key={mod.id}
                              type="button"
                              onClick={() =>
                                updateSlotAt(selectedSlotIndex, {
                                  module_id: mod.id,
                                  module_level: Math.min(
                                    selectedSlot.module_level || 3,
                                    mod.max_level || 3
                                  ),
                                })
                              }
                              title={tip}
                              className={`h-7 px-2.5 rounded text-[11px] font-mono cursor-pointer transition-colors ${
                                active
                                  ? mod.is_special
                                    ? "bg-purple-500/30 border border-purple-400 text-purple-100 font-semibold"
                                    : "bg-sky-500/25 border border-sky-400 text-sky-100 font-semibold"
                                  : mod.is_special
                                  ? "text-purple-300/80 hover:text-purple-100 border border-transparent"
                                  : "text-slate-400 hover:text-slate-200 border border-transparent"
                              }`}
                            >
                              {mod.type_label || mod.type || mod.name.slice(0, 4)}
                            </button>
                          );
                        })}
                      </div>

                      {selectedSlotActiveModule && (
                        <div className="flex items-center bg-[#0a0f18] border border-[#26354d] rounded-md p-0.5 gap-0.5">
                          {Array.from(
                            { length: selectedSlotActiveModule.max_level || 3 },
                            (_, idx) => idx + 1
                          ).map((lv) => {
                            const active = selectedSlot.module_level === lv;
                            return (
                              <button
                                key={lv}
                                type="button"
                                onClick={() => updateSlotAt(selectedSlotIndex, { module_level: lv })}
                                className={`h-7 px-2 rounded text-[11px] font-mono cursor-pointer ${
                                  active
                                    ? "bg-sky-500/25 border border-sky-400 text-sky-100 font-semibold"
                                    : "text-slate-400 hover:text-slate-200 border border-transparent"
                                }`}
                              >
                                Lv{lv}
                              </button>
                            );
                          })}
                        </div>
                      )}

                      {selectedSlotActiveModule && (
                        <div className="flex items-center gap-2 min-w-0 max-w-[560px]">
                          <span className="text-[11px] text-slate-200 font-medium shrink-0">
                            {selectedSlotActiveModule.name}
                          </span>
                          {selectedSlotActiveModuleLevel?.attrs && (
                            <span className="text-[10px] font-mono text-sky-300 shrink-0">
                              {selectedSlotActiveModuleLevel.attrs}
                            </span>
                          )}
                          {selectedSlotActiveModuleLevel?.desc && (
                            <span
                              title={selectedSlotActiveModuleLevel.desc}
                              className="text-[10px] text-slate-400 truncate"
                            >
                              {selectedSlotActiveModuleLevel.desc}
                            </span>
                          )}
                          {selectedSlotModuleUnderUnlocked && (
                            <button
                              type="button"
                              onClick={() =>
                                updateSlotAt(selectedSlotIndex, {
                                  evolve: Math.max(
                                    selectedSlot.evolve,
                                    selectedSlotActiveModule.unlock_phase ?? 2
                                  ),
                                  level: Math.max(
                                    selectedSlot.level,
                                    selectedSlotActiveModule.unlock_level ?? 60
                                  ),
                                })
                              }
                              className="px-1.5 py-0.5 rounded bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/50 text-[10px] text-amber-200 shrink-0 cursor-pointer"
                            >
                              未满解锁条件(E{selectedSlotActiveModule.unlock_phase ?? 2} Lv
                              {selectedSlotActiveModule.unlock_level ?? 60}) · 点此提升
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  )}

                  {/* IS Special Operator Battle Masteries (e.g. Mechanist, Radian) */}
                  {selectedSlot.available_battle_masters &&
                    selectedSlot.available_battle_masters.length > 0 && (
                      <div className="flex flex-wrap items-center gap-2.5">
                        <span className="text-[10px] font-mono text-emerald-400 shrink-0">
                          集成战略精通
                        </span>
                        {selectedSlot.available_battle_masters.map((bm) => {
                          const curLv = selectedSlot.battle_masters?.[bm.id] || 0;
                          const activeDesc =
                            curLv > 0
                              ? bm.levels.find((l) => l.level === curLv)?.description || ""
                              : "";
                          return (
                            <div key={bm.id} className="flex items-center gap-1.5">
                              <span
                                title={bm.levels
                                  .map((l) => `Lv${l.level}: ${l.description}`)
                                  .join("\n")}
                                className="text-[11px] text-slate-200"
                              >
                                {bm.name}
                              </span>
                              <div className="flex items-center bg-[#0a0f18] border border-[#26354d] rounded-md p-0.5 gap-0.5">
                                {[0, ...bm.levels.map((l) => l.level)].map((lv) => {
                                  const active = curLv === lv;
                                  const lvDesc =
                                    lv === 0
                                      ? "关闭该战斗精通"
                                      : bm.levels.find((l) => l.level === lv)?.description || "";
                                  return (
                                    <button
                                      key={lv}
                                      type="button"
                                      title={lvDesc}
                                      onClick={() => {
                                        const nextMap = { ...(selectedSlot.battle_masters || {}) };
                                        if (lv <= 0) delete nextMap[bm.id];
                                        else nextMap[bm.id] = lv;
                                        updateSlotAt(selectedSlotIndex, {
                                          battle_masters: nextMap,
                                        });
                                      }}
                                      className={`h-6 px-1.5 rounded text-[10px] font-mono cursor-pointer ${
                                        active
                                          ? lv > 0
                                            ? "bg-emerald-500/30 border border-emerald-400 text-emerald-100 font-semibold"
                                            : "bg-slate-600/40 border border-slate-400/70 text-slate-100"
                                          : "text-slate-400 hover:text-slate-200 border border-transparent"
                                      }`}
                                    >
                                      {lv === 0 ? "关" : `Lv${lv}`}
                                    </button>
                                  );
                                })}
                              </div>
                              {activeDesc && (
                                <span
                                  title={activeDesc}
                                  className="text-[10px] text-emerald-300/90 truncate max-w-[260px]"
                                >
                                  {activeDesc}
                                </span>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                </div>
              )}
          </div>
        )}
      </footer>

      {/* Operator Roster Slide-Over Drawer */}
      {drawerOpen && (
        <div
          className="fixed inset-0 z-50 flex justify-end"
          role="dialog"
          aria-modal="true"
          aria-labelledby="rosterDrawerTitle"
        >
          {/* Scrim */}
          <button
            type="button"
            aria-label="关闭干员目录"
            onClick={() => setDrawerOpen(false)}
            className="absolute inset-0 bg-black/70 backdrop-blur-[2px] cursor-default"
          />

          {/* Slide-Over Panel */}
          <section className="relative z-10 w-full max-w-[820px] h-full bg-[#101724] border-l border-[#2a3b57] shadow-2xl flex flex-col overflow-hidden">
            {/* Drawer Header */}
            <header className="px-5 py-3.5 border-b border-[#223047] bg-[#121a2a] flex items-center justify-between gap-4 shrink-0">
              <div>
                <div className="text-[11px] text-sky-400/90 font-semibold">
                  编队选择
                </div>
                <h3 id="rosterDrawerTitle" className="text-lg font-semibold text-white mt-0.5">
                  干员目录
                </h3>
              </div>

              <div className="flex items-center gap-3">
                <div className="text-right text-xs">
                  <div className="text-slate-200 font-medium">
                    {drawerTargetSlot !== null
                      ? drawerReplacing && squadSlots[drawerTargetSlot]
                        ? `更换 ${String(drawerTargetSlot + 1).padStart(2, "0")} 号位 · ${squadSlots[drawerTargetSlot]!.name}`
                        : `编入 ${String(drawerTargetSlot + 1).padStart(2, "0")} 号位`
                      : "编入下一个空位"}
                  </div>
                  <div className="text-[10px] font-mono text-slate-400 tabular-nums">
                    已编入 {filledCount} / {MAX_SQUAD_SLOTS}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setDrawerOpen(false)}
                  aria-label="关闭"
                  className="w-8 h-8 rounded-md bg-[#182336] hover:bg-rose-600/25 border border-[#2a3c58] hover:border-rose-400/60 text-slate-300 hover:text-rose-200 flex items-center justify-center cursor-pointer"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </header>

            {/* Drawer Filter Tools */}
            <div className="px-5 py-3 border-b border-[#212e43] bg-[#0e1522] space-y-2.5 shrink-0">
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative flex-1 min-w-[200px]">
                  <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2.5" />
                  <input
                    ref={drawerSearchRef}
                    value={searchQuery}
                    onChange={(e) => {
                      setSearchQuery(e.target.value);
                      setVisibleLimit(120);
                    }}
                    placeholder="搜索干员名称、ID、代号或自定义清单…"
                    className="w-full h-8 pl-8 pr-7 rounded-md bg-[#0a0f18] border border-[#2a3952] focus:border-sky-400 text-xs text-slate-100 outline-none"
                  />
                  {searchQuery && (
                    <button
                      type="button"
                      onClick={() => setSearchQuery("")}
                      className="absolute right-2 top-2 text-slate-500 hover:text-slate-200 cursor-pointer"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>

                {/* Source Filter */}
                <div className="flex items-center bg-[#090d16] border border-[#243249] rounded-md p-0.5">
                  {(
                    [
                      ["all", `全部 (${officialOps.length + customOps.length})`],
                      ["official", `官方 (${officialOps.length})`],
                      ["custom", `自定义 (${customOps.length})`],
                    ] as const
                  ).map(([val, label]) => (
                    <button
                      key={val}
                      type="button"
                      onClick={() => {
                        setSourceFilter(val);
                        setVisibleLimit(120);
                      }}
                      className={`h-7 px-2.5 rounded text-[11px] font-medium cursor-pointer transition-colors ${
                        sourceFilter === val
                          ? val === "custom"
                            ? "bg-amber-500/25 text-amber-200"
                            : "bg-sky-600 text-white"
                          : "text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                {/* Rarity Select */}
                <select
                  value={rarityFilter === null ? "all" : String(rarityFilter)}
                  onChange={(e) => {
                    const v = e.target.value;
                    setRarityFilter(v === "all" ? null : Number(v));
                    setVisibleLimit(120);
                  }}
                  aria-label="星级筛选"
                  className="h-8 px-2 rounded-md bg-[#0a0f18] border border-[#2a3952] text-xs text-slate-200 outline-none"
                >
                  <option value="all">全部星级</option>
                  {[6, 5, 4, 3, 2, 1].map((r) => (
                    <option key={r} value={String(r)}>
                      {r}★
                    </option>
                  ))}
                </select>
              </div>

              {/* Profession Pills */}
              <div className="flex flex-wrap items-center gap-1">
                <button
                  type="button"
                  onClick={() => {
                    setProfessionFilter("all");
                    setVisibleLimit(120);
                  }}
                  className={`px-2.5 py-1 rounded text-[11px] cursor-pointer border ${
                    professionFilter === "all"
                      ? "bg-sky-500/25 text-sky-200 border-sky-400/55"
                      : "bg-[#141d2e] text-slate-400 hover:text-slate-200 border-transparent"
                  }`}
                >
                  全部职业
                </button>
                {professions.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => {
                      setProfessionFilter(p.id);
                      setVisibleLimit(120);
                    }}
                    className={`px-2.5 py-1 rounded text-[11px] cursor-pointer border ${
                      professionFilter === p.id
                        ? "bg-sky-500/25 text-sky-200 border-sky-400/55"
                        : "bg-[#141d2e] text-slate-400 hover:text-slate-200 border-transparent"
                    }`}
                  >
                    {p.cn}
                  </button>
                ))}
                <span className="ml-auto text-[11px] font-mono text-slate-400 tabular-nums">
                  {filteredOperators.length} 名
                </span>
              </div>
            </div>

            {/* Drawer Operator Grid */}
            <div className="flex-1 overflow-y-auto p-4">
              {opCatalogLoading ? (
                <div className="py-16 flex items-center justify-center gap-2 text-xs text-slate-400">
                  <Loader2 className="w-4 h-4 animate-spin text-sky-400" />
                  <span>正在载入干员目录…</span>
                </div>
              ) : opCatalogError ? (
                <div className="py-10 text-center space-y-2 text-xs text-rose-300">
                  <div>{opCatalogError}</div>
                  <button
                    type="button"
                    onClick={() => {
                      setOpCatalogLoading(true);
                      setOpCatalogError(null);
                      editorApi
                        .fetchOperators()
                        .then((res) => {
                          setOfficialOps(res.official || []);
                          setCustomOps(res.custom || []);
                        })
                        .catch((err: unknown) => {
                          setOpCatalogError(err instanceof Error ? err.message : "干员目录加载失败");
                        })
                        .finally(() => setOpCatalogLoading(false));
                    }}
                    className="px-3 py-1 rounded bg-rose-700/80 hover:bg-rose-600 text-white cursor-pointer"
                  >
                    重试加载
                  </button>
                </div>
              ) : filteredOperators.length === 0 ? (
                <div className="py-16 text-center text-xs text-slate-500">没有匹配的干员</div>
              ) : (
                <>
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                    {filteredOperators.slice(0, visibleLimit).map((op) => {
                      const inSquad = squadSlotByOpId.get(op.id);
                      const isExactSelected =
                        inSquad !== undefined &&
                        (!op.is_custom || inSquad.slot.manifest_path === op.manifest_path);
                      const cardKey = op.is_custom ? `${op.id}::${op.manifest_path || ""}` : op.id;

                      return (
                        <button
                          key={cardKey}
                          type="button"
                          onClick={() => handlePickOperator(op)}
                          className={`group relative rounded-lg p-2 border text-left transition-all cursor-pointer flex items-center gap-2.5 min-w-0 ${
                            isExactSelected
                              ? "bg-sky-500/15 border-sky-400/80"
                              : "bg-[#151e2f] hover:bg-[#1b273e] border-[#243249] hover:border-sky-400/60"
                          }`}
                        >
                          <OperatorAvatar
                            name={op.name}
                            iconUrl={op.icon_url}
                            className="w-12 h-12 rounded border border-[#2b3b55]"
                          />
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-1 min-w-0">
                              <strong className="text-xs font-semibold text-slate-100 truncate">
                                {op.name}
                              </strong>
                              {op.is_custom && (
                                <span className="px-1 py-0.2 rounded bg-amber-500/20 border border-amber-500/40 text-[9px] text-amber-300 shrink-0">
                                  自定义
                                </span>
                              )}
                              {!op.is_custom && op.battle_masters && op.battle_masters.length > 0 && (
                                <span className="px-1 py-0.2 rounded bg-emerald-500/20 border border-emerald-400/45 text-[9px] text-emerald-200 shrink-0">
                                  特勤
                                </span>
                              )}
                              {!op.is_custom && op.modules && op.modules.length > 0 && (
                                <span className="px-1 py-0.2 rounded bg-sky-500/15 border border-sky-400/35 text-[9px] text-sky-300 font-mono shrink-0">
                                  模×{op.modules.length}
                                </span>
                              )}
                            </div>
                            <div className="text-[10px] text-slate-400 mt-0.5 truncate">
                              <span className="text-amber-300">{op.rarity}★</span> · {op.profession_cn}
                            </div>
                            {op.is_custom && op.source_manifest_name && (
                              <div className="text-[10px] text-amber-300/80 truncate mt-0.5">
                                {op.source_manifest_name}
                              </div>
                            )}
                          </div>

                          <div className="shrink-0 text-right">
                            {isExactSelected ? (
                              <span className="px-1.5 py-0.5 rounded bg-sky-500/25 border border-sky-400/60 font-mono text-[10px] text-sky-200 font-semibold">
                                #{String(inSquad.index + 1).padStart(2, "0")}
                              </span>
                            ) : (
                              <span className="text-[10px] font-mono text-slate-500 group-hover:text-sky-300">
                                + 编入
                              </span>
                            )}
                          </div>
                        </button>
                      );
                    })}
                  </div>

                  {filteredOperators.length > visibleLimit && (
                    <div className="mt-4 flex justify-center">
                      <button
                        type="button"
                        onClick={() => setVisibleLimit((n) => n + 120)}
                        className="px-4 py-1.5 rounded-md bg-[#182235] hover:bg-[#22314a] border border-[#2a3952] text-xs text-sky-300 cursor-pointer"
                      >
                        加载更多（剩余 {filteredOperators.length - visibleLimit} 名）
                      </button>
                    </div>
                  )}
                </>
              )}
            </div>

            {/* Drawer Footer */}
            <footer className="px-5 py-2.5 border-t border-[#223047] bg-[#0e1522] flex items-center justify-between gap-3 text-[11px] text-slate-400 shrink-0">
              <span>点击干员快速编入或移出编队；连续点击可快速凑齐 12 人小队。</span>
              <div className="flex items-center gap-3 shrink-0">
                <span>
                  <kbd className="px-1.5 py-0.5 rounded bg-[#182336] border border-[#2c3e5e] font-mono text-[10px] text-slate-200">
                    Esc
                  </kbd>{" "}
                  关闭
                </span>
                <button
                  type="button"
                  onClick={() => setDrawerOpen(false)}
                  className="px-3 py-1 rounded-md bg-sky-600 hover:bg-sky-500 text-white text-xs font-medium cursor-pointer"
                >
                  完成
                </button>
              </div>
            </footer>
          </section>
        </div>
      )}
    </div>
  );
};
