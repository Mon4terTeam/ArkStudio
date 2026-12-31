import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Dices,
  ExternalLink,
  FolderOpen,
  Layers,
  Loader2,
  LogIn,
  LogOut,
  Map as MapIcon,
  Package,
  Play,
  RefreshCw,
  Search,
  Sliders,
  Square,
  Trash2,
  Users,
  Wifi,
  X,
} from "lucide-react";
import {
  ApiError,
  editorApi,
  type CooperateCatalogResponse,
  type CooperateLobbyRequest,
  type CooperateMemberInfo,
  type CooperateRemoteInspectResponse,
  type CooperateRoomConfig,
  type CooperateRoomCustomOperator,
  type CooperateSquadEntry,
  type CooperateStageItem,
  type CooperateStatusResponse,
  type MountPlanResponse,
  type PackSummaryItem,
  type PackTrustChallenge,
  type RemotePackSummary,
} from "../api/client";
import { findUnsatisfiedEssentialGroups } from "../engine/affixes";
import { usePlatformRouter } from "../shell/router";
import { useCooperateHandoffStore } from "../store/cooperateHandoff";
import { useProjectStore } from "../store/projectStore";
import { useSessionStore } from "../store/sessionStore";
import { useWorkspaceStore } from "../store/workspaceStore";
import type {
  OperatorCatalogEntry,
  OperatorModuleInfo,
  ProfessionInfo,
} from "../types/squad";
import { ExtensionPackPicker, type ConcurrentEpScope } from "./ExtensionPackPicker";
import { OfficialStagePicker } from "./OfficialStagePicker";
import { PackTrustModal } from "./PackTrustModal";

type CoopRole = "host" | "join";
type RightTab = "squad" | "packs";
type StageSource = "official" | "editor" | "project";

const MAX_SQUAD_SIZE = 12;
const INITIAL_OP_VISIBLE = 72;

const REMOTE_ADDR_KEY = "arkstudio.cooperate.remote_addr";
const REMOTE_NICK_KEY = "arkstudio.cooperate.remote_nick";
const HOST_NICK_KEY = "arkstudio.cooperate.host_nick";
const HOST_SQUAD_KEY = "arkstudio.cooperate.host_squad";
const JOIN_SQUAD_KEY = "arkstudio.cooperate.join_squad";

function readStoredSquad(key: string): CooperateSquadEntry[] {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((x): x is CooperateSquadEntry => Boolean(x && typeof x === "object" && typeof x.id === "string" && x.id.trim()))
      .slice(0, MAX_SQUAD_SIZE);
  } catch {
    return [];
  }
}

function writeStoredSquad(key: string, squad: CooperateSquadEntry[]): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(squad));
  } catch {
    /* ignore storage quota/privacy errors */
  }
}

function parseEpScope(raw: unknown): ConcurrentEpScope | null {
  if (typeof raw !== "string") return null;
  const s = raw.trim().toLowerCase();
  if (s === "enemies" || s === "all" || s === "allies" || s === "none") {
    return s;
  }
  return null;
}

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

const PROFESSION_CN_MAP: Record<string, string> = Object.fromEntries(
  DEFAULT_PROFESSIONS.map((p) => [p.id, p.cn])
);

function randomSeed(): number {
  const n = Math.floor(Math.random() * 900000) + 1000;
  return n === 42 ? 1042 : n;
}

function readStorage(key: string, fallback: string): string {
  try {
    return window.localStorage.getItem(key) || fallback;
  } catch {
    return fallback;
  }
}

function writeStorage(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    /* ignore storage quota/privacy errors */
  }
}

interface UnifiedSkill {
  index: number; // 0-based skill_index
  id: string;
  name: string;
}

interface UnifiedOperator {
  id: string;
  name: string;
  appellation?: string;
  profession: string;
  profession_cn: string;
  rarity: number;
  max_evolve: number;
  max_level: number;
  default_skill_index: number;
  skills: UnifiedSkill[];
  modules: OperatorModuleInfo[];
  avatar_url: string;
  is_custom: boolean;
  is_room_custom: boolean;
  pack_id?: string;
  manifest_path?: string | null;
}

function normalizeCatalogOp(entry: OperatorCatalogEntry): UnifiedOperator {
  const skills: UnifiedSkill[] = (entry.skills || []).map((sk, idx) => ({
    index: typeof sk.slot === "number" && sk.slot >= 1 ? sk.slot - 1 : idx,
    id: sk.id || `s${idx + 1}`,
    name: sk.name || `技能 ${idx + 1}`,
  }));
  let defaultSkillIndex = 0;
  if (entry.is_custom && entry.default_skill_slot) {
    defaultSkillIndex = Math.max(0, Math.min(2, entry.default_skill_slot - 1));
  } else if (skills.length > 0) {
    defaultSkillIndex = skills[skills.length - 1].index;
  }
  const caps = entry.elite_caps && entry.elite_caps.length > 0 ? entry.elite_caps : [50, 80, 90];
  const maxEvolve =
    typeof entry.max_evolve === "number" ? Math.max(0, Math.min(2, entry.max_evolve)) : caps.length - 1;
  const maxLevel = entry.max_level ?? caps[Math.min(maxEvolve, caps.length - 1)] ?? 90;
  const prof = (entry.profession || "SPECIAL").toUpperCase();
  return {
    id: entry.id,
    name: entry.name || entry.id,
    appellation: entry.appellation,
    profession: prof,
    profession_cn: entry.profession_cn || PROFESSION_CN_MAP[prof] || prof,
    rarity: entry.rarity ?? 6,
    max_evolve: maxEvolve,
    max_level: maxLevel,
    default_skill_index: defaultSkillIndex,
    skills,
    modules: entry.modules || [],
    avatar_url: entry.icon_url || `/api/operators/avatar/${encodeURIComponent(entry.id)}`,
    is_custom: Boolean(entry.is_custom),
    is_room_custom: false,
    manifest_path: entry.manifest_path ?? null,
  };
}

function normalizeRoomCustomOp(op: CooperateRoomCustomOperator): UnifiedOperator {
  const skills: UnifiedSkill[] = (op.skills || []).map((sk, idx) => ({
    index: typeof sk.index === "number" ? sk.index : idx,
    id: sk.id || `s${idx + 1}`,
    name: sk.name || `技能 ${idx + 1}`,
  }));
  const defaultSkillIndex = skills.length > 0 ? skills[skills.length - 1].index : 0;
  const prof = (op.profession || "SPECIAL").toUpperCase();
  return {
    id: op.id,
    name: op.name || op.id,
    profession: prof,
    profession_cn: PROFESSION_CN_MAP[prof] || prof,
    rarity: op.rarity ?? 6,
    max_evolve: 2,
    max_level: 90,
    default_skill_index: defaultSkillIndex,
    skills,
    modules: [],
    avatar_url: op.avatar_url || `/api/operators/avatar/${encodeURIComponent(op.id)}`,
    is_custom: true,
    is_room_custom: true,
    pack_id: op.pack_id,
    manifest_path: null,
  };
}

function opToSquadEntry(op: UnifiedOperator): CooperateSquadEntry {
  return {
    id: op.id,
    name: op.name,
    skill_index: op.default_skill_index,
    module_id: null,
    module_level: 3,
    phase: op.max_evolve,
    level: op.max_level,
    is_custom: op.is_custom,
    manifest_path: op.manifest_path ?? null,
  };
}

function idsToSquadEntries(
  ids: string[],
  opMap: Map<string, UnifiedOperator>
): CooperateSquadEntry[] {
  const seen = new Set<string>();
  const out: CooperateSquadEntry[] = [];
  for (const rawId of ids || []) {
    const id = String(rawId || "").trim();
    if (!id || seen.has(id)) continue;
    seen.add(id);
    const meta = opMap.get(id);
    if (meta) {
      out.push(opToSquadEntry(meta));
    } else {
      out.push({ id, name: id, skill_index: 2 });
    }
    if (out.length >= MAX_SQUAD_SIZE) break;
  }
  return out;
}

function sideLabel(side: number): string {
  if (side === 1) return "P1 · SIDE_A";
  if (side === 2) return "P2 · SIDE_B";
  return `P${side}`;
}

interface OperatorAvatarProps {
  name: string;
  src?: string | null;
  className?: string;
}

const OperatorAvatar: React.FC<OperatorAvatarProps> = ({
  name,
  src,
  className = "w-9 h-9",
}) => {
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setFailed(false);
  }, [src]);

  if (!src || failed) {
    return (
      <div
        className={`${className} rounded-md flex items-center justify-center bg-[#0c121e] border border-[#24344d] text-slate-300 text-[11px] font-semibold select-none shrink-0`}
      >
        {(name || "?").slice(0, 2)}
      </div>
    );
  }

  return (
    <img
      src={src}
      alt={name}
      loading="lazy"
      onError={() => setFailed(true)}
      className={`${className} rounded-md object-cover object-top bg-[#0c121e] border border-[#24344d] shrink-0`}
    />
  );
};

