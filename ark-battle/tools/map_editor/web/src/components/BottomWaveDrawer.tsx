import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Bell,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Crosshair,
  Edit3,
  Film,
  Ghost,
  GitBranch,
  GripVertical,
  Info,
  ListTree,
  Music,
  Pause,
  Play,
  Plus,
  RotateCcw,
  SlidersHorizontal,
  Trash2,
  Wrench,
  X,
  Zap,
} from "lucide-react";
import { getActiveDrag, setActiveDrag } from "../engine/dndPayload";
import { ROUTE_PALETTE, getWaveActionTypeLabel } from "../engine/labels";
import { routeGeomSignature } from "../engine/routeStops";
import {
  buildBranchTimeline,
  buildWaveTimeline,
  solveAllProjectRoutes,
  type TimelineBar,
} from "../engine/waveSim";
import { useCatalogStore } from "../store/catalogStore";
import { useProjectStore } from "../store/projectStore";
import { useSessionStore } from "../store/sessionStore";
import {
  useWorkspaceStore,
  type ActionContainerRef,
  type ActionSelectionRef,
} from "../store/workspaceStore";
import { WAVE_ACTION_TYPE, type WaveActionModel } from "../types/project";

function sameActionRef(a: ActionSelectionRef | null, b: ActionSelectionRef): boolean {
  if (!a || a.scope !== b.scope || a.actIdx !== b.actIdx) return false;
  if (a.scope === "main" && b.scope === "main") {
    return a.waveIdx === b.waveIdx && a.fragIdx === b.fragIdx;
  }
  if (a.scope === "branch" && b.scope === "branch") {
    return a.branchName === b.branchName && a.phaseIdx === b.phaseIdx;
  }
  return false;
}

function actionColor(act: WaveActionModel, isBranch: boolean): string {
  const t = act.actionType ?? WAVE_ACTION_TYPE.SPAWN;
  if (t === WAVE_ACTION_TYPE.SPAWN || t === WAVE_ACTION_TYPE.PREVIEW_CURSOR) {
    const useExtra = isBranch ? true : Boolean(act.useExtraRoute);
    return ROUTE_PALETTE[(act.routeIndex + (useExtra ? 4 : 0)) % ROUTE_PALETTE.length];
  }
  if (
    t === WAVE_ACTION_TYPE.ACTIVATE_PREDEFINED ||
    t === WAVE_ACTION_TYPE.TRIGGER_PREDEFINED ||
    t === WAVE_ACTION_TYPE.WITHDRAW_PREDEFINED
  ) {
    return "#f59e0b";
  }
  if (t === WAVE_ACTION_TYPE.PLAY_BGM) return "#14b8a6";
  if (t === WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO) return "#38bdf8";
  return "#64748b";
}

const COMMON_NON_SPAWN_EVENTS: Array<{
  type: number;
  label: string;
  icon: React.ReactNode;
}> = [
  { type: WAVE_ACTION_TYPE.PREVIEW_CURSOR, label: "红线预警", icon: <Bell className="w-3 h-3 text-rose-400" /> },
  { type: WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO, label: "敌人弹窗介绍", icon: <Info className="w-3 h-3 text-sky-400" /> },
  { type: WAVE_ACTION_TYPE.PLAY_BGM, label: "切换 BGM", icon: <Music className="w-3 h-3 text-teal-400" /> },
  { type: WAVE_ACTION_TYPE.ACTIVATE_PREDEFINED, label: "激活预置装置", icon: <Wrench className="w-3 h-3 text-amber-400" /> },
  { type: WAVE_ACTION_TYPE.TRIGGER_PREDEFINED, label: "触发装置技能", icon: <Zap className="w-3 h-3 text-amber-300" /> },
  { type: WAVE_ACTION_TYPE.WITHDRAW_PREDEFINED, label: "撤除预置装置", icon: <Wrench className="w-3 h-3 text-slate-400" /> },
];

const ADVANCED_SCRIPT_EVENTS: Array<{ type: number; label: string }> = [
  { type: WAVE_ACTION_TYPE.BATTLE_EVENTS, label: "关卡事件 (BATTLE_EVENTS)" },
  { type: WAVE_ACTION_TYPE.PLAY_OPERA, label: "演出 (PLAY_OPERA)" },
  { type: WAVE_ACTION_TYPE.STORY, label: "剧情 (STORY)" },
  { type: WAVE_ACTION_TYPE.DIALOG, label: "对话 (DIALOG)" },
  { type: WAVE_ACTION_TYPE.TUTORIAL, label: "教学 (TUTORIAL)" },
  { type: WAVE_ACTION_TYPE.EMPTY, label: "空动作 (EMPTY)" },
];

const EventMenuButton: React.FC<{
  onPick: (actionType: number) => void;
}> = ({ onPick }) => {
  const [open, setOpen] = useState(false);
  const [showAdv, setShowAdv] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          setOpen((v) => !v);
        }}
        className="px-1.5 py-0.5 rounded bg-[#182336] hover:bg-[#22314a] border border-[#2a3952] text-[10px] text-slate-300 hover:text-white inline-flex items-center gap-0.5 cursor-pointer"
      >
        <Plus className="w-3 h-3" />
        <span>事件</span>
        <ChevronDown className="w-2.5 h-2.5 text-slate-400" />
      </button>

      {open && (
        <div
          onClick={(e) => e.stopPropagation()}
          className="absolute right-0 top-full mt-1 z-40 w-44 rounded-lg bg-[#111826] border border-[#2e405e] shadow-2xl py-1 text-[11px]"
        >
          {COMMON_NON_SPAWN_EVENTS.map((ev) => (
            <button
              key={ev.type}
              type="button"
              onClick={() => {
                setOpen(false);
                onPick(ev.type);
              }}
              className="w-full px-2.5 py-1.5 text-left hover:bg-[#1b273d] text-slate-200 flex items-center gap-2 cursor-pointer"
            >
              {ev.icon}
              <span>{ev.label}</span>
            </button>
          ))}
          <div className="my-1 border-t border-[#1e2a3f]" />
          <button
            type="button"
            onClick={() => setShowAdv((v) => !v)}
            className="w-full px-2.5 py-1 text-left text-[10px] text-slate-400 hover:text-slate-200 flex items-center justify-between cursor-pointer"
          >
            <span className="inline-flex items-center gap-1">
              <Film className="w-3 h-3" />
              高级演出 / 脚本
            </span>
            {showAdv ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
          </button>
          {showAdv &&
            ADVANCED_SCRIPT_EVENTS.map((ev) => (
              <button
                key={ev.type}
                type="button"
                onClick={() => {
                  setOpen(false);
                  onPick(ev.type);
                }}
                className="w-full px-3 py-1 text-left hover:bg-[#1b273d] text-[10px] text-slate-300 cursor-pointer"
              >
                {ev.label}
              </button>
            ))}
        </div>
      )}
    </div>
  );
};

interface DropIndicator {
  containerKey: string;
  insertIdx: number;
}

