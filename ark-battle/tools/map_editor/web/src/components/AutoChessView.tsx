import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Ban,
  Check,
  Code2,
  Coins,
  Copy,
  Crown,
  Dices,
  Heart,
  Loader2,
  LogIn,
  LogOut,
  Package,
  Play,
  RefreshCw,
  Search,
  Shield,
  Sliders,
  Square,
  Users,
  Wifi,
  Wrench,
  X,
} from "lucide-react";
import {
  ApiError,
  editorApi,
  type AutoChessBandItem,
  type AutoChessBanPlanResponse,
  type AutoChessBondItem,
  type AutoChessCatalogResponse,
  type AutoChessDiyCandidateItem,
  type AutoChessDiySelection,
  type AutoChessPresetItem,
  type AutoChessRemoteInspectResponse,
  type AutoChessRemotePackSummary,
  type AutoChessRemoteRoomConfig,
  type AutoChessStatusResponse,
  type MountPlanResponse,
  type PackSummaryItem,
} from "../api/client";
import { AutoChessMapPreview } from "./AutoChessMapPreview";
import { usePlatformRouter } from "../shell/router";
import { useSessionStore } from "../store/sessionStore";

const MATCH_STATE_LABELS: Record<string, string> = {
  LOADING: "加载中",
  PREPARE: "准备阶段",
  SP_PREPARE: "机变阶段",
  BATTLE: "战斗阶段",
  HELP_BATTLE: "联防支援",
  BOSS_BATTLE: "领袖战",
  END: "对局结束",
};

function stripRichTags(text: string): string {
  return (text || "")
    .replace(/\\r\\n|\\n/g, "\n")
    .replace(/<\/?>|<[@$][^>]*>/g, "");
}

function randomSeed(): number {
  return Math.floor(Math.random() * 900000) + 1000;
}

type PlayRole = "solo" | "host" | "join";
type RightTab = "band" | "ban" | "diy" | "squad";
type BanMode = "standard" | "custom" | "none";

const REMOTE_ADDR_STORAGE_KEY = "arkstudio.autochess.remote_addr";
const REMOTE_NICK_STORAGE_KEY = "arkstudio.autochess.remote_nick";

interface CustomRulesConfig {
  enabled: boolean;
  bonus_gold: number;
  round_gold_override: number | null;
  round_gold_curve: number[] | null;
  coin_carry_over: boolean;
  infinite_refresh: boolean;
  refresh_price_override: number | null;
  free_upgrade: boolean;
  start_shop_level: number;
  remove_bond_layer_cap: boolean;
  bond_layer_multiplier: number;
  bond_threshold_delta: number;
  char_merge_count: number | null;
  extra_deploy_limit: number;
  bonus_hp: number;
  god_mode_no_hp_loss: boolean;
  boss_hp_scale: number;
}

const DEFAULT_CUSTOM_RULES: CustomRulesConfig = {
  enabled: false,
  bonus_gold: 0,
  round_gold_override: null,
  round_gold_curve: null,
  coin_carry_over: false,
  infinite_refresh: false,
  refresh_price_override: null,
  free_upgrade: false,
  start_shop_level: 1,
  remove_bond_layer_cap: false,
  bond_layer_multiplier: 1,
  bond_threshold_delta: 0,
  char_merge_count: null,
  extra_deploy_limit: 0,
  bonus_hp: 0,
  god_mode_no_hp_loss: false,
  boss_hp_scale: 1,
};

function normalizeCustomRules(raw?: Record<string, unknown> | null): CustomRulesConfig {
  if (!raw || typeof raw !== "object") return { ...DEFAULT_CUSTOM_RULES };
  const parseOptInt = (v: unknown, min: number, max: number): number | null => {
    if (v === null || v === undefined || v === "") return null;
    const n = Number(v);
    if (!Number.isFinite(n)) return null;
    return Math.max(min, Math.min(max, Math.round(n)));
  };
  let curve: number[] | null = null;
  if (Array.isArray(raw.round_gold_curve) && raw.round_gold_curve.length > 0) {
    const nums = raw.round_gold_curve
      .map((x) => Math.max(0, Math.round(Number(x))))
      .filter((n) => Number.isFinite(n));
    if (nums.length > 0) curve = nums;
  }
  const multRaw = Number(raw.bond_layer_multiplier ?? 1);
  const bossRaw = Number(raw.boss_hp_scale ?? 1);
  return {
    enabled: Boolean(raw.enabled),
    bonus_gold: Math.max(-50, Math.min(500, Math.round(Number(raw.bonus_gold ?? 0) || 0))),
    round_gold_override: parseOptInt(raw.round_gold_override, 0, 500),
    round_gold_curve: curve,
    coin_carry_over: Boolean(raw.coin_carry_over),
    infinite_refresh: Boolean(raw.infinite_refresh),
    refresh_price_override: parseOptInt(raw.refresh_price_override, 0, 20),
    free_upgrade: Boolean(raw.free_upgrade),
    start_shop_level: Math.max(1, Math.min(6, Math.round(Number(raw.start_shop_level ?? 1) || 1))),
    remove_bond_layer_cap: Boolean(raw.remove_bond_layer_cap),
    bond_layer_multiplier: Number.isFinite(multRaw) ? Math.max(0.1, Math.min(20, multRaw)) : 1,
    bond_threshold_delta: Math.max(-3, Math.min(3, Math.round(Number(raw.bond_threshold_delta ?? 0) || 0))),
    char_merge_count: parseOptInt(raw.char_merge_count, 2, 6),
    extra_deploy_limit: Math.max(-5, Math.min(24, Math.round(Number(raw.extra_deploy_limit ?? 0) || 0))),
    bonus_hp: Math.max(-24, Math.min(500, Math.round(Number(raw.bonus_hp ?? 0) || 0))),
    god_mode_no_hp_loss: Boolean(raw.god_mode_no_hp_loss),
    boss_hp_scale: Number.isFinite(bossRaw) ? Math.max(0.05, Math.min(20, bossRaw)) : 1,
  };
}

function summarizeCustomRules(raw?: Record<string, unknown> | null): string[] {
  const c = normalizeCustomRules(raw);
  if (!c.enabled) return [];
  const tags: string[] = [];
  if (c.round_gold_curve && c.round_gold_curve.length > 0) {
    tags.push(`资金曲线 [${c.round_gold_curve.slice(0, 4).join(",")}${c.round_gold_curve.length > 4 ? "…" : ""}]`);
  } else if (c.round_gold_override !== null) {
    tags.push(`每回合 ${c.round_gold_override} 金`);
  }
  if (c.bonus_gold !== 0) tags.push(`每回合 ${c.bonus_gold > 0 ? "+" : ""}${c.bonus_gold} 金`);
  if (c.coin_carry_over) tags.push("资金保留");
  if (c.infinite_refresh) tags.push("免费刷新");
  else if (c.refresh_price_override !== null) tags.push(`刷新 ${c.refresh_price_override} 金`);
  if (c.free_upgrade) tags.push("免费升本");
  if (c.start_shop_level > 1) tags.push(`初始 Lv.${c.start_shop_level}`);
  if (c.remove_bond_layer_cap) tags.push("取消叠层上限");
  if (c.bond_layer_multiplier !== 1) tags.push(`叠层 ×${c.bond_layer_multiplier}`);
  if (c.bond_threshold_delta !== 0) {
    tags.push(`盟约人数 ${c.bond_threshold_delta > 0 ? "+" : ""}${c.bond_threshold_delta}`);
  }
  if (c.char_merge_count !== null) tags.push(`${c.char_merge_count} 合 1 精锐`);
  if (c.extra_deploy_limit !== 0) {
    tags.push(`上阵 ${c.extra_deploy_limit > 0 ? "+" : ""}${c.extra_deploy_limit}`);
  }
  if (c.bonus_hp !== 0) tags.push(`耐久 ${c.bonus_hp > 0 ? "+" : ""}${c.bonus_hp}`);
  if (c.god_mode_no_hp_loss) tags.push("不扣耐久");
  if (c.boss_hp_scale !== 1) tags.push(`Boss 血量 ×${c.boss_hp_scale}`);
  return tags;
}

function serializeCustomRulesJson(c: CustomRulesConfig): string {
  const out: Record<string, unknown> = { enabled: c.enabled };
  if (c.round_gold_override !== null) out.round_gold_override = c.round_gold_override;
  if (c.round_gold_curve && c.round_gold_curve.length > 0) out.round_gold_curve = c.round_gold_curve;
  if (c.bonus_gold !== 0) out.bonus_gold = c.bonus_gold;
  if (c.coin_carry_over) out.coin_carry_over = true;
  if (c.infinite_refresh) out.infinite_refresh = true;
  if (c.refresh_price_override !== null) out.refresh_price_override = c.refresh_price_override;
  if (c.free_upgrade) out.free_upgrade = true;
  if (c.start_shop_level !== 1) out.start_shop_level = c.start_shop_level;
  if (c.remove_bond_layer_cap) out.remove_bond_layer_cap = true;
  if (c.bond_layer_multiplier !== 1) out.bond_layer_multiplier = c.bond_layer_multiplier;
  if (c.bond_threshold_delta !== 0) out.bond_threshold_delta = c.bond_threshold_delta;
  if (c.char_merge_count !== null) out.char_merge_count = c.char_merge_count;
  if (c.extra_deploy_limit !== 0) out.extra_deploy_limit = c.extra_deploy_limit;
  if (c.bonus_hp !== 0) out.bonus_hp = c.bonus_hp;
  if (c.god_mode_no_hp_loss) out.god_mode_no_hp_loss = true;
  if (c.boss_hp_scale !== 1) out.boss_hp_scale = c.boss_hp_scale;
  return JSON.stringify(out, null, 2);
}

function hasNonDefaultCustomRule(c: CustomRulesConfig): boolean {
  return (
    c.bonus_gold !== DEFAULT_CUSTOM_RULES.bonus_gold ||
    c.round_gold_override !== DEFAULT_CUSTOM_RULES.round_gold_override ||
    (c.round_gold_curve !== null && c.round_gold_curve.length > 0) ||
    c.coin_carry_over !== DEFAULT_CUSTOM_RULES.coin_carry_over ||
    c.infinite_refresh !== DEFAULT_CUSTOM_RULES.infinite_refresh ||
    c.refresh_price_override !== DEFAULT_CUSTOM_RULES.refresh_price_override ||
    c.free_upgrade !== DEFAULT_CUSTOM_RULES.free_upgrade ||
    c.start_shop_level !== DEFAULT_CUSTOM_RULES.start_shop_level ||
    c.remove_bond_layer_cap !== DEFAULT_CUSTOM_RULES.remove_bond_layer_cap ||
    c.bond_layer_multiplier !== DEFAULT_CUSTOM_RULES.bond_layer_multiplier ||
    c.bond_threshold_delta !== DEFAULT_CUSTOM_RULES.bond_threshold_delta ||
    c.char_merge_count !== DEFAULT_CUSTOM_RULES.char_merge_count ||
    c.extra_deploy_limit !== DEFAULT_CUSTOM_RULES.extra_deploy_limit ||
    c.bonus_hp !== DEFAULT_CUSTOM_RULES.bonus_hp ||
    c.god_mode_no_hp_loss !== DEFAULT_CUSTOM_RULES.god_mode_no_hp_loss ||
    c.boss_hp_scale !== DEFAULT_CUSTOM_RULES.boss_hp_scale
  );
}

interface NumericRuleInputProps {
  value: number | null;
  fallback?: number;
  nullable?: boolean;
  integer?: boolean;
  min: number;
  max: number;
  placeholder?: string;
  disabled?: boolean;
  onCommit: (val: number | null) => void;
}

const NumericRuleInput: React.FC<NumericRuleInputProps> = ({
  value,
  fallback = 0,
  nullable = false,
  integer = true,
  min,
  max,
  placeholder,
  disabled = false,
  onCommit,
}) => {
  const [draft, setDraft] = useState<string>(value === null ? "" : String(value));
  const [focused, setFocused] = useState(false);
  const dirtyRef = useRef(false);

  useEffect(() => {
    if (!focused) {
      setDraft(value === null ? "" : String(value));
    }
  }, [value, focused]);

  const clamp = (n: number) => {
    const rounded = integer ? Math.round(n) : n;
    return Math.max(min, Math.min(max, rounded));
  };

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const raw = e.target.value;
    const pattern = integer ? /^-?\d*$/ : /^-?\d*\.?\d*$/;
    if (!pattern.test(raw)) return;
    dirtyRef.current = true;
    setDraft(raw);
    if (raw === "") {
      if (nullable) onCommit(null);
      return;
    }
    if (raw === "-" || raw === "." || raw === "-." || raw.endsWith(".")) {
      return;
    }
    const n = Number(raw);
    if (Number.isFinite(n) && n >= min && n <= max) {
      onCommit(integer ? Math.round(n) : n);
    }
  };

  const handleBlur = () => {
    setFocused(false);
    if (!dirtyRef.current) {
      setDraft(value === null ? "" : String(value));
      return;
    }
    dirtyRef.current = false;
    const trimmed = draft.trim();
    if (trimmed === "" || trimmed === "-" || trimmed === "." || trimmed === "-.") {
      if (nullable) {
        onCommit(null);
        setDraft("");
      } else {
        const fb = clamp(fallback);
        onCommit(fb);
        setDraft(String(fb));
      }
      return;
    }
    const n = Number(trimmed);
    if (!Number.isFinite(n)) {
      const next = value !== null ? value : nullable ? null : clamp(fallback);
      setDraft(next === null ? "" : String(next));
      return;
    }
    const clamped = clamp(n);
    onCommit(clamped);
    setDraft(String(clamped));
  };

  return (
    <input
      type="text"
      inputMode={integer ? "numeric" : "decimal"}
      disabled={disabled}
      placeholder={placeholder}
      value={draft}
      onFocus={() => {
        setFocused(true);
        dirtyRef.current = false;
      }}
      onChange={handleChange}
      onBlur={handleBlur}
      className="w-full h-7 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100 text-[11px] disabled:opacity-45"
    />
  );
};

const TIER_ROMAN: Record<number, string> = {
  1: "Ⅰ",
  2: "Ⅱ",
  3: "Ⅲ",
  4: "Ⅳ",
  5: "Ⅴ",
  6: "Ⅵ",
};