export const CooperateView: React.FC = () => {
  const showToast = useSessionStore((s) => s.showToast);
  const navigate = usePlatformRouter((s) => s.navigate);
  const openMapProject = usePlatformRouter((s) => s.openMapProject);
  const importOfficialStageInMap = usePlatformRouter((s) => s.importOfficialStageInMap);

  const editorProject = useProjectStore((s) => s.project);
  const editorProjectEpoch = useProjectStore((s) => s.projectEpoch);
  const editorDirty = useProjectStore((s) => s.dirty);
  const setEditorMode = useWorkspaceStore((s) => s.setEditorMode);
  const setActiveLayer = useWorkspaceStore((s) => s.setActiveLayer);
  const setLayer4Tab = useWorkspaceStore((s) => s.setLayer4Tab);
  const pendingHandoff = useCooperateHandoffStore((s) => s.pending);
  const consumeHandoff = useCooperateHandoffStore((s) => s.consumeHandoff);

  const [catalog, setCatalog] = useState<CooperateCatalogResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Mode & right column tab
  const [role, setRole] = useState<CoopRole>("host");
  const [rightTab, setRightTab] = useState<RightTab>("squad");

  // Stage & map config (host)
  const [stageSource, setStageSource] = useState<StageSource>("official");
  const [stageId, setStageId] = useState<string>("");
  const [selectedStageMeta, setSelectedStageMeta] = useState<CooperateStageItem | null>(null);
  const [projectName, setProjectName] = useState<string>("");
  const [challenge, setChallenge] = useState<boolean>(false);
  const [epRules, setEpRules] = useState<Record<string, unknown> | null>(null);
  const [concurrentEpScope, setConcurrentEpScope] = useState<ConcurrentEpScope>("enemies");

  // Co-op rules
  const [seed, setSeed] = useState<number>(() => randomSeed());
  const [sharedCost, setSharedCost] = useState<boolean>(true);
  const [sharedDeployLimit, setSharedDeployLimit] = useState<boolean>(false);
  const [characterLimitText, setCharacterLimitText] = useState<string>("");

  // Host networking
  const [hostNickName, setHostNickName] = useState<string>(() => readStorage(HOST_NICK_KEY, "房主"));
  const [showNetworkAdvanced, setShowNetworkAdvanced] = useState<boolean>(false);
  const [httpPort, setHttpPort] = useState<number>(19201);
  const [tcpPort, setTcpPort] = useState<number>(19200);
  const [advertiseHost, setAdvertiseHost] = useState<string>("");

  // Remote join state
  const [remoteAddress, setRemoteAddress] = useState<string>(() => readStorage(REMOTE_ADDR_KEY, ""));
  const [joinNickName, setJoinNickName] = useState<string>(() => readStorage(REMOTE_NICK_KEY, "队友"));
  const [joinReady, setJoinReady] = useState<boolean>(true);
  const [remoteInspect, setRemoteInspect] = useState<CooperateRemoteInspectResponse | null>(null);
  const [remoteInspecting, setRemoteInspecting] = useState<boolean>(false);
  const [remoteInspectError, setRemoteInspectError] = useState<string | null>(null);

  // Security trust modal
  const [packTrustChallenge, setPackTrustChallenge] = useState<PackTrustChallenge | null>(null);
  const dismissedTrustFpRef = useRef<string>("");

  // Squads (host P1 / join P2 — default empty, remembers last squad in localStorage)
  const [hostSquad, setHostSquad] = useState<CooperateSquadEntry[]>(() =>
    readStoredSquad(HOST_SQUAD_KEY)
  );
  const [joinSquad, setJoinSquad] = useState<CooperateSquadEntry[]>(() =>
    readStoredSquad(JOIN_SQUAD_KEY)
  );
  const squadInitRef = useRef<boolean>(true);

  // Operator catalog
  const [officialOps, setOfficialOps] = useState<OperatorCatalogEntry[]>([]);
  const [customOps, setCustomOps] = useState<OperatorCatalogEntry[]>([]);
  const [professions, setProfessions] = useState<ProfessionInfo[]>(DEFAULT_PROFESSIONS);
  const [opsLoading, setOpsLoading] = useState<boolean>(true);
  const [opSearch, setOpSearch] = useState<string>("");
  const [opProfession, setOpProfession] = useState<string>("ALL");
  const [opCustomOnly, setOpCustomOnly] = useState<boolean>(false);
  const [opVisibleLimit, setOpVisibleLimit] = useState<number>(INITIAL_OP_VISIBLE);

  // Packs (`ark-pack-v1`)
  const [availablePacks, setAvailablePacks] = useState<PackSummaryItem[]>([]);
  const [selectedPackIds, setSelectedPackIds] = useState<string[]>([]);
  const [packMountPlan, setPackMountPlan] = useState<MountPlanResponse | null>(null);
  const [packsRefreshing, setPacksRefreshing] = useState<boolean>(false);

  // Runtime status & actions
  const [status, setStatus] = useState<CooperateStatusResponse | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  // Hydration & sync guards
  const hydratedPhaseRef = useRef<"none" | "lobby" | "remote_lobby">("none");
  const prevHostSyncKeyRef = useRef<string>("");

  const isSessionLocked = Boolean(
    status?.running || status?.phase === "lobby" || status?.phase === "remote_lobby"
  );
  const isJoinRole = role === "join";

  // Effective remote room config (from live status or last inspect)
  const effectiveRemoteConfig: CooperateRoomConfig | null = useMemo(() => {
    if (!isJoinRole) return null;
    return status?.remote?.room_config ?? remoteInspect?.room_config ?? null;
  }, [isJoinRole, status?.remote?.room_config, remoteInspect?.room_config]);

  const effectiveRoomCustomOps: CooperateRoomCustomOperator[] = useMemo(() => {
    const out: CooperateRoomCustomOperator[] = [];
    const seen = new Set<string>();
    const sources = [
      status?.remote?.room_config?.room_custom_operators,
      remoteInspect?.room_custom_operators,
      remoteInspect?.room_config?.room_custom_operators,
      status?.room_config?.room_custom_operators,
    ];
    for (const list of sources) {
      if (!Array.isArray(list)) continue;
      for (const op of list) {
        if (!op?.id || seen.has(op.id)) continue;
        seen.add(op.id);
        out.push(op);
      }
    }
    return out;
  }, [status?.remote?.room_config?.room_custom_operators, status?.room_config?.room_custom_operators, remoteInspect]);

  const hasRemoteRoom = Boolean(
    status?.phase === "remote_lobby" || status?.running || remoteInspect
  );

  const roomCustomOpIdSet = useMemo(
    () => new Set(effectiveRoomCustomOps.map((op) => op.id)),
    [effectiveRoomCustomOps]
  );

  // Unified operator list:
  //   - Host: local custom + official
  //   - Guest: ONLY Host's room_custom_operators + official (never mix Guest's unshared local custom ops)
  const unifiedOperators: UnifiedOperator[] = useMemo(() => {
    const byId = new Map<string, UnifiedOperator>();
    if (isJoinRole) {
      for (const rop of effectiveRoomCustomOps) {
        const norm = normalizeRoomCustomOp(rop);
        byId.set(norm.id, norm);
      }
    } else {
      for (const op of customOps) {
        if (!byId.has(op.id)) {
          byId.set(op.id, normalizeCatalogOp(op));
        }
      }
    }
    for (const op of officialOps) {
      if (!byId.has(op.id)) {
        byId.set(op.id, normalizeCatalogOp(op));
      }
    }
    return Array.from(byId.values());
  }, [isJoinRole, effectiveRoomCustomOps, customOps, officialOps]);

  const opById = useMemo(() => {
    const m = new Map<string, UnifiedOperator>();
    for (const op of unifiedOperators) {
      m.set(op.id, op);
    }
    return m;
  }, [unifiedOperators]);

  const enrichSquadWithCatalog = useCallback(
    (entries: CooperateSquadEntry[]): CooperateSquadEntry[] =>
      entries.map((entry) => {
        const meta = opById.get(entry.id);
        if (!meta) return entry;
        return {
          ...entry,
          name: entry.name && entry.name !== entry.id ? entry.name : meta.name,
          skill_index:
            typeof entry.skill_index === "number" ? entry.skill_index : meta.default_skill_index,
          phase: typeof entry.phase === "number" ? entry.phase : meta.max_evolve,
          level: typeof entry.level === "number" ? entry.level : meta.max_level,
          is_custom: entry.is_custom ?? meta.is_custom,
          manifest_path: entry.manifest_path ?? meta.manifest_path ?? null,
        };
      }),
    [opById]
  );

  const stageSourceRef = useRef<StageSource>(stageSource);
  stageSourceRef.current = stageSource;

  const hydrateFromStatus = useCallback((st: CooperateStatusResponse) => {
    if (st.phase === "lobby" && st.lobby) {
      if (hydratedPhaseRef.current !== "lobby") {
        hydratedPhaseRef.current = "lobby";
        prevHostSyncKeyRef.current = "";
        setRole("host");
        const rc = st.room_config;
        if (rc) {
          const liveEditor = useProjectStore.getState().project;
          if (
            rc.stage_source === "project" &&
            stageSourceRef.current === "editor" &&
            liveEditor &&
            rc.project_name === liveEditor.name
          ) {
            setStageSource("editor");
          } else {
            setStageSource(rc.stage_source || "official");
          }
          if (rc.stage_id) setStageId(rc.stage_id);
          if (rc.stage_id && (rc.stage_code || rc.stage_name)) {
            setSelectedStageMeta({
              stage_id: rc.stage_id,
              code: rc.stage_code || rc.stage_id,
              name: rc.stage_name || rc.stage_id,
              level_id: "",
            });
          }
          if (rc.project_name) setProjectName(rc.project_name);
          setChallenge(Boolean(rc.challenge));
          if (typeof rc.seed === "number") setSeed(rc.seed);
          setSharedCost(Boolean(rc.shared_cost));
          setSharedDeployLimit(Boolean(rc.shared_deploy_limit));
          setCharacterLimitText(
            rc.character_limit !== null && rc.character_limit !== undefined
              ? String(rc.character_limit)
              : ""
          );
          const rcExt = rc as CooperateRoomConfig & {
            explicit_pack_ids?: string[];
            ep_rules?: Record<string, unknown> | null;
          };
          if (Array.isArray(rcExt.explicit_pack_ids)) {
            setSelectedPackIds(rcExt.explicit_pack_ids);
          } else if (Array.isArray(rc.pack_ids)) {
            setSelectedPackIds(rc.pack_ids.filter((id) => !id.startsWith("unit.")));
          }
          if (rcExt.ep_rules && typeof rcExt.ep_rules === "object") {
            const hydratedScope = parseEpScope(
              rcExt.ep_rules.scope ?? rcExt.ep_rules.concurrent_ep_scope
            );
            if (hydratedScope) setConcurrentEpScope(hydratedScope);
          }
        }
        const hostMember = (st.lobby.members || []).find((m) => m.is_host);
        if (hostMember) {
          if (hostMember.nick_name) setHostNickName(hostMember.nick_name);
          if (Array.isArray(hostMember.operators) && hostMember.operators.length > 0) {
            setHostSquad(hostMember.operators);
            squadInitRef.current = true;
          }
        }
      }
      return;
    }

    if (st.phase === "remote_lobby" && st.remote) {
      if (hydratedPhaseRef.current !== "remote_lobby") {
        hydratedPhaseRef.current = "remote_lobby";
        setRole("join");
        if (st.remote.room_address) setRemoteAddress(st.remote.room_address);
        if (st.remote.nick_name) setJoinNickName(st.remote.nick_name);
        const me = (st.remote.members || []).find((m) => m.uid === st.remote?.uid);
        if (me) {
          setJoinReady(Boolean(me.ready));
          if (Array.isArray(me.operators) && me.operators.length > 0) {
            setJoinSquad(me.operators);
          }
        }
      }
      return;
    }

    if (st.running && (st.role === "host" || st.role === "join")) {
      setRole(st.role);
      return;
    }

    if (!st.running && st.phase === "idle") {
      hydratedPhaseRef.current = "none";
      prevHostSyncKeyRef.current = "";
    }
  }, []);

  const pollStatus = useCallback(async () => {
    try {
      const st = await editorApi.fetchCooperateStatus();
      hydrateFromStatus(st);
      setStatus(st);
    } catch {
      /* ignore transient poll failures */
    }
  }, [hydrateFromStatus]);

  const loadBootstrap = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    setOpsLoading(true);
    try {
      const [catRes, opRes, stRes] = await Promise.allSettled([
        editorApi.fetchCooperateCatalog(),
        editorApi.fetchOperators(),
        editorApi.fetchCooperateStatus(),
      ]);

      if (catRes.status !== "fulfilled") {
        throw catRes.reason instanceof Error
          ? catRes.reason
          : new Error("双人协作目录加载失败");
      }
      const cat = catRes.value;
      setCatalog(cat);
      setAvailablePacks(cat.packs || []);
      if (cat.default_http_port) setHttpPort(cat.default_http_port);
      if (cat.default_tcp_port) setTcpPort(cat.default_tcp_port);
      if (cat.lan_ip) setAdvertiseHost((prev) => prev || cat.lan_ip);

      if (cat.projects && cat.projects.length > 0) {
        setProjectName((prev) => prev || cat.projects[0].name);
      }

      const tempOpMap = new Map<string, UnifiedOperator>();
      if (opRes.status === "fulfilled") {
        const off = opRes.value.official || [];
        const cus = opRes.value.custom || [];
        setOfficialOps(off);
        setCustomOps(cus);
        if (opRes.value.professions && opRes.value.professions.length > 0) {
          setProfessions(opRes.value.professions);
        }
        for (const o of [...cus, ...off]) {
          tempOpMap.set(o.id, normalizeCatalogOp(o));
        }
      }

      if (!squadInitRef.current) {
        squadInitRef.current = true;
        setHostSquad((prev) =>
          prev.length > 0 ? prev : idsToSquadEntries(cat.default_p1_operators || [], tempOpMap)
        );
      }
      setJoinSquad((prev) =>
        prev.length > 0 ? prev : idsToSquadEntries(cat.default_p2_operators || [], tempOpMap)
      );

      if (stRes.status === "fulfilled") {
        hydrateFromStatus(stRes.value);
        setStatus(stRes.value);
      }
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
      setOpsLoading(false);
    }
  }, [hydrateFromStatus]);

  useEffect(() => {
    void loadBootstrap();
  }, [loadBootstrap]);

  // Consume PlayPrepView -> CooperateView handoff (preserves live editor map, difficulty, squad, packs & EP rules)
  useEffect(() => {
    if (!pendingHandoff) return;
    const handoff = consumeHandoff();
    if (!handoff) return;
    if (status?.running) {
      showToast("当前已有运行中的联机对局，请先停止后再载入新配置", "warn");
      return;
    }
    setRole("host");
    setStageSource("editor");
    setChallenge(Boolean(handoff.challenge));
    setSelectedPackIds(handoff.packIds || []);
    const handoffEp = handoff.epRules ?? null;
    if (handoffEp) {
      const parsedScope = parseEpScope(handoffEp.scope ?? handoffEp.concurrent_ep_scope);
      if (parsedScope) setConcurrentEpScope(parsedScope);
      const { concurrent_ep_scope: _legacyScope, ...restEp } = handoffEp;
      setEpRules(Object.keys(restEp).length > 0 ? restEp : null);
    } else {
      setEpRules(null);
    }
    if (handoff.squad.length > 0) {
      squadInitRef.current = true;
      setHostSquad(handoff.squad);
    }
    const parts: string[] = [`地图「${handoff.projectName}」`];
    if (handoff.squad.length > 0) parts.push(`${handoff.squad.length} 名干员`);
    if (handoff.packIds.length > 0) parts.push(`${handoff.packIds.length} 个扩展包`);
    if (handoff.challenge) parts.push("突袭");
    showToast(`已从出战整备载入：${parts.join(" · ")}`, "ok");
  }, [pendingHandoff, consumeHandoff, status?.running, showToast]);

  // Persist user's last picked squads in localStorage
  useEffect(() => {
    writeStoredSquad(HOST_SQUAD_KEY, hostSquad);
  }, [hostSquad]);

  useEffect(() => {
    writeStoredSquad(JOIN_SQUAD_KEY, joinSquad);
  }, [joinSquad]);

  // Enrich squad names/defaults once operator catalog finishes loading
  useEffect(() => {
    if (opById.size === 0) return;
    setHostSquad((prev) => enrichSquadWithCatalog(prev));
    setJoinSquad((prev) => enrichSquadWithCatalog(prev));
  }, [opById, enrichSquadWithCatalog]);

  // Poll /api/cooperate/status every 1.5s while running or in lobby/remote_lobby
  const shouldPoll = Boolean(
    status?.running || status?.phase === "lobby" || status?.phase === "remote_lobby"
  );
  useEffect(() => {
    if (!shouldPoll) return;
    const id = window.setInterval(() => {
      void pollStatus();
    }, 1500);
    return () => window.clearInterval(id);
  }, [shouldPoll, pollStatus]);

  // Auto-open security trust modal when mid-lobby pack_trust_pending arrives
  const pendingTrust = status?.remote?.pack_trust_pending ?? null;
  useEffect(() => {
    if (!pendingTrust || !pendingTrust.pack_fingerprint) {
      dismissedTrustFpRef.current = "";
      return;
    }
    if (dismissedTrustFpRef.current === pendingTrust.pack_fingerprint) return;
    setPackTrustChallenge((prev) => {
      if (prev && prev.isMidLobbyChange && prev.packFingerprint === pendingTrust.pack_fingerprint) {
        return prev;
      }
      const rc = status?.remote?.room_config ?? remoteInspect?.room_config;
      return {
        roomAddress: pendingTrust.room_address || status?.remote?.room_address || remoteAddress,
        packFingerprint: pendingTrust.pack_fingerprint,
        packSummaries: pendingTrust.pack_summaries || [],
        isMidLobbyChange: true,
        hasCustomMap: rc?.stage_source === "project" || Boolean(remoteInspect?.has_custom_map),
      };
    });
  }, [pendingTrust, status?.remote?.room_address, status?.remote?.room_config, remoteInspect, remoteAddress]);

  // Implicit pack/manifest requirements from current map & Host squad
  const implicitPackContext = useMemo(() => {
    const mapManifests: string[] = [];
    const mapPackIds: string[] = [];
    const squadManifests: string[] = [];

    const addUnique = (arr: string[], val: string | null | undefined) => {
      const s = String(val || "").trim();
      if (s && !arr.includes(s)) arr.push(s);
    };

    if (stageSource === "editor" && editorProject) {
      for (const mf of editorProject.custom_manifests || []) addUnique(mapManifests, mf);
      const rawProjPacks = (editorProject as unknown as { pack_ids?: string[] }).pack_ids;
      for (const pid of rawProjPacks || []) addUnique(mapPackIds, pid);
    } else if (stageSource === "project" && projectName) {
      const saved = (catalog?.projects || []).find((p) => p.name === projectName);
      if (saved) {
        for (const mf of saved.custom_manifests || []) addUnique(mapManifests, mf);
        for (const pid of saved.pack_ids || []) addUnique(mapPackIds, pid);
      }
    }

    for (const entry of hostSquad) {
      const meta = opById.get(entry.id);
      const isCus = Boolean(entry.is_custom || meta?.is_custom);
      if (!isCus) continue;
      addUnique(squadManifests, entry.manifest_path || meta?.manifest_path);
    }

    const allManifestPaths = Array.from(new Set([...mapManifests, ...squadManifests]));
    const allRootPackIds = Array.from(new Set([...selectedPackIds, ...mapPackIds]));
    return {
      mapManifests,
      mapPackIds,
      squadManifests,
      allManifestPaths,
      allRootPackIds,
    };
  }, [stageSource, editorProject, projectName, catalog?.projects, hostSquad, opById, selectedPackIds]);

  const hostSquadOpIds = useMemo(
    () => hostSquad.map((op) => op.id).filter(Boolean),
    [hostSquad]
  );

  // Include seated guest (P2) operators when Host lobby is open so Host's ExtensionPackPicker
  // reflects mechanic dependencies automatically pulled in by P2's custom operators.
  const seatedGuestOpIds = useMemo(() => {
    if (status?.phase !== "lobby" || !status.lobby?.members) return [];
    const out: string[] = [];
    for (const m of status.lobby.members) {
      if (m.is_host) continue;
      for (const op of m.operators || []) {
        const id = String(op?.id || "").trim();
        if (id && !out.includes(id)) out.push(id);
      }
    }
    return out;
  }, [status?.phase, status?.lobby?.members]);

  const allLobbyOpIds = useMemo(
    () => Array.from(new Set([...hostSquadOpIds, ...seatedGuestOpIds])).sort(),
    [hostSquadOpIds, seatedGuestOpIds]
  );

  // Resolve pack dependencies live across manual selection + map + host & seated guest squads
  const resolvePacksKey = JSON.stringify({
    p: implicitPackContext.allRootPackIds,
    m: implicitPackContext.allManifestPaths,
    o: allLobbyOpIds,
  });
  useEffect(() => {
    if (isJoinRole) return;
    if (
      implicitPackContext.allRootPackIds.length === 0 &&
      implicitPackContext.allManifestPaths.length === 0 &&
      allLobbyOpIds.length === 0
    ) {
      setPackMountPlan(null);
      return;
    }
    let cancelled = false;
    void editorApi
      .resolvePacks({
        mode: "cooperate",
        pack_ids: implicitPackContext.allRootPackIds,
        manifest_paths: implicitPackContext.allManifestPaths,
        operator_ids: allLobbyOpIds,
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resolvePacksKey, isJoinRole]);

  const effectiveEpRules = useMemo<Record<string, unknown> | null>(() => {
    const hasConcurrentEp =
      selectedPackIds.includes("mech.concurrent_ep") ||
      Boolean(packMountPlan?.pack_ids.includes("mech.concurrent_ep"));
    const base: Record<string, unknown> = {};
    if (epRules) {
      for (const [k, v] of Object.entries(epRules)) {
        if (k !== "concurrent_ep_scope") base[k] = v;
      }
    }
    if (hasConcurrentEp) {
      base.scope = concurrentEpScope;
    } else {
      delete base.scope;
    }
    return Object.keys(base).length > 0 ? base : null;
  }, [selectedPackIds, packMountPlan?.pack_ids, epRules, concurrentEpScope]);

  // Editor map affix summary & Crisis Contract essential-fork validation
  const editorAffixSummary = useMemo(() => {
    if (!editorProject) return { enabledCount: 0, riskScore: 0, unsatisfied: [] as ReturnType<typeof findUnsatisfiedEssentialGroups> };
    const affixes = editorProject.affixes || [];
    const optional = affixes.filter((a) => a.scope === "optional");
    const enabledOptional = optional.filter((a) => a.enabled);
    const enabledIds = new Set(enabledOptional.map((a) => a.id));
    const unsatisfied = optional.length > 0 ? findUnsatisfiedEssentialGroups(optional, enabledIds) : [];
    const enabledCount = affixes.filter((a) => a.enabled).length;
    const riskScore = enabledOptional.reduce((acc, a) => acc + (a.score || 0), 0);
    return { enabledCount, riskScore, unsatisfied };
  }, [editorProject]);

  // Helpers
  const parsedCharacterLimit = useMemo<number | null>(() => {
    const trimmed = characterLimitText.trim();
    if (!trimmed) return null;
    const n = parseInt(trimmed, 10);
    if (!Number.isFinite(n) || n <= 0) return null;
    return Math.min(99, n);
  }, [characterLimitText]);

  const copyText = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      showToast(`已复制${label}`, "ok");
    } catch {
      showToast(`复制失败，请手动复制`, "warn");
    }
  };

  const refreshPacks = async () => {
    setPacksRefreshing(true);
    try {
      const res = await editorApi.fetchPacks({ mode: "cooperate" });
      setAvailablePacks(res.packs || []);
      showToast(`已刷新扩展包列表（${(res.packs || []).length} 个）`, "info");
    } catch (e) {
      showToast(`刷新扩展包失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setPacksRefreshing(false);
    }
  };

  const togglePackId = (packId: string) => {
    setSelectedPackIds((prev) =>
      prev.includes(packId) ? prev.filter((id) => id !== packId) : [...prev, packId]
    );
  };

  // Current active squad editor state
  const currentSquad: CooperateSquadEntry[] = role === "join" ? joinSquad : hostSquad;

  const setCurrentSquad = useCallback(
    (updater: (prev: CooperateSquadEntry[]) => CooperateSquadEntry[]) => {
      if (role === "join") {
        setJoinSquad(updater);
      } else {
        setHostSquad(updater);
      }
    },
    [role]
  );

  const currentSquadIdSet = useMemo(
    () => new Set(currentSquad.map((s) => s.id)),
    [currentSquad]
  );

  const toggleOperatorInSquad = (op: UnifiedOperator) => {
    setCurrentSquad((prev) => {
      if (prev.some((s) => s.id === op.id)) {
        return prev.filter((s) => s.id !== op.id);
      }
      if (prev.length >= MAX_SQUAD_SIZE) {
        showToast(`编队人数已达上限（${MAX_SQUAD_SIZE} 人）`, "warn");
        return prev;
      }
      return [...prev, opToSquadEntry(op)];
    });
  };

  const removeOperatorFromSquad = (id: string) => {
    setCurrentSquad((prev) => prev.filter((s) => s.id !== id));
  };

  const updateSquadEntry = (id: string, patch: Partial<CooperateSquadEntry>) => {
    setCurrentSquad((prev) =>
      prev.map((item) => (item.id === id ? { ...item, ...patch } : item))
    );
  };

  const buildHostLobbyPayload = useCallback((): CooperateLobbyRequest => {
    const nick = hostNickName.trim() || "房主";
    const isEditor = stageSource === "editor";
    return {
      stage_source: stageSource,
      stage_id: stageSource === "official" ? stageId : undefined,
      project_name: isEditor
        ? editorProject?.name || null
        : stageSource === "project"
        ? projectName || null
        : null,
      project:
        isEditor && editorProject
          ? (editorProject as unknown as Record<string, unknown>)
          : undefined,
      project_custom_manifests:
        isEditor && editorProject?.custom_manifests?.length
          ? editorProject.custom_manifests
          : undefined,
      ep_rules: effectiveEpRules,
      challenge,
      seed,
      shared_cost: sharedCost,
      shared_deploy_limit: sharedDeployLimit,
      character_limit: parsedCharacterLimit,
      pack_ids: selectedPackIds,
      operators: hostSquad,
      nick_name: nick,
      http_port: httpPort || undefined,
      tcp_port: tcpPort || undefined,
      advertise_host: advertiseHost.trim() || undefined,
    };
  }, [
    hostNickName,
    stageSource,
    stageId,
    projectName,
    editorProject,
    effectiveEpRules,
    challenge,
    seed,
    sharedCost,
    sharedDeployLimit,
    parsedCharacterLimit,
    selectedPackIds,
    hostSquad,
    httpPort,
    tcpPort,
    advertiseHost,
  ]);

  // Debounced auto-sync when Host modifies config or P1 squad while lobby is open
  const hostLobbySyncKey = useMemo(() => {
    if (status?.phase !== "lobby") return "";
    return JSON.stringify({
      stageSource,
      stageId,
      projectName,
      editorProjectEpoch: stageSource === "editor" ? editorProjectEpoch : 0,
      editorProjectName: stageSource === "editor" ? editorProject?.name || "" : "",
      epRules: effectiveEpRules,
      challenge,
      seed,
      sharedCost,
      sharedDeployLimit,
      parsedCharacterLimit,
      selectedPackIds,
      hostSquad,
      hostNickName,
    });
  }, [
    status?.phase,
    stageSource,
    stageId,
    projectName,
    editorProjectEpoch,
    editorProject?.name,
    effectiveEpRules,
    challenge,
    seed,
    sharedCost,
    sharedDeployLimit,
    parsedCharacterLimit,
    selectedPackIds,
    hostSquad,
    hostNickName,
  ]);

  useEffect(() => {
    if (!hostLobbySyncKey || status?.phase !== "lobby") {
      if (status?.phase !== "lobby") prevHostSyncKeyRef.current = "";
      return;
    }
    if (!prevHostSyncKeyRef.current) {
      prevHostSyncKeyRef.current = hostLobbySyncKey;
      return;
    }
    if (prevHostSyncKeyRef.current === hostLobbySyncKey) return;
    prevHostSyncKeyRef.current = hostLobbySyncKey;
    const timer = window.setTimeout(() => {
      void editorApi
        .updateCooperateLobby(buildHostLobbyPayload())
        .then((res) => setStatus(res))
        .catch(() => {
          /* ignore transient sync failures */
        });
    }, 500);
    return () => window.clearTimeout(timer);
  }, [hostLobbySyncKey, status?.phase, buildHostLobbyPayload]);

  // Validate stage/pack preconditions before opening/starting lobby
  const validateBeforeHost = (): boolean => {
    if (stageSource === "official" && !stageId) {
      showToast("请先选择一个官方关卡", "err");
      return false;
    }
    if (stageSource === "editor") {
      if (!editorProject) {
        showToast("当前地图编辑器尚未载入地图，请先打开或导入关卡", "err");
        return false;
      }
      if (editorAffixSummary.unsatisfied.length > 0) {
        showToast(
          `尚有必选合约分支未选择：${editorAffixSummary.unsatisfied.map((g) => g.label).join("、")}`,
          "err"
        );
        return false;
      }
    }
    if (stageSource === "project" && !projectName) {
      showToast("请先选择一个已保存的地图项目", "err");
      return false;
    }
    if (packMountPlan && !packMountPlan.ok) {
      showToast("扩展包存在依赖或冲突错误，请先处理", "err");
      return false;
    }
    return true;
  };

  // Actions
  const handleOpenLobby = async () => {
    if (!validateBeforeHost()) return;
    const nick = hostNickName.trim() || "房主";
    writeStorage(HOST_NICK_KEY, nick);
    setBusyAction("open_lobby");
    try {
      const res = await editorApi.openCooperateLobby(buildHostLobbyPayload());
      hydratedPhaseRef.current = res.phase === "lobby" ? "lobby" : "none";
      prevHostSyncKeyRef.current = "";
      setStatus(res);
      showToast("联机房间已创建，可复制房间地址给队友", "ok");
    } catch (e) {
      showToast(`创建房间失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSyncHostLobby = async () => {
    setBusyAction("sync_host");
    try {
      const res = await editorApi.updateCooperateLobby(buildHostLobbyPayload());
      prevHostSyncKeyRef.current = hostLobbySyncKey;
      setStatus(res);
      showToast("已同步房主配置与编队到房间", "ok");
    } catch (e) {
      showToast(`同步失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleKickMember = async (uid: string) => {
    setBusyAction(`kick_${uid}`);
    try {
      const res = await editorApi.kickCooperateLobbyMember(uid);
      setStatus(res);
      showToast("已移出该成员", "info");
    } catch (e) {
      showToast(`移出失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleStartLobby = async () => {
    if (!validateBeforeHost()) return;
    setBusyAction("start_lobby");
    try {
      const res = await editorApi.startCooperateLobby(buildHostLobbyPayload());
      hydratedPhaseRef.current = "none";
      prevHostSyncKeyRef.current = "";
      setStatus(res);
      showToast("已启动联机作战", "ok");
    } catch (e) {
      showToast(`开局失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleInspectRemote = async () => {
    const addr = remoteAddress.trim();
    if (!addr) {
      showToast("请先输入远程房间地址", "err");
      return;
    }
    writeStorage(REMOTE_ADDR_KEY, addr);
    setRemoteInspecting(true);
    setRemoteInspectError(null);
    try {
      const res = await editorApi.inspectRemoteCooperateRoom(addr);
      setRemoteInspect(res);
      showToast(`已读取房间信息（${res.members.length}/2 人）`, "ok");
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setRemoteInspectError(msg);
      showToast(`查询房间失败：${msg}`, "err");
    } finally {
      setRemoteInspecting(false);
    }
  };

  const openTrustModalFromError = (err: unknown, fallbackAddr: string): boolean => {
    if (
      err instanceof ApiError &&
      (err.errorCode === "PACK_TRUST_REQUIRED" ||
        err.data?.error_code === "PACK_TRUST_REQUIRED")
    ) {
      const data = err.data || {};
      const packs = Array.isArray(data.pack_summaries)
        ? (data.pack_summaries as RemotePackSummary[])
        : remoteInspect?.pack_summaries || [];
      const fingerprint =
        typeof data.pack_fingerprint === "string"
          ? data.pack_fingerprint
          : remoteInspect?.pack_fingerprint || "";
      const addr =
        typeof data.room_address === "string" && data.room_address
          ? data.room_address
          : remoteInspect?.room_address || fallbackAddr;
      const hasCustomMap =
        Boolean(data.has_custom_map) ||
        Boolean(remoteInspect?.has_custom_map) ||
        remoteInspect?.room_config?.stage_source === "project";
      setPackTrustChallenge({
        roomAddress: addr,
        packFingerprint: fingerprint,
        packSummaries: packs,
        isMidLobbyChange: false,
        hasCustomMap,
      });
      return true;
    }
    return false;
  };

  const executeJoinRemote = async (
    addr: string,
    nick: string,
    trustRemotePacks: boolean,
    trustedFingerprint: string
  ) => {
    setBusyAction("join_remote");
    setRemoteInspectError(null);
    try {
      const res = await editorApi.joinRemoteCooperateRoom({
        address: addr,
        nick_name: nick,
        operators: joinSquad,
        ready: joinReady,
        trust_remote_packs: trustRemotePacks,
        trusted_pack_fingerprint: trustedFingerprint || undefined,
      });
      hydratedPhaseRef.current = res.phase === "remote_lobby" ? "remote_lobby" : "none";
      setStatus(res);
      showToast(res.running ? "已加入并启动联机作战" : "已加入远程房间", "ok");
    } catch (e) {
      if (openTrustModalFromError(e, addr)) {
        return;
      }
      const msg = e instanceof Error ? e.message : String(e);
      setRemoteInspectError(msg);
      showToast(`加入房间失败：${msg}`, "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleJoinRemote = async () => {
    const addr = remoteAddress.trim();
    if (!addr) {
      showToast("请先输入远程房间地址", "err");
      return;
    }
    const nick = joinNickName.trim() || "队友";
    writeStorage(REMOTE_ADDR_KEY, addr);
    writeStorage(REMOTE_NICK_KEY, nick);

    setBusyAction("join_remote");
    setRemoteInspectError(null);
    try {
      const insp = await editorApi.inspectRemoteCooperateRoom(addr);
      setRemoteInspect(insp);
      if (insp.requires_pack_trust) {
        setPackTrustChallenge({
          roomAddress: insp.room_address || addr,
          packFingerprint: insp.pack_fingerprint || "",
          packSummaries: insp.pack_summaries || [],
          isMidLobbyChange: false,
          hasCustomMap:
            Boolean(insp.has_custom_map) || insp.room_config?.stage_source === "project",
        });
        setBusyAction(null);
        return;
      }
      setBusyAction(null);
      await executeJoinRemote(addr, nick, false, "");
    } catch (e) {
      if (openTrustModalFromError(e, addr)) {
        setBusyAction(null);
        return;
      }
      const msg = e instanceof Error ? e.message : String(e);
      setRemoteInspectError(msg);
      showToast(`连接房间失败：${msg}`, "err");
      setBusyAction(null);
    }
  };

  const handleConfirmPackTrust = async () => {
    if (!packTrustChallenge) return;
    const challenge = packTrustChallenge;
    setPackTrustChallenge(null);
    dismissedTrustFpRef.current = "";
    if (!challenge.isMidLobbyChange) {
      const addr = remoteAddress.trim();
      const nick = joinNickName.trim() || "队友";
      await executeJoinRemote(addr, nick, true, challenge.packFingerprint);
      return;
    }
    setBusyAction("confirm_packs");
    try {
      const res = await editorApi.confirmRemoteCooperatePacks({
        trusted_pack_fingerprint: challenge.packFingerprint,
      });
      setStatus(res);
      showToast("已确认信任并同步扩展包", "ok");
    } catch (e) {
      showToast(`确认扩展包失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleCancelPackTrust = () => {
    if (packTrustChallenge?.isMidLobbyChange && packTrustChallenge.packFingerprint) {
      dismissedTrustFpRef.current = packTrustChallenge.packFingerprint;
    }
    setPackTrustChallenge(null);
  };

  const handleUpdateRemote = async (overrideReady?: boolean) => {
    const nextReady = overrideReady !== undefined ? overrideReady : joinReady;
    const nick = joinNickName.trim() || "队友";
    writeStorage(REMOTE_NICK_KEY, nick);
    setBusyAction("update_remote");
    try {
      const res = await editorApi.updateRemoteCooperate({
        nick_name: nick,
        operators: joinSquad,
        ready: nextReady,
      });
      setStatus(res);
      showToast("已同步编队与就绪状态", "ok");
    } catch (e) {
      showToast(`同步失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleLeaveRemote = async () => {
    setBusyAction("leave_remote");
    try {
      const res = await editorApi.leaveRemoteCooperateRoom();
      hydratedPhaseRef.current = "none";
      dismissedTrustFpRef.current = "";
      setPackTrustChallenge(null);
      setStatus(res);
      showToast("已离开远程房间", "info");
    } catch (e) {
      showToast(`离开房间失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleStop = async () => {
    setBusyAction("stop");
    try {
      const wasLobby = status?.phase === "lobby";
      const res = await editorApi.stopCooperate();
      hydratedPhaseRef.current = "none";
      prevHostSyncKeyRef.current = "";
      setStatus(res);
      showToast(wasLobby ? "已关闭联机房间" : "已停止双人协作对局", "info");
    } catch (e) {
      showToast(`停止失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setBusyAction(null);
    }
  };

  // Derived data for rendering
  const selectedProject = useMemo(
    () => (catalog?.projects || []).find((p) => p.name === projectName) || null,
    [catalog?.projects, projectName]
  );

  const visibleMountedPackCount = useMemo(() => {
    const unitIds = new Set<string>(packMountPlan?.implicit_unit_pack_ids ?? []);
    for (const pk of availablePacks) {
      if (pk.kind === "unit") unitIds.add(pk.id);
    }
    for (const pk of packMountPlan?.packs ?? []) {
      if (pk.kind === "unit") unitIds.add(pk.id);
    }
    const ids = new Set<string>(selectedPackIds);
    for (const id of packMountPlan?.pack_ids ?? []) {
      if (!unitIds.has(id) && !id.startsWith("unit.")) {
        ids.add(id);
      }
    }
    return ids.size;
  }, [availablePacks, packMountPlan, selectedPackIds]);

  const filteredOperators = useMemo(() => {
    const q = opSearch.trim().toLowerCase();
    return unifiedOperators.filter((op) => {
      if (opCustomOnly && !op.is_custom) return false;
      if (opProfession !== "ALL" && op.profession !== opProfession) return false;
      if (!q) return true;
      return (
        op.name.toLowerCase().includes(q) ||
        op.id.toLowerCase().includes(q) ||
        (op.appellation || "").toLowerCase().includes(q)
      );
    });
  }, [unifiedOperators, opCustomOnly, opProfession, opSearch]);

  const visibleOperators = useMemo(
    () => filteredOperators.slice(0, opVisibleLimit),
    [filteredOperators, opVisibleLimit]
  );

  const renderMemberPreview = (m: CooperateMemberInfo, canKick: boolean, myUid?: string) => {
    const ops = m.operators || [];
    return (
      <div
        key={m.uid}
        className={`p-2.5 rounded-lg border space-y-1.5 ${
          myUid && m.uid === myUid
            ? "bg-emerald-950/30 border-emerald-500/45"
            : "bg-[#0a1220] border-[#22344f]"
        }`}
      >
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 min-w-0">
            <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-cyan-500/15 border border-cyan-500/35 text-cyan-200 shrink-0">
              {sideLabel(m.side)}
            </span>
            <span className="text-xs font-semibold text-slate-100 truncate">{m.nick_name}</span>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            {m.is_host && (
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-200">
                房主
              </span>
            )}
            {myUid && m.uid === myUid && !m.is_host && (
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-200">
                我
              </span>
            )}
            <span
              className={`text-[10px] px-1.5 py-0.5 rounded ${
                !m.online
                  ? "bg-slate-800 text-slate-400"
                  : m.ready
                    ? "bg-emerald-500/20 text-emerald-300"
                    : "bg-amber-500/20 text-amber-200"
              }`}
            >
              {!m.online ? "离线" : m.ready ? "已就绪" : "准备中"}
            </span>
            {canKick && !m.is_host && (
              <button
                type="button"
                title="移出队友"
                disabled={busyAction !== null}
                onClick={() => void handleKickMember(m.uid)}
                className="p-1 rounded hover:bg-rose-500/20 text-slate-400 hover:text-rose-300 cursor-pointer disabled:opacity-45"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1 text-[10px]">
          <span className="text-slate-500">编队 ({ops.length})：</span>
          {ops.length === 0 ? (
            <span className="text-slate-500">未选择干员</span>
          ) : (
            <>
              {ops.slice(0, 6).map((op) => {
                const name = op.name || opById.get(op.id)?.name || op.id;
                return (
                  <span
                    key={op.id}
                    className="px-1.5 py-0.5 rounded bg-[#131d2f] border border-[#24344e] text-slate-200"
                  >
                    {name}
                    {typeof op.skill_index === "number" ? ` S${op.skill_index + 1}` : ""}
                  </span>
                );
              })}
              {ops.length > 6 && (
                <span className="text-slate-400">+{ops.length - 6}</span>
              )}
            </>
          )}
        </div>
      </div>
    );
  };

  if (loading) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center gap-3 bg-[#0c1018] text-slate-300">
        <Loader2 className="w-7 h-7 animate-spin text-cyan-400" />
        <span className="text-sm">正在加载双人协作配置…</span>
      </div>
    );
  }

  if (loadError || !catalog) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center gap-3 bg-[#0c1018] text-rose-300 p-6">
        <div className="text-sm font-medium">双人协作目录加载失败：{loadError || "未知错误"}</div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadBootstrap()}
            className="px-3 py-1.5 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-100 text-xs cursor-pointer"
          >
            重试
          </button>
          <button
            type="button"
            onClick={() => navigate("setup")}
            className="px-3 py-1.5 rounded-md bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-semibold cursor-pointer"
          >
            前往环境配置
          </button>
        </div>
      </div>
    );
  }

  const hostJoinAddress = status?.lobby?.join_address || status?.lobby?.http_url || "";
  const lobbyMembers = status?.lobby?.members || [];
  const remoteMembers = status?.remote?.members || remoteInspect?.members || [];
  const server = status?.server || null;
  const checksTotal = server?.checks_total ?? 0;
  const checksMatched = server?.checks_matched ?? 0;
  const checksMismatched = server?.checks_mismatched ?? 0;
  const playerEntries = Object.entries(status?.players || {});
  const totalMountedPacks = visibleMountedPackCount;

  return (
    <div className="flex-1 overflow-y-auto bg-[#0c1018] text-slate-200 p-5">
      <div className="max-w-7xl mx-auto space-y-5">
        {/* Top Header & Primary Action Bar */}
        <div className="flex flex-wrap items-center justify-between gap-4 pb-4 border-b border-[#1f2b3e]">
          <div className="flex items-center gap-2.5">
            <Users className="w-5 h-5 text-cyan-400" />
            <h1 className="text-lg font-semibold text-slate-100">双人协作</h1>
            <span className="px-2 py-0.5 rounded bg-cyan-500/15 border border-cyan-500/35 text-cyan-200 text-[11px]">
              {status?.running
                ? "联机运行中"
                : status?.phase === "lobby"
                  ? "房间等待中"
                  : status?.phase === "remote_lobby"
                    ? "已加入房间"
                    : role === "host"
                      ? "创建联机房间"
                      : "加入远程房间"}
            </span>
          </div>

          <div className="flex items-center gap-2">
            {status?.phase === "lobby" && status.lobby ? (
              <>
                <button
                  type="button"
                  onClick={() => void handleStartLobby()}
                  disabled={busyAction !== null}
                  className="h-9 px-5 rounded-md bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-slate-950 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                >
                  {busyAction === "start_lobby" ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <Play className="w-3.5 h-3.5" />
                  )}
                  <span>开始联机作战（{lobbyMembers.length}/2）</span>
                </button>
                <button
                  type="button"
                  onClick={() => void handleStop()}
                  disabled={busyAction !== null}
                  className="h-9 px-3.5 rounded-md bg-rose-600/90 hover:bg-rose-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                >
                  {busyAction === "stop" ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <Square className="w-3.5 h-3.5" />
                  )}
                  <span>关闭房间</span>
                </button>
              </>
            ) : status?.phase === "remote_lobby" && status.remote ? (
              <button
                type="button"
                onClick={() => void handleLeaveRemote()}
                disabled={busyAction !== null}
                className="h-9 px-4 rounded-md bg-rose-600/90 hover:bg-rose-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
              >
                {busyAction === "leave_remote" ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <LogOut className="w-3.5 h-3.5" />
                )}
                <span>离开房间</span>
              </button>
            ) : status?.running ? (
              <button
                type="button"
                onClick={() => void handleStop()}
                disabled={busyAction !== null}
                className="h-9 px-4 rounded-md bg-rose-600 hover:bg-rose-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
              >
                {busyAction === "stop" ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Square className="w-3.5 h-3.5" />
                )}
                <span>停止对局</span>
              </button>
            ) : role === "join" ? (
              <button
                type="button"
                onClick={() => void handleJoinRemote()}
                disabled={busyAction !== null || !remoteAddress.trim()}
                className="h-9 px-5 rounded-md bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-slate-950 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
              >
                {busyAction === "join_remote" ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <LogIn className="w-3.5 h-3.5" />
                )}
                <span>加入房间</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void handleOpenLobby()}
                disabled={busyAction !== null}
                className="h-9 px-5 rounded-md bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
              >
                {busyAction === "open_lobby" ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Wifi className="w-3.5 h-3.5" />
                )}
                <span>创建联机房间</span>
              </button>
            )}
          </div>
        </div>

        {/* Main 2-column layout */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
          {/* LEFT COLUMN: Mode switcher, Live status, Stage, Rules, Lobby / Join */}
          <div className="lg:col-span-5 space-y-4">
            {/* 2-mode segmented switcher */}
            <div className="p-2 rounded-xl bg-[#111826] border border-[#233044]">
              <div className="grid grid-cols-2 gap-1.5">
                <button
                  type="button"
                  disabled={isSessionLocked}
                  onClick={() => setRole("host")}
                  className={`h-8 px-2.5 rounded-lg text-xs font-medium flex items-center justify-center gap-1.5 cursor-pointer transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${
                    role === "host"
                      ? "bg-sky-500/20 border border-sky-400/60 text-sky-200"
                      : "bg-[#0c121e] border border-[#223047] text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <Wifi className="w-3.5 h-3.5 shrink-0" />
                  <span>创建联机房间</span>
                </button>
                <button
                  type="button"
                  disabled={isSessionLocked}
                  onClick={() => setRole("join")}
                  className={`h-8 px-2.5 rounded-lg text-xs font-medium flex items-center justify-center gap-1.5 cursor-pointer transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${
                    role === "join"
                      ? "bg-emerald-500/20 border border-emerald-400/60 text-emerald-200"
                      : "bg-[#0c121e] border border-[#223047] text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <LogIn className="w-3.5 h-3.5 shrink-0" />
                  <span>加入远程房间</span>
                </button>
              </div>
            </div>

            {/* Global error banner */}
            {(status?.error || status?.remote?.last_error) && (
              <div className="p-3 rounded-xl bg-rose-950/45 border border-rose-500/45 text-xs text-rose-200 flex items-start gap-2">
                <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
                <span>{status?.error || status?.remote?.last_error}</span>
              </div>
            )}

            {/* LIVE RUNNING TELEMETRY PANEL */}
            {status?.running && (
              <section className="p-4 rounded-xl bg-[#0e1b29] border border-emerald-500/45 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-semibold text-emerald-300">
                    <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                    <span>实机运行状态</span>
                    {server?.stage_id && (
                      <span className="text-[11px] font-mono text-slate-300 font-normal">
                        {server.stage_id}
                      </span>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() => void pollStatus()}
                    className="h-6 px-2 rounded bg-slate-800 hover:bg-slate-700 text-[11px] text-slate-200 flex items-center gap-1 cursor-pointer"
                  >
                    <RefreshCw className="w-3 h-3" />
                    <span>刷新</span>
                  </button>
                </div>

                {checksMismatched > 0 && (
                  <div className="p-2.5 rounded-lg bg-rose-950/60 border border-rose-500/60 text-xs text-rose-200 flex items-center gap-2">
                    <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
                    <span className="font-semibold">
                      检测到帧同步校验失步（不匹配 {checksMismatched} / {checksTotal}）
                    </span>
                  </div>
                )}

                <div className="grid grid-cols-3 gap-2 text-xs">
                  <div className="p-2.5 rounded-lg bg-[#09121e] border border-[#1f3049]">
                    <div className="text-[10px] text-slate-400">逻辑步数</div>
                    <div className="font-mono font-semibold text-cyan-200 mt-0.5">
                      {server?.step_index ?? 0}
                    </div>
                  </div>
                  <div
                    className={`p-2.5 rounded-lg border ${
                      checksMismatched > 0
                        ? "bg-rose-950/45 border-rose-500/55"
                        : "bg-[#09121e] border-[#1f3049]"
                    }`}
                  >
                    <div className="text-[10px] text-slate-400">帧同步校验</div>
                    <div
                      className={`font-mono font-semibold mt-0.5 ${
                        checksMismatched > 0 ? "text-rose-300" : "text-emerald-300"
                      }`}
                    >
                      {checksMatched} / {checksTotal}
                    </div>
                  </div>
                  <div className="p-2.5 rounded-lg bg-[#09121e] border border-[#1f3049]">
                    <div className="text-[10px] text-slate-400">同步操作数</div>
                    <div className="font-mono font-semibold text-amber-200 mt-0.5">
                      {server?.total_ops_relayed ?? 0}
                    </div>
                  </div>
                </div>

                {playerEntries.length > 0 && (
                  <div className="space-y-1.5">
                    <div className="text-[10px] text-slate-400">客户端状态</div>
                    <div className="flex flex-wrap gap-1.5">
                      {playerEntries.map(([key, info]) => (
                        <span
                          key={key}
                          className={`px-2 py-0.5 rounded text-[11px] font-mono border flex items-center gap-1.5 ${
                            info?.alive
                              ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-200"
                              : "bg-slate-800/80 border-slate-700 text-slate-400"
                          }`}
                        >
                          <span
                            className={`w-1.5 h-1.5 rounded-full ${
                              info?.alive ? "bg-emerald-400" : "bg-slate-500"
                            }`}
                          />
                          <span>
                            {info?.slot || key} · {info?.alive ? "运行中" : "已退出"}
                          </span>
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                <div className="pt-1 flex items-center justify-between gap-2">
                  <span className="text-[11px] text-slate-400 font-mono truncate">
                    {server?.address || status?.lobby?.tcp_address || ""}
                  </span>
                  <button
                    type="button"
                    disabled={busyAction !== null}
                    onClick={() => void handleStop()}
                    className="h-8 px-3.5 rounded-md bg-rose-600 hover:bg-rose-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer shrink-0"
                  >
                    {busyAction === "stop" ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <Square className="w-3.5 h-3.5" />
                    )}
                    <span>停止对局</span>
                  </button>
                </div>
              </section>
            )}

            {/* HOST OPEN LOBBY CARD */}
            {role === "host" && status?.phase === "lobby" && status.lobby && (
              <section className="p-4 rounded-xl bg-[#0e1a2b] border border-sky-500/45 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-semibold text-sky-300">
                    <span className="w-2 h-2 rounded-full bg-sky-400 animate-pulse" />
                    <span>联机大厅 · {lobbyMembers.length} / 2 人</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => void pollStatus()}
                    className="h-6 px-2 rounded bg-slate-800 hover:bg-slate-700 text-[11px] text-slate-200 flex items-center gap-1 cursor-pointer"
                  >
                    <RefreshCw className="w-3 h-3" />
                    <span>刷新</span>
                  </button>
                </div>

                {hostJoinAddress && (
                  <div className="px-3 py-2 rounded-lg bg-[#080e19] border border-sky-500/35 flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-[10px] text-slate-400">房间地址（发给队友加入）</div>
                      <div className="font-mono text-xs font-bold text-sky-200 select-all truncate">
                        {hostJoinAddress}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => void copyText(hostJoinAddress, "房间地址")}
                      className="h-7 px-2.5 rounded bg-sky-500/20 hover:bg-sky-500/30 border border-sky-400/50 text-xs text-sky-100 font-medium flex items-center gap-1 cursor-pointer shrink-0"
                    >
                      <Copy className="w-3 h-3" />
                      <span>复制</span>
                    </button>
                  </div>
                )}

                <div className="space-y-2">
                  {lobbyMembers.map((m) => renderMemberPreview(m, true))}
                  {lobbyMembers.length < 2 && (
                    <div className="p-2.5 rounded-lg bg-[#09101b] border border-dashed border-[#24344e] text-[11px] text-slate-400 text-center">
                      等待 P2 队友通过房间地址加入…
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <button
                    type="button"
                    disabled={busyAction !== null}
                    onClick={() => void handleSyncHostLobby()}
                    className="h-8 px-3 rounded-md bg-[#162235] hover:bg-[#1e2d45] border border-[#2c4060] text-slate-100 text-xs font-medium cursor-pointer disabled:opacity-50"
                  >
                    {busyAction === "sync_host" ? "同步中…" : "同步配置到房间"}
                  </button>
                  <button
                    type="button"
                    disabled={busyAction !== null}
                    onClick={() => void handleStartLobby()}
                    className="h-8 px-4 rounded-md bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-slate-950 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                  >
                    <Play className="w-3.5 h-3.5" />
                    <span>开始联机作战</span>
                  </button>
                  <button
                    type="button"
                    disabled={busyAction !== null}
                    onClick={() => void handleStop()}
                    className="h-8 px-3 rounded-md bg-rose-600/85 hover:bg-rose-500 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                  >
                    关闭房间
                  </button>
                </div>
              </section>
            )}

            {/* HOST CONFIG SECTIONS */}
            {!isJoinRole ? (
              <>
                {/* Stage / Map Editor / Saved Project Selection */}
                <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                      <MapIcon className="w-3.5 h-3.5 text-cyan-400" />
                      <span>关卡选择</span>
                    </div>
                    <div className="flex items-center bg-[#0a0f18] border border-[#243249] rounded-md p-0.5 text-[11px]">
                      <button
                        type="button"
                        disabled={Boolean(status?.running)}
                        onClick={() => setStageSource("official")}
                        className={`px-2 py-0.5 rounded cursor-pointer transition-colors disabled:opacity-50 ${
                          stageSource === "official"
                            ? "bg-cyan-500/25 text-cyan-100 font-medium"
                            : "text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        官方关卡
                      </button>
                      <button
                        type="button"
                        disabled={Boolean(status?.running)}
                        onClick={() => setStageSource("editor")}
                        className={`px-2 py-0.5 rounded cursor-pointer transition-colors disabled:opacity-50 inline-flex items-center gap-1 ${
                          stageSource === "editor"
                            ? "bg-emerald-500/25 text-emerald-100 font-medium"
                            : "text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        {editorProject && (
                          <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 shrink-0" />
                        )}
                        <span>当前编辑器</span>
                      </button>
                      <button
                        type="button"
                        disabled={Boolean(status?.running)}
                        onClick={() => setStageSource("project")}
                        className={`px-2 py-0.5 rounded cursor-pointer transition-colors disabled:opacity-50 ${
                          stageSource === "project"
                            ? "bg-sky-500/25 text-sky-100 font-medium"
                            : "text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        已保存项目
                      </button>
                    </div>
                  </div>

                  {stageSource === "official" ? (
                    <div className="space-y-2.5 text-xs">
                      <OfficialStagePicker
                        value={stageId}
                        onChange={(st) => {
                          setStageId(st.stage_id);
                          setSelectedStageMeta({
                            stage_id: st.stage_id,
                            code: st.code,
                            name: st.name,
                            level_id: "",
                            zone_name: st.activity_name,
                          });
                        }}
                        disabled={Boolean(status?.running)}
                        defaultOpen={!stageId}
                        maxListHeightClass="max-h-52"
                        placeholder="按分类或关键词选择官方关卡…"
                        onError={(msg) => showToast(`官方关卡列表加载失败：${msg}`, "err")}
                      />

                      {/* Selected stage actions & Challenge toggle */}
                      <div className="p-2.5 rounded-lg bg-[#0b111c] border border-[#22324b] flex flex-wrap items-center justify-between gap-2">
                        <div className="min-w-0">
                          <div className="text-[10px] text-slate-400">当前已选关卡</div>
                          <div className="text-xs font-semibold text-slate-100 truncate">
                            {selectedStageMeta
                              ? `${selectedStageMeta.code} · ${selectedStageMeta.name}`
                              : stageId || "尚未选择"}
                          </div>
                          {stageId && (
                            <div className="text-[10px] font-mono text-slate-500 truncate">
                              {stageId}
                            </div>
                          )}
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          {stageId && (
                            <button
                              type="button"
                              onClick={() => importOfficialStageInMap(stageId)}
                              title="导入到地图编辑器查看地形、加危机合约词条或微调波次，再一键回到此处联机"
                              className="h-7 px-2 rounded bg-[#142033] hover:bg-[#1c2c45] border border-[#2a3f5f] text-[11px] text-sky-200 inline-flex items-center gap-1 cursor-pointer"
                            >
                              <ExternalLink className="w-3 h-3" />
                              <span>在编辑器中微调</span>
                            </button>
                          )}
                          <label className="h-7 flex items-center gap-1.5 text-xs cursor-pointer select-none px-2 rounded bg-[#121c2e] border border-[#273854]">
                            <input
                              type="checkbox"
                              checked={challenge}
                              onChange={(e) => setChallenge(e.target.checked)}
                              className="accent-rose-500"
                            />
                            <span className={challenge ? "text-rose-300 font-semibold" : "text-slate-300"}>
                              突袭
                            </span>
                          </label>
                        </div>
                      </div>
                    </div>
                  ) : stageSource === "editor" ? (
                    <div className="space-y-2.5 text-xs">
                      {!editorProject ? (
                        <div className="p-3 rounded-lg bg-[#0b111c] border border-dashed border-[#24344e] text-[11px] text-slate-400 flex items-center justify-between gap-2">
                          <span>地图编辑器尚未载入地图，可先打开项目或导入官方关卡</span>
                          <button
                            type="button"
                            onClick={() => {
                              setEditorMode("edit");
                              navigate("map");
                            }}
                            className="px-2.5 py-1 rounded bg-sky-600 hover:bg-sky-500 text-white text-[11px] font-medium cursor-pointer shrink-0"
                          >
                            前往地图编辑器
                          </button>
                        </div>
                      ) : (
                        <>
                          <div className="p-2.5 rounded-lg bg-[#0b111c] border border-emerald-500/35 space-y-2 text-[11px]">
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-semibold text-slate-100 flex items-center gap-1.5 min-w-0">
                                <Layers className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                                <span className="truncate">{editorProject.name || "未命名地图"}</span>
                                {editorDirty && (
                                  <span className="px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-400/40 text-amber-200 text-[10px] shrink-0">
                                    含未保存修改
                                  </span>
                                )}
                              </span>
                              <span className="font-mono text-slate-400 shrink-0 tabular-nums">
                                {editorProject.width}×{editorProject.height}
                              </span>
                            </div>

                            <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                              {editorAffixSummary.enabledCount > 0 && (
                                <span className="px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-500/35 text-amber-200">
                                  已启用词条 ×{editorAffixSummary.enabledCount}
                                  {editorAffixSummary.riskScore > 0
                                    ? ` · 危机等级 ${editorAffixSummary.riskScore}`
                                    : ""}
                                </span>
                              )}
                              {(editorProject.custom_manifests?.length ?? 0) > 0 && (
                                <span className="px-1.5 py-0.5 rounded bg-cyan-500/15 border border-cyan-500/35 text-cyan-200">
                                  项目自制包 ×{editorProject.custom_manifests!.length}
                                </span>
                              )}
                              <span className="text-slate-500">
                                实时使用编辑器当前画布与词条状态（无需先保存文件）
                              </span>
                            </div>

                            {editorAffixSummary.unsatisfied.length > 0 && (
                              <div className="p-2 rounded bg-amber-950/60 border border-amber-500/45 text-amber-100 flex items-center justify-between gap-2">
                                <span className="truncate">
                                  尚有必选合约分支未选：
                                  {editorAffixSummary.unsatisfied.map((g) => g.label).join("、")}
                                </span>
                                <button
                                  type="button"
                                  onClick={() => {
                                    setActiveLayer(4);
                                    setLayer4Tab("active");
                                    setEditorMode("edit");
                                    navigate("map");
                                  }}
                                  className="px-2 py-0.5 rounded bg-amber-500/25 hover:bg-amber-500/35 border border-amber-400/50 text-amber-100 text-[10px] shrink-0 cursor-pointer"
                                >
                                  去 ④ 词条层
                                </button>
                              </div>
                            )}

                            <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
                              <div className="flex items-center gap-1.5">
                                <button
                                  type="button"
                                  onClick={() => {
                                    setEditorMode("edit");
                                    navigate("map");
                                  }}
                                  className="h-7 px-2 rounded bg-[#142033] hover:bg-[#1c2c45] border border-[#2a3f5f] text-[11px] text-slate-200 inline-flex items-center gap-1 cursor-pointer"
                                >
                                  <ExternalLink className="w-3 h-3 text-sky-400" />
                                  <span>返回地图编辑</span>
                                </button>
                                <button
                                  type="button"
                                  onClick={() => {
                                    setEditorMode("play");
                                    navigate("map");
                                  }}
                                  className="h-7 px-2 rounded bg-[#142033] hover:bg-[#1c2c45] border border-[#2a3f5f] text-[11px] text-slate-200 cursor-pointer"
                                >
                                  返回出战整备
                                </button>
                              </div>
                              <label className="h-7 flex items-center gap-1.5 text-xs cursor-pointer select-none px-2 rounded bg-[#121c2e] border border-[#273854]">
                                <input
                                  type="checkbox"
                                  checked={challenge}
                                  onChange={(e) => setChallenge(e.target.checked)}
                                  className="accent-rose-500"
                                />
                                <span className={challenge ? "text-rose-300 font-semibold" : "text-slate-300"}>
                                  突袭
                                </span>
                              </label>
                            </div>
                          </div>
                        </>
                      )}
                    </div>
                  ) : (
                    <div className="space-y-2.5 text-xs">
                      {catalog.projects.length === 0 ? (
                        <div className="p-3 rounded-lg bg-[#0b111c] border border-dashed border-[#24344e] text-[11px] text-slate-400 flex items-center justify-between gap-2">
                          <span>暂无已保存的自定义地图项目</span>
                          <button
                            type="button"
                            onClick={() => {
                              setEditorMode("edit");
                              navigate("map");
                            }}
                            className="px-2.5 py-1 rounded bg-sky-600 hover:bg-sky-500 text-white text-[11px] font-medium cursor-pointer shrink-0"
                          >
                            前往地图工坊
                          </button>
                        </div>
                      ) : (
                        <>
                          <label className="block space-y-1">
                            <span className="text-[11px] text-slate-400">地图工坊已保存项目</span>
                            <select
                              value={projectName}
                              onChange={(e) => setProjectName(e.target.value)}
                              className="w-full h-8 px-2.5 rounded-md bg-[#0b101a] border border-[#2a3952] text-slate-100 text-xs"
                            >
                              {catalog.projects.map((p) => (
                                <option key={p.name} value={p.name}>
                                  {p.name} ({p.width}×{p.height}
                                  {p.theme_name ? ` · ${p.theme_name}` : ""})
                                </option>
                              ))}
                            </select>
                          </label>

                          {selectedProject && (
                            <div className="p-2.5 rounded-lg bg-[#0b111c] border border-[#22324b] space-y-1.5 text-[11px]">
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-medium text-slate-100 flex items-center gap-1.5 truncate">
                                  <FolderOpen className="w-3.5 h-3.5 text-sky-400 shrink-0" />
                                  <span className="truncate">{selectedProject.name}</span>
                                </span>
                                <span className="font-mono text-slate-400 shrink-0">
                                  {selectedProject.width}×{selectedProject.height}
                                </span>
                              </div>
                              <div className="text-slate-400">
                                主题：{selectedProject.theme_name || selectedProject.theme_id}
                              </div>
                              {(selectedProject.stacked_mechanics?.length ?? 0) > 0 && (
                                <div className="flex flex-wrap items-center gap-1 pt-0.5">
                                  <span className="text-[10px] text-slate-500">叠加机制：</span>
                                  {selectedProject.stacked_mechanics!.map((mech) => (
                                    <span
                                      key={mech}
                                      className="px-1.5 py-0.5 rounded bg-sky-500/15 border border-sky-500/35 text-sky-200 text-[10px]"
                                    >
                                      {mech}
                                    </span>
                                  ))}
                                </div>
                              )}
                              <div className="flex items-center justify-between gap-2 pt-1">
                                <button
                                  type="button"
                                  onClick={() => openMapProject(selectedProject.name)}
                                  className="h-7 px-2 rounded bg-[#142033] hover:bg-[#1c2c45] border border-[#2a3f5f] text-[11px] text-sky-200 inline-flex items-center gap-1 cursor-pointer"
                                >
                                  <ExternalLink className="w-3 h-3" />
                                  <span>在编辑器中打开</span>
                                </button>
                                <label className="h-7 flex items-center gap-1.5 text-xs cursor-pointer select-none px-2 rounded bg-[#121c2e] border border-[#273854]">
                                  <input
                                    type="checkbox"
                                    checked={challenge}
                                    onChange={(e) => setChallenge(e.target.checked)}
                                    className="accent-rose-500"
                                  />
                                  <span className={challenge ? "text-rose-300 font-semibold" : "text-slate-300"}>
                                    突袭
                                  </span>
                                </label>
                              </div>
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  )}
                </section>

                {/* Co-op Rules */}
                <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-3">
                  <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                    <Sliders className="w-3.5 h-3.5 text-sky-400" />
                    <span>协作规则</span>
                  </div>

                  <div className="space-y-2.5 text-xs">
                    <div className="grid grid-cols-2 gap-2">
                      <label className="p-2.5 rounded-lg bg-[#0b101a] border border-[#223047] flex items-center gap-2 cursor-pointer select-none">
                        <input
                          type="checkbox"
                          checked={sharedCost}
                          onChange={(e) => setSharedCost(e.target.checked)}
                          className="accent-cyan-500"
                        />
                        <span className="text-slate-200">共享部署费用</span>
                      </label>

                      <label className="p-2.5 rounded-lg bg-[#0b101a] border border-[#223047] flex items-center gap-2 cursor-pointer select-none">
                        <input
                          type="checkbox"
                          checked={sharedDeployLimit}
                          onChange={(e) => setSharedDeployLimit(e.target.checked)}
                          className="accent-cyan-500"
                        />
                        <span className="text-slate-200">共享部署上限</span>
                      </label>
                    </div>

                    <div className="grid grid-cols-2 gap-2.5">
                      <label className="block space-y-1">
                        <span className="text-[11px] text-slate-400">自定义部署人数上限</span>
                        <input
                          type="number"
                          min={1}
                          max={99}
                          value={characterLimitText}
                          onChange={(e) => setCharacterLimitText(e.target.value)}
                          placeholder="默认（按关卡原值）"
                          className="w-full h-8 px-2.5 rounded-md bg-[#0b101a] border border-[#2a3952] text-slate-100 text-xs placeholder:text-slate-500"
                        />
                      </label>

                      <label className="block space-y-1">
                        <span className="text-[11px] text-slate-400">随机种子</span>
                        <div className="flex gap-1.5">
                          <input
                            type="number"
                            value={seed}
                            onChange={(e) => {
                              const n = parseInt(e.target.value, 10);
                              if (Number.isFinite(n)) setSeed(n);
                            }}
                            className="flex-1 min-w-0 h-8 px-2.5 rounded-md bg-[#0b101a] border border-[#2a3952] text-slate-100 font-mono text-xs"
                          />
                          <button
                            type="button"
                            title="重新随机种子"
                            onClick={() => setSeed(randomSeed())}
                            className="h-8 w-8 rounded-md bg-[#162235] hover:bg-[#1f304a] border border-[#2c4060] text-cyan-300 flex items-center justify-center cursor-pointer shrink-0"
                          >
                            <Dices className="w-4 h-4" />
                          </button>
                        </div>
                      </label>
                    </div>
                  </div>
                </section>

                {/* Host Networking Settings */}
                <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-3 text-xs">
                  <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                    <Wifi className="w-3.5 h-3.5 text-sky-400" />
                    <span>房主与联机设置</span>
                  </div>

                  <label className="block space-y-1">
                    <span className="text-[11px] text-slate-400">房主昵称</span>
                    <input
                      type="text"
                      value={hostNickName}
                      onChange={(e) => setHostNickName(e.target.value)}
                      placeholder="房主"
                      className="w-full h-8 px-2.5 rounded-md bg-[#0b101a] border border-[#2a3952] text-slate-100 text-xs"
                    />
                  </label>

                  <div className="pt-1 border-t border-[#1d293d]">
                    <button
                      type="button"
                      onClick={() => setShowNetworkAdvanced((v) => !v)}
                      className="w-full flex items-center justify-between text-[11px] text-slate-400 hover:text-slate-200 cursor-pointer py-1"
                    >
                      <span className="flex items-center gap-1">
                        {showNetworkAdvanced ? (
                          <ChevronDown className="w-3.5 h-3.5" />
                        ) : (
                          <ChevronRight className="w-3.5 h-3.5" />
                        )}
                        <span>端口与公网映射（可选）</span>
                      </span>
                      <span className="font-mono text-[10px] text-slate-500">
                        {advertiseHost || catalog.lan_ip}:{httpPort}
                      </span>
                    </button>

                    {showNetworkAdvanced && (
                      <div className="space-y-2.5 pt-2">
                        <div className="grid grid-cols-2 gap-2">
                          <label className="block space-y-1">
                            <span className="text-[11px] text-slate-400">HTTP 大厅端口</span>
                            <input
                              type="number"
                              min={1024}
                              max={65535}
                              disabled={status?.phase === "lobby" || Boolean(status?.running)}
                              value={httpPort}
                              onChange={(e) =>
                                setHttpPort(parseInt(e.target.value, 10) || 19201)
                              }
                              className="w-full h-8 px-2 rounded bg-[#0b101a] border border-[#2a3952] font-mono text-slate-100 text-xs disabled:opacity-50"
                            />
                          </label>
                          <label className="block space-y-1">
                            <span className="text-[11px] text-slate-400">TCP 帧同步端口</span>
                            <input
                              type="number"
                              min={1024}
                              max={65535}
                              disabled={status?.phase === "lobby" || Boolean(status?.running)}
                              value={tcpPort}
                              onChange={(e) =>
                                setTcpPort(parseInt(e.target.value, 10) || 19200)
                              }
                              className="w-full h-8 px-2 rounded bg-[#0b101a] border border-[#2a3952] font-mono text-slate-100 text-xs disabled:opacity-50"
                            />
                          </label>
                        </div>
                        <label className="block space-y-1">
                          <span className="text-[11px] text-slate-400">
                            广播 / 公网映射地址（默认局域网 IP）
                          </span>
                          <input
                            type="text"
                            disabled={status?.phase === "lobby" || Boolean(status?.running)}
                            value={advertiseHost}
                            onChange={(e) => setAdvertiseHost(e.target.value)}
                            placeholder={catalog.lan_ip || "192.168.x.x"}
                            className="w-full h-8 px-2.5 rounded bg-[#0b101a] border border-[#2a3952] font-mono text-slate-100 text-xs disabled:opacity-50"
                          />
                        </label>
                      </div>
                    )}
                  </div>

                  {status?.phase !== "lobby" && !status?.running && (
                    <button
                      type="button"
                      disabled={busyAction !== null}
                      onClick={() => void handleOpenLobby()}
                      className="w-full h-9 rounded-md bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 text-xs font-bold flex items-center justify-center gap-1.5 cursor-pointer"
                    >
                      {busyAction === "open_lobby" ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <Wifi className="w-3.5 h-3.5" />
                      )}
                      <span>创建联机房间</span>
                    </button>
                  )}
                </section>
              </>
            ) : (
              /* JOIN REMOTE ROOM COLUMN */
              <>
                <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-3 text-xs">
                  <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                    <LogIn className="w-3.5 h-3.5 text-emerald-400" />
                    <span>连接远程房间</span>
                  </div>

                  <label className="block space-y-1">
                    <span className="text-[11px] text-slate-400">远程房间地址</span>
                    <input
                      type="text"
                      value={remoteAddress}
                      disabled={status?.phase === "remote_lobby" || Boolean(status?.running)}
                      onChange={(e) => setRemoteAddress(e.target.value)}
                      onKeyDown={(e) => {
                        if (
                          e.key === "Enter" &&
                          status?.phase !== "remote_lobby" &&
                          !status?.running
                        ) {
                          void handleInspectRemote();
                        }
                      }}
                      placeholder="192.168.x.x:19201 或 https://example.com/room"
                      className="w-full h-8 px-2.5 rounded-md bg-[#0b101a] border border-emerald-500/40 text-slate-100 font-mono text-xs disabled:opacity-55"
                    />
                  </label>

                  <label className="block space-y-1">
                    <span className="text-[11px] text-slate-400">我的昵称</span>
                    <input
                      type="text"
                      value={joinNickName}
                      disabled={Boolean(status?.running)}
                      onChange={(e) => setJoinNickName(e.target.value)}
                      placeholder="队友"
                      className="w-full h-8 px-2.5 rounded-md bg-[#0b101a] border border-[#2a3952] text-slate-100 text-xs disabled:opacity-55"
                    />
                  </label>

                  {remoteInspectError && (
                    <div className="p-2.5 rounded-lg bg-rose-950/45 border border-rose-500/45 text-[11px] text-rose-200">
                      {remoteInspectError}
                    </div>
                  )}

                  {status?.phase !== "remote_lobby" && !status?.running && (
                    <div className="flex items-center gap-2 pt-0.5">
                      <button
                        type="button"
                        disabled={remoteInspecting || !remoteAddress.trim()}
                        onClick={() => void handleInspectRemote()}
                        className="h-9 px-3.5 rounded-md bg-[#162235] hover:bg-[#1e2d45] disabled:opacity-45 border border-[#2c4060] text-slate-100 text-xs font-medium flex items-center gap-1.5 cursor-pointer"
                      >
                        {remoteInspecting ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <RefreshCw className="w-3.5 h-3.5" />
                        )}
                        <span>查询房间</span>
                      </button>
                      <button
                        type="button"
                        disabled={busyAction !== null || !remoteAddress.trim()}
                        onClick={() => void handleJoinRemote()}
                        className="flex-1 h-9 rounded-md bg-emerald-500 hover:bg-emerald-400 disabled:opacity-45 text-slate-950 text-xs font-bold flex items-center justify-center gap-1.5 cursor-pointer"
                      >
                        {busyAction === "join_remote" ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <LogIn className="w-3.5 h-3.5" />
                        )}
                        <span>加入房间</span>
                      </button>
                    </div>
                  )}
                </section>

                {/* Pending mid-lobby pack trust alert */}
                {pendingTrust && (
                  <div className="p-3.5 rounded-xl bg-amber-950/50 border border-amber-500/60 text-xs text-amber-100 space-y-2">
                    <div className="flex items-start gap-2">
                      <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                      <div>
                        <div className="font-semibold text-amber-200">
                          房主扩展包或地图需要安全确认
                        </div>
                        <div className="text-[11px] text-amber-100/85 mt-0.5">
                          指纹 <span className="font-mono">{pendingTrust.pack_fingerprint}</span>
                        </div>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        dismissedTrustFpRef.current = "";
                        setPackTrustChallenge({
                          roomAddress:
                            pendingTrust.room_address ||
                            status?.remote?.room_address ||
                            remoteAddress,
                          packFingerprint: pendingTrust.pack_fingerprint,
                          packSummaries: pendingTrust.pack_summaries || [],
                          isMidLobbyChange: true,
                          hasCustomMap:
                            effectiveRemoteConfig?.stage_source === "project" ||
                            Boolean(remoteInspect?.has_custom_map),
                        });
                      }}
                      className="h-7 px-3 rounded bg-amber-500 hover:bg-amber-400 text-slate-950 text-[11px] font-bold cursor-pointer"
                    >
                      查看详情并确认
                    </button>
                  </div>
                )}

                {/* Remote Room Details & Members */}
                {effectiveRemoteConfig ? (
                  <section className="p-4 rounded-xl bg-[#0e1b26] border border-emerald-500/40 space-y-3 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-emerald-200 flex items-center gap-1.5">
                        {status?.phase === "remote_lobby" && (
                          <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                        )}
                        <span>
                          {status?.phase === "remote_lobby" ? "已加入房间" : "房间配置预览"}
                        </span>
                      </span>
                      <span className="text-[10px] font-mono text-slate-400 truncate">
                        {status?.remote?.room_address || remoteInspect?.room_address}
                      </span>
                    </div>

                    <div className="grid grid-cols-2 gap-2 p-2.5 rounded-lg bg-[#09121c] border border-[#1e3148] text-[11px]">
                      <div className="col-span-2 flex items-center justify-between gap-2">
                        <span className="text-slate-400">作战关卡</span>
                        <span className="font-semibold text-slate-100 truncate">
                          {effectiveRemoteConfig.stage_source === "project"
                            ? `自定义地图 · ${effectiveRemoteConfig.project_name || effectiveRemoteConfig.stage_id}`
                            : `${effectiveRemoteConfig.stage_code || effectiveRemoteConfig.stage_id}${
                                effectiveRemoteConfig.stage_name
                                  ? ` ${effectiveRemoteConfig.stage_name}`
                                  : ""
                              }`}
                          {effectiveRemoteConfig.challenge && (
                            <span className="ml-1.5 px-1.5 py-0.2 rounded bg-rose-500/20 text-rose-300 text-[10px]">
                              突袭
                            </span>
                          )}
                        </span>
                      </div>
                      <div>
                        <span className="text-slate-400">共享费用：</span>
                        <span className="text-slate-200">
                          {effectiveRemoteConfig.shared_cost ? "开启" : "关闭"}
                        </span>
                      </div>
                      <div>
                        <span className="text-slate-400">共享部署上限：</span>
                        <span className="text-slate-200">
                          {effectiveRemoteConfig.shared_deploy_limit ? "开启" : "关闭"}
                        </span>
                      </div>
                      <div>
                        <span className="text-slate-400">部署上限：</span>
                        <span className="text-slate-200">
                          {effectiveRemoteConfig.character_limit ?? "关卡默认"}
                        </span>
                      </div>
                      <div>
                        <span className="text-slate-400">随机种子：</span>
                        <span className="font-mono text-cyan-200">
                          {effectiveRemoteConfig.seed}
                        </span>
                      </div>
                    </div>

                    {/* Mounted packs quick strip */}
                    {(effectiveRemoteConfig.pack_summaries?.length ?? 0) > 0 && (
                      <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                        <span className="text-slate-400 flex items-center gap-1">
                          <Package className="w-3 h-3 text-sky-400" />
                          <span>扩展包：</span>
                        </span>
                        {effectiveRemoteConfig.pack_summaries!.map((pk) => (
                          <span
                            key={pk.id}
                            className="px-2 py-0.5 rounded bg-sky-500/15 border border-sky-500/35 text-sky-200 text-[10px]"
                          >
                            {pk.name}
                          </span>
                        ))}
                      </div>
                    )}

                    {/* Room members */}
                    <div className="space-y-2">
                      {remoteMembers.map((m) =>
                        renderMemberPreview(m, false, status?.remote?.uid)
                      )}
                    </div>

                    {status?.phase === "remote_lobby" && (
                      <div className="pt-1 border-t border-[#1e3148] space-y-2.5">
                        <label className="flex items-center gap-2 text-xs cursor-pointer select-none">
                          <input
                            type="checkbox"
                            checked={joinReady}
                            onChange={(e) => {
                              const next = e.target.checked;
                              setJoinReady(next);
                              void handleUpdateRemote(next);
                            }}
                            className="accent-emerald-500"
                          />
                          <span className={joinReady ? "text-emerald-300 font-semibold" : "text-slate-300"}>
                            我已准备就绪
                          </span>
                        </label>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            disabled={busyAction !== null}
                            onClick={() => void handleUpdateRemote()}
                            className="flex-1 h-8 px-3 rounded-md bg-emerald-500/20 hover:bg-emerald-500/30 border border-emerald-400/50 text-emerald-100 text-xs font-semibold cursor-pointer disabled:opacity-50"
                          >
                            {busyAction === "update_remote" ? "同步中…" : "同步编队与就绪状态"}
                          </button>
                          <button
                            type="button"
                            disabled={busyAction !== null}
                            onClick={() => void handleLeaveRemote()}
                            className="h-8 px-3 rounded-md bg-rose-600/85 hover:bg-rose-500 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                          >
                            离开房间
                          </button>
                        </div>
                      </div>
                    )}
                  </section>
                ) : (
                  <div className="p-4 rounded-xl bg-[#0e1522] border border-dashed border-[#24344d] text-xs text-slate-400">
                    输入房主提供的房间地址后，点击「查询房间」查看关卡与规则，或直接点击「加入房间」。
                  </div>
                )}
              </>
            )}
          </div>

          {/* RIGHT COLUMN: 2 clean tabs (干员编队 | 扩展包与机制) */}
          <div className="lg:col-span-7 space-y-4">
            <div className="flex items-center justify-between gap-3 border-b border-[#1f2b3e] pb-2">
              <div className="flex items-center gap-1.5 text-xs">
                <button
                  type="button"
                  onClick={() => setRightTab("squad")}
                  className={`h-8 px-3.5 rounded-lg font-medium flex items-center gap-1.5 cursor-pointer transition-colors ${
                    rightTab === "squad"
                      ? "bg-cyan-500/20 border border-cyan-400/55 text-cyan-100"
                      : "bg-[#111826] border border-[#223047] text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <Users className="w-3.5 h-3.5" />
                  <span>干员编队</span>
                  <span className="px-1.5 py-0.2 rounded bg-black/35 text-[10px] font-mono">
                    {currentSquad.length}/{MAX_SQUAD_SIZE}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => setRightTab("packs")}
                  className={`h-8 px-3.5 rounded-lg font-medium flex items-center gap-1.5 cursor-pointer transition-colors ${
                    rightTab === "packs"
                      ? "bg-sky-500/20 border border-sky-400/55 text-sky-100"
                      : "bg-[#111826] border border-[#223047] text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <Package className="w-3.5 h-3.5" />
                  <span>扩展包与机制</span>
                  {(isJoinRole
                    ? effectiveRemoteConfig?.pack_summaries?.length ?? 0
                    : totalMountedPacks) > 0 && (
                    <span className="px-1.5 py-0.2 rounded bg-sky-500/25 text-sky-200 text-[10px] font-mono">
                      {isJoinRole
                        ? effectiveRemoteConfig?.pack_summaries?.length ?? 0
                        : totalMountedPacks}
                    </span>
                  )}
                  {!isJoinRole && packMountPlan && !packMountPlan.ok && (
                    <AlertTriangle className="w-3.5 h-3.5 text-rose-400" />
                  )}
                </button>
              </div>
            </div>

            {rightTab === "squad" ? (
              <div className="space-y-4">
                {/* Squad Slot Switcher / Header */}
                <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    {role === "host" ? (
                      <div className="flex items-center gap-2 text-xs font-semibold text-slate-100">
                        <span>房主编队 · P1 (SIDE_A)</span>
                        <span className="font-mono text-cyan-300">
                          {hostSquad.length}/{MAX_SQUAD_SIZE}
                        </span>
                      </div>
                    ) : (
                      <div className="flex items-center gap-2 text-xs font-semibold text-slate-100">
                        <span>队员编队 · P2 (SIDE_B)</span>
                        <span className="font-mono text-emerald-300">
                          {joinSquad.length}/{MAX_SQUAD_SIZE}
                        </span>
                        {effectiveRoomCustomOps.length > 0 && (
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-200 font-normal">
                            含 {effectiveRoomCustomOps.length} 名房间自定义干员
                          </span>
                        )}
                      </div>
                    )}

                    <div className="flex items-center gap-1.5">
                      {role === "host" && status?.phase === "lobby" && (
                        <button
                          type="button"
                          disabled={busyAction !== null}
                          onClick={() => void handleSyncHostLobby()}
                          className="h-7 px-2.5 rounded bg-sky-500/20 hover:bg-sky-500/30 border border-sky-400/50 text-sky-100 text-[11px] font-medium cursor-pointer disabled:opacity-50"
                        >
                          同步到房间
                        </button>
                      )}
                      {role === "join" && status?.phase === "remote_lobby" && (
                        <button
                          type="button"
                          disabled={busyAction !== null}
                          onClick={() => void handleUpdateRemote()}
                          className="h-7 px-2.5 rounded bg-emerald-500/20 hover:bg-emerald-500/30 border border-emerald-400/50 text-emerald-100 text-[11px] font-medium cursor-pointer disabled:opacity-50"
                        >
                          同步到房间
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={currentSquad.length === 0}
                        onClick={() => setCurrentSquad(() => [])}
                        className="h-7 px-2 rounded bg-[#0c121e] hover:bg-rose-950/50 border border-[#24344d] hover:border-rose-500/40 text-[11px] text-slate-400 hover:text-rose-200 disabled:opacity-40 cursor-pointer flex items-center gap-1"
                      >
                        <Trash2 className="w-3 h-3" />
                        <span>清空</span>
                      </button>
                    </div>
                  </div>

                  {/* Selected Squad Cards */}
                  {currentSquad.length === 0 ? (
                    <div className="p-5 rounded-lg bg-[#0b101a] border border-dashed border-[#24344d] text-xs text-slate-500 text-center">
                      当前编队为空，从下方干员列表中点击添加（最多 {MAX_SQUAD_SIZE} 人）。
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      {currentSquad.map((entry) => {
                        const meta = opById.get(entry.id);
                        const displayName = entry.name || meta?.name || entry.id;
                        const avatarSrc =
                          meta?.avatar_url ||
                          `/api/operators/avatar/${encodeURIComponent(entry.id)}`;
                        const skillList: UnifiedSkill[] =
                          meta && meta.skills.length > 0
                            ? meta.skills
                            : [
                                { index: 0, id: "s1", name: "技能 1" },
                                { index: 1, id: "s2", name: "技能 2" },
                                { index: 2, id: "s3", name: "技能 3" },
                              ];
                        const curSkill =
                          typeof entry.skill_index === "number"
                            ? entry.skill_index
                            : meta?.default_skill_index ?? 0;
                        const modules = meta?.modules || [];
                        const isCustom = Boolean(entry.is_custom || meta?.is_custom);
                        const isUnavailableRemoteCustom =
                          isJoinRole &&
                          hasRemoteRoom &&
                          isCustom &&
                          !roomCustomOpIdSet.has(entry.id);

                        return (
                          <div
                            key={entry.id}
                            className={`p-2.5 rounded-lg border flex items-start gap-2.5 ${
                              isUnavailableRemoteCustom
                                ? "bg-amber-950/25 border-amber-500/55"
                                : "bg-[#0b111c] border-[#22324a]"
                            }`}
                          >
                            <OperatorAvatar
                              name={displayName}
                              src={avatarSrc}
                              className="w-10 h-10"
                            />
                            <div className="min-w-0 flex-1 space-y-1.5">
                              <div className="flex items-center justify-between gap-1">
                                <div className="flex items-center gap-1.5 min-w-0">
                                  <span className="text-xs font-semibold text-slate-100 truncate">
                                    {displayName}
                                  </span>
                                  {isUnavailableRemoteCustom ? (
                                    <span
                                      title="房主未安装此自定义干员，请先移出编队再加入或同步"
                                      className="px-1 py-0.2 rounded bg-rose-500/20 border border-rose-500/40 text-rose-200 text-[9px] shrink-0"
                                    >
                                      房间未开放
                                    </span>
                                  ) : meta?.is_room_custom ? (
                                    <span className="px-1 py-0.2 rounded bg-emerald-500/20 text-emerald-200 text-[9px] shrink-0">
                                      房间扩展
                                    </span>
                                  ) : isCustom ? (
                                    <span className="px-1 py-0.2 rounded bg-amber-500/20 text-amber-200 text-[9px] shrink-0">
                                      自定义
                                    </span>
                                  ) : null}
                                  {meta && (
                                    <span className="text-[10px] text-slate-400 shrink-0">
                                      {meta.profession_cn} · {meta.rarity}★
                                    </span>
                                  )}
                                </div>
                                <button
                                  type="button"
                                  title="移出编队"
                                  onClick={() => removeOperatorFromSquad(entry.id)}
                                  className="p-0.5 rounded hover:bg-rose-500/20 text-slate-500 hover:text-rose-300 cursor-pointer shrink-0"
                                >
                                  <X className="w-3.5 h-3.5" />
                                </button>
                              </div>

                              <div className="flex flex-wrap items-center gap-1.5">
                                {/* S1/S2/S3 buttons */}
                                <div className="flex items-center gap-1">
                                  {skillList.slice(0, 3).map((sk) => {
                                    const active = curSkill === sk.index;
                                    return (
                                      <button
                                        key={sk.index}
                                        type="button"
                                        title={`S${sk.index + 1} · ${sk.name}`}
                                        onClick={() =>
                                          updateSquadEntry(entry.id, {
                                            skill_index: sk.index,
                                          })
                                        }
                                        className={`h-6 px-1.5 rounded border font-mono text-[10px] font-semibold cursor-pointer transition-colors ${
                                          active
                                            ? "bg-amber-500/20 border-amber-400/65 text-amber-200"
                                            : "bg-[#111a29] border-[#25354f] text-slate-400 hover:text-slate-200"
                                        }`}
                                      >
                                        S{sk.index + 1}
                                      </button>
                                    );
                                  })}
                                </div>

                                {/* Module selector for official ops with modules */}
                                {modules.length > 0 && (
                                  <select
                                    value={entry.module_id || ""}
                                    onChange={(e) =>
                                      updateSquadEntry(entry.id, {
                                        module_id: e.target.value || null,
                                        module_level: e.target.value ? 3 : undefined,
                                      })
                                    }
                                    className="flex-1 min-w-[100px] h-6 px-1.5 rounded bg-[#0a0f18] border border-[#263752] text-[10px] text-slate-200"
                                  >
                                    <option value="">无模组</option>
                                    {modules.map((mod) => (
                                      <option key={mod.id} value={mod.id}>
                                        {mod.type_label ? `[${mod.type_label}] ` : ""}
                                        {mod.name}
                                      </option>
                                    ))}
                                  </select>
                                )}
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </section>

                {/* Searchable Operator Picker */}
                <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="relative flex-1 min-w-[200px]">
                      <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2.5" />
                      <input
                        type="text"
                        value={opSearch}
                        onChange={(e) => {
                          setOpSearch(e.target.value);
                          setOpVisibleLimit(INITIAL_OP_VISIBLE);
                        }}
                        placeholder="搜索干员名称、代号或 ID…"
                        className="w-full h-8 pl-8 pr-7 rounded-md bg-[#0b101a] border border-[#2a3952] text-slate-100 text-xs placeholder:text-slate-500"
                      />
                      {opSearch && (
                        <button
                          type="button"
                          onClick={() => setOpSearch("")}
                          className="absolute right-2 top-2 text-slate-400 hover:text-slate-200 cursor-pointer"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>

                    <button
                      type="button"
                      onClick={() => {
                        setOpCustomOnly((v) => !v);
                        setOpVisibleLimit(INITIAL_OP_VISIBLE);
                      }}
                      className={`h-8 px-3 rounded-md border text-xs font-medium cursor-pointer transition-colors ${
                        opCustomOnly
                          ? "bg-amber-500/20 border-amber-400/60 text-amber-200"
                          : "bg-[#0b101a] border-[#2a3952] text-slate-300 hover:text-slate-100"
                      }`}
                    >
                      仅自定义
                    </button>
                  </div>

                  {/* Profession filter pills */}
                  <div className="flex flex-wrap items-center gap-1">
                    <button
                      type="button"
                      onClick={() => {
                        setOpProfession("ALL");
                        setOpVisibleLimit(INITIAL_OP_VISIBLE);
                      }}
                      className={`px-2 py-0.5 rounded text-[11px] cursor-pointer transition-colors ${
                        opProfession === "ALL"
                          ? "bg-cyan-500/25 border border-cyan-400/60 text-cyan-100 font-medium"
                          : "bg-[#0b111c] border border-[#223047] text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      全部 ({unifiedOperators.length})
                    </button>
                    {professions.map((prof) => (
                      <button
                        key={prof.id}
                        type="button"
                        onClick={() => {
                          setOpProfession(prof.id);
                          setOpVisibleLimit(INITIAL_OP_VISIBLE);
                        }}
                        className={`px-2 py-0.5 rounded text-[11px] cursor-pointer transition-colors ${
                          opProfession === prof.id
                            ? "bg-cyan-500/25 border border-cyan-400/60 text-cyan-100 font-medium"
                            : "bg-[#0b111c] border border-[#223047] text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        {prof.cn}
                      </button>
                    ))}
                  </div>

                  {opsLoading ? (
                    <div className="py-8 flex items-center justify-center gap-2 text-xs text-slate-400">
                      <Loader2 className="w-4 h-4 animate-spin text-cyan-400" />
                      <span>加载干员列表…</span>
                    </div>
                  ) : visibleOperators.length === 0 ? (
                    <div className="py-8 text-center text-xs text-slate-500">
                      {isJoinRole && opCustomOnly && !hasRemoteRoom
                        ? "请先在左侧输入房间地址并点击「查询房间」或「加入房间」，以查看房主开放的自定义干员"
                        : isJoinRole && opCustomOnly && effectiveRoomCustomOps.length === 0
                          ? "当前房主未开放自定义干员"
                          : "没有匹配的干员"}
                    </div>
                  ) : (
                    <>
                      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-1.5 max-h-[420px] overflow-y-auto pr-1">
                        {visibleOperators.map((op) => {
                          const selected = currentSquadIdSet.has(op.id);
                          return (
                            <button
                              key={op.id}
                              type="button"
                              onClick={() => toggleOperatorInSquad(op)}
                              className={`p-1.5 rounded-lg border text-left flex items-center gap-2 cursor-pointer transition-colors ${
                                selected
                                  ? "bg-cyan-500/15 border-cyan-400/70"
                                  : "bg-[#0b101a] border-[#1f2c42] hover:border-[#364c70]"
                              }`}
                            >
                              <div className="relative shrink-0">
                                <OperatorAvatar
                                  name={op.name}
                                  src={op.avatar_url}
                                  className="w-9 h-9"
                                />
                                {selected && (
                                  <span className="absolute -top-1 -right-1 w-4 h-4 rounded-full bg-cyan-400 text-slate-950 flex items-center justify-center">
                                    <Check className="w-2.5 h-2.5 stroke-[3]" />
                                  </span>
                                )}
                              </div>
                              <div className="min-w-0 flex-1">
                                <div className="text-[11px] font-medium text-slate-100 truncate">
                                  {op.name}
                                </div>
                                <div className="flex items-center gap-1 text-[10px] text-slate-400">
                                  <span>{op.profession_cn}</span>
                                  <span className="text-amber-300/90">{op.rarity}★</span>
                                  {op.is_room_custom ? (
                                    <span className="text-emerald-300">房</span>
                                  ) : op.is_custom ? (
                                    <span className="text-amber-300">自</span>
                                  ) : null}
                                </div>
                              </div>
                            </button>
                          );
                        })}
                      </div>

                      {filteredOperators.length > visibleOperators.length && (
                        <div className="flex justify-center pt-1">
                          <button
                            type="button"
                            onClick={() => setOpVisibleLimit((n) => n + 96)}
                            className="h-7 px-3 rounded bg-[#162235] hover:bg-[#1e2d45] border border-[#2c4060] text-[11px] text-slate-200 cursor-pointer"
                          >
                            加载更多（已显示 {visibleOperators.length} / {filteredOperators.length}）
                          </button>
                        </div>
                      )}
                    </>
                  )}
                </section>
              </div>
            ) : isJoinRole ? (
              /* PACKS & MECHANICS TAB — Guest read-only view */
              <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-4">
                <div className="space-y-4 text-xs">
                  <div className="flex items-center justify-between">
                    <div className="font-semibold text-slate-200 flex items-center gap-1.5">
                      <Package className="w-4 h-4 text-sky-400" />
                      <span>房主已挂载扩展包与机制</span>
                    </div>
                    <span className="text-[11px] text-slate-400">由房主同步（只读）</span>
                  </div>

                  {!effectiveRemoteConfig ? (
                    <div className="p-4 rounded-lg bg-[#0b101a] border border-dashed border-[#24344d] text-slate-400 text-center">
                      请先在左侧输入房间地址并点击「查询房间」或「加入房间」。
                    </div>
                  ) : (
                    <>
                      {(effectiveRemoteConfig.stage_source === "project" ||
                        remoteInspect?.has_custom_map) && (
                        <div className="p-3 rounded-lg bg-sky-950/35 border border-sky-500/40 flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <FolderOpen className="w-4 h-4 text-sky-400 shrink-0" />
                            <div>
                              <div className="font-semibold text-sky-100">自定义地图</div>
                              <div className="text-[11px] text-slate-300">
                                {effectiveRemoteConfig.project_name || effectiveRemoteConfig.stage_id}
                              </div>
                            </div>
                          </div>
                          <span className="text-[10px] px-2 py-0.5 rounded bg-sky-500/20 text-sky-200">
                            房主下发
                          </span>
                        </div>
                      )}

                      <div className="space-y-2">
                        <div className="text-[11px] text-slate-400 font-medium">
                          已挂载扩展包（{effectiveRemoteConfig.pack_summaries?.length ?? 0}）
                        </div>
                        {(effectiveRemoteConfig.pack_summaries?.length ?? 0) === 0 ? (
                          <div className="p-3 rounded-lg bg-[#0b101a] border border-[#223047] text-slate-500">
                            无（原版规则）
                          </div>
                        ) : (
                          <div className="space-y-1.5">
                            {effectiveRemoteConfig.pack_summaries!.map((pk) => (
                              <div
                                key={pk.id}
                                className="p-2.5 rounded-lg bg-[#0b111c] border border-sky-500/35 space-y-0.5"
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <div className="flex items-center gap-1.5 flex-wrap min-w-0">
                                    <span className="font-semibold text-sky-100">{pk.name}</span>
                                    {pk.origin === "implicit_unit" && (
                                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-cyan-500/15 border border-cyan-500/35 text-cyan-200 leading-none">
                                        自选单位自动挂载
                                      </span>
                                    )}
                                    {pk.origin === "dependency" && (
                                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/15 border border-emerald-500/35 text-emerald-200 leading-none">
                                        {pk.kind === "unit" ? "地图 / 依赖单位" : "自动依赖"}
                                      </span>
                                    )}
                                    {!pk.origin && pk.kind === "unit" && (
                                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-cyan-500/15 border border-cyan-500/35 text-cyan-200 leading-none">
                                        自定义单位
                                      </span>
                                    )}
                                  </div>
                                  <span className="text-[10px] font-mono text-slate-400 shrink-0">
                                    {pk.id}
                                    {pk.version ? ` v${pk.version}` : ""}
                                  </span>
                                </div>
                                {pk.description && (
                                  <div className="text-[11px] text-slate-400">
                                    {pk.description}
                                  </div>
                                )}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>

                      <div className="space-y-2">
                        <div className="text-[11px] text-slate-400 font-medium">
                          房间自定义干员（{effectiveRoomCustomOps.length}）
                        </div>
                        {effectiveRoomCustomOps.length === 0 ? (
                          <div className="p-3 rounded-lg bg-[#0b101a] border border-[#223047] text-slate-500">
                            无房间扩展干员
                          </div>
                        ) : (
                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                            {effectiveRoomCustomOps.map((rop) => (
                              <div
                                key={rop.id}
                                className="p-2 rounded-lg bg-[#0b111c] border border-emerald-500/30 flex items-center gap-2"
                              >
                                <OperatorAvatar
                                  name={rop.name}
                                  src={
                                    rop.avatar_url ||
                                    `/api/operators/avatar/${encodeURIComponent(rop.id)}`
                                  }
                                  className="w-8 h-8"
                                />
                                <div className="min-w-0">
                                  <div className="font-semibold text-slate-100 truncate">
                                    {rop.name}
                                  </div>
                                  <div className="text-[10px] text-slate-400 truncate">
                                    {PROFESSION_CN_MAP[(rop.profession || "").toUpperCase()] ||
                                      rop.profession ||
                                      "自定义"}
                                    {rop.rarity ? ` · ${rop.rarity}★` : ""}
                                    {rop.pack_id ? ` · ${rop.pack_id}` : ""}
                                  </div>
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    </>
                  )}
                </div>
              </section>
            ) : (
              /* PACKS & MECHANICS TAB — Host shared ExtensionPackPicker (hides kind === "unit" packs) */
              <ExtensionPackPicker
                title="共享机制 / 规则模组"
                packs={availablePacks}
                selectedPackIds={selectedPackIds}
                onTogglePack={togglePackId}
                mountPlan={packMountPlan}
                disabled={Boolean(status?.running)}
                loading={packsRefreshing}
                onRefresh={() => void refreshPacks()}
                epScope={concurrentEpScope}
                onEpScopeChange={setConcurrentEpScope}
                hideUnitPacks={true}
                columns={2}
                emptyText="暂无适用于双人协作的共享机制或规则模组。"
                className="bg-[#121926] border-[#233044] p-4"
              />
            )}
          </div>
        </div>
      </div>

      {/* Shared Untrusted Remote Pack / Custom Map Security Confirmation Modal */}
      <PackTrustModal
        challenge={packTrustChallenge}
        busy={busyAction === "join_remote" || busyAction === "confirm_packs"}
        modeLabel="双人协作"
        onCancel={handleCancelPackTrust}
        onConfirm={() => void handleConfirmPackTrust()}
      />
    </div>
  );
};