export const BottomWaveDrawer: React.FC = () => {
  const project = useProjectStore((s) => s.project);
  const enemiesCatalog = useCatalogStore((s) => s.enemiesCatalog);
  const showToast = useSessionStore((s) => s.showToast);

  const bottomOpen = useWorkspaceStore((s) => s.bottomOpen);
  const setBottomOpen = useWorkspaceStore((s) => s.setBottomOpen);
  const bottomHeight = useWorkspaceStore((s) => s.bottomHeight);
  const setBottomHeight = useWorkspaceStore((s) => s.setBottomHeight);
  const deckScope = useWorkspaceStore((s) => s.deckScope);
  const setDeckScope = useWorkspaceStore((s) => s.setDeckScope);
  const deckView = useWorkspaceStore((s) => s.deckView);
  const setDeckView = useWorkspaceStore((s) => s.setDeckView);
  const rhythmGroupBy = useWorkspaceStore((s) => s.rhythmGroupBy);
  const setRhythmGroupBy = useWorkspaceStore((s) => s.setRhythmGroupBy);
  const activeWaveScope = useWorkspaceStore((s) => s.activeWaveScope);
  const setActiveWaveScope = useWorkspaceStore((s) => s.setActiveWaveScope);
  const routeFilterInDeck = useWorkspaceStore((s) => s.routeFilterInDeck);
  const setRouteFilterInDeck = useWorkspaceStore((s) => s.setRouteFilterInDeck);

  const selection = useWorkspaceStore((s) => s.selection);
  const setSelection = useWorkspaceStore((s) => s.setSelection);
  const activeRouteIsExtra = useWorkspaceStore((s) => s.activeRouteIsExtra);
  const activeRouteIndex = useWorkspaceStore((s) => s.activeRouteIndex);
  const setActiveRoute = useWorkspaceStore((s) => s.setActiveRoute);
  const setHoveredRoute = useWorkspaceStore((s) => s.setHoveredRoute);
  const setHoveredTrapAlias = useWorkspaceStore((s) => s.setHoveredTrapAlias);
  const pickingRouteFor = useWorkspaceStore((s) => s.pickingRouteFor);
  const setPickingRouteFor = useWorkspaceStore((s) => s.setPickingRouteFor);

  const simPlaying = useWorkspaceStore((s) => s.simPlaying);
  const setSimPlaying = useWorkspaceStore((s) => s.setSimPlaying);
  const simTime = useWorkspaceStore((s) => s.simTime);
  const setSimTime = useWorkspaceStore((s) => s.setSimTime);
  const simSpeed = useWorkspaceStore((s) => s.simSpeed);
  const setSimSpeed = useWorkspaceStore((s) => s.setSimSpeed);
  const showGhosts = useWorkspaceStore((s) => s.showGhosts);
  const setShowGhosts = useWorkspaceStore((s) => s.setShowGhosts);

  const addWave = useProjectStore((s) => s.addWave);
  const removeWave = useProjectStore((s) => s.removeWave);
  const updateWave = useProjectStore((s) => s.updateWave);
  const addFragment = useProjectStore((s) => s.addFragment);
  const removeFragment = useProjectStore((s) => s.removeFragment);
  const updateFragment = useProjectStore((s) => s.updateFragment);
  const insertActionAt = useProjectStore((s) => s.insertActionAt);
  const moveAction = useProjectStore((s) => s.moveAction);
  const updateWaveAction = useProjectStore((s) => s.updateWaveAction);
  const deleteWaveAction = useProjectStore((s) => s.deleteWaveAction);
  const addBranch = useProjectStore((s) => s.addBranch);
  const renameBranch = useProjectStore((s) => s.renameBranch);
  const deleteBranch = useProjectStore((s) => s.deleteBranch);
  const addBranchPhase = useProjectStore((s) => s.addBranchPhase);
  const deleteBranchPhase = useProjectStore((s) => s.deleteBranchPhase);
  const updateBranchPhasePreDelay = useProjectStore((s) => s.updateBranchPhasePreDelay);
  const updateBranchAction = useProjectStore((s) => s.updateBranchAction);
  const deleteBranchAction = useProjectStore((s) => s.deleteBranchAction);

  const [collapsedWaves, setCollapsedWaves] = useState<Record<number, boolean>>({});
  const [collapsedFrags, setCollapsedFrags] = useState<Record<string, boolean>>({});
  const [collapsedBranches, setCollapsedBranches] = useState<Record<string, boolean>>({});
  const [collapsedPhases, setCollapsedPhases] = useState<Record<string, boolean>>({});
  const [dropInd, setDropInd] = useState<DropIndicator | null>(null);
  const [creatingBranch, setCreatingBranch] = useState(false);
  const [newBranchName, setNewBranchName] = useState("");
  const [renamingBranch, setRenamingBranch] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [rhythmPxPerSec, setRhythmPxPerSec] = useState(18);

  const enemyMap = useMemo(() => {
    const m = new Map<string, (typeof enemiesCatalog)[number]>();
    for (const e of enemiesCatalog) m.set(e.id, e);
    return m;
  }, [enemiesCatalog]);

  const branchNames = useMemo(() => Object.keys(project?.branches || {}), [project?.branches]);

  // Director triggers referencing branches
  const branchTriggers = useMemo(() => {
    const map = new Map<string, string[]>();
    for (const rule of project?.director || []) {
      for (const act of rule.do || []) {
        if (act.action === "waves.trigger_branch" && act.branch) {
          const arr = map.get(act.branch) || [];
          arr.push(rule.id);
          map.set(act.branch, arr);
        }
      }
    }
    return map;
  }, [project?.director]);

  const solvedRoutes = useMemo(() => (project ? solveAllProjectRoutes(project) : null), [project]);

  const mainTimeline = useMemo(
    () => (project ? buildWaveTimeline(project) : { bars: [], totalDuration: 20 }),
    [project]
  );

  const activeBranchForSim = useMemo(() => {
    if (activeWaveScope.kind === "branch" && project?.branches?.[activeWaveScope.name]) {
      return activeWaveScope.name;
    }
    return branchNames[0] || null;
  }, [activeWaveScope, project?.branches, branchNames]);

  const branchTimeline = useMemo(() => {
    if (!project || !activeBranchForSim) return { bars: [], totalDuration: 20 };
    return buildBranchTimeline(project, activeBranchForSim);
  }, [project, activeBranchForSim]);

  const simDuration = deckScope === "branches" ? branchTimeline.totalDuration : mainTimeline.totalDuration;

  // Ghost playback loop
  useEffect(() => {
    if (!simPlaying) return;
    let rafId = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = Math.min(0.1, (now - last) / 1000);
      last = now;
      const cur = useWorkspaceStore.getState();
      const next = cur.simTime + dt * cur.simSpeed;
      cur.setSimTime(next >= simDuration ? 0 : next);
      rafId = requestAnimationFrame(tick);
    };
    rafId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafId);
  }, [simPlaying, simDuration]);

  // Rhythm tracks (merged by geometric route or by enemy)
  const rhythmLanes = useMemo(() => {
    const bars = mainTimeline.bars.filter((b) => {
      if (!routeFilterInDeck) return true;
      const isRouteAct =
        b.action.actionType === WAVE_ACTION_TYPE.SPAWN ||
        b.action.actionType === WAVE_ACTION_TYPE.PREVIEW_CURSOR;
      if (!isRouteAct) return false;
      const k = `${b.action.useExtraRoute ? "extra" : "main"}:${b.action.routeIndex}`;
      return k === routeFilterInDeck;
    });

    interface Lane {
      key: string;
      label: string;
      sub: string;
      color: string;
      bars: TimelineBar[];
    }
    const lanes: Lane[] = [];
    const byKey = new Map<string, Lane>();

    const pushToLane = (key: string, label: string, sub: string, color: string, bar: TimelineBar) => {
      let lane = byKey.get(key);
      if (!lane) {
        lane = { key, label, sub, color, bars: [] };
        byKey.set(key, lane);
        lanes.push(lane);
      }
      lane.bars.push(bar);
    };

    for (const bar of bars) {
      const act = bar.action;
      const isSpawn = act.actionType === WAVE_ACTION_TYPE.SPAWN;
      const isRouteAct = isSpawn || act.actionType === WAVE_ACTION_TYPE.PREVIEW_CURSOR;

      if (rhythmGroupBy === "route") {
        if (isRouteAct) {
          const isExtra = Boolean(act.useExtraRoute);
          const solved = isExtra
            ? solvedRoutes?.extra.get(act.routeIndex)
            : solvedRoutes?.main.get(act.routeIndex);
          const rt = isExtra ? project?.extra_routes?.[act.routeIndex] : project?.routes?.[act.routeIndex];
          const sig = routeGeomSignature(solved) || `${isExtra ? "e" : "m"}:${act.routeIndex}`;
          const col = actionColor(act, false);
          const label = isExtra ? `支#${act.routeIndex + 1}` : `主#${act.routeIndex + 1}`;
          const sub = rt
            ? `(${rt.startPosition.row},${rt.startPosition.col})→(${rt.endPosition.row},${rt.endPosition.col})`
            : "";
          pushToLane(`rt:${isExtra ? "e" : "m"}:${sig}`, label, sub, col, bar);
        } else {
          pushToLane("events", "全局 / 装置事件", "非路径动作", "#94a3b8", bar);
        }
      } else {
        if (isSpawn) {
          const info = enemyMap.get(act.key);
          pushToLane(`en:${act.key}`, info?.name || act.key, act.key, "#f43f5e", bar);
        } else {
          pushToLane("events", "演出 / 装置事件", "非出怪动作", "#94a3b8", bar);
        }
      }
    }
    return lanes;
  }, [mainTimeline.bars, rhythmGroupBy, routeFilterInDeck, solvedRoutes, project?.routes, project?.extra_routes, enemyMap]);

  // Wave gate timestamps for Rhythm view dividers
  const waveStarts = useMemo(() => {
    const starts: Array<{ waveIdx: number; sec: number }> = [];
    const seen = new Set<number>();
    for (const b of mainTimeline.bars) {
      if (!seen.has(b.waveIdx)) {
        seen.add(b.waveIdx);
        starts.push({ waveIdx: b.waveIdx, sec: b.waveStartSec });
      }
    }
    return starts;
  }, [mainTimeline.bars]);

  if (!project) return null;

  const waves = project.waves || [];
  const mainRoutes = project.routes || [];
  const extraRoutes = project.extra_routes || [];
  const mainActionTotal = waves.reduce(
    (acc, w) => acc + (w.fragments || []).reduce((fa, f) => fa + (f.actions || []).length, 0),
    0
  );

  const selectedActionRef = selection?.kind === "action" ? selection.ref : null;

  // Vertical top-edge resize drag
  const startResizeDrag = (e: React.MouseEvent) => {
    e.preventDefault();
    const startY = e.clientY;
    const startH = bottomHeight;
    const onMove = (mv: MouseEvent) => {
      setBottomHeight(startH + (startY - mv.clientY));
    };
    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  // Unified drop handler (enemy from catalog OR action move/reorder)
  const handleDropInto = (dst: ActionContainerRef, insertIdx: number) => {
    const payload = getActiveDrag();
    setDropInd(null);
    setActiveDrag(null);
    if (!payload) return;

    if (payload.kind === "enemy") {
      const useExtra = dst.scope === "branch";
      const pool = useExtra ? extraRoutes : mainRoutes;
      const defaultRouteIdx =
        activeRouteIsExtra === useExtra && pool[activeRouteIndex] ? activeRouteIndex : 0;
      const ref = insertActionAt(dst, insertIdx, {
        actionType: WAVE_ACTION_TYPE.SPAWN,
        key: payload.enemyId,
        count: 1,
        interval: 1.0,
        routeIndex: defaultRouteIdx,
        useExtraRoute: useExtra,
        autoPreviewRoute: true,
      });
      if (ref) setSelection({ kind: "action", ref });
      return;
    }

    if (payload.kind === "action") {
      const nextRef = moveAction(payload.ref, dst, insertIdx);
      if (nextRef) {
        setSelection({ kind: "action", ref: nextRef });
      }
    }
  };

  const handleInsertEvent = (dst: ActionContainerRef, actionType: number, existingLen: number) => {
    const useExtra = dst.scope === "branch";
    const defaultKey =
      actionType === WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO
        ? project.enemies?.[0]?.id || enemiesCatalog[0]?.id || ""
        : actionType === WAVE_ACTION_TYPE.ACTIVATE_PREDEFINED ||
          actionType === WAVE_ACTION_TYPE.TRIGGER_PREDEFINED ||
          actionType === WAVE_ACTION_TYPE.WITHDRAW_PREDEFINED
        ? project.traps.find((t) => t.alias)?.alias || ""
        : "";
    const ref = insertActionAt(dst, existingLen, {
      actionType,
      key: defaultKey,
      count: 1,
      interval: 0,
      routeIndex: activeRouteIsExtra === useExtra ? activeRouteIndex : 0,
      useExtraRoute: useExtra,
      autoPreviewRoute: false,
    });
    if (ref) setSelection({ kind: "action", ref });
  };

  const matchesRouteFilter = (act: WaveActionModel, isBranch: boolean): boolean => {
    if (!routeFilterInDeck) return true;
    const isRouteAct =
      act.actionType === WAVE_ACTION_TYPE.SPAWN || act.actionType === WAVE_ACTION_TYPE.PREVIEW_CURSOR;
    if (!isRouteAct) return false;
    const useExtra = isBranch ? true : Boolean(act.useExtraRoute);
    return `${useExtra ? "extra" : "main"}:${act.routeIndex}` === routeFilterInDeck;
  };

  const renderActionRow = (
    act: WaveActionModel,
    ref: ActionSelectionRef,
    container: ActionContainerRef,
    containerKey: string,
    idx: number
  ) => {
    const isBranch = ref.scope === "branch";
    const aType = act.actionType ?? WAVE_ACTION_TYPE.SPAWN;
    const isSpawn = aType === WAVE_ACTION_TYPE.SPAWN;
    const isRouteAct = isSpawn || aType === WAVE_ACTION_TYPE.PREVIEW_CURSOR;
    const isPredefined =
      aType === WAVE_ACTION_TYPE.ACTIVATE_PREDEFINED ||
      aType === WAVE_ACTION_TYPE.TRIGGER_PREDEFINED ||
      aType === WAVE_ACTION_TYPE.WITHDRAW_PREDEFINED;
    const useExtra = isBranch ? true : Boolean(act.useExtraRoute);
    const routePool = useExtra ? extraRoutes : mainRoutes;
    const enemyInfo = isSpawn || aType === WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO ? enemyMap.get(act.key) : undefined;
    const col = actionColor(act, isBranch);

    const selected = sameActionRef(selectedActionRef, ref);
    const pickingThis = sameActionRef(pickingRouteFor, ref);
    const indBefore = dropInd?.containerKey === containerKey && dropInd.insertIdx === idx;
    const indAfter = dropInd?.containerKey === containerKey && dropInd.insertIdx === idx + 1;

    const patch = (p: Partial<WaveActionModel>) => {
      if (ref.scope === "main") {
        updateWaveAction(ref.waveIdx, ref.fragIdx, ref.actIdx, p);
      } else {
        updateBranchAction(ref.branchName, ref.phaseIdx, ref.actIdx, p);
      }
    };

    const remove = () => {
      if (ref.scope === "main") {
        deleteWaveAction(ref.waveIdx, ref.fragIdx, ref.actIdx);
      } else {
        deleteBranchAction(ref.branchName, ref.phaseIdx, ref.actIdx);
      }
      if (selected) setSelection(null);
    };

    const primaryText = isSpawn
      ? enemyInfo?.name || act.key || "未指定敌人"
      : aType === WAVE_ACTION_TYPE.PREVIEW_CURSOR
      ? "红线预警"
      : aType === WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO
      ? `弹窗介绍 · ${enemyInfo?.name || act.key || "未指定"}`
      : aType === WAVE_ACTION_TYPE.PLAY_BGM
      ? `切换 BGM · ${act.key || "未填写"}`
      : isPredefined
      ? `${getWaveActionTypeLabel(aType)} · ${act.key || "未指定装置"}`
      : `${getWaveActionTypeLabel(aType)}${act.key ? ` · ${act.key}` : ""}`;

    return (
      <div
        key={`${containerKey}_${idx}`}
        draggable
        onDragStart={(e) => {
          setActiveDrag({ kind: "action", ref });
          e.dataTransfer.setData("text/plain", primaryText);
          e.dataTransfer.effectAllowed = "move";
        }}
        onDragEnd={() => {
          setActiveDrag(null);
          setDropInd(null);
        }}
        onDragOver={(e) => {
          if (!getActiveDrag()) return;
          e.preventDefault();
          e.stopPropagation();
          const rect = e.currentTarget.getBoundingClientRect();
          const insertIdx = e.clientY < rect.top + rect.height / 2 ? idx : idx + 1;
          setDropInd({ containerKey, insertIdx });
        }}
        onDrop={(e) => {
          e.preventDefault();
          e.stopPropagation();
          const rect = e.currentTarget.getBoundingClientRect();
          const insertIdx = e.clientY < rect.top + rect.height / 2 ? idx : idx + 1;
          handleDropInto(container, insertIdx);
        }}
        onMouseEnter={() => {
          if (isRouteAct) setHoveredRoute({ isExtra: useExtra, index: act.routeIndex });
          if (isPredefined && act.key) setHoveredTrapAlias(act.key);
        }}
        onMouseLeave={() => {
          if (isRouteAct) setHoveredRoute(null);
          if (isPredefined) setHoveredTrapAlias(null);
        }}
        onClick={() => {
          setSelection({ kind: "action", ref });
          if (isRouteAct) setActiveRoute(useExtra, act.routeIndex, false);
        }}
        className={`group relative flex items-center gap-1.5 px-2 py-1 rounded-md border text-[11px] cursor-pointer transition-colors ${
          selected
            ? "bg-sky-500/15 border-sky-400/70"
            : "bg-[#121927] border-[#212d42] hover:border-[#344766]"
        } ${indBefore ? "border-t-2 border-t-sky-400" : ""} ${indAfter ? "border-b-2 border-b-sky-400" : ""}`}
      >
        <GripVertical className="w-3.5 h-3.5 text-slate-600 group-hover:text-slate-400 shrink-0 cursor-grab" />

        {/* Avatar / Type icon */}
        {isSpawn || aType === WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO ? (
          enemyInfo?.icon_url ? (
            <img
              src={enemyInfo.icon_url}
              alt=""
              draggable={false}
              className="w-6 h-6 rounded border border-[#2f3d56] object-cover bg-[#0b0f17] shrink-0"
            />
          ) : (
            <div className="w-6 h-6 rounded border border-[#2f3d56] bg-[#0b0f17] shrink-0 flex items-center justify-center text-[10px] font-semibold text-rose-300">
              {(enemyInfo?.name || "敌").slice(0, 1)}
            </div>
          )
        ) : (
          <div
            className="w-6 h-6 rounded border border-[#2a3852] bg-[#0e1420] shrink-0 flex items-center justify-center"
            style={{ color: col }}
          >
            {aType === WAVE_ACTION_TYPE.PREVIEW_CURSOR ? (
              <Bell className="w-3.5 h-3.5" />
            ) : aType === WAVE_ACTION_TYPE.PLAY_BGM ? (
              <Music className="w-3.5 h-3.5" />
            ) : isPredefined ? (
              <Wrench className="w-3.5 h-3.5" />
            ) : (
              <Film className="w-3.5 h-3.5" />
            )}
          </div>
        )}

        {/* Primary Name */}
        <span className="font-medium text-slate-100 truncate min-w-[78px] max-w-[160px]" title={primaryText}>
          {primaryText}
        </span>

        {/* Inline Delay */}
        <label
          onClick={(e) => e.stopPropagation()}
          title="延迟 (秒)"
          className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-[#0c111b] border border-[#223047] text-[10px] text-slate-400 shrink-0"
        >
          <span>+</span>
          <input
            type="number"
            step={0.5}
            min={0}
            value={act.preDelay}
            onChange={(e) => patch({ preDelay: Math.max(0, Number(e.target.value)) })}
            className="w-10 bg-transparent text-slate-200 font-mono text-right outline-none"
          />
          <span>s</span>
        </label>

        {/* Inline Count & Interval for SPAWN */}
        {isSpawn && (
          <>
            <label
              onClick={(e) => e.stopPropagation()}
              title="数量"
              className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-[#0c111b] border border-[#223047] text-[10px] text-slate-400 shrink-0"
            >
              <span>×</span>
              <input
                type="number"
                step={1}
                min={1}
                value={act.count}
                onChange={(e) => patch({ count: Math.max(1, Math.round(Number(e.target.value))) })}
                className="w-8 bg-transparent text-slate-100 font-mono text-right outline-none"
              />
            </label>
            {act.count > 1 && (
              <label
                onClick={(e) => e.stopPropagation()}
                title="每只间隔 (秒)"
                className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-[#0c111b] border border-[#223047] text-[10px] text-slate-400 shrink-0"
              >
                <span>隔</span>
                <input
                  type="number"
                  step={0.5}
                  min={0}
                  value={act.interval}
                  onChange={(e) => patch({ interval: Math.max(0, Number(e.target.value)) })}
                  className="w-9 bg-transparent text-slate-200 font-mono text-right outline-none"
                />
                <span>s</span>
              </label>
            )}
          </>
        )}

        {/* Route Chip + Pick-from-canvas button */}
        {isRouteAct && (
          <div
            onClick={(e) => e.stopPropagation()}
            className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[#0c111b] border border-[#223047] shrink-0"
          >
            <span className="w-2 h-2 rounded-full shrink-0" style={{ backgroundColor: col }} />
            <select
              value={act.routeIndex}
              onChange={(e) => {
                const nextIdx = Number(e.target.value);
                patch({ routeIndex: nextIdx });
                setActiveRoute(useExtra, nextIdx, false);
              }}
              className="bg-transparent text-[10px] text-slate-200 outline-none cursor-pointer max-w-[76px]"
            >
              {routePool.map((rt, rIdx) =>
                rt ? (
                  <option key={rIdx} value={rIdx} className="bg-[#101724]">
                    {useExtra ? `支#${rIdx + 1}` : `主#${rIdx + 1}`}
                  </option>
                ) : null
              )}
            </select>
            <button
              type="button"
              onClick={() => setPickingRouteFor(pickingThis ? null : ref)}
              title="在画布上点选路线"
              className={`p-0.5 rounded cursor-pointer transition-colors ${
                pickingThis
                  ? "bg-amber-500 text-slate-950"
                  : "text-slate-400 hover:text-sky-300 hover:bg-[#1a2538]"
              }`}
            >
              <Crosshair className="w-3 h-3" />
            </button>
          </div>
        )}

        {/* Restrained non-default badges */}
        <div className="flex items-center gap-1 flex-1 min-w-0 overflow-hidden">
          {isSpawn && act.autoPreviewRoute === false && (
            <span className="px-1 rounded bg-slate-700/60 text-slate-400 text-[9px] shrink-0">无红线</span>
          )}
          {isSpawn && act.autoDisplayEnemyInfo && (
            <span className="px-1 rounded bg-sky-500/20 text-sky-300 text-[9px] shrink-0">弹窗</span>
          )}
          {act.hiddenGroup && (
            <span className="px-1 rounded bg-purple-500/20 text-purple-300 text-[9px] truncate max-w-[84px]">
              组:{act.hiddenGroup}
            </span>
          )}
          {act.dontBlockWave && (
            <span className="px-1 rounded bg-amber-500/20 text-amber-300 text-[9px] shrink-0">不阻塞</span>
          )}
          {act.blockFragment && (
            <span className="px-1 rounded bg-cyan-500/20 text-cyan-300 text-[9px] shrink-0">阻片段</span>
          )}
          {act.notCountInTotal && (
            <span className="px-1 rounded bg-slate-700/60 text-slate-300 text-[9px] shrink-0">不计数</span>
          )}
        </div>

        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            remove();
          }}
          title="删除动作"
          className="p-0.5 text-slate-600 hover:text-rose-400 opacity-0 group-hover:opacity-100 shrink-0 cursor-pointer"
        >
          <Trash2 className="w-3.5 h-3.5" />
        </button>
      </div>
    );
  };

  return (
    <section
      style={bottomOpen ? { height: bottomHeight } : undefined}
      className={`shrink-0 bg-[#0f1520] border-t border-[#243044] flex flex-col select-none ${
        bottomOpen ? "" : "h-[36px]"
      }`}
    >
      {/* Top vertical resize bar */}
      {bottomOpen && (
        <div
          onMouseDown={startResizeDrag}
          title="拖拽调整编排区高度"
          className="h-1.5 -mt-0.5 cursor-ns-resize hover:bg-sky-500/40 transition-colors shrink-0"
        />
      )}

      {/* Header Bar */}
      <div className="h-9 px-2.5 border-b border-[#1d2739] bg-[#111826] flex items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2 min-w-0">
          <button
            type="button"
            onClick={() => setBottomOpen(!bottomOpen)}
            className="p-1 rounded hover:bg-[#1c2638] text-slate-300 cursor-pointer shrink-0"
            title={bottomOpen ? "收起编排台" : "展开编排台"}
          >
            {bottomOpen ? <ChevronDown className="w-4 h-4" /> : <ChevronUp className="w-4 h-4" />}
          </button>

          {/* Scope Tabs: Main Flow | Event / Boss Branches */}
          <div className="flex items-center bg-[#0b1019] border border-[#233044] rounded-md p-0.5 shrink-0">
            <button
              type="button"
              onClick={() => {
                setDeckScope("main");
                setActiveWaveScope({ kind: "main" });
                setBottomOpen(true);
              }}
              className={`px-2 py-0.5 rounded text-[11px] font-medium flex items-center gap-1 cursor-pointer transition-colors ${
                deckScope === "main"
                  ? "bg-sky-600/25 text-sky-200"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <ListTree className="w-3.5 h-3.5" />
              <span>
                主流程 ({waves.length}波 · {mainActionTotal})
              </span>
            </button>
            <button
              type="button"
              onClick={() => {
                setDeckScope("branches");
                if (branchNames.length > 0 && activeWaveScope.kind !== "branch") {
                  setActiveWaveScope({ kind: "branch", name: branchNames[0] });
                }
                setBottomOpen(true);
              }}
              className={`px-2 py-0.5 rounded text-[11px] font-medium flex items-center gap-1 cursor-pointer transition-colors ${
                deckScope === "branches"
                  ? "bg-purple-600/25 text-purple-200"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <GitBranch className="w-3.5 h-3.5" />
              <span>事件 / 分支 ({branchNames.length})</span>
            </button>
          </div>

          {bottomOpen && deckScope === "main" && (
            <button
              type="button"
              onClick={addWave}
              className="px-2 py-0.5 rounded bg-[#182336] hover:bg-[#22314a] border border-[#2a3952] text-[11px] text-slate-200 flex items-center gap-1 cursor-pointer shrink-0"
            >
              <Plus className="w-3 h-3 text-sky-400" />
              <span>波次</span>
            </button>
          )}

          {bottomOpen && deckScope === "branches" && (
            creatingBranch ? (
              <div className="flex items-center gap-1 shrink-0">
                <input
                  autoFocus
                  value={newBranchName}
                  onChange={(e) => setNewBranchName(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      const clean = newBranchName.trim();
                      if (clean && addBranch(clean)) {
                        setActiveWaveScope({ kind: "branch", name: clean });
                        setNewBranchName("");
                        setCreatingBranch(false);
                      } else if (clean) {
                        showToast(`分支「${clean}」已存在`, "warn");
                      }
                    } else if (e.key === "Escape") {
                      setCreatingBranch(false);
                    }
                  }}
                  placeholder="分支名…"
                  className="w-28 px-2 py-0.5 rounded bg-[#0c111b] border border-purple-500/50 text-[11px] text-slate-100 outline-none"
                />
                <button
                  type="button"
                  onClick={() => {
                    const clean = newBranchName.trim();
                    if (clean && addBranch(clean)) {
                      setActiveWaveScope({ kind: "branch", name: clean });
                      setNewBranchName("");
                      setCreatingBranch(false);
                    }
                  }}
                  className="p-0.5 rounded bg-purple-600 text-white cursor-pointer"
                >
                  <Check className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setCreatingBranch(false)}
                  className="p-0.5 rounded text-slate-400 hover:text-white cursor-pointer"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setCreatingBranch(true)}
                className="px-2 py-0.5 rounded bg-purple-600/20 hover:bg-purple-600/35 border border-purple-500/40 text-[11px] text-purple-200 flex items-center gap-1 cursor-pointer shrink-0"
              >
                <Plus className="w-3 h-3" />
                <span>新建分支</span>
              </button>
            )
          )}

          {bottomOpen && routeFilterInDeck && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-sky-500/20 border border-sky-400/40 text-[10px] text-sky-200 shrink-0">
              <span>
                仅看 {routeFilterInDeck.startsWith("extra:") ? "支#" : "主#"}
                {Number(routeFilterInDeck.split(":")[1]) + 1}
              </span>
              <button
                type="button"
                onClick={() => setRouteFilterInDeck(null)}
                className="hover:text-white cursor-pointer"
              >
                <X className="w-3 h-3" />
              </button>
            </span>
          )}
        </div>

        {/* Right Controls: View Switcher + Ghost Sim */}
        <div className="flex items-center gap-2 shrink-0">
          {bottomOpen && deckScope === "main" && (
            <div className="flex items-center bg-[#0b1019] border border-[#233044] rounded-md p-0.5">
              <button
                type="button"
                onClick={() => setDeckView("flow")}
                className={`px-2 py-0.5 rounded text-[11px] cursor-pointer ${
                  deckView === "flow" ? "bg-[#1e2c44] text-sky-200 font-medium" : "text-slate-400 hover:text-slate-200"
                }`}
              >
                编排流
              </button>
              <button
                type="button"
                onClick={() => setDeckView("rhythm")}
                className={`px-2 py-0.5 rounded text-[11px] cursor-pointer ${
                  deckView === "rhythm" ? "bg-[#1e2c44] text-sky-200 font-medium" : "text-slate-400 hover:text-slate-200"
                }`}
              >
                节奏图
              </button>
            </div>
          )}

          {/* Compact Ghost Playback */}
          <div className="flex items-center gap-1 px-1.5 py-0.5 rounded-md bg-[#0b1019] border border-[#233044] text-[11px]">
            <button
              type="button"
              onClick={() => setSimPlaying(!simPlaying)}
              title={simPlaying ? "暂停推演" : "推演出怪走位"}
              className="p-0.5 rounded hover:bg-[#1a2538] text-sky-300 cursor-pointer"
            >
              {simPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
            </button>
            <button
              type="button"
              onClick={() => {
                setSimPlaying(false);
                setSimTime(0);
              }}
              title="归零"
              className="p-0.5 rounded hover:bg-[#1a2538] text-slate-400 hover:text-slate-200 cursor-pointer"
            >
              <RotateCcw className="w-3 h-3" />
            </button>
            <button
              type="button"
              onClick={() => setSimSpeed(simSpeed === 1 ? 2 : simSpeed === 2 ? 4 : 1)}
              className="px-1 rounded text-[10px] font-mono text-slate-300 hover:bg-[#1a2538] cursor-pointer"
              title="推演倍速"
            >
              {simSpeed}×
            </button>
            <button
              type="button"
              onClick={() => setShowGhosts(!showGhosts)}
              title={showGhosts ? "隐藏画布推演虚影" : "显示画布推演虚影"}
              className={`p-0.5 rounded cursor-pointer ${showGhosts ? "text-amber-300" : "text-slate-600"}`}
            >
              <Ghost className="w-3.5 h-3.5" />
            </button>
            <span className="font-mono text-[10px] text-slate-300 tabular-nums px-1">
              {simTime.toFixed(1)}s
            </span>
          </div>
        </div>
      </div>

      {/* Body: Main Flow */}
      {bottomOpen && deckScope === "main" && deckView === "flow" && (
        <div className="flex-1 min-h-0 overflow-y-auto p-2.5 space-y-2">
          {waves.length === 0 ? (
            <div className="p-6 text-center text-xs text-slate-500 border border-dashed border-[#243044] rounded-lg">
              暂无波次，点击上方「+ 波次」添加
            </div>
          ) : (
            waves.map((wave, wi) => {
              const waveCollapsed = Boolean(collapsedWaves[wi]);
              const frags = wave.fragments || [];
              const waveSpawnCount = frags.reduce(
                (acc, f) =>
                  acc +
                  (f.actions || []).reduce(
                    (aa, a) => aa + (a.actionType === WAVE_ACTION_TYPE.SPAWN ? a.count || 1 : 0),
                    0
                  ),
                0
              );
              const waveActCount = frags.reduce((acc, f) => acc + (f.actions || []).length, 0);
              const maxWait = wave.maxTimeWaitingForNextWave ?? -1;
              const gateMode: "clear" | "timed" | "none" =
                maxWait < 0 ? "clear" : maxWait === 0 ? "none" : "timed";

              return (
                <React.Fragment key={wi}>
                  <div className="rounded-lg border border-[#233046] bg-[#111826] overflow-hidden">
                    {/* Wave Header */}
                    <div
                      onClick={() => setCollapsedWaves((p) => ({ ...p, [wi]: !p[wi] }))}
                      onDragOver={(e) => {
                        if (!waveCollapsed || !getActiveDrag()) return;
                        e.preventDefault();
                      }}
                      onDrop={(e) => {
                        if (!waveCollapsed) return;
                        e.preventDefault();
                        const lastFi = Math.max(0, frags.length - 1);
                        const len = frags[lastFi]?.actions?.length || 0;
                        handleDropInto({ scope: "main", waveIdx: wi, fragIdx: lastFi }, len);
                      }}
                      className="px-2.5 py-1.5 bg-[#151e2f] hover:bg-[#192438] flex items-center justify-between gap-2 cursor-pointer"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        {waveCollapsed ? (
                          <ChevronRight className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                        ) : (
                          <ChevronDown className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                        )}
                        <span className="text-xs font-semibold text-sky-300 shrink-0">第 {wi + 1} 波</span>
                        <label
                          onClick={(e) => e.stopPropagation()}
                          className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-[#0c111b] border border-[#223047] text-[10px] text-slate-400"
                          title="本波开始前延迟 (preDelay)"
                        >
                          <span>前摇 +</span>
                          <input
                            type="number"
                            step={0.5}
                            min={0}
                            value={wave.preDelay}
                            onChange={(e) => updateWave(wi, { preDelay: Math.max(0, Number(e.target.value)) })}
                            className="w-9 bg-transparent text-slate-200 font-mono text-right outline-none"
                          />
                          <span>s</span>
                        </label>
                        <span className="text-[10px] text-slate-400 tabular-nums truncate">
                          {frags.length} 片段 · {waveActCount} 动作 · {waveSpawnCount} 敌
                        </span>
                      </div>

                      <div className="flex items-center gap-1 shrink-0" onClick={(e) => e.stopPropagation()}>
                        <button
                          type="button"
                          onClick={() => addFragment(wi)}
                          className="px-1.5 py-0.5 rounded bg-[#1a263b] hover:bg-[#23334e] text-[10px] text-slate-200 flex items-center gap-0.5 cursor-pointer"
                        >
                          <Plus className="w-3 h-3 text-sky-400" />
                          <span>片段</span>
                        </button>
                        {waves.length > 1 && (
                          <button
                            type="button"
                            onClick={() => removeWave(wi)}
                            title="删除波次"
                            className="p-1 text-slate-500 hover:text-rose-400 cursor-pointer"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </div>

                    {/* Fragments */}
                    {!waveCollapsed && (
                      <div className="p-2 space-y-2">
                        {frags.map((frag, fi) => {
                          const fk = `${wi}_${fi}`;
                          const fragCollapsed = Boolean(collapsedFrags[fk]);
                          const actions = frag.actions || [];
                          const container: ActionContainerRef = { scope: "main", waveIdx: wi, fragIdx: fi };
                          const containerKey = `m:${wi}:${fi}`;
                          const visibleIndices = actions
                            .map((a, ai) => ({ a, ai }))
                            .filter(({ a }) => matchesRouteFilter(a, false));

                          return (
                            <div
                              key={fk}
                              className="rounded-md border border-[#1e2a3f] bg-[#0d131f] overflow-hidden"
                              onDragOver={(e) => {
                                if (!getActiveDrag()) return;
                                e.preventDefault();
                                setDropInd({ containerKey, insertIdx: actions.length });
                              }}
                              onDragLeave={(e) => {
                                if (!e.currentTarget.contains(e.relatedTarget as Node)) {
                                  setDropInd((cur) => (cur?.containerKey === containerKey ? null : cur));
                                }
                              }}
                              onDrop={(e) => {
                                e.preventDefault();
                                handleDropInto(container, actions.length);
                              }}
                            >
                              <div
                                onClick={() => setCollapsedFrags((p) => ({ ...p, [fk]: !p[fk] }))}
                                className="px-2 py-1 bg-[#121a2a] flex items-center justify-between gap-2 cursor-pointer"
                              >
                                <div className="flex items-center gap-1.5 min-w-0">
                                  {fragCollapsed ? (
                                    <ChevronRight className="w-3 h-3 text-slate-500 shrink-0" />
                                  ) : (
                                    <ChevronDown className="w-3 h-3 text-slate-500 shrink-0" />
                                  )}
                                  <span className="text-[11px] font-medium text-slate-300 shrink-0">
                                    片段 {fi + 1}
                                  </span>
                                  <label
                                    onClick={(e) => e.stopPropagation()}
                                    className="inline-flex items-center gap-0.5 px-1.5 py-0.2 rounded bg-[#0a0f18] border border-[#202d44] text-[10px] text-slate-400"
                                  >
                                    <span>{fi === 0 ? "开波 +" : "承上 +"}</span>
                                    <input
                                      type="number"
                                      step={0.5}
                                      min={0}
                                      value={frag.preDelay}
                                      onChange={(e) =>
                                        updateFragment(wi, fi, {
                                          preDelay: Math.max(0, Number(e.target.value)),
                                        })
                                      }
                                      className="w-9 bg-transparent text-slate-200 font-mono text-right outline-none"
                                    />
                                    <span>s</span>
                                  </label>
                                  <span className="text-[10px] text-slate-500 tabular-nums">
                                    {actions.length} 项
                                  </span>
                                </div>

                                <div className="flex items-center gap-1 shrink-0">
                                  <EventMenuButton
                                    onPick={(t) => handleInsertEvent(container, t, actions.length)}
                                  />
                                  {frags.length > 1 && (
                                    <button
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        removeFragment(wi, fi);
                                      }}
                                      title="删除片段"
                                      className="p-0.5 text-slate-500 hover:text-rose-400 cursor-pointer"
                                    >
                                      <Trash2 className="w-3 h-3" />
                                    </button>
                                  )}
                                </div>
                              </div>

                              {!fragCollapsed && (
                                <div className="p-1.5 space-y-1">
                                  {visibleIndices.length === 0 ? (
                                    <div
                                      className={`py-2.5 text-center text-[11px] rounded border border-dashed transition-colors ${
                                        dropInd?.containerKey === containerKey
                                          ? "border-sky-400 bg-sky-500/10 text-sky-200"
                                          : "border-[#223047] text-slate-500"
                                      }`}
                                    >
                                      {routeFilterInDeck ? "此筛选路线在本片段无动作" : "将左侧敌人拖到此处出怪"}
                                    </div>
                                  ) : (
                                    visibleIndices.map(({ a, ai }) =>
                                      renderActionRow(
                                        a,
                                        { scope: "main", waveIdx: wi, fragIdx: fi, actIdx: ai },
                                        container,
                                        containerKey,
                                        ai
                                      )
                                    )
                                  )}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {/* Explicit Wave Gate between waves */}
                  {wi < waves.length - 1 && (
                    <div className="flex items-center gap-2 px-2 py-0.5 text-[10px] text-slate-400">
                      <div className="flex-1 h-px bg-[#223047]" />
                      <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[#131c2c] border border-amber-500/35 text-amber-200/90">
                        <span className="font-medium text-amber-300">波次闸门</span>
                        <select
                          value={gateMode}
                          onChange={(e) => {
                            const m = e.target.value as "clear" | "timed" | "none";
                            updateWave(wi, {
                              maxTimeWaitingForNextWave: m === "clear" ? -1 : m === "none" ? 0 : 15,
                            });
                          }}
                          className="bg-transparent text-amber-100 outline-none cursor-pointer"
                        >
                          <option value="clear" className="bg-[#101724]">
                            等本波清场 (-1)
                          </option>
                          <option value="timed" className="bg-[#101724]">
                            清场或限时
                          </option>
                          <option value="none" className="bg-[#101724]">
                            不等清场 (0s)
                          </option>
                        </select>
                        {gateMode === "timed" && (
                          <label className="inline-flex items-center gap-0.5 text-amber-200">
                            <span>≤</span>
                            <input
                              type="number"
                              step={1}
                              min={1}
                              value={maxWait}
                              onChange={(e) =>
                                updateWave(wi, {
                                  maxTimeWaitingForNextWave: Math.max(1, Number(e.target.value)),
                                })
                              }
                              className="w-10 px-1 rounded bg-[#0c111b] border border-amber-500/30 text-right font-mono outline-none"
                            />
                            <span>s</span>
                          </label>
                        )}
                        <label className="inline-flex items-center gap-0.5 text-slate-400 pl-1 border-l border-[#283854]">
                          <span>后摇</span>
                          <input
                            type="number"
                            step={0.5}
                            min={-1}
                            value={wave.postDelay}
                            onChange={(e) => updateWave(wi, { postDelay: Number(e.target.value) })}
                            className="w-9 bg-transparent text-slate-200 font-mono text-right outline-none"
                          />
                          <span>s</span>
                        </label>
                      </div>
                      <div className="flex-1 h-px bg-[#223047]" />
                    </div>
                  )}
                </React.Fragment>
              );
            })
          )}
        </div>
      )}

      {/* Body: Branches Scope */}
      {bottomOpen && deckScope === "branches" && (
        <div className="flex-1 min-h-0 overflow-y-auto p-2.5 space-y-2">
          {branchNames.length === 0 ? (
            <div className="p-6 text-center text-xs text-slate-500 border border-dashed border-[#2a354d] rounded-lg">
              暂无事件 / Boss 分支，点击上方「+ 新建分支」创建
            </div>
          ) : (
            branchNames.map((bn) => {
              const br = project.branches?.[bn];
              const phases = br?.phases || [];
              const brCollapsed = Boolean(collapsedBranches[bn]);
              const triggers = branchTriggers.get(bn) || [];
              const isSimTarget = activeBranchForSim === bn;
              const actCount = phases.reduce((s, p) => s + (p.actions || []).length, 0);

              return (
                <div key={bn} className="rounded-lg border border-purple-500/35 bg-[#121726] overflow-hidden">
                  {/* Branch Header */}
                  <div
                    onClick={() => setCollapsedBranches((p) => ({ ...p, [bn]: !p[bn] }))}
                    className="px-2.5 py-1.5 bg-[#181e33] hover:bg-[#1e2640] flex items-center justify-between gap-2 cursor-pointer"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      {brCollapsed ? (
                        <ChevronRight className="w-3.5 h-3.5 text-purple-300 shrink-0" />
                      ) : (
                        <ChevronDown className="w-3.5 h-3.5 text-purple-300 shrink-0" />
                      )}
                      {renamingBranch === bn ? (
                        <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                          <input
                            autoFocus
                            value={renameDraft}
                            onChange={(e) => setRenameDraft(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                const next = renameDraft.trim();
                                if (next && renameBranch(bn, next)) {
                                  if (activeWaveScope.kind === "branch" && activeWaveScope.name === bn) {
                                    setActiveWaveScope({ kind: "branch", name: next });
                                  }
                                }
                                setRenamingBranch(null);
                              } else if (e.key === "Escape") {
                                setRenamingBranch(null);
                              }
                            }}
                            className="w-32 px-1.5 py-0.5 rounded bg-[#0c111b] border border-purple-400 text-xs text-slate-100 outline-none"
                          />
                          <button
                            type="button"
                            onClick={() => {
                              const next = renameDraft.trim();
                              if (next && renameBranch(bn, next)) {
                                if (activeWaveScope.kind === "branch" && activeWaveScope.name === bn) {
                                  setActiveWaveScope({ kind: "branch", name: next });
                                }
                              }
                              setRenamingBranch(null);
                            }}
                            className="p-0.5 text-emerald-400 cursor-pointer"
                          >
                            <Check className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      ) : (
                        <span className="text-xs font-semibold text-purple-200 font-mono truncate">{bn}</span>
                      )}

                      <span className="text-[10px] text-slate-400 shrink-0">
                        {phases.length} 阶段 · {actCount} 项
                      </span>

                      {triggers.length > 0 && (
                        <span className="px-1.5 py-0.2 rounded bg-amber-500/15 border border-amber-500/35 text-[10px] text-amber-200 truncate max-w-[160px]">
                          触发：{triggers.join(", ")}
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-1 shrink-0" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        onClick={() => setActiveWaveScope({ kind: "branch", name: bn })}
                        className={`px-1.5 py-0.5 rounded text-[10px] cursor-pointer ${
                          isSimTarget
                            ? "bg-purple-500/30 text-purple-100 border border-purple-400/50"
                            : "bg-[#141c2c] text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        {isSimTarget ? "推演中" : "推演"}
                      </button>
                      <button
                        type="button"
                        onClick={() => addBranchPhase(bn, 0)}
                        className="px-1.5 py-0.5 rounded bg-[#1d2740] hover:bg-[#273556] text-[10px] text-slate-200 flex items-center gap-0.5 cursor-pointer"
                      >
                        <Plus className="w-3 h-3 text-purple-300" />
                        <span>阶段</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setRenamingBranch(bn);
                          setRenameDraft(bn);
                        }}
                        title="重命名分支"
                        className="p-1 text-slate-400 hover:text-slate-100 cursor-pointer"
                      >
                        <Edit3 className="w-3 h-3" />
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteBranch(bn)}
                        title="删除分支"
                        className="p-1 text-slate-500 hover:text-rose-400 cursor-pointer"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>

                  {!brCollapsed && (
                    <div className="p-2 space-y-2">
                      {phases.map((ph, pi) => {
                        const pk = `${bn}_${pi}`;
                        const phCollapsed = Boolean(collapsedPhases[pk]);
                        const actions = ph.actions || [];
                        const container: ActionContainerRef = { scope: "branch", branchName: bn, phaseIdx: pi };
                        const containerKey = `b:${bn}:${pi}`;
                        const visibleIndices = actions
                          .map((a, ai) => ({ a, ai }))
                          .filter(({ a }) => matchesRouteFilter(a, true));

                        return (
                          <div
                            key={pk}
                            className="rounded-md border border-[#242c47] bg-[#0e1320] overflow-hidden"
                            onDragOver={(e) => {
                              if (!getActiveDrag()) return;
                              e.preventDefault();
                              setDropInd({ containerKey, insertIdx: actions.length });
                            }}
                            onDragLeave={(e) => {
                              if (!e.currentTarget.contains(e.relatedTarget as Node)) {
                                setDropInd((cur) => (cur?.containerKey === containerKey ? null : cur));
                              }
                            }}
                            onDrop={(e) => {
                              e.preventDefault();
                              handleDropInto(container, actions.length);
                            }}
                          >
                            <div
                              onClick={() => setCollapsedPhases((p) => ({ ...p, [pk]: !p[pk] }))}
                              className="px-2 py-1 bg-[#141b2e] flex items-center justify-between gap-2 cursor-pointer"
                            >
                              <div className="flex items-center gap-1.5">
                                {phCollapsed ? (
                                  <ChevronRight className="w-3 h-3 text-slate-500" />
                                ) : (
                                  <ChevronDown className="w-3 h-3 text-slate-500" />
                                )}
                                <span className="text-[11px] font-medium text-purple-200">阶段 {pi + 1}</span>
                                <label
                                  onClick={(e) => e.stopPropagation()}
                                  className="inline-flex items-center gap-0.5 px-1.5 py-0.2 rounded bg-[#0a0f18] border border-[#202d44] text-[10px] text-slate-400"
                                >
                                  <span>延迟 +</span>
                                  <input
                                    type="number"
                                    step={0.5}
                                    min={0}
                                    value={ph.preDelay}
                                    onChange={(e) =>
                                      updateBranchPhasePreDelay(bn, pi, Math.max(0, Number(e.target.value)))
                                    }
                                    className="w-9 bg-transparent text-slate-200 font-mono text-right outline-none"
                                  />
                                  <span>s</span>
                                </label>
                              </div>

                              <div className="flex items-center gap-1">
                                <EventMenuButton
                                  onPick={(t) => handleInsertEvent(container, t, actions.length)}
                                />
                                {phases.length > 1 && (
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      deleteBranchPhase(bn, pi);
                                    }}
                                    title="删除阶段"
                                    className="p-0.5 text-slate-500 hover:text-rose-400 cursor-pointer"
                                  >
                                    <Trash2 className="w-3 h-3" />
                                  </button>
                                )}
                              </div>
                            </div>

                            {!phCollapsed && (
                              <div className="p-1.5 space-y-1">
                                {visibleIndices.length === 0 ? (
                                  <div
                                    className={`py-2.5 text-center text-[11px] rounded border border-dashed transition-colors ${
                                      dropInd?.containerKey === containerKey
                                        ? "border-purple-400 bg-purple-500/10 text-purple-200"
                                        : "border-[#25304d] text-slate-500"
                                    }`}
                                  >
                                    将左侧敌人拖到此处（自动绑定分支路线）
                                  </div>
                                ) : (
                                  visibleIndices.map(({ a, ai }) =>
                                    renderActionRow(
                                      a,
                                      { scope: "branch", branchName: bn, phaseIdx: pi, actIdx: ai },
                                      container,
                                      containerKey,
                                      ai
                                    )
                                  )
                                )}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}

      {/* Body: Merged-Track Rhythm View (synchronized X+Y scroll) */}
      {bottomOpen && deckScope === "main" && deckView === "rhythm" && (
        <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
          <div className="px-2.5 py-1 border-b border-[#1c2638] bg-[#0d131e] flex items-center justify-between gap-2 text-[11px] shrink-0">
            <div className="flex items-center gap-1">
              <SlidersHorizontal className="w-3 h-3 text-slate-500 mr-0.5" />
              <button
                type="button"
                onClick={() => setRhythmGroupBy("route")}
                className={`px-2 py-0.5 rounded text-[10px] cursor-pointer ${
                  rhythmGroupBy === "route"
                    ? "bg-sky-500/25 text-sky-200 font-medium"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                按路径合轨
              </button>
              <button
                type="button"
                onClick={() => setRhythmGroupBy("enemy")}
                className={`px-2 py-0.5 rounded text-[10px] cursor-pointer ${
                  rhythmGroupBy === "enemy"
                    ? "bg-rose-500/25 text-rose-200 font-medium"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                按敌人合轨
              </button>
              <span className="text-[10px] text-slate-500 ml-2">{rhythmLanes.length} 轨</span>
            </div>
            <div className="flex items-center gap-1 text-[10px] text-slate-400">
              <span>缩放</span>
              {[10, 18, 28].map((px) => (
                <button
                  key={px}
                  type="button"
                  onClick={() => setRhythmPxPerSec(px)}
                  className={`px-1.5 py-0.2 rounded cursor-pointer ${
                    rhythmPxPerSec === px ? "bg-[#22324c] text-sky-200" : "hover:text-slate-200"
                  }`}
                >
                  {px === 10 ? "远" : px === 18 ? "中" : "近"}
                </button>
              ))}
            </div>
          </div>

          <div className="flex-1 min-h-0 overflow-auto relative">
            {rhythmLanes.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-500">暂无时间轴数据</div>
            ) : (
              (() => {
                const laneLabelW = 160;
                const totalW = Math.max(600, Math.ceil(mainTimeline.totalDuration * rhythmPxPerSec) + 40);
                const tickStep = rhythmPxPerSec <= 10 ? 10 : 5;
                const ticks: number[] = [];
                for (let t = 0; t <= mainTimeline.totalDuration; t += tickStep) ticks.push(t);

                return (
                  <div style={{ width: laneLabelW + totalW }} className="relative min-w-full">
                    {/* Sticky Time Ruler */}
                    <div className="sticky top-0 z-20 flex h-6 bg-[#101725] border-b border-[#223047]">
                      <div
                        style={{ width: laneLabelW }}
                        className="sticky left-0 z-30 shrink-0 bg-[#101725] border-r border-[#223047] px-2 flex items-center text-[10px] text-slate-400 font-medium"
                      >
                        {rhythmGroupBy === "route" ? "路径轨道" : "敌人轨道"}
                      </div>
                      <div
                        className="relative flex-1 cursor-pointer"
                        onClick={(e) => {
                          const rect = e.currentTarget.getBoundingClientRect();
                          const sec = Math.max(0, (e.clientX - rect.left) / rhythmPxPerSec);
                          setSimTime(sec);
                        }}
                      >
                        {ticks.map((t) => (
                          <div
                            key={t}
                            style={{ left: t * rhythmPxPerSec }}
                            className="absolute top-0 bottom-0 border-l border-[#23324a] pl-1 text-[9px] font-mono text-slate-500 leading-6 pointer-events-none"
                          >
                            {t}s
                          </div>
                        ))}
                        {waveStarts.map((ws) => (
                          <div
                            key={ws.waveIdx}
                            style={{ left: ws.sec * rhythmPxPerSec }}
                            className="absolute top-0 px-1 bg-amber-500/20 text-amber-300 text-[9px] font-mono leading-5 rounded-b pointer-events-none"
                          >
                            W{ws.waveIdx + 1}
                          </div>
                        ))}
                      </div>
                    </div>

                    {/* Lane Rows */}
                    <div className="relative divide-y divide-[#1a2436]">
                      {rhythmLanes.map((lane) => (
                        <div key={lane.key} className="flex h-9 hover:bg-[#141d2e]/50">
                          <div
                            style={{ width: laneLabelW }}
                            className="sticky left-0 z-10 shrink-0 bg-[#0f1623] border-r border-[#223047] px-2 flex items-center gap-1.5 overflow-hidden"
                          >
                            <span
                              className="w-2 h-2 rounded-full shrink-0"
                              style={{ backgroundColor: lane.color }}
                            />
                            <div className="min-w-0">
                              <div className="text-[11px] font-medium text-slate-200 truncate">
                                {lane.label}
                              </div>
                              {lane.sub && (
                                <div className="text-[9px] text-slate-500 truncate font-mono">{lane.sub}</div>
                              )}
                            </div>
                          </div>

                          <div className="relative flex-1">
                            {/* Grid lines & Wave Gates */}
                            {ticks.map((t) => (
                              <div
                                key={t}
                                style={{ left: t * rhythmPxPerSec }}
                                className="absolute top-0 bottom-0 border-l border-[#182233] pointer-events-none"
                              />
                            ))}
                            {waveStarts
                              .filter((ws) => ws.waveIdx > 0)
                              .map((ws) => (
                                <div
                                  key={ws.waveIdx}
                                  style={{ left: ws.sec * rhythmPxPerSec }}
                                  className="absolute top-0 bottom-0 border-l border-dashed border-amber-400/50 pointer-events-none"
                                />
                              ))}

                            {/* Action Blocks */}
                            {lane.bars.map((bar) => {
                              const ref: ActionSelectionRef = {
                                scope: "main",
                                waveIdx: bar.waveIdx,
                                fragIdx: bar.fragIdx,
                                actIdx: bar.actIdx,
                              };
                              const selected = sameActionRef(selectedActionRef, ref);
                              const left = bar.startSec * rhythmPxPerSec;
                              const width = Math.max(24, (bar.endSec - bar.startSec) * rhythmPxPerSec);
                              const col = actionColor(bar.action, false);
                              const isSpawn = bar.action.actionType === WAVE_ACTION_TYPE.SPAWN;
                              const info = isSpawn ? enemyMap.get(bar.action.key) : undefined;
                              const label = isSpawn
                                ? `${info?.name || bar.action.key}${bar.action.count > 1 ? ` ×${bar.action.count}` : ""}`
                                : getWaveActionTypeLabel(bar.action.actionType);

                              return (
                                <button
                                  key={bar.id}
                                  type="button"
                                  onClick={() => {
                                    setSelection({ kind: "action", ref });
                                    if (
                                      isSpawn ||
                                      bar.action.actionType === WAVE_ACTION_TYPE.PREVIEW_CURSOR
                                    ) {
                                      setActiveRoute(Boolean(bar.action.useExtraRoute), bar.action.routeIndex, false);
                                    }
                                  }}
                                  onMouseEnter={() => {
                                    if (
                                      isSpawn ||
                                      bar.action.actionType === WAVE_ACTION_TYPE.PREVIEW_CURSOR
                                    ) {
                                      setHoveredRoute({
                                        isExtra: Boolean(bar.action.useExtraRoute),
                                        index: bar.action.routeIndex,
                                      });
                                    }
                                  }}
                                  onMouseLeave={() => setHoveredRoute(null)}
                                  style={{
                                    left,
                                    width,
                                    backgroundColor: `${col}33`,
                                    borderColor: selected ? "#38bdf8" : col,
                                  }}
                                  title={`${label} · ${bar.startSec.toFixed(1)}s`}
                                  className={`absolute top-1.5 h-6 px-1.5 rounded border text-[10px] text-slate-100 truncate flex items-center gap-1 cursor-pointer ${
                                    selected ? "ring-1 ring-sky-400 z-10" : "hover:brightness-125"
                                  }`}
                                >
                                  <span className="truncate">{label}</span>
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      ))}

                      {/* Playhead Line */}
                      <div
                        style={{ left: laneLabelW + simTime * rhythmPxPerSec }}
                        className="absolute top-0 bottom-0 w-0.5 bg-sky-400/90 pointer-events-none z-10"
                      />
                    </div>
                  </div>
                );
              })()
            )}
          </div>
        </div>
      )}
    </section>
  );
};