export const AutoChessView: React.FC = () => {
  const showToast = useSessionStore((s) => s.showToast);
  const navigate = usePlatformRouter((s) => s.navigate);

  const [catalog, setCatalog] = useState<AutoChessCatalogResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [versionSwitching, setVersionSwitching] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Core match config
  const [playRole, setPlayRole] = useState<PlayRole>("solo");
  const [versionId, setVersionId] = useState<string>("");
  const [modeId, setModeId] = useState("mode_single_20");
  const [hostNickName, setHostNickName] = useState<string>("房主");
  const [dedicatedOnly, setDedicatedOnly] = useState<boolean>(false);

  // Remote LAN client state ("多人 · 加入房间")
  const [remoteAddress, setRemoteAddress] = useState<string>(() => {
    try {
      return window.localStorage.getItem(REMOTE_ADDR_STORAGE_KEY) || "";
    } catch {
      return "";
    }
  });
  const [joinNickName, setJoinNickName] = useState<string>(() => {
    try {
      return window.localStorage.getItem(REMOTE_NICK_STORAGE_KEY) || "队友";
    } catch {
      return "队友";
    }
  });
  const [remoteInspect, setRemoteInspect] = useState<AutoChessRemoteInspectResponse | null>(null);
  const [remoteInspecting, setRemoteInspecting] = useState(false);
  const [remoteInspectError, setRemoteInspectError] = useState<string | null>(null);
  const [remoteDiyOverlay, setRemoteDiyOverlay] = useState<AutoChessDiyCandidateItem[] | null>(null);

  // Security confirmation modal state before downloading/loading any untrusted remote packs
  const [packWarningModal, setPackWarningModal] = useState<{
    mode: "pre_join" | "mid_lobby";
    roomAddress: string;
    packs: AutoChessRemotePackSummary[];
    fingerprint: string;
  } | null>(null);
  const [packRiskAck, setPackRiskAck] = useState(false);

  const [stageId, setStageId] = useState("act3autochess_m01");
  const [bandId, setBandId] = useState("band_amiya");
  const [bossId, setBossId] = useState("");
  const [hiddenBossId, setHiddenBossId] = useState("");
  const [selectedEnemyTypes, setSelectedEnemyTypes] = useState<string[]>([]);
  const [seed, setSeed] = useState<number>(() => randomSeed());
  const [defaultPotentialRank, setDefaultPotentialRank] = useState<number>(5);

  // Right panel tabs & search
  const [rightTab, setRightTab] = useState<RightTab>("ban");
  const [bandSearch, setBandSearch] = useState("");

  // BAN bond config
  const [banMode, setBanMode] = useState<BanMode>("standard");
  const [banSeed, setBanSeed] = useState<number>(() => randomSeed());
  const [banGroupChoice, setBanGroupChoice] = useState<0 | 1>(0);
  const [banPlan, setBanPlan] = useState<AutoChessBanPlanResponse | null>(null);
  const [customBannedBonds, setCustomBannedBonds] = useState<string[]>([]);
  const [customBanInitialized, setCustomBanInitialized] = useState(false);
  const [showBannedOps, setShowBannedOps] = useState(false);

  // DIY selections (5-tier <= 2, 6-tier <= 2)
  const [diySelections, setDiySelections] = useState<AutoChessDiySelection[]>([]);
  const [diySearch, setDiySearch] = useState("");
  const [diyBondFilter, setDiyBondFilter] = useState<string>("ALL");

  // Preset squad overrides
  const [squadOverrides, setSquadOverrides] = useState<
    Record<string, { skill_index?: number; current_equip?: string }>
  >({});
  const [squadSearch, setSquadSearch] = useState("");
  const [squadTierFilter, setSquadTierFilter] = useState<number>(0);

  // Custom rule overrides (visual + pure JSON bidirectional)
  const [customRules, setCustomRules] = useState<CustomRulesConfig>({ ...DEFAULT_CUSTOM_RULES });
  const [rulesJsonMode, setRulesJsonMode] = useState(false);
  const [rulesJsonText, setRulesJsonText] = useState(() => serializeCustomRulesJson(DEFAULT_CUSTOM_RULES));
  const [rulesJsonDirty, setRulesJsonDirty] = useState(false);
  const [rulesJsonError, setRulesJsonError] = useState<string | null>(null);

  const patchCustomRules = useCallback((patch: Partial<CustomRulesConfig>) => {
    setCustomRules((prev) => {
      const next = normalizeCustomRules({ ...prev, ...patch });
      setRulesJsonText(serializeCustomRulesJson(next));
      setRulesJsonDirty(false);
      setRulesJsonError(null);
      return next;
    });
  }, []);

  const editCustomRule = useCallback((patch: Partial<CustomRulesConfig>) => {
    setCustomRules((prev) => {
      const next = normalizeCustomRules({ ...prev, ...patch, enabled: true });
      setRulesJsonText(serializeCustomRulesJson(next));
      setRulesJsonDirty(false);
      setRulesJsonError(null);
      return next;
    });
  }, []);

  const parseRulesJson = useCallback(
    (
      rawText: string,
      wasEnabled: boolean,
      autoEnableIfNonDefault: boolean
    ): { ok: true; rules: CustomRulesConfig } | { ok: false; error: string } => {
      try {
        const parsed = JSON.parse(rawText || "{}");
        if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
          return { ok: false, error: "必须是 JSON 对象" };
        }
        const next = normalizeCustomRules(parsed as Record<string, unknown>);
        if (autoEnableIfNonDefault && !wasEnabled && !next.enabled && hasNonDefaultCustomRule(next)) {
          next.enabled = true;
        }
        return { ok: true, rules: next };
      } catch (e) {
        return { ok: false, error: e instanceof Error ? e.message : String(e) };
      }
    },
    []
  );

  // Unified Pack selection (`ark-pack-v1`)
  const [availablePacks, setAvailablePacks] = useState<PackSummaryItem[]>([]);
  const [selectedPackIds, setSelectedPackIds] = useState<string[]>([]);
  const [concurrentEpScope, setConcurrentEpScope] = useState<"enemies" | "all">("enemies");
  const [packMountPlan, setPackMountPlan] = useState<MountPlanResponse | null>(null);

  // Advanced JSON overrides
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [ruleOverridesText, setRuleOverridesText] = useState("[]");
  const [clientOverridesText, setClientOverridesText] = useState("{}");

  // Live session status
  const [status, setStatus] = useState<AutoChessStatusResponse | null>(null);
  const [launching, setLaunching] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [showAuditLog, setShowAuditLog] = useState(false);

  // Hydration & lifecycle guards
  const hydratedPhaseRef = useRef<"none" | "lobby" | "remote_lobby">("none");
  const prevHostSyncKeyRef = useRef<string>("");
  const prevRemoteSyncKeyRef = useRef<string>("");
  const leavingRef = useRef(false);
  const wasRunningRef = useRef(false);
  const manualStoppingRef = useRef(false);
  const catalogReqSeqRef = useRef(0);

  const loadCatalog = useCallback(
    async (requestedVersion?: string, requestedPackIds?: string[], silent = false) => {
      const seq = ++catalogReqSeqRef.current;
      if (!silent) {
        if (requestedVersion) {
          setVersionSwitching(true);
        } else {
          setLoading(true);
        }
        setError(null);
      }
      try {
        const cat = await editorApi.fetchAutoChessCatalog(
          requestedVersion || undefined,
          requestedPackIds && requestedPackIds.length > 0 ? requestedPackIds : undefined
        );
        if (seq !== catalogReqSeqRef.current) return;
        setCatalog(cat);
        setVersionId((prev) => (requestedVersion ? cat.version_id : prev || cat.version_id));
        setModeId((prev) =>
          cat.modes.some((m) => m.mode_id === prev)
            ? prev
            : cat.modes.some((m) => m.mode_id === "mode_single_20")
              ? "mode_single_20"
              : (cat.modes[0]?.mode_id ?? prev)
        );
        setStageId((prev) =>
          cat.stages.length > 0 && !cat.stages.some((s) => s.stage_id === prev) ? cat.stages[0].stage_id : prev
        );
        setBandId((prev) =>
          cat.bands.length > 0 && !cat.bands.some((b) => b.band_id === prev) ? cat.bands[0].band_id : prev
        );
      } catch (e) {
        if (seq === catalogReqSeqRef.current && !silent) {
          setError(e instanceof Error ? e.message : String(e));
        }
      } finally {
        if (seq === catalogReqSeqRef.current) {
          setLoading(false);
          setVersionSwitching(false);
        }
      }
    },
    []
  );

  const handleVersionChange = async (nextVer: string) => {
    if (!nextVer || nextVer === versionId) return;
    setVersionId(nextVer);
    await loadCatalog(nextVer, selectedPackIds);
    const picked = catalog?.versions?.find((v) => v.version_id === nextVer);
    showToast(`已切换规则版本：${picked?.label || nextVer}`, "info");
  };

  const hydrateFromStatus = useCallback((st: AutoChessStatusResponse) => {
    if (st.phase === "lobby" && st.lobby) {
      if (hydratedPhaseRef.current !== "lobby") {
        hydratedPhaseRef.current = "lobby";
        prevHostSyncKeyRef.current = "";
        setPlayRole("host");
        setDedicatedOnly(!st.lobby.include_host_seat);
        const rc = st.lobby.room_config;
        if (rc?.version_id) {
          setVersionId(rc.version_id);
          void loadCatalog(rc.version_id, Array.isArray(rc.pack_ids) ? rc.pack_ids : undefined, true);
        }
        if (rc?.mode_id || st.lobby.mode_id) setModeId(rc?.mode_id || st.lobby.mode_id);
        if (rc?.stage_id || st.lobby.stage_id) setStageId(rc?.stage_id || st.lobby.stage_id);
        if (rc?.boss_id !== undefined) setBossId(rc.boss_id || "");
        if (rc?.hidden_boss_id !== undefined) setHiddenBossId(rc.hidden_boss_id || "");
        if (Array.isArray(rc?.enemy_types)) setSelectedEnemyTypes(rc.enemy_types);
        if (typeof rc?.seed === "number") setSeed(rc.seed);
        if (typeof rc?.default_potential_rank === "number") {
          setDefaultPotentialRank(rc.default_potential_rank);
        }
        if (rc?.ban_mode) setBanMode(rc.ban_mode);
        if (typeof rc?.ban_seed === "number") setBanSeed(rc.ban_seed);
        if (rc?.ban_group_choice === 0 || rc?.ban_group_choice === 1) {
          setBanGroupChoice(rc.ban_group_choice);
        }
        if (rc?.ban_mode === "custom" && Array.isArray(rc?.banned_bond_ids)) {
          setCustomBannedBonds(rc.banned_bond_ids);
          setCustomBanInitialized(true);
        }
        if (Array.isArray(rc?.pack_ids)) setSelectedPackIds(rc.pack_ids);
        if (rc?.ep_rules?.scope === "all" || rc?.ep_rules?.scope === "enemies") {
          setConcurrentEpScope(rc.ep_rules.scope);
        }
        if (rc?.sandbox_overrides) {
          const nr = normalizeCustomRules(rc.sandbox_overrides);
          setCustomRules(nr);
          setRulesJsonText(serializeCustomRulesJson(nr));
          setRulesJsonDirty(false);
          setRulesJsonError(null);
        }
        const hostMember = st.lobby.members.find((m) => m.is_host);
        if (hostMember) {
          if (hostMember.nick_name) setHostNickName(hostMember.nick_name);
          if (hostMember.band_id) setBandId(hostMember.band_id);
          if (Array.isArray(hostMember.diy_selections)) setDiySelections(hostMember.diy_selections);
          if (hostMember.squad_overrides && typeof hostMember.squad_overrides === "object") {
            setSquadOverrides(hostMember.squad_overrides);
          }
        }
      }
      return;
    }

    if (st.phase === "remote_lobby" && st.remote) {
      if (hydratedPhaseRef.current !== "remote_lobby") {
        hydratedPhaseRef.current = "remote_lobby";
        prevRemoteSyncKeyRef.current = "";
        setPlayRole("join");
        if (st.remote.room_address) setRemoteAddress(st.remote.room_address);
        if (st.remote.nick_name) setJoinNickName(st.remote.nick_name);
        if (st.remote.band_id) setBandId(st.remote.band_id);
        if (Array.isArray(st.remote.diy_selections)) setDiySelections(st.remote.diy_selections);
        if (st.remote.squad_overrides && typeof st.remote.squad_overrides === "object") {
          setSquadOverrides(st.remote.squad_overrides);
        }
      }
      return;
    }

    if (!st.running && st.phase !== "lobby" && st.phase !== "remote_lobby") {
      hydratedPhaseRef.current = "none";
      prevHostSyncKeyRef.current = "";
      prevRemoteSyncKeyRef.current = "";
    }
  }, [loadCatalog]);

  const pollStatus = useCallback(async () => {
    try {
      const st = await editorApi.fetchAutoChessStatus();
      if (leavingRef.current) return;
      hydrateFromStatus(st);
      if (wasRunningRef.current && !st.running && !manualStoppingRef.current) {
        if (st.exit_code !== null && st.exit_code !== 0) {
          showToast(`游戏窗口异常退出（退出码 ${st.exit_code}）`, "warn");
        }
      }
      wasRunningRef.current = Boolean(st.running);
      setStatus(st);
    } catch {
      /* ignore transient poll error */
    }
  }, [hydrateFromStatus, showToast]);

  const loadAvailablePacks = useCallback(async () => {
    try {
      const res = await editorApi.fetchPacks({ mode: "autochess" });
      // Show AutoChess mode mods & opt-in mechanics (exclude individual unit manifests)
      const list = (res.packs || []).filter(
        (p) => p.kind === "mode_mod" || p.kind === "mechanic" || p.contribution_keys.includes("autochess")
      );
      setAvailablePacks(list);
    } catch {
      /* optional pack discovery */
    }
  }, []);

  useEffect(() => {
    void loadCatalog();
    void loadAvailablePacks();
    void pollStatus();
  }, [loadCatalog, loadAvailablePacks, pollStatus]);

  // Live dependency & conflict resolution + catalog overlay refresh whenever selectedPackIds changes
  const packSelectionKey = selectedPackIds.join(",");
  useEffect(() => {
    if (versionId) {
      void loadCatalog(versionId, selectedPackIds, true);
    }
    if (selectedPackIds.length === 0) {
      setPackMountPlan(null);
      return;
    }
    let cancelled = false;
    void editorApi
      .resolvePacks({ mode: "autochess", pack_ids: selectedPackIds })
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
  }, [packSelectionKey]);

  const shouldPollStatus =
    Boolean(status?.running) ||
    status?.phase === "lobby" ||
    (status?.phase === "remote_lobby" && status.remote?.state !== "error");

  useEffect(() => {
    if (!shouldPollStatus) return;
    const timer = window.setInterval(() => {
      void pollStatus();
    }, 1200);
    return () => window.clearInterval(timer);
  }, [shouldPollStatus, pollStatus]);

  // Keep playRole aligned when returning to page with an active lobby or remote session
  useEffect(() => {
    if (status?.phase === "lobby") {
      setPlayRole("host");
    } else if (status?.phase === "remote_lobby" || (status?.running && status.remote && !status.match)) {
      setPlayRole("join");
    }
  }, [status?.phase, status?.running, status?.remote, status?.match]);

  const isJoinRole = playRole === "join";
  const effectiveRemoteConfig: AutoChessRemoteRoomConfig | null = useMemo(() => {
    if (!isJoinRole) return null;
    return status?.remote?.room_config ?? remoteInspect?.room_config ?? null;
  }, [isJoinRole, status?.remote?.room_config, remoteInspect?.room_config]);

  // Sync local catalog version to host's version when in join mode
  const remoteVersionId = effectiveRemoteConfig?.version_id || "";
  useEffect(() => {
    if (!isJoinRole || !remoteVersionId) return;
    if (catalog && catalog.version_id !== remoteVersionId) {
      void loadCatalog(remoteVersionId, undefined, true);
    }
  }, [isJoinRole, remoteVersionId, catalog, loadCatalog]);

  // Auto-open security confirmation modal if remote server added/changed packs while waiting in lobby
  const awaitingTrustFp =
    status?.remote?.state === "awaiting_pack_trust" ? status.remote.pack_fingerprint || "changed" : "";
  useEffect(() => {
    if (!awaitingTrustFp || !status?.remote || leavingRef.current) return;
    setPackWarningModal((prev) => {
      if (prev && prev.mode === "mid_lobby" && prev.fingerprint === awaitingTrustFp) return prev;
      setPackRiskAck(false);
      return {
        mode: "mid_lobby",
        roomAddress: status.remote!.room_address,
        packs: status.remote!.synced_packs || [],
        fingerprint: awaitingTrustFp,
      };
    });
  }, [awaitingTrustFp, status?.remote]);
  // Refresh host DIY candidate overlay if host changes mounted packs while client is in remote_lobby
  const remotePackIdsKey = (effectiveRemoteConfig?.pack_ids ?? []).join(",");
  const activeRemoteAddr = status?.remote?.room_address || "";
  useEffect(() => {
    if (!isJoinRole || !activeRemoteAddr) return;
    let cancelled = false;
    void editorApi
      .inspectRemoteAutoChessRoom(activeRemoteAddr)
      .then((res) => {
        if (cancelled) return;
        setRemoteInspect(res);
        setRemoteDiyOverlay(res.diy_candidates_overlay ?? null);
      })
      .catch(() => {
        /* ignore transient refresh */
      });
    return () => {
      cancelled = true;
    };
  }, [isJoinRole, activeRemoteAddr, remotePackIdsKey]);

  // Fetch authoritative standard BAN plan whenever mode/banSeed/groupChoice/version changes
  useEffect(() => {
    if (!catalog || !modeId) return;
    let cancelled = false;
    void editorApi
      .fetchAutoChessBanPlan({
        mode_id: modeId,
        seed: banSeed,
        group_choice: banGroupChoice,
        version_id: versionId || catalog.version_id,
      })
      .then((res) => {
        if (!cancelled) setBanPlan(res);
      })
      .catch(() => {
        /* ignore transient */
      });
    return () => {
      cancelled = true;
    };
  }, [catalog, modeId, banSeed, banGroupChoice, versionId]);

  const bondMap = useMemo(() => {
    const m = new Map<string, AutoChessBondItem>();
    for (const b of catalog?.bonds ?? []) {
      m.set(b.bond_id, b);
    }
    return m;
  }, [catalog?.bonds]);

  const bandMap = useMemo(() => {
    const m = new Map<string, AutoChessBandItem>();
    for (const b of catalog?.bands ?? []) {
      m.set(b.band_id, b);
    }
    return m;
  }, [catalog?.bands]);

  const getVersionLabel = useCallback(
    (vid?: string | null) => {
      const target = vid || catalog?.version_id || "";
      const found = catalog?.versions?.find((v) => v.version_id === target);
      return found?.label || target;
    },
    [catalog?.versions, catalog?.version_id]
  );

  const selectedMode = useMemo(
    () => catalog?.modes.find((m) => m.mode_id === modeId),
    [catalog?.modes, modeId]
  );

  const isMultiMode = useMemo(
    () => playRole === "host" || Boolean(selectedMode?.is_multi || modeId.startsWith("mode_multi_")),
    [playRole, selectedMode, modeId]
  );

  const singleModes = useMemo(
    () => (catalog?.modes ?? []).filter((m) => !m.is_multi && !m.mode_id.startsWith("mode_multi_")),
    [catalog?.modes]
  );

  const multiModes = useMemo(
    () => (catalog?.modes ?? []).filter((m) => Boolean(m.is_multi) || m.mode_id.startsWith("mode_multi_")),
    [catalog?.modes]
  );

  const switchPlayRole = useCallback(
    (next: PlayRole) => {
      if (status?.running || status?.phase === "lobby" || status?.phase === "remote_lobby") return;
      setPlayRole(next);
      if (next === "solo") {
        const target = singleModes.find((m) => m.mode_id === "mode_single_20") || singleModes[0];
        if (target) setModeId(target.mode_id);
      } else {
        const target = multiModes.find((m) => m.mode_id === "mode_multi_abyss") || multiModes[0];
        if (target) setModeId(target.mode_id);
      }
    },
    [status?.running, status?.phase, singleModes, multiModes]
  );

  const copyText = useCallback(
    async (text: string, label: string) => {
      try {
        await navigator.clipboard.writeText(text);
        showToast(`已复制${label}`, "ok");
      } catch {
        showToast(`复制失败，请手动复制${label}`, "err");
      }
    },
    [showToast]
  );

  const modeInactiveSet = useMemo(
    () => new Set(selectedMode?.inactive_bonds ?? []),
    [selectedMode]
  );

  // Effective banned & active bond sets across all 3 ban modes (or host-synced in join mode)
  const effectiveBannedBonds = useMemo<Set<string>>(() => {
    const s = new Set<string>(modeInactiveSet);
    if (isJoinRole) {
      for (const b of effectiveRemoteConfig?.banned_bond_ids ?? []) {
        s.add(b);
      }
      return s;
    }
    if (banMode === "standard" && banPlan) {
      for (const b of banPlan.banned_bonds) s.add(b);
    } else if (banMode === "custom") {
      for (const b of customBannedBonds) {
        if (bondMap.get(b)?.bannable) s.add(b);
      }
    }
    return s;
  }, [isJoinRole, effectiveRemoteConfig, banMode, banPlan, customBannedBonds, modeInactiveSet, bondMap]);

  const effectiveActiveBonds = useMemo<Set<string>>(() => {
    const s = new Set<string>();
    for (const b of catalog?.bonds ?? []) {
      if (!effectiveBannedBonds.has(b.bond_id)) {
        s.add(b.bond_id);
      }
    }
    return s;
  }, [catalog?.bonds, effectiveBannedBonds]);

  const isBondListBanned = useCallback(
    (bondIds: string[]): boolean => {
      if (!bondIds || bondIds.length === 0) return false;
      const core = bondIds.filter((b) => bondMap.get(b)?.is_power);
      if (core.length > 0) {
        return !core.some((b) => effectiveActiveBonds.has(b));
      }
      const bannableSub = bondIds.filter((b) => bondMap.get(b)?.bannable);
      if (bannableSub.length > 0) {
        return !bannableSub.some((b) => effectiveActiveBonds.has(b));
      }
      return false;
    },
    [bondMap, effectiveActiveBonds]
  );

  const bannedPresetOps = useMemo(
    () => (catalog?.preset_operators ?? []).filter((op) => isBondListBanned(op.bond_ids)),
    [catalog?.preset_operators, isBondListBanned]
  );

  const activeDiyCandidates = useMemo(
    () => (isJoinRole && remoteDiyOverlay ? remoteDiyOverlay : (catalog?.diy_candidates ?? [])),
    [isJoinRole, remoteDiyOverlay, catalog?.diy_candidates]
  );

  const diyCandidateMap = useMemo(() => {
    const m = new Map<string, AutoChessDiyCandidateItem>();
    for (const c of activeDiyCandidates) m.set(c.char_id, c);
    return m;
  }, [activeDiyCandidates]);

  const normalBosses = useMemo(
    () => (catalog?.bosses ?? []).filter((b) => !b.is_hidden),
    [catalog?.bosses]
  );

  const hiddenBosses = useMemo(
    () => (catalog?.bosses ?? []).filter((b) => b.is_hidden),
    [catalog?.bosses]
  );

  const filteredBands = useMemo(() => {
    const list = catalog?.bands ?? [];
    const q = bandSearch.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (b) =>
        b.band_id.toLowerCase().includes(q) ||
        b.name.toLowerCase().includes(q) ||
        b.desc.toLowerCase().includes(q)
    );
  }, [catalog?.bands, bandSearch]);

  const selectedBand: AutoChessBandItem | undefined = useMemo(
    () => catalog?.bands.find((b) => b.band_id === bandId),
    [catalog?.bands, bandId]
  );

  const filteredDiyCandidates = useMemo(() => {
    const list = activeDiyCandidates;
    const q = diySearch.trim().toLowerCase();
    return list.filter((c) => {
      if (diyBondFilter === "SYS" && !c.is_system_custom) return false;
      if (diyBondFilter !== "ALL" && diyBondFilter !== "SYS" && !c.bond_ids.includes(diyBondFilter)) {
        return false;
      }
      if (!q) return true;
      return (
        c.name.toLowerCase().includes(q) ||
        c.char_id.toLowerCase().includes(q) ||
        c.bond_ids.some((b) => (bondMap.get(b)?.name || b).toLowerCase().includes(q))
      );
    });
  }, [activeDiyCandidates, diySearch, diyBondFilter, bondMap]);

  const filteredPresetOps = useMemo(() => {
    const list = catalog?.preset_operators ?? [];
    const q = squadSearch.trim().toLowerCase();
    return list.filter((op) => {
      if (squadTierFilter > 0 && op.chess_level !== squadTierFilter) return false;
      if (!q) return true;
      return (
        op.name.toLowerCase().includes(q) ||
        op.char_id.toLowerCase().includes(q) ||
        op.bond_ids.some((b) => (bondMap.get(b)?.name || b).toLowerCase().includes(q))
      );
    });
  }, [catalog?.preset_operators, squadSearch, squadTierFilter, bondMap]);

  const tier5Diy = useMemo(() => diySelections.filter((d) => d.tier === 5), [diySelections]);
  const tier6Diy = useMemo(() => diySelections.filter((d) => d.tier === 6), [diySelections]);
  const diyCharSet = useMemo(() => new Set(diySelections.map((d) => d.char_id)), [diySelections]);

  const diyLimit5 = Number(catalog?.diy_limits?.["5"] ?? 2);
  const diyLimit6 = Number(catalog?.diy_limits?.["6"] ?? 2);

  const addDiyOperator = (cand: AutoChessDiyCandidateItem, tier: 5 | 6) => {
    if (isBondListBanned(cand.bond_ids)) {
      showToast(`${cand.name} 所属核心盟约已被本局禁用`, "err");
      return;
    }
    if (diyCharSet.has(cand.char_id)) {
      showToast(`${cand.name} 已在自选编队中`, "info");
      return;
    }
    const curCount = tier === 5 ? tier5Diy.length : tier6Diy.length;
    const lim = tier === 5 ? diyLimit5 : diyLimit6;
    if (curCount >= lim) {
      showToast(`第${TIER_ROMAN[tier]}阶最多只能编入 ${lim} 名自选干员`, "err");
      return;
    }
    setDiySelections((prev) => [
      ...prev,
      {
        tier,
        char_id: cand.char_id,
        skill_index: cand.default_skill_index,
        current_equip: cand.default_uni_equip_id,
      },
    ]);
  };

  const removeDiyOperator = (charId: string) => {
    setDiySelections((prev) => prev.filter((d) => d.char_id !== charId));
  };

  const updateDiyOperator = (charId: string, patch: Partial<AutoChessDiySelection>) => {
    setDiySelections((prev) => prev.map((d) => (d.char_id === charId ? { ...d, ...patch } : d)));
  };

  const toggleCustomBanBond = (bondId: string) => {
    if (!bondMap.get(bondId)?.bannable || modeInactiveSet.has(bondId)) return;
    setCustomBanInitialized(true);
    setCustomBannedBonds((prev) =>
      prev.includes(bondId) ? prev.filter((b) => b !== bondId) : [...prev, bondId]
    );
  };

  /** Switch from standard/none directly into custom ban mode seeded from current banned bonds, and optionally toggle one bond immediately. */
  const switchToCustomBan = (toggleBondId?: string) => {
    const base =
      banMode === "custom"
        ? customBannedBonds
        : customBanInitialized && !toggleBondId
          ? customBannedBonds
          : Array.from(effectiveBannedBonds).filter((b) => bondMap.get(b)?.bannable && !modeInactiveSet.has(b));
    let next = [...base];
    if (toggleBondId && bondMap.get(toggleBondId)?.bannable && !modeInactiveSet.has(toggleBondId)) {
      next = next.includes(toggleBondId) ? next.filter((b) => b !== toggleBondId) : [...next, toggleBondId];
    }
    setCustomBannedBonds(next);
    setCustomBanInitialized(true);
    setBanMode("custom");
  };

  const applyRandom5Plus5ToCustom = () => {
    const bannableCores = (catalog?.bonds ?? []).filter(
      (b) => b.is_power && b.bannable && !modeInactiveSet.has(b.bond_id)
    );
    const bannableSubs = (catalog?.bonds ?? []).filter(
      (b) => !b.is_power && b.bannable && !modeInactiveSet.has(b.bond_id)
    );
    const shuffle = <T,>(arr: T[]): T[] => {
      const copy = [...arr];
      for (let i = copy.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [copy[i], copy[j]] = [copy[j], copy[i]];
      }
      return copy;
    };
    const picked = [
      ...shuffle(bannableCores).slice(0, 5).map((b) => b.bond_id),
      ...shuffle(bannableSubs).slice(0, 5).map((b) => b.bond_id),
    ];
    setCustomBannedBonds(picked);
    setCustomBanInitialized(true);
    setBanMode("custom");
  };

  const togglePackId = (packId: string) => {
    setSelectedPackIds((prev) =>
      prev.includes(packId) ? prev.filter((id) => id !== packId) : [...prev, packId]
    );
  };

  const toggleEnemyType = (et: string) => {
    setSelectedEnemyTypes((prev) => {
      if (prev.includes(et)) return prev.filter((x) => x !== et);
      if (prev.length >= 3) return [...prev.slice(1), et];
      return [...prev, et];
    });
  };

  const updatePresetOverride = (
    chessId: string,
    defaultSkill: number,
    defaultEquip: string,
    patch: { skill_index?: number; current_equip?: string }
  ) => {
    setSquadOverrides((prev) => {
      const cur = prev[chessId] || {};
      const nextSkill = patch.skill_index !== undefined ? patch.skill_index : (cur.skill_index ?? defaultSkill);
      const nextEquip = patch.current_equip !== undefined ? patch.current_equip : (cur.current_equip ?? defaultEquip);
      if (nextSkill === defaultSkill && nextEquip === defaultEquip) {
        const clone = { ...prev };
        delete clone[chessId];
        return clone;
      }
      return {
        ...prev,
        [chessId]: {
          ...(nextSkill !== defaultSkill ? { skill_index: nextSkill } : {}),
          ...(nextEquip !== defaultEquip ? { current_equip: nextEquip } : {}),
        },
      };
    });
  };

  const applyPreset = (preset: AutoChessPresetItem) => {
    const nextRules = normalizeCustomRules(preset.sandbox_overrides);
    setCustomRules(nextRules);
    setRulesJsonText(serializeCustomRulesJson(nextRules));
    setRulesJsonDirty(false);
    setRulesJsonError(null);
    const isVanilla =
      !nextRules.enabled &&
      (!preset.rule_overrides || preset.rule_overrides.length === 0) &&
      (!preset.client_overrides || Object.keys(preset.client_overrides).length === 0);
    if (!isVanilla) {
      if (preset.rule_overrides && preset.rule_overrides.length > 0) {
        setRuleOverridesText(JSON.stringify(preset.rule_overrides, null, 2));
      }
      if (preset.client_overrides && Object.keys(preset.client_overrides).length > 0) {
        setClientOverridesText(JSON.stringify(preset.client_overrides, null, 2));
      }
    }
    showToast(`已切换规则：${preset.name}`, "ok");
  };

  const handleApplyRulesJson = () => {
    const res = parseRulesJson(rulesJsonText, customRules.enabled, rulesJsonDirty);
    if (!res.ok) {
      setRulesJsonError(res.error);
      return;
    }
    setCustomRules(res.rules);
    setRulesJsonText(serializeCustomRulesJson(res.rules));
    setRulesJsonDirty(false);
    setRulesJsonError(null);
    showToast("已应用规则 JSON", "ok");
  };

  const handleToggleRulesMode = () => {
    if (!rulesJsonMode) {
      setRulesJsonText(serializeCustomRulesJson(customRules));
      setRulesJsonDirty(false);
      setRulesJsonError(null);
      setRulesJsonMode(true);
      return;
    }
    const res = parseRulesJson(rulesJsonText, customRules.enabled, rulesJsonDirty);
    if (!res.ok) {
      setRulesJsonError(res.error);
      return;
    }
    setCustomRules(res.rules);
    setRulesJsonText(serializeCustomRulesJson(res.rules));
    setRulesJsonDirty(false);
    setRulesJsonError(null);
    setRulesJsonMode(false);
  };

  const handleToggleRulesEnabled = (checked: boolean) => {
    if (rulesJsonMode) {
      const res = parseRulesJson(rulesJsonText, customRules.enabled, false);
      if (!res.ok) {
        setRulesJsonError(res.error);
        showToast(`自定义规则 JSON 解析失败：${res.error}`, "err");
        return;
      }
      const next: CustomRulesConfig = { ...res.rules, enabled: checked };
      setCustomRules(next);
      setRulesJsonText(serializeCustomRulesJson(next));
      setRulesJsonDirty(false);
      setRulesJsonError(null);
      return;
    }
    patchCustomRules({ enabled: checked });
  };

  const bannedCoreCount = useMemo(
    () => (catalog?.bonds ?? []).filter((b) => b.is_power && effectiveBannedBonds.has(b.bond_id)).length,
    [catalog?.bonds, effectiveBannedBonds]
  );
  const bannedSubCount = useMemo(
    () =>
      (catalog?.bonds ?? []).filter(
        (b) => !b.is_power && b.bannable && effectiveBannedBonds.has(b.bond_id)
      ).length,
    [catalog?.bonds, effectiveBannedBonds]
  );

  const validDiySelections = useMemo(
    () =>
      diySelections.filter((d) => {
        const cand = diyCandidateMap.get(d.char_id);
        return cand ? !isBondListBanned(cand.bond_ids) : true;
      }),
    [diySelections, diyCandidateMap, isBondListBanned]
  );

  const buildLaunchPayload = (opts?: { silent?: boolean }) => {
    let effectiveCustomRules = customRules;
    if (rulesJsonMode || rulesJsonDirty) {
      const parsedCustom = parseRulesJson(rulesJsonText, customRules.enabled, rulesJsonDirty);
      if (!parsedCustom.ok) {
        if (!opts?.silent) {
          setRulesJsonError(parsedCustom.error);
          showToast(`自定义规则 JSON 解析失败：${parsedCustom.error}`, "err");
        }
        return null;
      }
      effectiveCustomRules = parsedCustom.rules;
      if (!opts?.silent) {
        setCustomRules(parsedCustom.rules);
        setRulesJsonText(serializeCustomRulesJson(parsedCustom.rules));
        setRulesJsonDirty(false);
        setRulesJsonError(null);
      }
    }

    let parsedRules: Record<string, unknown>[] = [];
    let parsedClient: Record<string, unknown> = {};
    try {
      const r = JSON.parse(ruleOverridesText || "[]");
      if (!Array.isArray(r)) throw new Error("服务端规则覆盖必须是 JSON 数组");
      parsedRules = r as Record<string, unknown>[];
    } catch (e) {
      if (!opts?.silent) {
        showToast(`服务端规则 JSON 解析失败：${e instanceof Error ? e.message : String(e)}`, "err");
      }
      return null;
    }
    try {
      const c = JSON.parse(clientOverridesText || "{}");
      if (typeof c !== "object" || c === null || Array.isArray(c)) {
        throw new Error("客户端数值覆盖必须是 JSON 对象");
      }
      parsedClient = c as Record<string, unknown>;
    } catch (e) {
      if (!opts?.silent) {
        showToast(`客户端覆盖 JSON 解析失败：${e instanceof Error ? e.message : String(e)}`, "err");
      }
      return null;
    }

    const bannedPayload: string[] =
      banMode === "none"
        ? []
        : Array.from(effectiveBannedBonds).filter((b) => bondMap.get(b)?.bannable);

    if (packMountPlan && !packMountPlan.ok) {
      if (!opts?.silent) {
        showToast(packMountPlan.errors[0]?.message || "扩展包存在依赖或冲突问题", "err");
      }
      return null;
    }

    return {
      version_id: versionId || catalog?.version_id || null,
      mode_id: modeId,
      host_lan: isMultiMode,
      dedicated_only: isMultiMode && dedicatedOnly,
      nick_name: isMultiMode ? hostNickName.trim() || "房主" : "Doctor",
      stage_id: stageId,
      band_id: bandId,
      boss_id: bossId || null,
      hidden_boss_id: hiddenBossId || null,
      enemy_types: selectedEnemyTypes.length > 0 ? selectedEnemyTypes : null,
      seed,
      default_potential_rank: defaultPotentialRank,
      ban_mode: banMode,
      ban_seed: banSeed,
      ban_group_choice: banGroupChoice,
      banned_bond_ids: bannedPayload,
      diy_selections: validDiySelections,
      squad_overrides: Object.keys(squadOverrides).length > 0 ? squadOverrides : undefined,
      pack_ids: selectedPackIds.length > 0 ? selectedPackIds : undefined,
      ep_rules: selectedPackIds.includes("mech.concurrent_ep")
        ? { scope: concurrentEpScope }
        : undefined,
      sandbox_overrides: {
        ...effectiveCustomRules,
      },
      rule_overrides: parsedRules,
      client_overrides: parsedClient,
    };
  };

  const handleLaunch = async () => {
    const payload = buildLaunchPayload();
    if (!payload) return;
    setLaunching(true);
    try {
      const res = await editorApi.launchAutoChess(payload);
      wasRunningRef.current = Boolean(res.running);
      setStatus(res);
      showToast("对局启动中", "ok");
    } catch (e) {
      showToast(`启动失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setLaunching(false);
    }
  };

  const handleOpenLobby = async () => {
    const payload = buildLaunchPayload();
    if (!payload) return;
    setLaunching(true);
    try {
      const res = await editorApi.openAutoChessLobby(payload);
      hydratedPhaseRef.current = "lobby";
      prevHostSyncKeyRef.current = "";
      wasRunningRef.current = Boolean(res.running);
      setStatus(res);
      showToast("房间已创建", "ok");
    } catch (e) {
      showToast(`创建失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setLaunching(false);
    }
  };

  // Auto-push host config edits to waiting lobby so joining teammates see live updates
  const hostLobbySyncKey = useMemo(() => {
    if (status?.phase !== "lobby" || !catalog) return "";
    if (banMode === "standard" && (!banPlan || banPlan.seed !== banSeed)) return "";
    return JSON.stringify({
      versionId,
      modeId,
      stageId,
      bandId,
      bossId,
      hiddenBossId,
      selectedEnemyTypes,
      seed,
      defaultPotentialRank,
      banMode,
      banSeed,
      banGroupChoice,
      banned: Array.from(effectiveBannedBonds).sort(),
      diy: validDiySelections,
      squadOverrides,
      selectedPackIds,
      concurrentEpScope,
      customRules,
      hostNickName,
    });
  }, [
    status?.phase,
    catalog,
    banPlan,
    versionId,
    modeId,
    stageId,
    bandId,
    bossId,
    hiddenBossId,
    selectedEnemyTypes,
    seed,
    defaultPotentialRank,
    banMode,
    banSeed,
    banGroupChoice,
    effectiveBannedBonds,
    validDiySelections,
    squadOverrides,
    selectedPackIds,
    concurrentEpScope,
    customRules,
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
      const payload = buildLaunchPayload({ silent: true });
      if (!payload) return;
      void editorApi.updateAutoChessLobby(payload).catch(() => {
        /* ignore transient lobby update */
      });
    }, 400);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hostLobbySyncKey]);

  const handleInspectRemote = async (addrOverride?: string) => {
    const addr = (addrOverride ?? remoteAddress).trim();
    if (!addr) {
      showToast("请先输入房主提供的房间地址（例如 host:19101 或 https://example.com）", "err");
      return;
    }
    try {
      window.localStorage.setItem(REMOTE_ADDR_STORAGE_KEY, addr);
    } catch {
      /* ignore storage errors */
    }
    setRemoteInspecting(true);
    setRemoteInspectError(null);
    try {
      const res = await editorApi.inspectRemoteAutoChessRoom(addr);
      setRemoteInspect(res);
      setRemoteDiyOverlay(res.diy_candidates_overlay ?? null);
      showToast(`已同步房间配置（${res.room_address} · ${res.members.length}/${res.max_players} 人）`, "ok");
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setRemoteInspectError(msg);
      showToast(`读取房间失败：${msg}`, "err");
    } finally {
      setRemoteInspecting(false);
    }
  };

  const openPackTrustModalFromError = (err: unknown, fallbackAddr: string): boolean => {
    if (err instanceof ApiError && err.errorCode === "PACK_TRUST_REQUIRED") {
      const data = err.data || {};
      const packs = Array.isArray(data.pack_summaries)
        ? (data.pack_summaries as AutoChessRemotePackSummary[])
        : (remoteInspect?.pack_summaries ?? []);
      const fingerprint =
        typeof data.pack_fingerprint === "string"
          ? data.pack_fingerprint
          : (remoteInspect?.pack_fingerprint ?? "");
      const roomAddress =
        typeof data.room_address === "string" && data.room_address
          ? data.room_address
          : remoteInspect?.room_address || fallbackAddr;
      setPackRiskAck(false);
      setPackWarningModal({
        mode: "pre_join",
        roomAddress,
        packs,
        fingerprint,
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
    setLaunching(true);
    setRemoteInspectError(null);
    try {
      const res = await editorApi.joinRemoteAutoChessRoom({
        address: addr,
        nick_name: nick,
        band_id: bandId,
        diy_selections: validDiySelections,
        squad_overrides: Object.keys(squadOverrides).length > 0 ? squadOverrides : undefined,
        trust_remote_packs: trustRemotePacks,
        trusted_pack_fingerprint: trustedFingerprint || undefined,
      });
      hydratedPhaseRef.current = res.phase === "remote_lobby" ? "remote_lobby" : "none";
      prevRemoteSyncKeyRef.current = "";
      wasRunningRef.current = Boolean(res.running);
      setStatus(res);
      if (res.running) {
        showToast("已连接对局，正在启动游戏", "ok");
      } else {
        showToast("已加入远程房间大厅，等待开局", "ok");
      }
    } catch (e) {
      if (openPackTrustModalFromError(e, addr)) {
        return;
      }
      const rawMsg = e instanceof Error ? e.message : String(e);
      const msg = rawMsg.replace(/^PACK_TRUST_REQUIRED:\s*/, "");
      setRemoteInspectError(msg);
      showToast(`加入房间失败：${msg}`, "err");
    } finally {
      setLaunching(false);
    }
  };

  const handleJoinRemote = async () => {
    const addr = remoteAddress.trim();
    if (!addr) {
      showToast("请先输入服务端 / 房间地址", "err");
      return;
    }
    const nick = joinNickName.trim() || "队友";
    try {
      window.localStorage.setItem(REMOTE_ADDR_STORAGE_KEY, addr);
      window.localStorage.setItem(REMOTE_NICK_STORAGE_KEY, nick);
    } catch {
      /* ignore storage errors */
    }
    setLaunching(true);
    setRemoteInspectError(null);
    try {
      // Always fetch latest room info before joining so we inspect any unsandboxed remote packs first
      const insp = await editorApi.inspectRemoteAutoChessRoom(addr);
      setRemoteInspect(insp);
      setRemoteDiyOverlay(insp.diy_candidates_overlay ?? null);
      if (insp.requires_pack_trust) {
        setPackRiskAck(false);
        setPackWarningModal({
          mode: "pre_join",
          roomAddress: insp.room_address,
          packs: insp.pack_summaries || [],
          fingerprint: insp.pack_fingerprint || "",
        });
        setLaunching(false);
        return;
      }
      setLaunching(false);
      await executeJoinRemote(addr, nick, false, "");
    } catch (e) {
      if (openPackTrustModalFromError(e, addr)) {
        setLaunching(false);
        return;
      }
      const rawMsg = e instanceof Error ? e.message : String(e);
      const msg = rawMsg.replace(/^PACK_TRUST_REQUIRED:\s*/, "");
      setRemoteInspectError(msg);
      showToast(`连接房间失败：${msg}`, "err");
      setLaunching(false);
    }
  };

  const handleConfirmPackWarning = async () => {
    if (!packWarningModal || !packRiskAck) return;
    const modal = packWarningModal;
    setPackWarningModal(null);
    setPackRiskAck(false);
    if (modal.mode === "pre_join") {
      const addr = remoteAddress.trim();
      const nick = joinNickName.trim() || "队友";
      await executeJoinRemote(addr, nick, true, modal.fingerprint);
      return;
    }
    setLaunching(true);
    try {
      const res = await editorApi.confirmRemoteAutoChessPacks({
        trusted_pack_fingerprint: modal.fingerprint,
      });
      wasRunningRef.current = Boolean(res.running);
      setStatus(res);
      showToast("已确认扩展包风险，正在同步并启动游戏", "ok");
    } catch (e) {
      showToast(`确认失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setLaunching(false);
    }
  };

  const handleCancelPackWarning = async () => {
    const mode = packWarningModal?.mode;
    setPackWarningModal(null);
    setPackRiskAck(false);
    if (mode === "mid_lobby") {
      leavingRef.current = true;
      try {
        await handleLeaveRemote();
      } finally {
        leavingRef.current = false;
      }
    }
  };

  const handleLeaveRemote = async () => {
    leavingRef.current = true;
    manualStoppingRef.current = true;
    setStopping(true);
    try {
      const res = await editorApi.leaveRemoteAutoChessRoom();
      hydratedPhaseRef.current = "none";
      prevRemoteSyncKeyRef.current = "";
      wasRunningRef.current = Boolean(res.running);
      setStatus(res);
      showToast("已退出远程联机房间", "info");
    } catch (e) {
      showToast(`退出失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setStopping(false);
      leavingRef.current = false;
      manualStoppingRef.current = false;
    }
  };

  // Auto-sync client's band/DIY/squad/nick while waiting in remote_lobby
  const remoteLoadoutSyncKey = useMemo(() => {
    if (status?.phase !== "remote_lobby" || status.remote?.state !== "waiting" || !catalog) return "";
    return JSON.stringify({
      joinNickName,
      bandId,
      diy: validDiySelections,
      squadOverrides,
    });
  }, [status?.phase, status?.remote?.state, catalog, joinNickName, bandId, validDiySelections, squadOverrides]);

  useEffect(() => {
    if (!remoteLoadoutSyncKey || status?.phase !== "remote_lobby") {
      if (status?.phase !== "remote_lobby") prevRemoteSyncKeyRef.current = "";
      return;
    }
    if (!prevRemoteSyncKeyRef.current) {
      prevRemoteSyncKeyRef.current = remoteLoadoutSyncKey;
      return;
    }
    if (prevRemoteSyncKeyRef.current === remoteLoadoutSyncKey) return;
    prevRemoteSyncKeyRef.current = remoteLoadoutSyncKey;
    const timer = window.setTimeout(() => {
      void editorApi
        .updateRemoteAutoChessLoadout({
          nick_name: joinNickName.trim() || "队友",
          band_id: bandId,
          diy_selections: validDiySelections,
          squad_overrides: Object.keys(squadOverrides).length > 0 ? squadOverrides : undefined,
        })
        .catch(() => {
          /* ignore transient sync error */
        });
    }, 400);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [remoteLoadoutSyncKey]);

  const handleStartLobby = async () => {
    const payload = buildLaunchPayload();
    if (!payload) return;
    setLaunching(true);
    try {
      const res = await editorApi.startAutoChessLobby(payload);
      hydratedPhaseRef.current = "none";
      prevHostSyncKeyRef.current = "";
      wasRunningRef.current = Boolean(res.running);
      setStatus(res);
      const cnt = res.match?.player_count ?? 1;
      showToast(`已按当前 ${cnt} 人开局，所有队友正在自动拉起游戏`, "ok");
    } catch (e) {
      showToast(`开局失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setLaunching(false);
    }
  };

  const handleKickMember = async (uid: string) => {
    try {
      const res = await editorApi.kickAutoChessLobbyMember(uid);
      setStatus(res);
    } catch (e) {
      showToast(`移除失败：${e instanceof Error ? e.message : String(e)}`, "err");
    }
  };

  const handleStop = async () => {
    manualStoppingRef.current = true;
    setStopping(true);
    try {
      const wasLobby = status?.phase === "lobby";
      const res = await editorApi.stopAutoChess();
      hydratedPhaseRef.current = "none";
      prevHostSyncKeyRef.current = "";
      wasRunningRef.current = Boolean(res.running);
      setStatus(res);
      showToast(wasLobby ? "已关闭联机房间" : "已停止卫戍协议对局与本地服务", "info");
    } catch (e) {
      showToast(`停止失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setStopping(false);
      manualStoppingRef.current = false;
    }
  };

  if (loading) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center gap-3 bg-[#0c1018] text-slate-300">
        <Loader2 className="w-7 h-7 animate-spin text-amber-400" />
        <span className="text-sm">正在加载卫戍协议配置数据…</span>
      </div>
    );
  }

  if (error || !catalog) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center gap-3 bg-[#0c1018] text-rose-300 p-6">
        <div className="text-sm font-medium">卫戍协议目录加载失败：{error || "未知错误"}</div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadCatalog()}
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

  const coreBonds = catalog.bonds.filter((b) => b.is_power);
  const subBonds = catalog.bonds.filter((b) => !b.is_power);
  const squadOverrideCount = Object.keys(squadOverrides).length;

  return (
    <div className="flex-1 overflow-y-auto bg-[#0c1018] text-slate-200 p-5">
      <div className="max-w-7xl mx-auto space-y-5">
        {/* Header & Launch Bar */}
        <div className="flex flex-wrap items-center justify-between gap-4 pb-4 border-b border-[#1f2b3e]">
          <div className="flex items-center gap-2">
            <Crown className="w-5 h-5 text-amber-400" />
            <h1 className="text-lg font-semibold text-slate-100">卫戍协议 · 规程</h1>
            <span className="px-2 py-0.5 rounded bg-amber-500/15 border border-amber-500/30 text-amber-300 text-[11px]">
              {getVersionLabel(catalog.version_id)}
            </span>
          </div>

          <div className="flex items-center gap-2">
            {status?.phase === "lobby" && status.lobby ? (
              <>
                <button
                  type="button"
                  onClick={() => void handleStartLobby()}
                  disabled={launching || status.lobby.member_count < 1}
                  className="h-9 px-5 rounded-md bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-slate-950 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                >
                  {launching ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                  <span>开始对局（当前 {status.lobby.member_count} 人）</span>
                </button>
                <button
                  type="button"
                  onClick={() => void handleStop()}
                  disabled={stopping}
                  className="h-9 px-3.5 rounded-md bg-rose-600/90 hover:bg-rose-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                >
                  {stopping ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Square className="w-3.5 h-3.5" />}
                  <span>关闭房间</span>
                </button>
              </>
            ) : status?.phase === "remote_lobby" && status.remote ? (
              <button
                type="button"
                onClick={() => void handleLeaveRemote()}
                disabled={stopping}
                className="h-9 px-4 rounded-md bg-rose-600/90 hover:bg-rose-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
              >
                {stopping ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <LogOut className="w-3.5 h-3.5" />}
                <span>退出房间</span>
              </button>
            ) : status?.running ? (
              <button
                type="button"
                onClick={() => void handleStop()}
                disabled={stopping}
                className="h-9 px-4 rounded-md bg-rose-600 hover:bg-rose-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
              >
                {stopping ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Square className="w-3.5 h-3.5" />}
                <span>停止对局</span>
              </button>
            ) : isJoinRole ? (
              <button
                type="button"
                onClick={() => void handleJoinRemote()}
                disabled={launching || !remoteAddress.trim()}
                className="h-9 px-5 rounded-md bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-slate-950 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
              >
                {launching ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <LogIn className="w-3.5 h-3.5" />}
                <span>加入房间</span>
              </button>
            ) : isMultiMode ? (
              <button
                type="button"
                onClick={() => void handleOpenLobby()}
                disabled={launching}
                className="h-9 px-5 rounded-md bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
              >
                {launching ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Wifi className="w-3.5 h-3.5" />}
                <span>{dedicatedOnly ? "启动独立服务端" : "创建房间"}</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void handleLaunch()}
                disabled={launching}
                className="h-9 px-5 rounded-md bg-amber-500 hover:bg-amber-400 disabled:opacity-50 text-slate-950 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
              >
                {launching ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                <span>启动对局</span>
              </button>
            )}
          </div>
        </div>

        {/* Waiting Lobby Card (Host) */}
        {status?.phase === "lobby" && status.lobby && (
          <div className="p-4 rounded-xl bg-[#0e1a2b] border border-sky-500/45 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-sky-300">
                <span className="w-2 h-2 rounded-full bg-sky-400 animate-pulse" />
                <span>
                  等待大厅 · {status.lobby.member_count} / {status.lobby.max_players} 人
                </span>
              </div>
              <button
                type="button"
                onClick={() => void pollStatus()}
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-[11px] text-slate-200 flex items-center gap-1 cursor-pointer"
              >
                <RefreshCw className="w-3 h-3" />
                <span>刷新</span>
              </button>
            </div>

            {status.lobby.room_address && (
              <div className="px-3 py-2.5 rounded-lg bg-[#080d17] border border-sky-500/35 flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2.5 min-w-0">
                  <span className="text-[11px] text-slate-400 shrink-0">房间地址</span>
                  <span className="font-mono text-sm font-bold text-sky-200 select-all truncate">
                    {status.lobby.room_address}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => void copyText(status.lobby!.room_address!, "房间地址")}
                  className="h-7 px-2.5 rounded-md bg-sky-500/20 hover:bg-sky-500/30 border border-sky-400/50 text-xs text-sky-100 font-medium flex items-center gap-1.5 cursor-pointer shrink-0"
                >
                  <Copy className="w-3 h-3" />
                  <span>复制地址</span>
                </button>
              </div>
            )}

            {(status.lobby.room_config?.pack_summaries?.length ?? 0) > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                <span className="text-slate-400 flex items-center gap-1">
                  <Package className="w-3 h-3 text-sky-400" />
                  <span>已挂载扩展包</span>
                </span>
                {status.lobby.room_config!.pack_summaries!.map((pk) => (
                  <span
                    key={pk.id}
                    className="px-2 py-0.5 rounded bg-sky-500/15 border border-sky-400/40 text-sky-100"
                  >
                    {pk.name}
                  </span>
                ))}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2 text-xs">
              {status.lobby.members.map((m) => (
                <div
                  key={m.uid}
                  className="p-2.5 rounded bg-[#0b1524] border border-emerald-500/35 flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="font-semibold text-slate-100 truncate">
                      P{m.wire_index} · {m.nick_name}
                    </div>
                    <div className="text-[10px] text-slate-400 truncate">
                      {bandMap.get(m.band_id)?.name || "默认策略"}
                      {m.diy_count ? ` · 自选 ${m.diy_count}` : ""}
                    </div>
                  </div>
                  {m.is_host ? (
                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-200 shrink-0">
                      房主
                    </span>
                  ) : (
                    <button
                      type="button"
                      title="移出房间"
                      onClick={() => void handleKickMember(m.uid)}
                      className="p-1 rounded hover:bg-rose-500/20 text-slate-400 hover:text-rose-300 cursor-pointer"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
              ))}
              {status.lobby.member_count < status.lobby.max_players && (
                <div className="p-2.5 rounded bg-[#09101b] border border-dashed border-[#24344e] text-[11px] text-slate-500 flex items-center justify-center">
                  空位（最多 {status.lobby.max_players} 人）
                </div>
              )}
            </div>
          </div>
        )}

        {/* Remote Client Waiting / Syncing Card */}
        {status?.phase === "remote_lobby" && status.remote && (
          <div className="p-4 rounded-xl bg-[#0e1e26] border border-emerald-500/45 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-emerald-300">
                <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                <span>
                  {status.remote.state === "awaiting_pack_trust"
                    ? "待确认扩展包风险"
                    : status.remote.state === "syncing"
                      ? "正在同步扩展包…"
                      : status.remote.state === "launching"
                        ? "正在启动游戏…"
                        : status.remote.state === "error"
                          ? "连接异常"
                          : `等待开局 · ${status.remote.room_address}`}
                </span>
                <span className="px-1.5 py-0.5 rounded bg-emerald-500/15 border border-emerald-400/35 text-[11px] text-emerald-200 font-mono">
                  P{status.remote.wire_index} · {status.remote.nick_name}
                </span>
              </div>
              <button
                type="button"
                onClick={() => void pollStatus()}
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-[11px] text-slate-200 flex items-center gap-1 cursor-pointer"
              >
                <RefreshCw className="w-3 h-3" />
                <span>刷新</span>
              </button>
            </div>

            {status.remote.error && (
              <div className="p-2.5 rounded-lg bg-rose-950/45 border border-rose-500/45 text-xs text-rose-200 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-start gap-2 min-w-0">
                  <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
                  <span>{status.remote.error}</span>
                </div>
                <button
                  type="button"
                  disabled={stopping}
                  onClick={() => void handleLeaveRemote()}
                  className="h-7 px-2.5 rounded bg-rose-600/85 hover:bg-rose-500 disabled:opacity-50 text-white text-[11px] font-medium shrink-0 cursor-pointer"
                >
                  返回重新输入
                </button>
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2 text-xs">
              {status.remote.members.map((m) => (
                <div
                  key={m.uid}
                  className={`p-2.5 rounded border flex items-center justify-between gap-2 ${
                    m.uid === status.remote?.uid
                      ? "bg-emerald-950/35 border-emerald-400/60"
                      : "bg-[#0b1524] border-[#22344f]"
                  }`}
                >
                  <div className="min-w-0">
                    <div className="font-semibold text-slate-100 truncate">
                      P{m.wire_index} · {m.nick_name}
                    </div>
                    <div className="text-[10px] text-slate-400 truncate">
                      {bandMap.get(m.band_id)?.name || "默认策略"}
                      {m.diy_count ? ` · 自选 ${m.diy_count}` : ""}
                    </div>
                  </div>
                  {m.is_host ? (
                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-200 shrink-0">
                      房主
                    </span>
                  ) : m.uid === status.remote?.uid ? (
                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-200 shrink-0">
                      我
                    </span>
                  ) : null}
                </div>
              ))}
            </div>

            <div className="text-[11px] text-slate-400">右侧策略与编队改动实时同步。</div>
          </div>
        )}

        {/* Remote LAN Client Running Card */}
        {status?.running && status.remote && !status.match && (
          <div className="p-4 rounded-xl bg-[#111c2b] border border-emerald-500/40 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-emerald-300">
                <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                <span>
                  远程联机对局运行中 · P{status.remote.wire_index} {status.remote.nick_name}
                </span>
                <span className="text-slate-400 font-normal">
                  房间 {status.remote.room_address}
                </span>
              </div>
              <button
                type="button"
                onClick={() => void pollStatus()}
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-[11px] text-slate-200 flex items-center gap-1 cursor-pointer"
              >
                <RefreshCw className="w-3 h-3" />
                <span>刷新状态</span>
              </button>
            </div>
            {status.remote.synced_packs.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                <span className="text-slate-400 flex items-center gap-1">
                  <Package className="w-3 h-3 text-emerald-400" />
                  <span>
                    已从房主同步 {status.remote.synced_packs.length} 个扩展包
                    {status.remote.synced_asset_count > 0 ? `（含 ${status.remote.synced_asset_count} 个资源文件）` : ""}：
                  </span>
                </span>
                {status.remote.synced_packs.map((pk) => (
                  <span
                    key={pk.id}
                    className="px-2 py-0.5 rounded bg-emerald-500/15 border border-emerald-400/35 text-emerald-100"
                  >
                    {pk.name}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Live Telemetry Card when running */}
        {status?.running && status.match && (
          <div className="p-4 rounded-xl bg-[#111c2b] border border-emerald-500/40 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-emerald-300">
                <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                <span>
                  运行中 · {getVersionLabel(status.match.version_id)} ·{" "}
                  {MATCH_STATE_LABELS[status.match.state] || status.match.state} · 第{" "}
                  {status.match.round} / {status.match.max_rounds} 回合
                </span>
                <span className="text-slate-400 font-normal">
                  {status.lan?.enabled
                    ? status.lan.room_address
                      ? `房间 ${status.lan.room_address}`
                      : status.lan.dedicated_only
                        ? "独立联机服务端"
                        : "多人联机房间"
                    : "本地对局"}
                </span>
              </div>
              <button
                type="button"
                onClick={() => void pollStatus()}
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-[11px] text-slate-200 flex items-center gap-1 cursor-pointer"
              >
                <RefreshCw className="w-3 h-3" />
                <span>刷新状态</span>
              </button>
            </div>

            {/* LAN Multiplayer Room Panel */}
            {status.lan?.enabled && (
              <div className="p-3 rounded-lg bg-[#0c1422] border border-sky-500/35 space-y-2.5 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-sky-300 font-semibold">
                    <Wifi className="w-3.5 h-3.5" />
                    <span>
                      多人联机房间（在线 {status.lan.online_count}/{status.lan.player_count} · 加载完成{" "}
                      {status.lan.loading_ready_count}/{status.lan.player_count}）
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 text-[11px] text-slate-300">
                    <span>
                      房间：{status.lan.room_address || "多人联机房间"}
                    </span>
                    {status.lan.room_address && (
                      <button
                        type="button"
                        onClick={() => void copyText(status.lan!.room_address!, "房间地址")}
                        className="px-1.5 py-0.5 rounded bg-sky-500/15 hover:bg-sky-500/25 border border-sky-500/30 text-sky-200 flex items-center gap-1 cursor-pointer"
                      >
                        <Copy className="w-3 h-3" />
                        <span>复制房间地址</span>
                      </button>
                    )}
                  </div>
                </div>

                {status.match.players && status.match.players.length > 1 && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
                    {status.match.players.map((pl) => (
                      <div
                        key={pl.index}
                        className={`p-2 rounded border ${
                          pl.online
                            ? "bg-[#0e1828] border-emerald-500/35"
                            : "bg-[#0a101b] border-[#1f2c42] opacity-75"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="font-semibold text-slate-100 truncate">
                            P{pl.wire_index} · {pl.nick_name}
                          </span>
                          <span
                            className={`text-[10px] px-1.5 py-0.5 rounded ${
                              pl.ready
                                ? "bg-emerald-500/20 text-emerald-300"
                                : pl.online
                                  ? pl.loading_ready
                                    ? "bg-sky-500/20 text-sky-300"
                                    : "bg-amber-500/20 text-amber-300"
                                  : "bg-slate-800 text-slate-400"
                            }`}
                          >
                            {pl.ready ? "已就绪" : pl.online ? (pl.loading_ready ? "在线" : "加载中") : "等待加入"}
                          </span>
                        </div>
                        <div className="mt-1 flex items-center gap-2 text-[11px] text-slate-400 font-mono">
                          <span className="text-rose-300">HP {pl.hp}/{pl.max_hp}</span>
                          <span className="text-amber-300">{pl.gold}金</span>
                          <span className="text-sky-300">Lv.{pl.shop_level}</span>
                          <span>上阵 {pl.deployed}/{pl.max_deploy}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {status.match.player && (!status.match.players || status.match.players.length <= 1) && (
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 text-xs">
                <div className="p-2 rounded bg-[#0c1320] border border-[#1f2e45]">
                  <div className="text-[10px] text-slate-400">耐久</div>
                  <div className="font-semibold text-rose-300">
                    {status.match.player.hp} / {status.match.player.max_hp}
                  </div>
                </div>
                <div className="p-2 rounded bg-[#0c1320] border border-[#1f2e45]">
                  <div className="text-[10px] text-slate-400">资金</div>
                  <div className="font-semibold text-amber-300">{status.match.player.gold}</div>
                </div>
                <div className="p-2 rounded bg-[#0c1320] border border-[#1f2e45]">
                  <div className="text-[10px] text-slate-400">商店等级</div>
                  <div className="font-semibold text-sky-300">Lv.{status.match.player.shop_level}</div>
                </div>
                <div className="p-2 rounded bg-[#0c1320] border border-[#1f2e45]">
                  <div className="text-[10px] text-slate-400">已部署 / 待部署</div>
                  <div className="font-semibold text-emerald-300">
                    {status.match.player.deployed}/{status.match.player.max_deploy} · 手牌 {status.match.player.hand}
                  </div>
                </div>
                <div className="p-2 rounded bg-[#0c1320] border border-[#1f2e45]">
                  <div className="text-[10px] text-slate-400">已激活盟约</div>
                  <div className="font-semibold text-purple-300 truncate">
                    {status.match.player.active_bonds.length > 0
                      ? status.match.player.active_bonds
                          .map((b) => `${bondMap.get(b.bond_id)?.name || b.bond_id}(${b.layer})`)
                          .join(", ")
                      : "暂无"}
                  </div>
                </div>
              </div>
            )}

            {status.match.boss_lockstep && (
              <div className="p-2.5 rounded bg-rose-950/40 border border-rose-500/30 text-xs flex items-center justify-between">
                <span className="text-rose-200 font-medium">
                  Boss 战（同步帧 #{status.match.boss_lockstep.frame_seq}）：
                  {catalog.bosses.find((b) => b.boss_id === status.match?.boss_lockstep?.boss_id)?.name ||
                    status.match.boss_lockstep.boss_id}
                </span>
                <span className="font-mono text-rose-300">
                  HP {status.match.boss_lockstep.cur_hp} / {status.match.boss_lockstep.max_hp}
                </span>
              </div>
            )}

            {status.audit_tail.length > 0 && (
              <div className="space-y-1.5">
                <button
                  type="button"
                  onClick={() => setShowAuditLog((v) => !v)}
                  className="text-[11px] text-slate-400 hover:text-slate-200 cursor-pointer"
                >
                  {showAuditLog ? "收起协议日志" : "查看协议日志"}
                </button>
                {showAuditLog && (
                  <div className="max-h-28 overflow-y-auto rounded bg-[#0a0f18] border border-[#1b273b] p-2 font-mono text-[11px] text-slate-400 space-y-0.5">
                    {status.audit_tail.slice(-8).map((ev, i) => (
                      <div key={i} className="truncate">
                        [{ev.ts.toFixed(1)}s] {ev.dir} #{ev.msg_id} R{ev.round}{" "}
                        {MATCH_STATE_LABELS[ev.state] || ev.state}: {ev.summary}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* Main 2-column configuration */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Left: Mode, Stage, Boss, Enemy Types, Potential, Sandbox & Overrides */}
          <div className="lg:col-span-5 space-y-4">
            <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-3">
              <div className="text-xs font-semibold text-slate-200 flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-1.5">
                  <Sliders className="w-3.5 h-3.5 text-sky-400" />
                  <span>对局参数</span>
                </span>
                {status?.running && (
                  <span className="text-[11px] font-normal text-amber-300/90">
                    对局进行中，参数调整将在下一局生效
                  </span>
                )}
              </div>

              <div className="space-y-2.5 text-xs">
                {multiModes.length > 0 && (
                  <div className="space-y-2 p-2.5 rounded-lg bg-[#0b111c] border border-[#223048]">
                    <div className="grid grid-cols-3 gap-1.5">
                      <button
                        type="button"
                        disabled={Boolean(status?.running || status?.phase === "lobby" || status?.phase === "remote_lobby")}
                        onClick={() => switchPlayRole("solo")}
                        className={`h-8 px-1.5 rounded text-[11px] font-medium flex items-center justify-center gap-1 cursor-pointer transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${
                          playRole === "solo"
                            ? "bg-amber-500/20 border border-amber-400/60 text-amber-200"
                            : "bg-[#111927] border border-[#24324a] text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        <Shield className="w-3 h-3 shrink-0" />
                        <span className="truncate">单人 · 规程20</span>
                      </button>
                      <button
                        type="button"
                        disabled={Boolean(status?.running || status?.phase === "lobby" || status?.phase === "remote_lobby")}
                        onClick={() => switchPlayRole("host")}
                        className={`h-8 px-1.5 rounded text-[11px] font-medium flex items-center justify-center gap-1 cursor-pointer transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${
                          playRole === "host"
                            ? "bg-sky-500/20 border border-sky-400/60 text-sky-200"
                            : "bg-[#111927] border border-[#24324a] text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        <Wifi className="w-3 h-3 shrink-0" />
                        <span className="truncate">多人 · 创建</span>
                      </button>
                      <button
                        type="button"
                        disabled={Boolean(status?.running || status?.phase === "lobby" || status?.phase === "remote_lobby")}
                        onClick={() => switchPlayRole("join")}
                        className={`h-8 px-1.5 rounded text-[11px] font-medium flex items-center justify-center gap-1 cursor-pointer transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${
                          playRole === "join"
                            ? "bg-emerald-500/20 border border-emerald-400/60 text-emerald-200"
                            : "bg-[#111927] border border-[#24324a] text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        <LogIn className="w-3 h-3 shrink-0" />
                        <span className="truncate">多人 · 加入</span>
                      </button>
                    </div>

                    {playRole === "host" && (
                      <div className="space-y-2 pt-1.5 border-t border-[#1e2a3d]">
                        <div className="flex flex-wrap items-center gap-2">
                          <label className="flex-1 min-w-[150px] flex items-center gap-2">
                            <span className="text-[11px] text-slate-400 shrink-0">房主昵称</span>
                            <input
                              type="text"
                              value={hostNickName}
                              onChange={(e) => setHostNickName(e.target.value)}
                              placeholder="房主"
                              className="flex-1 h-7 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100 text-[11px]"
                            />
                          </label>
                          <label
                            className={`flex items-center gap-1.5 text-[11px] text-slate-300 select-none shrink-0 ${
                              status?.phase === "lobby" || status?.running
                                ? "opacity-50 cursor-not-allowed"
                                : "cursor-pointer"
                            }`}
                          >
                            <input
                              type="checkbox"
                              checked={dedicatedOnly}
                              disabled={status?.phase === "lobby" || Boolean(status?.running)}
                              onChange={(e) => setDedicatedOnly(e.target.checked)}
                              className="accent-sky-400"
                            />
                            <span>无窗口服务端</span>
                          </label>
                        </div>
                      </div>
                    )}

                    {playRole === "join" && (
                      <div className="space-y-2 pt-1.5 border-t border-[#1e2a3d]">
                        <label className="block space-y-1">
                          <span className="text-[11px] text-slate-400">服务端 / 房间地址</span>
                          <div className="flex gap-1.5">
                            <input
                              type="text"
                              value={remoteAddress}
                              disabled={status?.phase === "remote_lobby" || Boolean(status?.running)}
                              onChange={(e) => setRemoteAddress(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === "Enter" && status?.phase !== "remote_lobby" && !status?.running) {
                                  void handleInspectRemote();
                                }
                              }}
                              placeholder="host:19101 或 https://example.com"
                              className="flex-1 h-8 px-2.5 rounded bg-[#0c111b] border border-emerald-500/40 text-slate-100 font-mono text-[11px] disabled:opacity-55"
                            />
                            <button
                              type="button"
                              disabled={
                                remoteInspecting ||
                                !remoteAddress.trim() ||
                                status?.phase === "remote_lobby" ||
                                Boolean(status?.running)
                              }
                              onClick={() => void handleInspectRemote()}
                              className="h-8 px-2.5 rounded bg-emerald-500/20 hover:bg-emerald-500/30 disabled:opacity-45 disabled:cursor-not-allowed border border-emerald-400/50 text-emerald-100 text-[11px] font-medium flex items-center gap-1 cursor-pointer shrink-0"
                            >
                              {remoteInspecting ? (
                                <Loader2 className="w-3 h-3 animate-spin" />
                              ) : (
                                <RefreshCw className="w-3 h-3" />
                              )}
                              <span>读取</span>
                            </button>
                          </div>
                        </label>

                        <label className="flex items-center gap-2">
                          <span className="text-[11px] text-slate-400 shrink-0">我的昵称</span>
                          <input
                            type="text"
                            value={joinNickName}
                            disabled={Boolean(status?.running)}
                            onChange={(e) => setJoinNickName(e.target.value)}
                            placeholder="队友"
                            className="flex-1 h-7 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100 text-[11px] disabled:opacity-55"
                          />
                        </label>

                        {remoteInspectError && (
                          <div className="p-2 rounded bg-rose-950/40 border border-rose-500/40 text-[11px] text-rose-200">
                            {remoteInspectError}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {isJoinRole ? (
                  effectiveRemoteConfig ? (
                    <div className="space-y-3 pt-1">
                      <div className="p-3 rounded-lg bg-[#0b1522] border border-emerald-500/35 space-y-2">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-semibold text-emerald-200">房间配置（已同步）</span>
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-500/35 text-amber-200">
                            {getVersionLabel(effectiveRemoteConfig.version_id)}
                          </span>
                        </div>
                        <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px] text-slate-300">
                          <div>
                            <span className="text-slate-400">模式：</span>
                            <span>
                              {catalog.modes.find((m) => m.mode_id === effectiveRemoteConfig.mode_id)?.name ||
                                "多人联机"}
                            </span>
                          </div>
                          <div>
                            <span className="text-slate-400">种子：</span>
                            <span className="font-mono text-sky-200">{effectiveRemoteConfig.seed ?? "-"}</span>
                          </div>
                          <div>
                            <span className="text-slate-400">禁盟：</span>
                            <span className="text-rose-200">
                              {effectiveRemoteConfig.ban_mode === "none"
                                ? "全开"
                                : `${bannedCoreCount}核+${bannedSubCount}副`}
                            </span>
                          </div>
                          <div>
                            <span className="text-slate-400">潜能：</span>
                            <span>
                              {(effectiveRemoteConfig.default_potential_rank ?? 5) >= 5 ? "满潜" : "潜能 1"}
                            </span>
                          </div>
                          <div>
                            <span className="text-slate-400">领袖：</span>
                            <span>
                              {effectiveRemoteConfig.boss_id
                                ? normalBosses.find((b) => b.boss_id === effectiveRemoteConfig.boss_id)?.name ||
                                  effectiveRemoteConfig.boss_id
                                : "随机"}
                            </span>
                          </div>
                          <div>
                            <span className="text-slate-400">隐秘：</span>
                            <span>
                              {effectiveRemoteConfig.hidden_boss_id
                                ? hiddenBosses.find((b) => b.boss_id === effectiveRemoteConfig.hidden_boss_id)?.name ||
                                  effectiveRemoteConfig.hidden_boss_id
                                : "随机"}
                            </span>
                          </div>
                        </div>

                        {summarizeCustomRules(effectiveRemoteConfig.sandbox_overrides).length > 0 && (
                          <div className="pt-1.5 border-t border-[#1e2d42] flex flex-wrap gap-1">
                            {summarizeCustomRules(effectiveRemoteConfig.sandbox_overrides).map((tag) => (
                              <span
                                key={tag}
                                className="px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-500/35 text-[10px] text-amber-200"
                              >
                                {tag}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>

                      <AutoChessMapPreview
                        stages={catalog.stages}
                        stageId={effectiveRemoteConfig.stage_id || stageId}
                        readOnly
                      />

                      <div className="p-3 rounded-lg bg-[#0b111c] border border-[#223047] space-y-1.5">
                        <div className="flex items-center justify-between text-xs font-medium text-slate-200">
                          <span className="flex items-center gap-1.5">
                            <Package className="w-3.5 h-3.5 text-sky-400" />
                            <span>服务端扩展包</span>
                          </span>
                          <span className="text-[10px] text-slate-400">开局自动同步</span>
                        </div>
                        {(effectiveRemoteConfig.pack_summaries?.length ?? 0) === 0 ? (
                          <div className="text-[11px] text-slate-500">无（原版规则）</div>
                        ) : (
                          <div className="space-y-1.5">
                            {effectiveRemoteConfig.pack_summaries!.map((pk) => (
                              <div
                                key={pk.id}
                                className="p-2 rounded bg-[#0f1929] border border-sky-500/35 text-[11px]"
                              >
                                <div className="font-medium text-sky-100">{pk.name}</div>
                                {pk.description && (
                                  <div className="text-[10px] text-slate-400 mt-0.5">{pk.description}</div>
                                )}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  ) : (
                    <div className="p-3.5 rounded-lg bg-[#0b111c] border border-dashed border-[#263752] text-[11px] text-slate-400">
                      输入服务端或房主地址后点击「读取」，自动同步地图、禁盟与规则。
                    </div>
                  )
                ) : (
                  <>
                    {catalog.versions && catalog.versions.length > 0 && (
                      <label className="block space-y-1">
                        <span className="text-slate-400 flex items-center justify-between">
                          <span>规则版本</span>
                          {versionSwitching && <Loader2 className="w-3 h-3 animate-spin text-amber-400" />}
                        </span>
                        <select
                          value={versionId || catalog.version_id}
                          onChange={(e) => void handleVersionChange(e.target.value)}
                          disabled={versionSwitching || Boolean(status?.running)}
                          className="w-full h-8 px-2.5 rounded bg-[#0c111b] border border-amber-500/40 text-amber-100 disabled:opacity-50"
                        >
                          {catalog.versions.map((v) => (
                            <option key={v.version_id} value={v.version_id}>
                              {v.label}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}

                    <label className="block space-y-1">
                      <span className="text-slate-400">作战地图</span>
                      <select
                        value={stageId}
                        onChange={(e) => setStageId(e.target.value)}
                        className="w-full h-8 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100"
                      >
                        {catalog.stages.map((s) => (
                          <option key={s.stage_id} value={s.stage_id}>
                            {s.name || s.stage_id}
                            {s.preview?.feature_summary ? ` · ${s.preview.feature_summary}` : ""}
                          </option>
                        ))}
                      </select>
                    </label>

                    {/* Visual 9x4 Tactical Map Preview + 10-Map Gallery Picker */}
                    <AutoChessMapPreview
                      stages={catalog.stages}
                      stageId={stageId}
                      onSelectStage={setStageId}
                    />

                    <div className="grid grid-cols-2 gap-2.5">
                      <label className="block space-y-1">
                        <span className="text-slate-400">常规领袖 Boss</span>
                        <select
                          value={bossId}
                          onChange={(e) => setBossId(e.target.value)}
                          className="w-full h-8 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100"
                        >
                          <option value="">按种子随机</option>
                          {normalBosses.map((b) => (
                            <option key={b.boss_id} value={b.boss_id}>
                              {b.name}
                            </option>
                          ))}
                        </select>
                      </label>

                      <label className="block space-y-1">
                        <span className="text-slate-400">R15 隐秘核心</span>
                        <select
                          value={hiddenBossId}
                          onChange={(e) => setHiddenBossId(e.target.value)}
                          disabled={(selectedMode?.max_rounds ?? 14) < 15}
                          className="w-full h-8 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100 disabled:opacity-45"
                        >
                          <option value="">按种子随机</option>
                          {hiddenBosses.map((b) => (
                            <option key={b.boss_id} value={b.boss_id}>
                              {b.name}（隐秘）
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>

                    <div className="grid grid-cols-2 gap-2.5">
                      <label className="block space-y-1">
                        <span className="text-slate-400">干员默认潜能</span>
                        <select
                          value={defaultPotentialRank}
                          onChange={(e) => setDefaultPotentialRank(parseInt(e.target.value, 10))}
                          className="w-full h-8 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100"
                        >
                          <option value={5}>满潜（潜能 6）</option>
                          <option value={0}>初始（潜能 1）</option>
                        </select>
                      </label>

                      <label className="block space-y-1">
                        <span className="text-slate-400">对局随机种子</span>
                        <div className="flex gap-1">
                          <input
                            type="number"
                            value={seed}
                            onChange={(e) => {
                              const v = parseInt(e.target.value, 10);
                              setSeed(Number.isNaN(v) ? 0 : v);
                            }}
                            className="w-full h-8 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100"
                          />
                          <button
                            type="button"
                            title="随机种子"
                            onClick={() => setSeed(randomSeed())}
                            className="h-8 px-2 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 cursor-pointer"
                          >
                            <Dices className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </label>
                    </div>

                    {/* Special enemy type override */}
                    {catalog.enemy_types && catalog.enemy_types.length > 0 && (
                      <div className="space-y-1.5 pt-0.5">
                        <div className="flex items-center justify-between text-slate-400">
                          <span>特训敌人（留空随机）</span>
                          {selectedEnemyTypes.length > 0 && (
                            <button
                              type="button"
                              onClick={() => setSelectedEnemyTypes([])}
                              className="text-[11px] text-amber-400 hover:underline cursor-pointer"
                            >
                              重置
                            </button>
                          )}
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          {catalog.enemy_types.map((et) => {
                            const picked = selectedEnemyTypes.includes(et.type);
                            const shortName = et.name.replace(/^特训敌人[·・]/, "");
                            return (
                              <button
                                key={et.type}
                                type="button"
                                title={et.description}
                                onClick={() => toggleEnemyType(et.type)}
                                className={`px-2 py-0.5 rounded text-[11px] border cursor-pointer transition-colors ${
                                  picked
                                    ? "bg-sky-500/20 border-sky-400 text-sky-200"
                                    : "bg-[#0c111b] border-[#24324a] text-slate-400 hover:text-slate-200"
                                }`}
                              >
                                {shortName}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </>
                )}

                <div className="pt-1 text-[11px] text-slate-400 flex flex-wrap gap-x-3 gap-y-0.5 border-t border-[#1e2a3d]">
                  <span>
                    盟约：可用 {effectiveActiveBonds.size} / 禁用 {bannedCoreCount}+{bannedSubCount}
                  </span>
                  <span>
                    自选：{validDiySelections.length}/{diyLimit5 + diyLimit6}
                  </span>
                  {customRules.enabled && (
                    <span className="text-amber-300">
                      规则覆盖：{summarizeCustomRules(customRules as unknown as Record<string, unknown>).length} 项
                    </span>
                  )}
                </div>
              </div>
            </section>
          </div>

          {/* Right: 4 Pre-Match Tabs (BAN / Band / DIY / Preset Squad) + Packs, Sandbox & Overrides */}
          <div className="lg:col-span-7 space-y-4">
            {/* Tab Bar */}
            <div className="grid grid-cols-4 gap-1.5 p-1 rounded-xl bg-[#121926] border border-[#233044] text-xs">
              <button
                type="button"
                onClick={() => setRightTab("ban")}
                className={`h-9 px-2 rounded-lg font-medium flex items-center justify-center gap-1.5 whitespace-nowrap min-w-0 cursor-pointer transition-colors ${
                  rightTab === "ban"
                    ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Ban className="w-3.5 h-3.5 shrink-0" />
                <span>盟约禁用</span>
                <span className="text-[10px] px-1.5 py-0.2 rounded bg-slate-800/90 text-slate-300">
                  {bannedCoreCount}+{bannedSubCount}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setRightTab("band")}
                className={`h-9 px-2 rounded-lg font-medium flex items-center justify-center gap-1.5 whitespace-nowrap min-w-0 cursor-pointer transition-colors ${
                  rightTab === "band"
                    ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Shield className="w-3.5 h-3.5 shrink-0" />
                <span>开局策略</span>
              </button>

              <button
                type="button"
                onClick={() => setRightTab("diy")}
                className={`h-9 px-2 rounded-lg font-medium flex items-center justify-center gap-1.5 whitespace-nowrap min-w-0 cursor-pointer transition-colors ${
                  rightTab === "diy"
                    ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Users className="w-3.5 h-3.5 shrink-0" />
                <span>自选编队</span>
                <span className="text-[10px] px-1.5 py-0.2 rounded bg-slate-800/90 text-slate-300">
                  {validDiySelections.length}/{diyLimit5 + diyLimit6}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setRightTab("squad")}
                className={`h-9 px-2 rounded-lg font-medium flex items-center justify-center gap-1.5 whitespace-nowrap min-w-0 cursor-pointer transition-colors ${
                  rightTab === "squad"
                    ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Sliders className="w-3.5 h-3.5 shrink-0" />
                <span>预设调配</span>
                {squadOverrideCount > 0 && (
                  <span className="text-[10px] px-1.5 py-0.2 rounded bg-sky-500/25 text-sky-200">
                    {squadOverrideCount}
                  </span>
                )}
              </button>
            </div>

            {/* TAB 1: BAN 盟约 */}
            {rightTab === "ban" && (
              <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-4">
                {isJoinRole ? (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="text-emerald-200 font-medium">
                        {effectiveRemoteConfig
                          ? `已同步禁用盟约（${
                              effectiveRemoteConfig.ban_mode === "none"
                                ? "全开"
                                : effectiveRemoteConfig.ban_mode === "custom"
                                  ? "自选"
                                  : `随机 5+5 · 种子 ${effectiveRemoteConfig.ban_seed ?? "-"}`
                            }）`
                          : "请先读取房间地址"}
                      </span>
                      <span className="text-[11px] text-slate-400">由服务端同步</span>
                    </div>

                    <div className="space-y-1.5">
                      <div className="text-[11px] text-slate-400">
                        核心盟约（出战{" "}
                        <strong className="text-sky-300">
                          {coreBonds.filter((b) => !effectiveBannedBonds.has(b.bond_id)).length}
                        </strong>{" "}
                        / 禁用 <strong className="text-rose-300">{bannedCoreCount}</strong>）
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {coreBonds.map((bo) => {
                          const banned = effectiveBannedBonds.has(bo.bond_id);
                          return (
                            <span
                              key={bo.bond_id}
                              title={`${bo.name}（${bo.chess_count} 名预设干员）· ${stripRichTags(bo.desc)}`}
                              className={`px-2.5 py-1 rounded-md text-xs border flex items-center gap-1 ${
                                banned
                                  ? "bg-rose-950/40 border-rose-500/45 text-rose-300 line-through"
                                  : "bg-sky-500/15 border-sky-400/50 text-sky-100"
                              }`}
                            >
                              <span className="text-[10px] opacity-80">{banned ? "✕" : "✓"}</span>
                              <span>{bo.name}</span>
                            </span>
                          );
                        })}
                      </div>
                    </div>

                    <div className="space-y-1.5">
                      <div className="text-[11px] text-slate-400">
                        附加盟约（已禁 <strong className="text-rose-300">{bannedSubCount}</strong> 个）
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {subBonds.map((bo) => {
                          const perm = !bo.bannable;
                          const banned = effectiveBannedBonds.has(bo.bond_id);
                          return (
                            <span
                              key={bo.bond_id}
                              title={`${bo.name} · ${stripRichTags(bo.desc)}`}
                              className={`px-2.5 py-1 rounded-md text-xs border flex items-center gap-1 ${
                                banned
                                  ? "bg-rose-950/40 border-rose-500/45 text-rose-300 line-through"
                                  : perm
                                    ? "bg-amber-500/10 border-amber-500/30 text-amber-200"
                                    : "bg-slate-800/80 border-slate-600 text-slate-200"
                              }`}
                            >
                              {!perm && <span className="text-[10px] opacity-80">{banned ? "✕" : "✓"}</span>}
                              <span>{bo.name}</span>
                              {perm ? " · 常驻" : ""}
                            </span>
                          );
                        })}
                      </div>
                    </div>
                  </div>
                ) : (
                  <>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 text-xs">
                    {(
                      [
                        ["standard", "随机 5+5"],
                        ["custom", "自选禁用"],
                        ["none", "全开不禁"],
                      ] as const
                    ).map(([m, label]) => (
                      <button
                        key={m}
                        type="button"
                        onClick={() => {
                          if (m === "custom") {
                            switchToCustomBan();
                          } else {
                            setBanMode(m);
                          }
                        }}
                        className={`px-2.5 py-1.5 rounded-md border text-xs cursor-pointer transition-colors ${
                          banMode === m
                            ? "bg-amber-500/20 border-amber-500/60 text-amber-200 font-medium"
                            : "bg-[#0c111b] border-[#25334a] text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>

                  {banMode === "standard" && banPlan?.has_random_ban !== false && (
                    <button
                      type="button"
                      onClick={() => setBanSeed((s) => ((s * 1664525 + 1013904223) >>> 0) % 900000 + 1)}
                      className="px-2.5 py-1.5 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs flex items-center gap-1 cursor-pointer"
                    >
                      <Dices className="w-3.5 h-3.5 text-amber-400" />
                      <span>换一批分组</span>
                    </button>
                  )}
                </div>

                {/* Standard 5+5 Mode */}
                {banMode === "standard" && banPlan && banPlan.has_random_ban === false && (
                  <div className="space-y-3">
                    <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 text-xs text-amber-200/90 leading-relaxed">
                      当前模式（{selectedMode?.name}）采用简化盟约池，仅固定关闭以下 {banPlan.mode_inactive.length} 个盟约，不额外叠加随机 5+5 禁用。
                    </div>
                    <div className="space-y-1.5">
                      <div className="text-xs text-slate-300 font-medium">本模式固定未开放盟约</div>
                      <div className="flex flex-wrap gap-1.5">
                        {banPlan.mode_inactive.map((bid) => (
                          <span
                            key={bid}
                            className="px-2 py-0.5 rounded text-[11px] bg-slate-900 border border-slate-700 text-slate-400 line-through"
                          >
                            {bondMap.get(bid)?.name || bid}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>
                )}

                {banMode === "standard" && banPlan && banPlan.has_random_ban !== false && (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="text-slate-300 font-medium">核心盟约二选一</span>
                      <button
                        type="button"
                        onClick={() => switchToCustomBan()}
                        className="text-[11px] text-amber-400 hover:underline cursor-pointer"
                      >
                        自选微调
                      </button>
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      {([0, 1] as const).map((grpIdx) => {
                        const list = grpIdx === 0 ? banPlan.group_a : banPlan.group_b;
                        const selected = banGroupChoice === grpIdx;
                        return (
                          <div
                            key={grpIdx}
                            onClick={() => setBanGroupChoice(grpIdx)}
                            role="button"
                            tabIndex={0}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") setBanGroupChoice(grpIdx);
                            }}
                            className={`text-left p-3 rounded-lg border transition-colors cursor-pointer space-y-2 ${
                              selected
                                ? "bg-emerald-500/10 border-emerald-400/70"
                                : "bg-[#0b1019] border-[#233044] opacity-75 hover:opacity-95"
                            }`}
                          >
                            <div className="flex items-center justify-between text-xs font-semibold">
                              <span className={selected ? "text-emerald-300" : "text-slate-400"}>
                                方案 {grpIdx === 0 ? "A" : "B"}（{list.length} 核心）
                              </span>
                              <span
                                className={`text-[10px] px-1.5 py-0.5 rounded ${
                                  selected
                                    ? "bg-emerald-500/20 text-emerald-200"
                                    : "bg-rose-500/15 text-rose-300"
                                }`}
                              >
                                {selected ? "已选出战" : "本组禁用"}
                              </span>
                            </div>
                            <div className="flex flex-wrap gap-1.5">
                              {list.map((bid) => (
                                <button
                                  key={bid}
                                  type="button"
                                  title="点击直接切换该盟约并进入自选模式"
                                  onClick={(ev) => {
                                    ev.stopPropagation();
                                    switchToCustomBan(bid);
                                  }}
                                  className={`px-2 py-0.5 rounded text-[11px] border cursor-pointer transition-colors ${
                                    selected
                                      ? "bg-sky-500/15 hover:bg-sky-500/30 border-sky-400/50 text-sky-100"
                                      : "bg-slate-900 hover:bg-slate-800 border-slate-700 text-slate-400 line-through"
                                  }`}
                                >
                                  {bondMap.get(bid)?.name || bid}
                                </button>
                              ))}
                            </div>
                          </div>
                        );
                      })}
                    </div>

                    <div className="space-y-1.5 pt-1">
                      <div className="text-xs text-slate-300 font-medium">
                        附加盟约（已禁 {banPlan.banned_sub.length} 个）
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {subBonds.map((bo) => {
                          const banned = effectiveBannedBonds.has(bo.bond_id);
                          const perm = !bo.bannable && !modeInactiveSet.has(bo.bond_id);
                          return (
                            <button
                              key={bo.bond_id}
                              type="button"
                              disabled={perm || modeInactiveSet.has(bo.bond_id)}
                              title={
                                perm
                                  ? `${stripRichTags(bo.desc)}（常驻不可禁）`
                                  : `${stripRichTags(bo.desc)}（点击进入自选并切换）`
                              }
                              onClick={() => switchToCustomBan(bo.bond_id)}
                              className={`px-2 py-1 rounded text-[11px] border transition-colors ${
                                perm || modeInactiveSet.has(bo.bond_id)
                                  ? "cursor-default"
                                  : "cursor-pointer hover:brightness-115"
                              } ${
                                banned
                                  ? "bg-rose-950/30 border-rose-500/35 text-rose-300/80 line-through"
                                  : perm
                                    ? "bg-amber-500/10 border-amber-500/30 text-amber-200"
                                    : "bg-slate-800/70 border-slate-600 text-slate-200"
                              }`}
                            >
                              {bo.name}
                              {perm ? " · 常驻" : ""}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  </div>
                )}

                {/* Custom Click-to-Ban Mode */}
                {banMode === "custom" && (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="text-slate-300 font-medium">点击切换禁用状态</span>
                      <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                        <button
                          type="button"
                          onClick={applyRandom5Plus5ToCustom}
                          className="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 cursor-pointer flex items-center gap-1"
                        >
                          <Dices className="w-3 h-3 text-amber-400" />
                          <span>随机 5+5</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setCustomBanInitialized(true);
                            setCustomBannedBonds([]);
                          }}
                          className="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-amber-300 cursor-pointer"
                        >
                          清空禁用
                        </button>
                      </div>
                    </div>

                    {bannedCoreCount >= coreBonds.filter((b) => !modeInactiveSet.has(b.bond_id)).length && (
                      <div className="p-2 rounded-md bg-amber-950/40 border border-amber-500/40 text-[11px] text-amber-200">
                        请至少保留 1 个核心盟约。
                      </div>
                    )}

                    <div className="space-y-1.5">
                      <div className="text-[11px] text-slate-400">
                        核心盟约（出战{" "}
                        <strong className="text-sky-300">
                          {coreBonds.filter((b) => !effectiveBannedBonds.has(b.bond_id)).length}
                        </strong>{" "}
                        / 禁用 <strong className="text-rose-300">{bannedCoreCount}</strong>）
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {coreBonds.map((bo) => {
                          const lockedOff = modeInactiveSet.has(bo.bond_id);
                          const banned = effectiveBannedBonds.has(bo.bond_id);
                          return (
                            <button
                              key={bo.bond_id}
                              type="button"
                              disabled={lockedOff}
                              title={`${bo.name}（${bo.chess_count} 名预设干员）· ${stripRichTags(bo.desc)}`}
                              onClick={() => toggleCustomBanBond(bo.bond_id)}
                              className={`px-2.5 py-1 rounded-md text-xs border flex items-center gap-1 cursor-pointer transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${
                                banned
                                  ? "bg-rose-950/40 hover:bg-rose-950/60 border-rose-500/50 text-rose-300 line-through"
                                  : "bg-sky-500/15 hover:bg-sky-500/25 border-sky-400/55 text-sky-100"
                              }`}
                            >
                              <span className="text-[10px] opacity-80">{banned ? "✕" : "✓"}</span>
                              <span>{bo.name}</span>
                              <span className="text-[10px] opacity-60 no-underline">({bo.chess_count})</span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                    <div className="space-y-1.5">
                      <div className="text-[11px] text-slate-400 flex items-center justify-between">
                        <span>
                          附加盟约（已禁 <strong className="text-rose-300">{bannedSubCount}</strong> 个；带「常驻」不可禁）
                        </span>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {subBonds.map((bo) => {
                          const lockedOff = modeInactiveSet.has(bo.bond_id);
                          const perm = !bo.bannable;
                          const banned = effectiveBannedBonds.has(bo.bond_id);
                          return (
                            <button
                              key={bo.bond_id}
                              type="button"
                              disabled={lockedOff || perm}
                              title={`${bo.name}（${bo.chess_count} 名预设干员）· ${stripRichTags(bo.desc)}`}
                              onClick={() => toggleCustomBanBond(bo.bond_id)}
                              className={`px-2.5 py-1 rounded-md text-xs border flex items-center gap-1 transition-colors ${
                                lockedOff || perm
                                  ? "cursor-not-allowed opacity-75"
                                  : "cursor-pointer"
                              } ${
                                banned
                                  ? "bg-rose-950/40 hover:bg-rose-950/60 border-rose-500/50 text-rose-300 line-through"
                                  : perm
                                    ? "bg-amber-500/10 border-amber-500/30 text-amber-200"
                                    : "bg-slate-800/80 hover:bg-slate-700/80 border-slate-600 text-slate-200"
                              }`}
                            >
                              {!perm && !lockedOff && (
                                <span className="text-[10px] opacity-80">{banned ? "✕" : "✓"}</span>
                              )}
                              <span>{bo.name}</span>
                              {perm && !lockedOff ? " · 常驻" : ""}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  </div>
                )}

                {banMode === "none" && (
                  <div className="p-3 rounded-lg bg-emerald-950/25 border border-emerald-500/30 text-xs text-emerald-200">
                    不禁用任何盟约。
                  </div>
                )}
                  </>
                )}

                {/* Banned Preset Operators Preview */}
                <div className="pt-2 border-t border-[#1f2c42] space-y-2">
                  <button
                    type="button"
                    onClick={() => setShowBannedOps((v) => !v)}
                    className="w-full flex items-center justify-between text-xs text-slate-300 cursor-pointer"
                  >
                    <span>
                      已排除预设干员：
                      <strong className="text-rose-300 ml-1">{bannedPresetOps.length}</strong> /{" "}
                      {catalog.preset_operators.length}
                    </span>
                    <span className="text-[11px] text-slate-400">{showBannedOps ? "收起名单" : "查看名单"}</span>
                  </button>
                  {showBannedOps && (
                    <div className="max-h-44 overflow-y-auto p-2.5 rounded-lg bg-[#0a0f18] border border-[#1d293e] flex flex-wrap gap-1.5">
                      {bannedPresetOps.length === 0 ? (
                        <span className="text-[11px] text-slate-500">无被禁预设干员</span>
                      ) : (
                        bannedPresetOps.map((op) => (
                          <span
                            key={op.chess_id}
                            className="px-2 py-0.5 rounded bg-rose-950/35 border border-rose-500/30 text-[11px] text-rose-200"
                          >
                            {TIER_ROMAN[op.chess_level]}·{op.name}
                          </span>
                        ))
                      )}
                    </div>
                  )}
                </div>
              </section>
            )}

            {/* TAB 2: 开局策略 */}
            {rightTab === "band" && (
              <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                    <Shield className="w-3.5 h-3.5 text-emerald-400" />
                    <span>策略 / 分队选择 ({filteredBands.length})</span>
                  </div>
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2" />
                    <input
                      value={bandSearch}
                      onChange={(e) => setBandSearch(e.target.value)}
                      placeholder="搜索策略名或效果…"
                      className="h-7 pl-8 pr-2.5 rounded bg-[#0c111b] border border-[#2a3952] text-xs text-slate-100 w-52"
                    />
                  </div>
                </div>

                {selectedBand && (
                  <div className="p-3 rounded-lg bg-[#0d1524] border border-amber-500/40 text-xs space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-amber-200">
                        {selectedBand.name}
                      </span>
                      <span className="flex items-center gap-2 text-[11px]">
                        <span className="flex items-center gap-1 text-rose-300">
                          <Heart className="w-3 h-3" /> {selectedBand.total_hp}
                        </span>
                        <span className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                          {selectedBand.skill_type === 2 ? `主动技能 (${selectedBand.skill_cost}金)` : "被动效果"}
                        </span>
                      </span>
                    </div>
                    <div className="text-[11px] text-slate-300 leading-relaxed whitespace-pre-line">
                      {stripRichTags(selectedBand.desc || selectedBand.skill_desc)}
                    </div>
                  </div>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-[430px] overflow-y-auto pr-1">
                  {filteredBands.map((b) => {
                    const active = b.band_id === bandId;
                    return (
                      <button
                        key={b.band_id}
                        type="button"
                        onClick={() => setBandId(b.band_id)}
                        className={`text-left p-2.5 rounded-lg border transition-colors cursor-pointer ${
                          active
                            ? "bg-amber-500/15 border-amber-500/60 text-amber-100"
                            : "bg-[#0c111b] border-[#223047] hover:border-[#364b6e] text-slate-200"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2 text-xs font-medium">
                          <span className="truncate">{b.name}</span>
                          <span className="shrink-0 text-[11px] text-rose-300 flex items-center gap-0.5">
                            <Heart className="w-3 h-3" />
                            {b.total_hp}
                          </span>
                        </div>
                        <div className="mt-1 text-[11px] text-slate-400 line-clamp-3 whitespace-pre-line">
                          {stripRichTags(b.desc || b.skill_desc)}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </section>
            )}

            {/* TAB 3: 自选编队 (DIY Ⅴ阶×2 + Ⅵ阶×2) */}
            {rightTab === "diy" && (
              <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-4">
                <div className="text-xs text-slate-400">
                  Ⅴ阶 / Ⅵ阶各限 2 名，按干员势力自动归属盟约。
                </div>

                {/* Selected DIY slots */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {(
                    [
                      [5, tier5Diy, diyLimit5, "text-amber-300 border-amber-500/35"],
                      [6, tier6Diy, diyLimit6, "text-orange-300 border-orange-500/35"],
                    ] as const
                  ).map(([tier, list, limit, accent]) => (
                    <div key={tier} className={`p-3 rounded-lg bg-[#0b1019] border ${accent} space-y-2`}>
                      <div className="text-xs font-semibold flex items-center justify-between">
                        <span>
                          {TIER_ROMAN[tier]}阶自选（{list.length} / {limit}）
                        </span>
                        <span className="text-[10px] text-slate-400 font-normal">
                          每人 {tier === 5 ? 8 : 5} 张
                        </span>
                      </div>
                      {list.length === 0 ? (
                        <div className="text-[11px] text-slate-500 py-2">从下方列表添加</div>
                      ) : (
                        <div className="space-y-2">
                          {list.map((sel) => {
                            const cand = diyCandidateMap.get(sel.char_id);
                            const bannedNow = cand ? isBondListBanned(cand.bond_ids) : false;
                            return (
                              <div
                                key={sel.char_id}
                                className={`p-2 rounded border text-xs space-y-1.5 ${
                                  bannedNow
                                    ? "bg-rose-950/30 border-rose-500/50"
                                    : "bg-[#121a29] border-[#263650]"
                                }`}
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <div className="flex items-center gap-1.5 min-w-0">
                                    <span className="font-semibold text-slate-100 truncate">
                                      {cand?.name || sel.char_id}
                                    </span>
                                    {(cand?.bond_ids ?? []).map((bid) => (
                                      <span
                                        key={bid}
                                        className="px-1.5 py-0.2 rounded bg-sky-500/15 text-sky-200 text-[10px]"
                                      >
                                        {bondMap.get(bid)?.name || bid}
                                      </span>
                                    ))}
                                    {bannedNow && (
                                      <span className="text-[10px] text-rose-300 font-medium">已禁（启动时忽略）</span>
                                    )}
                                  </div>
                                  <button
                                    type="button"
                                    onClick={() => removeDiyOperator(sel.char_id)}
                                    className="text-slate-400 hover:text-rose-300 cursor-pointer"
                                  >
                                    <X className="w-3.5 h-3.5" />
                                  </button>
                                </div>
                                <div className="grid grid-cols-2 gap-1.5">
                                  <select
                                    value={sel.skill_index}
                                    onChange={(e) =>
                                      updateDiyOperator(sel.char_id, {
                                        skill_index: parseInt(e.target.value, 10),
                                      })
                                    }
                                    className="h-7 px-1.5 rounded bg-[#0c111b] border border-[#2a3952] text-[11px] text-slate-200"
                                  >
                                    {(cand?.skills ?? []).map((sk) => (
                                      <option key={sk.skill_index} value={sk.skill_index}>
                                        {sk.skill_index + 1}技能·{sk.name}
                                      </option>
                                    ))}
                                  </select>
                                  <select
                                    value={sel.current_equip}
                                    onChange={(e) =>
                                      updateDiyOperator(sel.char_id, { current_equip: e.target.value })
                                    }
                                    className="h-7 px-1.5 rounded bg-[#0c111b] border border-[#2a3952] text-[11px] text-slate-200"
                                  >
                                    <option value="">无模组</option>
                                    {(cand?.modules ?? []).map((mod) => (
                                      <option key={mod.equip_id} value={mod.equip_id}>
                                        {mod.type_label ? `[${mod.type_label}] ` : ""}
                                        {mod.name}
                                      </option>
                                    ))}
                                  </select>
                                </div>
                                {cand?.custom_garrison_desc && (
                                  <div className="text-[10px] leading-snug text-amber-200/90 bg-amber-950/25 border border-amber-500/25 rounded px-2 py-1">
                                    <div>特质：{stripRichTags(cand.custom_garrison_desc)}</div>
                                    {cand.custom_golden_garrison_desc && (
                                      <div className="text-amber-300/80">
                                        精锐：{stripRichTags(cand.custom_golden_garrison_desc)}
                                      </div>
                                    )}
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  ))}
                </div>

                {/* DIY Candidate Browser */}
                <div className="space-y-2.5 pt-2 border-t border-[#1f2c42]">
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="relative flex-1 min-w-[160px]">
                      <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2" />
                      <input
                        value={diySearch}
                        onChange={(e) => setDiySearch(e.target.value)}
                        placeholder="搜索 6★ 或原型干员名 / 盟约…"
                        className="w-full h-7 pl-8 pr-2.5 rounded bg-[#0c111b] border border-[#2a3952] text-xs text-slate-100"
                      />
                    </div>
                    <select
                      value={diyBondFilter}
                      onChange={(e) => setDiyBondFilter(e.target.value)}
                      className="h-7 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-xs text-slate-200"
                    >
                      <option value="ALL">全部候选 ({activeDiyCandidates.length})</option>
                      <option value="emptyShip">协防干员</option>
                      <option value="SYS">精英原型干员</option>
                      {coreBonds.map((b) => (
                        <option key={b.bond_id} value={b.bond_id}>
                          {b.name}
                          {effectiveBannedBonds.has(b.bond_id) ? "（已禁）" : ""}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 max-h-72 overflow-y-auto pr-1">
                    {filteredDiyCandidates.map((cand) => {
                      const banned = isBondListBanned(cand.bond_ids);
                      const picked = diyCharSet.has(cand.char_id);
                      return (
                        <div
                          key={cand.char_id}
                          className={`flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg border text-xs ${
                            banned
                              ? "bg-[#0a0e16] border-[#1c2536] opacity-45"
                              : picked
                                ? "bg-emerald-950/30 border-emerald-500/40"
                                : "bg-[#0c111b] border-[#223047]"
                          }`}
                        >
                          <div className="min-w-0 flex items-center gap-1.5">
                            <span className="font-medium text-slate-100 truncate">{cand.name}</span>
                            {cand.custom_garrison_desc && (
                              <span
                                title={`特质：${stripRichTags(cand.custom_garrison_desc)}${cand.custom_golden_garrison_desc ? `\n精锐：${stripRichTags(cand.custom_golden_garrison_desc)}` : ""}`}
                                className="shrink-0 px-1 py-0.2 rounded bg-amber-500/20 border border-amber-500/40 text-amber-200 text-[10px]"
                              >
                                特质
                              </span>
                            )}
                            {cand.bond_ids.map((bid) => (
                              <span
                                key={bid}
                                className={`shrink-0 px-1.5 py-0.2 rounded text-[10px] ${
                                  effectiveBannedBonds.has(bid)
                                    ? "bg-rose-950/50 text-rose-300 line-through"
                                    : bid === "emptyShip"
                                      ? "bg-slate-800 text-slate-300"
                                      : "bg-sky-500/15 text-sky-200"
                                }`}
                              >
                                {bondMap.get(bid)?.name || bid}
                              </span>
                            ))}
                          </div>
                          <div className="shrink-0 flex items-center gap-1">
                            {banned ? (
                              <span className="text-[10px] text-rose-400">已禁</span>
                            ) : picked ? (
                              <span className="text-[10px] text-emerald-300 flex items-center gap-0.5">
                                <Check className="w-3 h-3" /> 已选
                              </span>
                            ) : (
                              <>
                                <button
                                  type="button"
                                  disabled={tier5Diy.length >= diyLimit5}
                                  onClick={() => addDiyOperator(cand, 5)}
                                  className="px-1.5 py-0.5 rounded bg-amber-500/15 hover:bg-amber-500/30 disabled:opacity-35 text-amber-200 text-[10px] cursor-pointer"
                                >
                                  +Ⅴ
                                </button>
                                <button
                                  type="button"
                                  disabled={tier6Diy.length >= diyLimit6}
                                  onClick={() => addDiyOperator(cand, 6)}
                                  className="px-1.5 py-0.5 rounded bg-orange-500/15 hover:bg-orange-500/30 disabled:opacity-35 text-orange-200 text-[10px] cursor-pointer"
                                >
                                  +Ⅵ
                                </button>
                              </>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              </section>
            )}

            {/* TAB 4: 预设干员技能/模组调配 */}
            {rightTab === "squad" && (
              <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1">
                    {[0, 1, 2, 3, 4, 5, 6].map((t) => (
                      <button
                        key={t}
                        type="button"
                        onClick={() => setSquadTierFilter(t)}
                        className={`px-2 py-1 rounded text-[11px] cursor-pointer ${
                          squadTierFilter === t
                            ? "bg-amber-500/20 text-amber-200 border border-amber-500/50"
                            : "bg-[#0c111b] text-slate-400 border border-[#24324a]"
                        }`}
                      >
                        {t === 0 ? "全部" : `${TIER_ROMAN[t]}阶`}
                      </button>
                    ))}
                  </div>
                  <div className="flex items-center gap-2">
                    <div className="relative">
                      <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2" />
                      <input
                        value={squadSearch}
                        onChange={(e) => setSquadSearch(e.target.value)}
                        placeholder="搜索干员或盟约…"
                        className="h-7 pl-8 pr-2 rounded bg-[#0c111b] border border-[#2a3952] text-xs text-slate-100 w-40"
                      />
                    </div>
                    {squadOverrideCount > 0 && (
                      <button
                        type="button"
                        onClick={() => setSquadOverrides({})}
                        className="text-[11px] text-amber-400 hover:underline cursor-pointer"
                      >
                        重置全部 ({squadOverrideCount})
                      </button>
                    )}
                  </div>
                </div>

                <div className="space-y-1.5 max-h-[430px] overflow-y-auto pr-1">
                  {filteredPresetOps.map((op) => {
                    const banned = isBondListBanned(op.bond_ids);
                    const ov = squadOverrides[op.chess_id];
                    const curSkill = ov?.skill_index ?? op.default_skill_index;
                    const curEquip = ov?.current_equip ?? op.default_uni_equip_id;
                    const modified = Boolean(ov);
                    return (
                      <div
                        key={op.chess_id}
                        className={`grid grid-cols-12 items-center gap-2 px-2.5 py-1.5 rounded-lg border text-xs ${
                          banned
                            ? "bg-[#0a0e16] border-[#1c2536] opacity-50"
                            : modified
                              ? "bg-sky-950/25 border-sky-500/40"
                              : "bg-[#0c111b] border-[#223047]"
                        }`}
                      >
                        <div className="col-span-5 min-w-0 flex items-center gap-1.5">
                          <span className="text-[10px] px-1 rounded bg-slate-800 text-slate-300 shrink-0">
                            {TIER_ROMAN[op.chess_level]}
                          </span>
                          <span className="font-medium text-slate-100 truncate">{op.name}</span>
                          {banned && <span className="text-[10px] text-rose-400 shrink-0">已禁</span>}
                          <div className="hidden sm:flex items-center gap-1 truncate">
                            {op.bond_ids.slice(0, 2).map((bid) => (
                              <span
                                key={bid}
                                className="px-1 rounded bg-slate-800/90 text-[10px] text-slate-400 shrink-0"
                              >
                                {bondMap.get(bid)?.name || bid}
                              </span>
                            ))}
                          </div>
                        </div>

                        <div className="col-span-3">
                          <select
                            value={curSkill}
                            onChange={(e) =>
                              updatePresetOverride(op.chess_id, op.default_skill_index, op.default_uni_equip_id, {
                                skill_index: parseInt(e.target.value, 10),
                              })
                            }
                            className="w-full h-7 px-1.5 rounded bg-[#0a0f18] border border-[#2a3952] text-[11px] text-slate-200"
                          >
                            {op.skills.length > 0 ? (
                              op.skills.map((sk) => (
                                <option key={sk.skill_index} value={sk.skill_index}>
                                  {sk.skill_index + 1}·{sk.name}
                                </option>
                              ))
                            ) : (
                              <option value={curSkill}>技能 {curSkill + 1}</option>
                            )}
                          </select>
                        </div>

                        <div className="col-span-4">
                          <select
                            value={curEquip}
                            onChange={(e) =>
                              updatePresetOverride(op.chess_id, op.default_skill_index, op.default_uni_equip_id, {
                                current_equip: e.target.value,
                              })
                            }
                            className="w-full h-7 px-1.5 rounded bg-[#0a0f18] border border-[#2a3952] text-[11px] text-slate-200"
                          >
                            <option value="">无模组</option>
                            {op.modules.map((mod) => (
                              <option key={mod.equip_id} value={mod.equip_id}>
                                {mod.type_label ? `[${mod.type_label}] ` : ""}
                                {mod.name}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </section>
            )}

            {/* Packs, Sandbox Rules & Advanced JSON (Host / Solo only; in Join mode these are synced from Host) */}
            {!isJoinRole && (
              <>
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
              {/* Unified Pack Mount Picker (`ark-pack-v1`) */}
              <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-2.5">
                <div className="flex items-center justify-between">
                  <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                    <Package className="w-3.5 h-3.5 text-sky-400" />
                    <span>扩展包</span>
                    {selectedPackIds.length > 0 && (
                      <span className="text-[10px] px-1.5 py-0.2 rounded bg-sky-500/20 text-sky-200">
                        已选 {selectedPackIds.length}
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
                  <div className="text-[11px] text-slate-500">暂无可用扩展包</div>
                ) : (
                  <div className="space-y-1.5">
                    {availablePacks.map((pk) => {
                      const checked = selectedPackIds.includes(pk.id);
                      const isAutoDep =
                        !checked && Boolean(packMountPlan?.auto_dependency_ids.includes(pk.id));
                      return (
                        <div
                          key={pk.id}
                          className={`p-2 rounded-lg border text-xs transition-colors space-y-2 ${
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
                                  {pk.kind === "mechanic" ? "共享机制" : "玩法扩展"}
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

                {packMountPlan && packMountPlan.auto_dependency_ids.length > 0 && (
                  <div className="text-[11px] text-emerald-300/90">
                    自动挂载依赖：
                    {packMountPlan.auto_dependency_ids
                      .map((id) => packMountPlan.packs.find((p) => p.id === id)?.name || id)
                      .join("、")}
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

              {/* Custom Rules (Visual + Pure JSON) */}
              <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                    <Coins className="w-3.5 h-3.5 text-amber-400" />
                    <span>自定义规则</span>
                    {customRules.enabled && (
                      <span className="text-[10px] px-1.5 py-0.2 rounded bg-amber-500/20 text-amber-200">
                        {summarizeCustomRules(customRules as unknown as Record<string, unknown>).length} 项
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={handleToggleRulesMode}
                      className={`h-6 px-2 rounded border text-[11px] flex items-center gap-1 cursor-pointer transition-colors ${
                        rulesJsonMode
                          ? "bg-sky-500/20 border-sky-400/60 text-sky-200"
                          : "bg-[#0c111b] border-[#263650] text-slate-300 hover:text-slate-100"
                      }`}
                    >
                      <Code2 className="w-3 h-3" />
                      <span>{rulesJsonMode ? "可视化" : "JSON"}</span>
                    </button>
                    <label className="flex items-center gap-1.5 text-xs cursor-pointer select-none">
                      <input
                        type="checkbox"
                        checked={customRules.enabled}
                        onChange={(e) => handleToggleRulesEnabled(e.target.checked)}
                        className="accent-amber-500"
                      />
                      <span className={customRules.enabled ? "text-amber-300 font-medium" : "text-slate-400"}>
                        启用
                      </span>
                    </label>
                  </div>
                </div>

                {/* Quick rule presets */}
                {catalog.presets.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    {catalog.presets.map((p) => {
                      const isActivePreset =
                        !rulesJsonDirty &&
                        serializeCustomRulesJson(customRules) ===
                          serializeCustomRulesJson(normalizeCustomRules(p.sandbox_overrides));
                      return (
                        <button
                          key={p.id}
                          type="button"
                          title={p.description}
                          onClick={() => applyPreset(p)}
                          className={`px-2 py-0.5 rounded border text-[11px] cursor-pointer transition-colors ${
                            isActivePreset
                              ? "bg-amber-500/20 border-amber-400/65 text-amber-200 font-medium"
                              : "bg-[#0c111b] hover:bg-[#162033] border-[#24324a] hover:border-amber-500/45 text-slate-300 hover:text-amber-200"
                          }`}
                        >
                          {p.name}
                        </button>
                      );
                    })}
                  </div>
                )}

                {rulesJsonMode ? (
                  <div className="space-y-2 text-xs">
                    <textarea
                      rows={11}
                      value={rulesJsonText}
                      onChange={(e) => {
                        setRulesJsonText(e.target.value);
                        setRulesJsonDirty(true);
                        setRulesJsonError(null);
                      }}
                      spellCheck={false}
                      className="w-full p-2.5 rounded bg-[#090e17] border border-[#2a3952] font-mono text-[11px] text-slate-200 leading-relaxed"
                    />
                    {rulesJsonError && (
                      <div className="p-2 rounded bg-rose-950/40 border border-rose-500/40 text-[11px] text-rose-200">
                        {rulesJsonError}
                      </div>
                    )}
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[10px] text-slate-500">
                        支持 round_gold_curve（如 [6,8,10,12]）等全部字段
                      </span>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => void copyText(rulesJsonText, "规则 JSON")}
                          className="h-7 px-2.5 rounded bg-slate-800 hover:bg-slate-700 text-[11px] text-slate-200 cursor-pointer"
                        >
                          复制
                        </button>
                        <button
                          type="button"
                          onClick={handleApplyRulesJson}
                          className="h-7 px-3 rounded bg-amber-500/20 hover:bg-amber-500/30 border border-amber-400/60 text-[11px] text-amber-100 font-medium cursor-pointer"
                        >
                          应用 JSON
                        </button>
                      </div>
                    </div>
                  </div>
                ) : (
                  <div
                    className={`space-y-3 text-xs transition-opacity ${
                      customRules.enabled ? "" : "opacity-60"
                    }`}
                  >
                    {customRules.round_gold_curve && customRules.round_gold_curve.length > 0 && (
                      <div className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-md bg-amber-500/12 border border-amber-500/35 text-[11px] text-amber-200">
                        <span className="truncate font-mono">
                          资金曲线：[{customRules.round_gold_curve.join(", ")}]
                        </span>
                        <button
                          type="button"
                          onClick={() => patchCustomRules({ round_gold_curve: null })}
                          className="px-1.5 py-0.5 rounded bg-amber-500/20 hover:bg-amber-500/35 text-amber-100 text-[10px] shrink-0 cursor-pointer"
                        >
                          清除
                        </button>
                      </div>
                    )}

                    {/* Economy & Shop */}
                    <div className="space-y-2">
                      <div className="text-[10px] uppercase tracking-wide text-slate-500 font-semibold">
                        经济与商店
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        <label className="block space-y-1">
                          <span className="text-[11px] text-slate-400">每回合固定资金</span>
                          <NumericRuleInput
                            nullable
                            integer
                            min={0}
                            max={500}
                            placeholder="原版 4→10"
                            value={customRules.round_gold_override}
                            onCommit={(v) =>
                              editCustomRule({
                                round_gold_override: v,
                                round_gold_curve: null,
                              })
                            }
                          />
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[11px] text-slate-400">每回合额外资金</span>
                          <NumericRuleInput
                            integer
                            min={-50}
                            max={500}
                            fallback={0}
                            value={customRules.bonus_gold}
                            onCommit={(v) => editCustomRule({ bonus_gold: v ?? 0 })}
                          />
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[11px] text-slate-400">单次刷新费用</span>
                          <NumericRuleInput
                            nullable
                            integer
                            min={0}
                            max={20}
                            placeholder="原版 1"
                            disabled={customRules.infinite_refresh}
                            value={customRules.refresh_price_override}
                            onCommit={(v) => editCustomRule({ refresh_price_override: v })}
                          />
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[11px] text-slate-400">初始商店等级</span>
                          <NumericRuleInput
                            integer
                            min={1}
                            max={6}
                            fallback={1}
                            value={customRules.start_shop_level}
                            onCommit={(v) => editCustomRule({ start_shop_level: v ?? 1 })}
                          />
                        </label>
                      </div>
                      <div className="flex flex-wrap gap-x-4 gap-y-1.5 pt-0.5 text-[11px]">
                        <label className="flex items-center gap-1.5 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={customRules.coin_carry_over}
                            onChange={(e) => editCustomRule({ coin_carry_over: e.target.checked })}
                            className="accent-amber-500"
                          />
                          <span>资金保留</span>
                        </label>
                        <label className="flex items-center gap-1.5 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={customRules.infinite_refresh}
                            onChange={(e) => editCustomRule({ infinite_refresh: e.target.checked })}
                            className="accent-amber-500"
                          />
                          <span>免费刷新</span>
                        </label>
                        <label className="flex items-center gap-1.5 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={customRules.free_upgrade}
                            onChange={(e) => editCustomRule({ free_upgrade: e.target.checked })}
                            className="accent-amber-500"
                          />
                          <span>免费升本</span>
                        </label>
                      </div>
                    </div>

                    {/* Bonds & Squad */}
                    <div className="space-y-2 pt-2 border-t border-[#1e2a3d]">
                      <div className="text-[10px] uppercase tracking-wide text-slate-500 font-semibold">
                        盟约与阵容
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        <label className="block space-y-1">
                          <span className="text-[11px] text-slate-400">叠层倍率</span>
                          <NumericRuleInput
                            integer={false}
                            min={0.1}
                            max={20}
                            fallback={1}
                            value={customRules.bond_layer_multiplier}
                            onCommit={(v) => editCustomRule({ bond_layer_multiplier: v ?? 1 })}
                          />
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[11px] text-slate-400">盟约激活人数偏移</span>
                          <select
                            value={customRules.bond_threshold_delta}
                            onChange={(e) =>
                              editCustomRule({ bond_threshold_delta: parseInt(e.target.value, 10) || 0 })
                            }
                            className="w-full h-7 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100 text-[11px]"
                          >
                            <option value={-2}>-2 人</option>
                            <option value={-1}>-1 人</option>
                            <option value={0}>原版</option>
                            <option value={1}>+1 人</option>
                          </select>
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[11px] text-slate-400">干员合成张数</span>
                          <select
                            value={customRules.char_merge_count ?? ""}
                            onChange={(e) =>
                              editCustomRule({
                                char_merge_count:
                                  e.target.value === "" ? null : parseInt(e.target.value, 10),
                              })
                            }
                            className="w-full h-7 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100 text-[11px]"
                          >
                            <option value="">原版（3 张）</option>
                            <option value={2}>2 合 1</option>
                          </select>
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[11px] text-slate-400">额外上阵人数</span>
                          <NumericRuleInput
                            integer
                            min={-5}
                            max={24}
                            fallback={0}
                            value={customRules.extra_deploy_limit}
                            onCommit={(v) => editCustomRule({ extra_deploy_limit: v ?? 0 })}
                          />
                        </label>
                      </div>
                      <label className="flex items-center gap-1.5 text-[11px] cursor-pointer pt-0.5">
                        <input
                          type="checkbox"
                          checked={customRules.remove_bond_layer_cap}
                          onChange={(e) => editCustomRule({ remove_bond_layer_cap: e.target.checked })}
                          className="accent-amber-500"
                        />
                        <span>取消盟约叠层上限</span>
                      </label>
                    </div>

                    {/* HP & Boss */}
                    <div className="space-y-2 pt-2 border-t border-[#1e2a3d]">
                      <div className="text-[10px] uppercase tracking-wide text-slate-500 font-semibold">
                        耐久与 Boss
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        <label className="block space-y-1">
                          <span className="text-[11px] text-slate-400">初始额外耐久</span>
                          <NumericRuleInput
                            integer
                            min={-24}
                            max={500}
                            fallback={0}
                            value={customRules.bonus_hp}
                            onCommit={(v) => editCustomRule({ bonus_hp: v ?? 0 })}
                          />
                        </label>
                        <label className="block space-y-1">
                          <span className="text-[11px] text-slate-400">Boss 血量倍率</span>
                          <NumericRuleInput
                            integer={false}
                            min={0.05}
                            max={20}
                            fallback={1}
                            value={customRules.boss_hp_scale}
                            onCommit={(v) => editCustomRule({ boss_hp_scale: v ?? 1 })}
                          />
                        </label>
                      </div>
                      <label className="flex items-center gap-1.5 text-[11px] cursor-pointer pt-0.5">
                        <input
                          type="checkbox"
                          checked={customRules.god_mode_no_hp_loss}
                          onChange={(e) => editCustomRule({ god_mode_no_hp_loss: e.target.checked })}
                          className="accent-amber-500"
                        />
                        <span>战败不扣耐久</span>
                      </label>
                    </div>
                  </div>
                )}
              </section>
            </div>

            {/* Advanced Server + Client Modding JSON */}
            <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-2.5">
              <button
                type="button"
                onClick={() => setShowAdvanced((v) => !v)}
                className="w-full flex items-center justify-between text-xs font-semibold text-slate-200 cursor-pointer"
              >
                <span className="flex items-center gap-1.5">
                  <Wrench className="w-3.5 h-3.5 text-purple-400" />
                  <span>高级 JSON 覆盖</span>
                </span>
                <span className="text-[11px] text-slate-400">{showAdvanced ? "收起" : "展开"}</span>
              </button>

              {showAdvanced && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1 text-xs">
                  <label className="block space-y-1">
                    <span className="text-slate-400">服务端规则数组</span>
                    <textarea
                      rows={5}
                      value={ruleOverridesText}
                      onChange={(e) => setRuleOverridesText(e.target.value)}
                      spellCheck={false}
                      className="w-full p-2 rounded bg-[#0a0f18] border border-[#2a3952] font-mono text-[11px] text-slate-200"
                    />
                  </label>

                  <label className="block space-y-1">
                    <span className="text-slate-400">客户端数值对象</span>
                    <textarea
                      rows={5}
                      value={clientOverridesText}
                      onChange={(e) => setClientOverridesText(e.target.value)}
                      spellCheck={false}
                      className="w-full p-2 rounded bg-[#0a0f18] border border-[#2a3952] font-mono text-[11px] text-slate-200"
                    />
                  </label>
                </div>
              )}
            </section>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Unsandboxed Remote Pack Security Warning Modal */}
      {packWarningModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4">
          <div className="w-full max-w-lg rounded-xl bg-[#121722] border border-rose-500/60 shadow-2xl overflow-hidden">
            <div className="px-5 py-3.5 bg-rose-950/60 border-b border-rose-500/40 flex items-center gap-2.5">
              <AlertTriangle className="w-5 h-5 text-rose-400 shrink-0" />
              <div>
                <h2 className="text-sm font-bold text-rose-100">安全警告：加载远程扩展包</h2>
                <div className="text-[11px] text-rose-200/80 font-mono">{packWarningModal.roomAddress}</div>
              </div>
            </div>

            <div className="p-5 space-y-4 text-xs text-slate-200">
              <div className="p-3 rounded-lg bg-amber-950/40 border border-amber-500/45 text-amber-100 space-y-1.5 leading-relaxed">
                <div className="font-semibold text-amber-200">
                  {packWarningModal.mode === "mid_lobby"
                    ? "服务端开局时新增或变更了以下扩展包，已暂停下载："
                    : "该房间挂载了远程扩展包，开局将下载其脚本与资源文件："}
                </div>
                <ul className="list-disc pl-4 space-y-0.5 text-[11px] text-amber-100/90">
                  <li>
                    <strong>扩展包当前未做安全沙箱限制</strong>，可能包含 Lua / JS 脚本、游戏配置修改及二进制文件。
                  </li>
                  <li>
                    加载不可信来源的扩展包<strong>可能导致任意代码执行、程序崩溃、数据损坏或其他危险情况</strong>。
                  </li>
                  <li>仅在完全信任该服务端或房主时继续。</li>
                </ul>
              </div>

              <div className="space-y-1.5">
                <div className="text-[11px] text-slate-400 font-medium">
                  待加载扩展包（{packWarningModal.packs.length}）
                </div>
                <div className="max-h-40 overflow-y-auto space-y-1.5 pr-1">
                  {packWarningModal.packs.length === 0 ? (
                    <div className="p-2 rounded bg-[#0b1019] border border-[#24324a] text-[11px] text-slate-300">
                      自定义清单 / 规则覆写
                    </div>
                  ) : (
                    packWarningModal.packs.map((pk) => (
                      <div
                        key={pk.id}
                        className="p-2.5 rounded-lg bg-[#0b1019] border border-rose-500/30 space-y-0.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-slate-100">{pk.name}</span>
                          <span className="text-[10px] font-mono text-slate-400">
                            {pk.id}
                            {pk.version ? ` v${pk.version}` : ""}
                          </span>
                        </div>
                        {pk.description && (
                          <div className="text-[11px] text-slate-400">{pk.description}</div>
                        )}
                      </div>
                    ))
                  )}
                </div>
              </div>

              <label className="flex items-start gap-2.5 p-2.5 rounded-lg bg-[#0c121e] border border-[#25354f] cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={packRiskAck}
                  onChange={(e) => setPackRiskAck(e.target.checked)}
                  className="mt-0.5 accent-rose-500"
                />
                <span className="text-[11px] text-slate-200 leading-snug">
                  我已了解上述风险（扩展包无沙箱限制，可能产生任何危险后果），信任此服务端并继续。
                </span>
              </label>
            </div>

            <div className="px-5 py-3 bg-[#0c111b] border-t border-[#1f2b3e] flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => void handleCancelPackWarning()}
                className="h-8 px-3.5 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium cursor-pointer"
              >
                {packWarningModal.mode === "mid_lobby" ? "拒绝并退出" : "取消"}
              </button>
              <button
                type="button"
                disabled={!packRiskAck || launching}
                onClick={() => void handleConfirmPackWarning()}
                className="h-8 px-4 rounded-md bg-rose-600 hover:bg-rose-500 disabled:opacity-40 disabled:cursor-not-allowed text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer"
              >
                {launching ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <AlertTriangle className="w-3.5 h-3.5" />}
                <span>确认并继续</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
