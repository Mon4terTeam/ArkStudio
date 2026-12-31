import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Ban,
  Check,
  ChevronLeft,
  ChevronRight,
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
  RotateCcw,
  Search,
  Shield,
  Sliders,
  Square,
  Table2,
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
  type AutoChessBossItem,
  type AutoChessCatalogResponse,
  type AutoChessDiyCandidateItem,
  type AutoChessDiySelection,
  type AutoChessPresetItem,
  type AutoChessRemoteInspectResponse,
  type AutoChessRemotePackSummary,
  type AutoChessRemoteRoomConfig,
  type AutoChessRoundDifficultyEntry,
  type AutoChessStatusResponse,
  type MountPlanResponse,
  type PackSummaryItem,
  type PackTrustChallenge,
} from "../api/client";
import { AutoChessMapPreview } from "./AutoChessMapPreview";
import { ExtensionPackPicker, type ConcurrentEpScope } from "./ExtensionPackPicker";
import { InteractiveCurveChart, type CurvePoint } from "./InteractiveCurveChart";
import { PackTrustModal } from "./PackTrustModal";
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

function formatCustomDiyTooltip(cand: AutoChessDiyCandidateItem): string {
  const lines = ["自制干员 · 开局自动挂载所需机制与资源"];
  if (cand.requires && cand.requires.length > 0) {
    lines.push(`所需依赖：${cand.requires.join("、")}`);
  }
  return lines.join("\n");
}

function randomSeed(): number {
  return Math.floor(Math.random() * 900000) + 1000;
}

type PlayRole = "solo" | "host" | "join";
type RightTab = "band" | "ban" | "diy" | "squad" | "rules";
type BanMode = "standard" | "custom" | "none";

const REMOTE_ADDR_STORAGE_KEY = "arkstudio.autochess.remote_addr";
const REMOTE_NICK_STORAGE_KEY = "arkstudio.autochess.remote_nick";

const DEFAULT_FALLBACK_ROUND_GOLD = [4, 5, 6, 7, 8, 9, 10, 11, 12, 12, 12, 12, 12, 12, 12];
const ROUND_NUMBERS_15 = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15] as const;

const DEFAULT_FALLBACK_WAVE_SCORES: Record<string, number> = {
  "1": 20840,
  "2": 73920,
  "3": 139330,
  "4": 148930,
  "5": 235420,
  "6": 295750,
  "7": 377260,
  "8": 353880,
  "9": 326060,
  "10": 405310,
  "11": 498550,
  "12": 791510,
  "13": 908910,
  "14": 229240,
  "15": 229240,
};

type DifficultyMetricKey = "hp" | "atk" | "aspd" | "mspd";

interface DiffMetricMeta {
  key: DifficultyMetricKey;
  label: string;
  shortLabel: string;
  accent: string;
  activeBtnClass: string;
  activeInputClass: string;
  step: number;
  min: number;
  max: number;
  eps: number;
  toDisplay: (e: AutoChessRoundDifficultyEntry) => number;
  fromDisplay: (v: number) => Partial<AutoChessRoundDifficultyEntry>;
  formatValue: (v: number) => string;
  formatTick: (v: number) => string;
  formatDelta: (d: number) => string;
}

const DIFF_METRICS: readonly DiffMetricMeta[] = [
  {
    key: "hp",
    label: "生命倍率",
    shortLabel: "生命",
    accent: "#fb7185",
    activeBtnClass: "bg-rose-500/20 border-rose-400/65 text-rose-100",
    activeInputClass: "border-rose-400/75 ring-1 ring-rose-400/35",
    step: 0.05,
    min: 0.1,
    max: 50,
    eps: 1e-4,
    toDisplay: (e) => cleanFloat(e.hp, 4),
    fromDisplay: (v) => ({ hp: cleanFloat(Math.max(0.1, Math.min(50, v)), 4) }),
    formatValue: (v) => `${cleanFloat(v, 2)}×`,
    formatTick: (v) => `${cleanFloat(v, 2)}×`,
    formatDelta: (d) => `${d > 0 ? "+" : ""}${cleanFloat(d, 2)}×`,
  },
  {
    key: "atk",
    label: "攻击倍率",
    shortLabel: "攻击",
    accent: "#fbbf24",
    activeBtnClass: "bg-amber-500/20 border-amber-400/65 text-amber-100",
    activeInputClass: "border-amber-400/75 ring-1 ring-amber-400/35",
    step: 0.05,
    min: 0.1,
    max: 20,
    eps: 1e-4,
    toDisplay: (e) => cleanFloat(e.atk, 4),
    fromDisplay: (v) => ({ atk: cleanFloat(Math.max(0.1, Math.min(20, v)), 4) }),
    formatValue: (v) => `${cleanFloat(v, 2)}×`,
    formatTick: (v) => `${cleanFloat(v, 2)}×`,
    formatDelta: (d) => `${d > 0 ? "+" : ""}${cleanFloat(d, 2)}×`,
  },
  {
    key: "aspd",
    label: "攻速加成",
    shortLabel: "攻速",
    accent: "#38bdf8",
    activeBtnClass: "bg-sky-500/20 border-sky-400/65 text-sky-100",
    activeInputClass: "border-sky-400/75 ring-1 ring-sky-400/35",
    step: 1,
    min: -80,
    max: 300,
    eps: 1e-3,
    toDisplay: (e) => cleanFloat(e.aspd, 2),
    fromDisplay: (v) => ({ aspd: cleanFloat(Math.max(-80, Math.min(300, v)), 2) }),
    formatValue: (v) => (v > 0 ? `+${cleanFloat(v, 2)}` : `${cleanFloat(v, 2)}`),
    formatTick: (v) => (v > 0 ? `+${cleanFloat(v, 1)}` : `${cleanFloat(v, 1)}`),
    formatDelta: (d) => `${d > 0 ? "+" : ""}${cleanFloat(d, 2)}`,
  },
  {
    key: "mspd",
    label: "移速加成",
    shortLabel: "移速%",
    accent: "#34d399",
    activeBtnClass: "bg-emerald-500/20 border-emerald-400/65 text-emerald-100",
    activeInputClass: "border-emerald-400/75 ring-1 ring-emerald-400/35",
    step: 1,
    min: -80,
    max: 300,
    eps: 1e-2,
    toDisplay: (e) => cleanFloat(e.mspd * 100, 2),
    fromDisplay: (v) => ({ mspd: cleanFloat(Math.max(-80, Math.min(300, v)) / 100, 4) }),
    formatValue: (v) => (v > 0 ? `+${cleanFloat(v, 2)}%` : `${cleanFloat(v, 2)}%`),
    formatTick: (v) => (v > 0 ? `+${cleanFloat(v, 1)}%` : `${cleanFloat(v, 1)}%`),
    formatDelta: (d) => `${d > 0 ? "+" : ""}${cleanFloat(d, 2)}%`,
  },
];

const DIFF_METRIC_MAP: Record<DifficultyMetricKey, DiffMetricMeta> = {
  hp: DIFF_METRICS[0],
  atk: DIFF_METRICS[1],
  aspd: DIFF_METRICS[2],
  mspd: DIFF_METRICS[3],
};

function isDiffEntryEqual(
  a: AutoChessRoundDifficultyEntry,
  b: AutoChessRoundDifficultyEntry
): boolean {
  return (
    Math.abs(a.hp - b.hp) <= 1e-4 &&
    Math.abs(a.atk - b.atk) <= 1e-4 &&
    Math.abs(a.aspd - b.aspd) <= 1e-3 &&
    Math.abs(a.mspd - b.mspd) <= 1e-4
  );
}

function formatWaveScoreExact(score: number): string {
  return Math.max(0, Math.round(score)).toLocaleString("en-US");
}

function formatWaveScoreAxis(score: number): string {
  const v = Math.round(score);
  if (v === 0) return "0";
  if (Math.abs(v) >= 1_000_000) {
    return `${cleanFloat(v / 1_000_000, 2)}M`;
  }
  if (Math.abs(v) >= 1_000) {
    return `${cleanFloat(v / 1_000, 1)}k`;
  }
  return String(v);
}

function getCatalogDefaultWaveScores(cat: AutoChessCatalogResponse | null): Record<string, number> {
  const out: Record<string, number> = {};
  const src = cat?.default_round_wave_slots;
  for (const r of ROUND_NUMBERS_15) {
    const rk = String(r);
    const raw = src?.[rk]?.default_score;
    if (typeof raw === "number" && Number.isFinite(raw) && raw >= 0) {
      out[rk] = Math.round(raw);
    } else {
      out[rk] = DEFAULT_FALLBACK_WAVE_SCORES[rk] ?? 0;
    }
  }
  return out;
}

function cleanFloat(n: number, digits = 4): number {
  const f = 10 ** digits;
  const r = Math.round(n * f) / f;
  return Object.is(r, -0) ? 0 : r;
}

function formatHpCompact(hp: number): string {
  const v = Math.max(0, Math.round(hp));
  if (v >= 100000000) {
    return `${cleanFloat(v / 100000000, 2)}亿`;
  }
  if (v >= 10000) {
    return `${cleanFloat(v / 10000, 2)}万`;
  }
  return v.toLocaleString("zh-CN");
}

function getCatalogDefaultRoundGold(cat: AutoChessCatalogResponse | null): number[] {
  if (Array.isArray(cat?.default_round_gold) && cat.default_round_gold.length > 0) {
    const src = cat.default_round_gold.map((x) => {
      const n = Number(x);
      return Number.isFinite(n) ? Math.max(0, Math.min(500, Math.round(n))) : 12;
    });
    const out: number[] = [];
    for (let i = 0; i < 15; i++) {
      out.push(src[i] ?? src[src.length - 1] ?? DEFAULT_FALLBACK_ROUND_GOLD[i] ?? 12);
    }
    return out;
  }
  const balGold = (cat?.default_balance?.round_base_gold as Record<string, unknown> | undefined)
    ?.default as Record<string, unknown> | undefined;
  if (balGold && typeof balGold === "object") {
    const out: number[] = [];
    let found = false;
    for (let r = 1; r <= 15; r++) {
      const raw = balGold[String(r)];
      const n = Number(raw);
      if (raw !== undefined && Number.isFinite(n)) {
        found = true;
        out.push(Math.max(0, Math.min(500, Math.round(n))));
      } else {
        out.push(DEFAULT_FALLBACK_ROUND_GOLD[r - 1] ?? 12);
      }
    }
    if (found) return out;
  }
  return [...DEFAULT_FALLBACK_ROUND_GOLD];
}

function getCatalogDefaultDifficultyCurve(
  cat: AutoChessCatalogResponse | null
): Record<string, AutoChessRoundDifficultyEntry> {
  const out: Record<string, AutoChessRoundDifficultyEntry> = {};
  const src = cat?.default_difficulty_curve;
  for (const r of ROUND_NUMBERS_15) {
    const key = String(r);
    const entry = src?.[key];
    if (entry && typeof entry === "object") {
      const hp = Number(entry.hp);
      const atk = Number(entry.atk);
      const aspd = Number(entry.aspd);
      const mspd = Number(entry.mspd);
      out[key] = {
        hp: Number.isFinite(hp) ? cleanFloat(Math.max(0.05, Math.min(100, hp)), 4) : 1,
        atk: Number.isFinite(atk) ? cleanFloat(Math.max(0.05, Math.min(50, atk)), 4) : 1,
        aspd: Number.isFinite(aspd) ? cleanFloat(Math.max(-100, Math.min(300, aspd)), 2) : 0,
        mspd: Number.isFinite(mspd) ? cleanFloat(Math.max(-0.8, Math.min(3, mspd)), 4) : 0,
      };
    } else {
      out[key] = { hp: 1, atk: 1, aspd: 0, mspd: 0 };
    }
  }
  return out;
}

interface CustomRulesConfig {
  enabled: boolean;
  // 经济与商店
  bonus_gold: number;
  round_gold_override: number | null;
  round_gold_curve: number[] | null;
  coin_carry_over: boolean;
  infinite_refresh: boolean;
  refresh_price_override: number | null;
  free_upgrade: boolean;
  start_shop_level: number;
  // 盟约与阵容
  remove_bond_layer_cap: boolean;
  bond_layer_multiplier: number;
  bond_threshold_delta: number;
  char_merge_count: number | null;
  extra_deploy_limit: number;
  // 耐久与最终 Boss
  bonus_hp: number;
  god_mode_no_hp_loss: boolean;
  boss_hp_scale: number;
  hidden_boss_hp_scale: number | null;
  boss_hp_override: number | null;
  hidden_boss_hp_override: number | null;
  boss_hp_overrides: Record<string, number> | null;
  // 每波次敌人难度曲线 (R1..R15)
  round_difficulty_curve: Record<string, AutoChessRoundDifficultyEntry> | null;
  // 每波次隐藏分 / 槽位容量 (R1..R15)
  round_wave_scores: Record<string, number> | null;
  min_replaced_enemy_count: number | null;
  max_replaced_enemy_count: number | null;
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
  hidden_boss_hp_scale: null,
  boss_hp_override: null,
  hidden_boss_hp_override: null,
  boss_hp_overrides: null,
  round_difficulty_curve: null,
  round_wave_scores: null,
  min_replaced_enemy_count: null,
  max_replaced_enemy_count: null,
};

function normalizeCustomRules(
  raw?: Record<string, unknown> | null,
  defaultWaveScores: Record<string, number> = DEFAULT_FALLBACK_WAVE_SCORES
): CustomRulesConfig {
  if (!raw || typeof raw !== "object") return { ...DEFAULT_CUSTOM_RULES };
  const parseOptInt = (v: unknown, min: number, max: number): number | null => {
    if (v === null || v === undefined || v === "") return null;
    const n = Number(v);
    if (!Number.isFinite(n)) return null;
    return Math.max(min, Math.min(max, Math.round(n)));
  };
  const parseOptFloat = (v: unknown, min: number, max: number, digits = 4): number | null => {
    if (v === null || v === undefined || v === "") return null;
    const n = Number(v);
    if (!Number.isFinite(n)) return null;
    return cleanFloat(Math.max(min, Math.min(max, n)), digits);
  };

  let curve: number[] | null = null;
  if (Array.isArray(raw.round_gold_curve) && raw.round_gold_curve.length > 0) {
    const nums = raw.round_gold_curve
      .slice(0, 30)
      .map((x) => Math.max(0, Math.min(500, Math.round(Number(x)))))
      .filter((n) => Number.isFinite(n));
    if (nums.length > 0) curve = nums;
  }

  let bossHpOverrides: Record<string, number> | null = null;
  if (
    raw.boss_hp_overrides &&
    typeof raw.boss_hp_overrides === "object" &&
    !Array.isArray(raw.boss_hp_overrides)
  ) {
    const out: Record<string, number> = {};
    for (const [k, v] of Object.entries(raw.boss_hp_overrides as Record<string, unknown>)) {
      const key = k.trim();
      const val = parseOptInt(v, 1, 2147483647);
      if (key && val !== null) out[key] = val;
    }
    if (Object.keys(out).length > 0) bossHpOverrides = out;
  }

  let roundDifficultyCurve: Record<string, AutoChessRoundDifficultyEntry> | null = null;
  if (
    raw.round_difficulty_curve &&
    typeof raw.round_difficulty_curve === "object" &&
    !Array.isArray(raw.round_difficulty_curve)
  ) {
    const entries: [number, AutoChessRoundDifficultyEntry][] = [];
    for (const [k, v] of Object.entries(raw.round_difficulty_curve as Record<string, unknown>)) {
      const r = parseInt(k, 10);
      if (!Number.isFinite(r) || r < 1 || r > 15) continue;
      if (!v || typeof v !== "object" || Array.isArray(v)) continue;
      const obj = v as Record<string, unknown>;
      const hpRaw = Number(obj.hp);
      const atkRaw = Number(obj.atk);
      const aspdRaw = Number(obj.aspd);
      const mspdRaw = Number(obj.mspd);
      entries.push([
        r,
        {
          hp: Number.isFinite(hpRaw) ? cleanFloat(Math.max(0.05, Math.min(100, hpRaw)), 4) : 1,
          atk: Number.isFinite(atkRaw) ? cleanFloat(Math.max(0.05, Math.min(50, atkRaw)), 4) : 1,
          aspd: Number.isFinite(aspdRaw) ? cleanFloat(Math.max(-100, Math.min(300, aspdRaw)), 2) : 0,
          mspd: Number.isFinite(mspdRaw) ? cleanFloat(Math.max(-0.8, Math.min(3, mspdRaw)), 4) : 0,
        },
      ]);
    }
    if (entries.length > 0) {
      entries.sort((a, b) => a[0] - b[0]);
      roundDifficultyCurve = {};
      for (const [r, entry] of entries) {
        roundDifficultyCurve[String(r)] = entry;
      }
    }
  }

  // Direct round_wave_scores (0..50000000), with transparent migration from legacy wave_score_scale / round_wave_score_scales
  const scoreMap = new Map<number, number>();
  const legacyGlobalScaleRaw = Number(raw.wave_score_scale ?? 1);
  const legacyGlobalScale =
    Number.isFinite(legacyGlobalScaleRaw) && Math.abs(legacyGlobalScaleRaw - 1) > 1e-6
      ? Math.max(0.1, Math.min(20, legacyGlobalScaleRaw))
      : null;
  const legacyRoundScales: Record<string, number> = {};
  if (
    raw.round_wave_score_scales &&
    typeof raw.round_wave_score_scales === "object" &&
    !Array.isArray(raw.round_wave_score_scales)
  ) {
    for (const [k, v] of Object.entries(raw.round_wave_score_scales as Record<string, unknown>)) {
      const r = parseInt(k, 10);
      if (!Number.isFinite(r) || r < 1 || r > 15) continue;
      const sc = parseOptFloat(v, 0.1, 20, 4);
      if (sc !== null) legacyRoundScales[String(r)] = sc;
    }
  }
  if (legacyGlobalScale !== null || Object.keys(legacyRoundScales).length > 0) {
    for (const r of ROUND_NUMBERS_15) {
      const rk = String(r);
      const sc = legacyRoundScales[rk] ?? legacyGlobalScale;
      if (sc !== null && Math.abs(sc - 1) > 1e-6) {
        const base = defaultWaveScores[rk] ?? DEFAULT_FALLBACK_WAVE_SCORES[rk] ?? 0;
        scoreMap.set(r, Math.max(0, Math.min(50_000_000, Math.round(base * sc))));
      }
    }
  }
  if (
    raw.round_wave_scores &&
    typeof raw.round_wave_scores === "object" &&
    !Array.isArray(raw.round_wave_scores)
  ) {
    for (const [k, v] of Object.entries(raw.round_wave_scores as Record<string, unknown>)) {
      const r = parseInt(k, 10);
      if (!Number.isFinite(r) || r < 1 || r > 15) continue;
      const val = parseOptInt(v, 0, 50_000_000);
      if (val !== null) scoreMap.set(r, val);
    }
  }
  let roundWaveScores: Record<string, number> | null = null;
  if (scoreMap.size > 0) {
    roundWaveScores = {};
    for (const [r, val] of Array.from(scoreMap.entries()).sort((a, b) => a[0] - b[0])) {
      roundWaveScores[String(r)] = val;
    }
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
    bond_layer_multiplier: Number.isFinite(multRaw)
      ? cleanFloat(Math.max(0.1, Math.min(20, multRaw)), 4)
      : 1,
    bond_threshold_delta: Math.max(-3, Math.min(3, Math.round(Number(raw.bond_threshold_delta ?? 0) || 0))),
    char_merge_count: parseOptInt(raw.char_merge_count, 2, 6),
    extra_deploy_limit: Math.max(-5, Math.min(24, Math.round(Number(raw.extra_deploy_limit ?? 0) || 0))),
    bonus_hp: Math.max(-24, Math.min(500, Math.round(Number(raw.bonus_hp ?? 0) || 0))),
    god_mode_no_hp_loss: Boolean(raw.god_mode_no_hp_loss),
    boss_hp_scale: Number.isFinite(bossRaw) ? cleanFloat(Math.max(0.05, Math.min(20, bossRaw)), 4) : 1,
    hidden_boss_hp_scale: parseOptFloat(raw.hidden_boss_hp_scale, 0.05, 20, 4),
    boss_hp_override: parseOptInt(raw.boss_hp_override, 1, 2147483647),
    hidden_boss_hp_override: parseOptInt(raw.hidden_boss_hp_override, 1, 2147483647),
    boss_hp_overrides: bossHpOverrides,
    round_difficulty_curve: roundDifficultyCurve,
    round_wave_scores: roundWaveScores,
    min_replaced_enemy_count: parseOptInt(raw.min_replaced_enemy_count, 1, 20),
    max_replaced_enemy_count: parseOptInt(raw.max_replaced_enemy_count, 1, 30),
  };
}

function summarizeCustomRules(
  raw?: Record<string, unknown> | null,
  defaultWaveScores: Record<string, number> = DEFAULT_FALLBACK_WAVE_SCORES
): string[] {
  const c = normalizeCustomRules(raw, defaultWaveScores);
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
  if (c.remove_bond_layer_cap) tags.push("无限叠层");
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
  if (c.boss_hp_scale !== 1) tags.push(`领袖血量 ×${c.boss_hp_scale}`);
  if (c.hidden_boss_hp_scale !== null) tags.push(`隐秘血量 ×${c.hidden_boss_hp_scale}`);
  if (c.boss_hp_override !== null) tags.push(`领袖基础 ${formatHpCompact(c.boss_hp_override)}`);
  if (c.hidden_boss_hp_override !== null) tags.push(`隐秘基础 ${formatHpCompact(c.hidden_boss_hp_override)}`);
  if (c.boss_hp_overrides && Object.keys(c.boss_hp_overrides).length > 0) {
    tags.push(`指定领袖血量 (${Object.keys(c.boss_hp_overrides).length})`);
  }
  if (c.round_difficulty_curve && Object.keys(c.round_difficulty_curve).length > 0) {
    tags.push("自定义波次难度曲线");
  }
  if (c.round_wave_scores && Object.keys(c.round_wave_scores).length > 0) {
    tags.push(`波次隐藏分 (${Object.keys(c.round_wave_scores).length}波)`);
  }
  if (c.min_replaced_enemy_count !== null && c.max_replaced_enemy_count !== null) {
    tags.push(`单槽出怪 ${c.min_replaced_enemy_count}~${c.max_replaced_enemy_count}`);
  } else if (c.min_replaced_enemy_count !== null) {
    tags.push(`单槽出怪 ≥${c.min_replaced_enemy_count}`);
  } else if (c.max_replaced_enemy_count !== null) {
    tags.push(`单槽出怪 ≤${c.max_replaced_enemy_count}`);
  }
  return tags;
}

function serializeCustomRulesObject(c: CustomRulesConfig): Record<string, unknown> {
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
  if (c.hidden_boss_hp_scale !== null) out.hidden_boss_hp_scale = c.hidden_boss_hp_scale;
  if (c.boss_hp_override !== null) out.boss_hp_override = c.boss_hp_override;
  if (c.hidden_boss_hp_override !== null) out.hidden_boss_hp_override = c.hidden_boss_hp_override;
  if (c.boss_hp_overrides && Object.keys(c.boss_hp_overrides).length > 0) {
    out.boss_hp_overrides = c.boss_hp_overrides;
  }
  if (c.round_difficulty_curve && Object.keys(c.round_difficulty_curve).length > 0) {
    out.round_difficulty_curve = c.round_difficulty_curve;
  }
  if (c.round_wave_scores && Object.keys(c.round_wave_scores).length > 0) {
    out.round_wave_scores = c.round_wave_scores;
  }
  if (c.min_replaced_enemy_count !== null) out.min_replaced_enemy_count = c.min_replaced_enemy_count;
  if (c.max_replaced_enemy_count !== null) out.max_replaced_enemy_count = c.max_replaced_enemy_count;
  return out;
}

function serializeCustomRulesJson(c: CustomRulesConfig): string {
  return JSON.stringify(serializeCustomRulesObject(c), null, 2);
}

function hasCustomRuleOverrides(c: CustomRulesConfig): boolean {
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
    c.boss_hp_scale !== DEFAULT_CUSTOM_RULES.boss_hp_scale ||
    c.hidden_boss_hp_scale !== null ||
    c.boss_hp_override !== null ||
    c.hidden_boss_hp_override !== null ||
    (c.boss_hp_overrides !== null && Object.keys(c.boss_hp_overrides).length > 0) ||
    (c.round_difficulty_curve !== null && Object.keys(c.round_difficulty_curve).length > 0) ||
    (c.round_wave_scores !== null && Object.keys(c.round_wave_scores).length > 0) ||
    c.min_replaced_enemy_count !== null ||
    c.max_replaced_enemy_count !== null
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
  className?: string;
  inputRef?: React.RefObject<HTMLInputElement | null>;
  resetKey?: string | number;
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
  className,
  inputRef,
  resetKey,
  onCommit,
}) => {
  const [draft, setDraft] = useState<string>(value === null ? "" : String(value));
  const [focused, setFocused] = useState(false);
  const dirtyRef = useRef(false);
  const prevResetKeyRef = useRef<string | number | undefined>(resetKey);

  useEffect(() => {
    const resetChanged = prevResetKeyRef.current !== resetKey;
    prevResetKeyRef.current = resetKey;
    if (resetChanged || !focused) {
      setDraft(value === null ? "" : String(value));
      if (resetChanged) dirtyRef.current = false;
    }
  }, [value, focused, resetKey]);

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
      ref={inputRef}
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
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.currentTarget.blur();
        }
      }}
      className={
        className ??
        "w-full h-7 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100 text-[11px] disabled:opacity-45"
      }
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
  const [packTrustChallenge, setPackTrustChallenge] = useState<PackTrustChallenge | null>(null);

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
  const [activeDiffMetric, setActiveDiffMetric] = useState<DifficultyMetricKey>("hp");
  const [selectedDiffRound, setSelectedDiffRound] = useState<number>(1);
  const [showDiffTable, setShowDiffTable] = useState(false);
  const [selectedWaveRound, setSelectedWaveRound] = useState<number>(1);
  const [showWaveTable, setShowWaveTable] = useState(false);
  const [remoteDiffMetric, setRemoteDiffMetric] = useState<DifficultyMetricKey>("hp");
  const [remoteDiffRound, setRemoteDiffRound] = useState<number>(1);
  const [remoteWaveRound, setRemoteWaveRound] = useState<number>(1);
  const [showRemoteRulesJson, setShowRemoteRulesJson] = useState(false);

  const diffHpInputRef = useRef<HTMLInputElement | null>(null);
  const diffAtkInputRef = useRef<HTMLInputElement | null>(null);
  const diffAspdInputRef = useRef<HTMLInputElement | null>(null);
  const diffMspdInputRef = useRef<HTMLInputElement | null>(null);
  const waveScoreInputRef = useRef<HTMLInputElement | null>(null);
  const defaultWaveScoresRef = useRef<Record<string, number>>(DEFAULT_FALLBACK_WAVE_SCORES);

  const patchCustomRules = useCallback((patch: Partial<CustomRulesConfig>) => {
    setCustomRules((prev) => {
      const next = normalizeCustomRules({ ...prev, ...patch }, defaultWaveScoresRef.current);
      setRulesJsonText(serializeCustomRulesJson(next));
      setRulesJsonDirty(false);
      setRulesJsonError(null);
      return next;
    });
  }, []);

  const editCustomRule = useCallback((patch: Partial<CustomRulesConfig>) => {
    setCustomRules((prev) => {
      const next = normalizeCustomRules(
        { ...prev, ...patch, enabled: true },
        defaultWaveScoresRef.current
      );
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
        const next = normalizeCustomRules(
          parsed as Record<string, unknown>,
          defaultWaveScoresRef.current
        );
        if (autoEnableIfNonDefault && !wasEnabled && !next.enabled && hasCustomRuleOverrides(next)) {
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
  const [packsLoading, setPacksLoading] = useState(false);
  const [selectedPackIds, setSelectedPackIds] = useState<string[]>([]);
  const [concurrentEpScope, setConcurrentEpScope] = useState<ConcurrentEpScope>("enemies");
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
        const rcWithExplicit = rc as (AutoChessRemoteRoomConfig & { explicit_pack_ids?: string[] }) | undefined;
        if (Array.isArray(rcWithExplicit?.explicit_pack_ids)) {
          setSelectedPackIds(rcWithExplicit.explicit_pack_ids);
        } else if (Array.isArray(rc?.pack_ids)) {
          setSelectedPackIds(rc.pack_ids.filter((id) => !id.startsWith("unit.")));
        }
        if (
          rc?.ep_rules?.scope === "all" ||
          rc?.ep_rules?.scope === "enemies" ||
          rc?.ep_rules?.scope === "allies" ||
          rc?.ep_rules?.scope === "none"
        ) {
          setConcurrentEpScope(rc.ep_rules.scope);
        }
        if (rc?.sandbox_overrides) {
          const nr = normalizeCustomRules(rc.sandbox_overrides, defaultWaveScoresRef.current);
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
    setPacksLoading(true);
    try {
      const res = await editorApi.fetchPacks({ mode: "autochess", exclude_kinds: ["unit"] });
      // Show AutoChess mode mods & opt-in mechanics (exclude individual unit manifests)
      const list = (res.packs || []).filter(
        (p) =>
          p.kind !== "unit" &&
          (p.kind === "mode_mod" || p.kind === "mechanic" || p.contribution_keys.includes("autochess"))
      );
      setAvailablePacks(list);
    } catch {
      /* optional pack discovery */
    } finally {
      setPacksLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCatalog();
    void loadAvailablePacks();
    void pollStatus();
  }, [loadCatalog, loadAvailablePacks, pollStatus]);

  // Live catalog overlay refresh whenever selectedPackIds changes
  const packSelectionKey = selectedPackIds.join(",");
  useEffect(() => {
    if (versionId) {
      void loadCatalog(versionId, selectedPackIds, true);
    }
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
    setPackTrustChallenge((prev) => {
      if (prev && prev.isMidLobbyChange && prev.packFingerprint === awaitingTrustFp) return prev;
      return {
        roomAddress: status.remote!.room_address,
        packFingerprint: awaitingTrustFp,
        packSummaries: status.remote!.synced_packs || [],
        isMidLobbyChange: true,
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

  const activeDiyCandidates = useMemo(() => {
    if (isJoinRole) {
      if (remoteDiyOverlay) return remoteDiyOverlay;
      return (catalog?.diy_candidates ?? []).filter((c) => !c.is_custom_unit);
    }
    return catalog?.diy_candidates ?? [];
  }, [isJoinRole, remoteDiyOverlay, catalog?.diy_candidates]);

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

  const customDiyCount = useMemo(
    () => activeDiyCandidates.filter((c) => Boolean(c.is_custom_unit)).length,
    [activeDiyCandidates]
  );

  useEffect(() => {
    if (diyBondFilter === "CUSTOM" && customDiyCount === 0) {
      setDiyBondFilter("ALL");
    }
  }, [diyBondFilter, customDiyCount]);

  const filteredDiyCandidates = useMemo(() => {
    const list = activeDiyCandidates;
    const q = diySearch.trim().toLowerCase();
    return list.filter((c) => {
      if (diyBondFilter === "CUSTOM" && !c.is_custom_unit) return false;
      if (diyBondFilter === "SYS" && !c.is_system_custom) return false;
      if (
        diyBondFilter !== "ALL" &&
        diyBondFilter !== "SYS" &&
        diyBondFilter !== "CUSTOM" &&
        !c.bond_ids.includes(diyBondFilter)
      ) {
        return false;
      }
      if (!q) return true;
      return (
        c.name.toLowerCase().includes(q) ||
        c.char_id.toLowerCase().includes(q) ||
        Boolean(c.pack_id && c.pack_id.toLowerCase().includes(q)) ||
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
    const nextRules = normalizeCustomRules(preset.sandbox_overrides, defaultWaveScoresRef.current);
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

  const handleFormatRulesJson = () => {
    try {
      const parsed = JSON.parse(rulesJsonText || "{}");
      if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
        setRulesJsonError("必须是 JSON 对象");
        return;
      }
      setRulesJsonText(JSON.stringify(parsed, null, 2));
      setRulesJsonError(null);
    } catch (e) {
      setRulesJsonError(e instanceof Error ? e.message : String(e));
    }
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

  const defaultRoundGold = useMemo(() => getCatalogDefaultRoundGold(catalog), [catalog]);
  const defaultDifficultyCurve = useMemo(() => getCatalogDefaultDifficultyCurve(catalog), [catalog]);
  const defaultWaveScores = useMemo(() => getCatalogDefaultWaveScores(catalog), [catalog]);
  defaultWaveScoresRef.current = defaultWaveScores;
  const visibleRulePresets = useMemo(
    () => (catalog?.presets ?? []).filter((p) => p.id !== "unlimited_stack"),
    [catalog?.presets]
  );

  const bossNameMap = useMemo(() => {
    const m = new Map<string, string>();
    for (const b of catalog?.bosses ?? []) {
      m.set(b.boss_id, b.name);
    }
    return m;
  }, [catalog?.bosses]);

  const getBossBaseHp = useCallback(
    (boss: AutoChessBossItem | undefined): number | null => {
      if (!boss || !boss.blood_by_mode) return null;
      const byMode = boss.blood_by_mode;
      const val =
        byMode[modeId] ??
        byMode["mode_single_20"] ??
        byMode["mode_multi_abyss"] ??
        byMode["mode_single_1"] ??
        Object.values(byMode)[0];
      return typeof val === "number" && Number.isFinite(val) && val > 0 ? val : null;
    },
    [modeId]
  );

  const r14BossPreview = useMemo(() => {
    const picked = bossId ? normalBosses.find((b) => b.boss_id === bossId) : undefined;
    const pickedBase = getBossBaseHp(picked);
    const baseValues = normalBosses
      .map((b) => getBossBaseHp(b))
      .filter((v): v is number => v !== null);
    const minBase = baseValues.length > 0 ? Math.min(...baseValues) : null;
    const maxBase = baseValues.length > 0 ? Math.max(...baseValues) : null;
    const placeholder = pickedBase
      ? `原版 ${formatHpCompact(pickedBase)}`
      : minBase !== null && maxBase !== null
        ? minBase === maxBase
          ? `原版 ${formatHpCompact(minBase)}`
          : `原版约 ${formatHpCompact(Math.round((minBase + maxBase) / 2))}`
        : "原版约 460万";

    const scale = customRules.enabled ? customRules.boss_hp_scale : 1;
    const globalOv = customRules.enabled ? customRules.boss_hp_override : null;
    const perBossOv =
      picked && customRules.enabled ? (customRules.boss_hp_overrides?.[picked.boss_id] ?? null) : null;
    const clampHp = (v: number) => Math.min(2147483647, Math.max(1, Math.round(v)));
    const multiSuffix = isMultiMode ? " · 多人×人数" : "";

    let summary: string;
    if (picked && pickedBase !== null) {
      const rawBase = perBossOv ?? globalOv ?? pickedBase;
      const eff = clampHp(rawBase * scale);
      summary =
        eff !== pickedBase
          ? `${picked.name}：单人 ${formatHpCompact(eff)}（原版 ${formatHpCompact(pickedBase)}）${multiSuffix}`
          : `${picked.name}：单人 ${formatHpCompact(eff)}${multiSuffix}`;
    } else if (globalOv !== null) {
      const eff = clampHp(globalOv * scale);
      summary = `常规领袖：单人 ${formatHpCompact(eff)}${multiSuffix}`;
    } else if (minBase !== null && maxBase !== null) {
      const minE = clampHp(minBase * scale);
      const maxE = clampHp(maxBase * scale);
      summary = `随机常规领袖：单人 ${
        minE === maxE ? formatHpCompact(minE) : `${formatHpCompact(minE)} ~ ${formatHpCompact(maxE)}`
      }${multiSuffix}`;
    } else {
      summary = `常规领袖：按当前模式基准${multiSuffix}`;
    }
    return { placeholder, summary };
  }, [bossId, normalBosses, getBossBaseHp, customRules, isMultiMode]);

  const r15BossPreview = useMemo(() => {
    const picked = hiddenBossId ? hiddenBosses.find((b) => b.boss_id === hiddenBossId) : undefined;
    const pickedBase = getBossBaseHp(picked);
    const baseValues = hiddenBosses
      .map((b) => getBossBaseHp(b))
      .filter((v): v is number => v !== null);
    const minBase = baseValues.length > 0 ? Math.min(...baseValues) : null;
    const maxBase = baseValues.length > 0 ? Math.max(...baseValues) : null;
    const placeholder = pickedBase
      ? `原版 ${formatHpCompact(pickedBase)}`
      : minBase !== null && maxBase !== null
        ? minBase === maxBase
          ? `原版 ${formatHpCompact(minBase)}`
          : `原版约 ${formatHpCompact(Math.round((minBase + maxBase) / 2))}`
        : "原版约 1408万";

    const scale = customRules.enabled
      ? (customRules.hidden_boss_hp_scale ?? customRules.boss_hp_scale)
      : 1;
    const globalOv = customRules.enabled ? customRules.hidden_boss_hp_override : null;
    const perBossOv =
      picked && customRules.enabled ? (customRules.boss_hp_overrides?.[picked.boss_id] ?? null) : null;
    const clampHp = (v: number) => Math.min(2147483647, Math.max(1, Math.round(v)));
    const multiSuffix = isMultiMode ? " · 多人×人数" : "";

    let summary: string;
    if (picked && pickedBase !== null) {
      const rawBase = perBossOv ?? globalOv ?? pickedBase;
      const eff = clampHp(rawBase * scale);
      summary =
        eff !== pickedBase
          ? `${picked.name}：单人 ${formatHpCompact(eff)}（原版 ${formatHpCompact(pickedBase)}）${multiSuffix}`
          : `${picked.name}：单人 ${formatHpCompact(eff)}${multiSuffix}`;
    } else if (globalOv !== null) {
      const eff = clampHp(globalOv * scale);
      summary = `隐秘核心：单人 ${formatHpCompact(eff)}${multiSuffix}`;
    } else if (minBase !== null && maxBase !== null) {
      const minE = clampHp(minBase * scale);
      const maxE = clampHp(maxBase * scale);
      summary = `随机隐秘核心：单人 ${
        minE === maxE ? formatHpCompact(minE) : `${formatHpCompact(minE)} ~ ${formatHpCompact(maxE)}`
      }${multiSuffix}`;
    } else {
      summary = `隐秘核心：按当前模式基准${multiSuffix}`;
    }
    return { placeholder, summary };
  }, [hiddenBossId, hiddenBosses, getBossBaseHp, customRules, isMultiMode]);

  const remoteCustomRules = useMemo(
    () => normalizeCustomRules(effectiveRemoteConfig?.sandbox_overrides, defaultWaveScores),
    [effectiveRemoteConfig?.sandbox_overrides, defaultWaveScores]
  );

  const localCustomRuleTags = useMemo(
    () => summarizeCustomRules(customRules as unknown as Record<string, unknown>, defaultWaveScores),
    [customRules, defaultWaveScores]
  );

  const remoteCustomRuleTags = useMemo(
    () => summarizeCustomRules(effectiveRemoteConfig?.sandbox_overrides, defaultWaveScores),
    [effectiveRemoteConfig?.sandbox_overrides, defaultWaveScores]
  );

  const effectiveCustomRulesEnabled = isJoinRole ? remoteCustomRules.enabled : customRules.enabled;
  const effectiveCustomRuleTags = isJoinRole ? remoteCustomRuleTags : localCustomRuleTags;

  const focusInputSoon = (ref: React.RefObject<HTMLInputElement | null>) => {
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => {
        const el = ref.current;
        if (el) {
          el.focus();
          el.select();
        }
      });
    });
  };

  const focusDiffInput = (metric: DifficultyMetricKey) => {
    const map: Record<DifficultyMetricKey, React.RefObject<HTMLInputElement | null>> = {
      hp: diffHpInputRef,
      atk: diffAtkInputRef,
      aspd: diffAspdInputRef,
      mspd: diffMspdInputRef,
    };
    focusInputSoon(map[metric]);
  };

  const updateRoundGoldCell = (idx: number, val: number) => {
    const base =
      customRules.round_gold_curve && customRules.round_gold_curve.length > 0
        ? [...customRules.round_gold_curve]
        : [...defaultRoundGold];
    while (base.length <= idx) {
      base.push(defaultRoundGold[base.length] ?? base[base.length - 1] ?? 12);
    }
    base[idx] = Math.max(0, Math.min(500, Math.round(val)));
    editCustomRule({ round_gold_curve: base, round_gold_override: null });
  };

  const commitDifficultyCurve = (next: Record<string, AutoChessRoundDifficultyEntry>) => {
    const allDefault = ROUND_NUMBERS_15.every((r) => {
      const rk = String(r);
      const def = defaultDifficultyCurve[rk] ?? { hp: 1, atk: 1, aspd: 0, mspd: 0 };
      const cur = next[rk] ?? def;
      return isDiffEntryEqual(cur, def);
    });
    if (allDefault) {
      patchCustomRules({ round_difficulty_curve: null });
      return;
    }
    editCustomRule({ round_difficulty_curve: next });
  };

  const updateDifficultyCell = (round: number, patch: Partial<AutoChessRoundDifficultyEntry>) => {
    const next: Record<string, AutoChessRoundDifficultyEntry> = {};
    for (const r of ROUND_NUMBERS_15) {
      const rk = String(r);
      const src =
        customRules.round_difficulty_curve?.[rk] ??
        defaultDifficultyCurve[rk] ?? { hp: 1, atk: 1, aspd: 0, mspd: 0 };
      next[rk] = { ...src };
    }
    const key = String(round);
    next[key] = { ...next[key], ...patch };
    commitDifficultyCurve(next);
  };

  const resetDifficultyMetric = (metric: DifficultyMetricKey) => {
    if (!customRules.round_difficulty_curve) return;
    const next: Record<string, AutoChessRoundDifficultyEntry> = {};
    for (const r of ROUND_NUMBERS_15) {
      const rk = String(r);
      const def = defaultDifficultyCurve[rk] ?? { hp: 1, atk: 1, aspd: 0, mspd: 0 };
      const src = customRules.round_difficulty_curve[rk] ?? def;
      next[rk] = { ...src, [metric]: def[metric] };
    }
    commitDifficultyCurve(next);
  };

  const resetDifficultyRound = (round: number) => {
    const def = defaultDifficultyCurve[String(round)] ?? { hp: 1, atk: 1, aspd: 0, mspd: 0 };
    updateDifficultyCell(round, def);
  };

  const updateWaveScore = (round: number, val: number | null) => {
    const rk = String(round);
    const def = defaultWaveScores[rk] ?? DEFAULT_FALLBACK_WAVE_SCORES[rk] ?? 0;
    const next: Record<string, number> = { ...(customRules.round_wave_scores ?? {}) };
    if (val === null) {
      delete next[rk];
      patchCustomRules({ round_wave_scores: Object.keys(next).length > 0 ? next : null });
      return;
    }
    const clamped = Math.max(0, Math.min(50_000_000, Math.round(val)));
    if (clamped === def) {
      delete next[rk];
      patchCustomRules({ round_wave_scores: Object.keys(next).length > 0 ? next : null });
      return;
    }
    next[rk] = clamped;
    editCustomRule({ round_wave_scores: next });
  };

  const activeDiffMeta = DIFF_METRIC_MAP[activeDiffMetric];

  const diffModifiedCounts = useMemo(() => {
    const counts: Record<DifficultyMetricKey, number> = { hp: 0, atk: 0, aspd: 0, mspd: 0 };
    if (!customRules.round_difficulty_curve) return counts;
    for (const r of ROUND_NUMBERS_15) {
      const rk = String(r);
      const def = defaultDifficultyCurve[rk] ?? { hp: 1, atk: 1, aspd: 0, mspd: 0 };
      const cur = customRules.round_difficulty_curve[rk] ?? def;
      for (const m of DIFF_METRICS) {
        if (Math.abs(m.toDisplay(cur) - m.toDisplay(def)) > m.eps) {
          counts[m.key] += 1;
        }
      }
    }
    return counts;
  }, [customRules.round_difficulty_curve, defaultDifficultyCurve]);

  const diffTotalModifiedRounds = useMemo(() => {
    if (!customRules.round_difficulty_curve) return 0;
    let total = 0;
    for (const r of ROUND_NUMBERS_15) {
      const rk = String(r);
      const def = defaultDifficultyCurve[rk] ?? { hp: 1, atk: 1, aspd: 0, mspd: 0 };
      const cur = customRules.round_difficulty_curve[rk] ?? def;
      if (!isDiffEntryEqual(cur, def)) total += 1;
    }
    return total;
  }, [customRules.round_difficulty_curve, defaultDifficultyCurve]);

  const diffChartPoints = useMemo<CurvePoint[]>(() => {
    return ROUND_NUMBERS_15.map((r) => {
      const rk = String(r);
      const def = defaultDifficultyCurve[rk] ?? { hp: 1, atk: 1, aspd: 0, mspd: 0 };
      const cur = customRules.round_difficulty_curve?.[rk] ?? def;
      const otherInfo = DIFF_METRICS.filter((m) => m.key !== activeDiffMetric)
        .map((m) => `${m.shortLabel} ${m.formatValue(m.toDisplay(cur))}`)
        .join(" · ");
      return {
        key: rk,
        label: `R${r}`,
        value: activeDiffMeta.toDisplay(cur),
        defaultValue: activeDiffMeta.toDisplay(def),
        badge: r === 14 ? "领袖" : r === 15 ? "隐秘" : undefined,
        subInfo: otherInfo,
      };
    });
  }, [customRules.round_difficulty_curve, defaultDifficultyCurve, activeDiffMetric, activeDiffMeta]);

  const waveModifiedCount = useMemo(() => {
    if (!customRules.round_wave_scores) return 0;
    let count = 0;
    for (const r of ROUND_NUMBERS_15) {
      const rk = String(r);
      const def = defaultWaveScores[rk] ?? DEFAULT_FALLBACK_WAVE_SCORES[rk] ?? 0;
      const cur = customRules.round_wave_scores[rk];
      if (cur !== undefined && cur !== def) count += 1;
    }
    return count;
  }, [customRules.round_wave_scores, defaultWaveScores]);

  const waveHasAnyCustom =
    waveModifiedCount > 0 ||
    customRules.min_replaced_enemy_count !== null ||
    customRules.max_replaced_enemy_count !== null;

  const waveChartStep = useMemo(() => {
    let peak = 0;
    for (const r of ROUND_NUMBERS_15) {
      const rk = String(r);
      const def = defaultWaveScores[rk] ?? DEFAULT_FALLBACK_WAVE_SCORES[rk] ?? 0;
      const cur = customRules.round_wave_scores?.[rk] ?? def;
      if (def > peak) peak = def;
      if (cur > peak) peak = cur;
    }
    if (peak > 5_000_000) return 50000;
    if (peak > 2_000_000) return 10000;
    return 5000;
  }, [customRules.round_wave_scores, defaultWaveScores]);

  const waveChartPoints = useMemo<CurvePoint[]>(() => {
    return ROUND_NUMBERS_15.map((r) => {
      const rk = String(r);
      const def = defaultWaveScores[rk] ?? DEFAULT_FALLBACK_WAVE_SCORES[rk] ?? 0;
      const cur = customRules.round_wave_scores?.[rk] ?? def;
      const slotInfo = catalog?.default_round_wave_slots?.[rk];
      const slots = slotInfo?.slots ?? 0;
      const avg = slots > 0 ? Math.round(cur / slots) : null;
      const parts: string[] = [];
      if (r >= 14) parts.push("领袖波次小怪");
      if (slots > 0 && avg !== null) {
        parts.push(`${slots} 槽位 · 均分 ${formatWaveScoreExact(avg)} / 槽`);
      }
      return {
        key: rk,
        label: `R${r}`,
        value: cur,
        defaultValue: def,
        badge: r === 14 ? "领袖" : r === 15 ? "隐秘" : undefined,
        subInfo: parts.length > 0 ? parts.join(" · ") : undefined,
      };
    });
  }, [customRules.round_wave_scores, defaultWaveScores, catalog?.default_round_wave_slots]);

  const remoteDiffMeta = DIFF_METRIC_MAP[remoteDiffMetric];

  const remoteDiffModifiedCounts = useMemo(() => {
    const counts: Record<DifficultyMetricKey, number> = { hp: 0, atk: 0, aspd: 0, mspd: 0 };
    if (!remoteCustomRules.round_difficulty_curve) return counts;
    for (const r of ROUND_NUMBERS_15) {
      const rk = String(r);
      const def = defaultDifficultyCurve[rk] ?? { hp: 1, atk: 1, aspd: 0, mspd: 0 };
      const cur = remoteCustomRules.round_difficulty_curve[rk] ?? def;
      for (const m of DIFF_METRICS) {
        if (Math.abs(m.toDisplay(cur) - m.toDisplay(def)) > m.eps) {
          counts[m.key] += 1;
        }
      }
    }
    return counts;
  }, [remoteCustomRules.round_difficulty_curve, defaultDifficultyCurve]);

  const remoteDiffChartPoints = useMemo<CurvePoint[]>(() => {
    if (!remoteCustomRules.round_difficulty_curve) return [];
    return ROUND_NUMBERS_15.map((r) => {
      const rk = String(r);
      const def = defaultDifficultyCurve[rk] ?? { hp: 1, atk: 1, aspd: 0, mspd: 0 };
      const cur = remoteCustomRules.round_difficulty_curve?.[rk] ?? def;
      const otherInfo = DIFF_METRICS.filter((m) => m.key !== remoteDiffMetric)
        .map((m) => `${m.shortLabel} ${m.formatValue(m.toDisplay(cur))}`)
        .join(" · ");
      return {
        key: rk,
        label: `R${r}`,
        value: remoteDiffMeta.toDisplay(cur),
        defaultValue: remoteDiffMeta.toDisplay(def),
        badge: r === 14 ? "领袖" : r === 15 ? "隐秘" : undefined,
        subInfo: otherInfo,
      };
    });
  }, [remoteCustomRules.round_difficulty_curve, defaultDifficultyCurve, remoteDiffMetric, remoteDiffMeta]);

  const remoteWaveChartPoints = useMemo<CurvePoint[]>(() => {
    if (!remoteCustomRules.round_wave_scores) return [];
    return ROUND_NUMBERS_15.map((r) => {
      const rk = String(r);
      const def = defaultWaveScores[rk] ?? DEFAULT_FALLBACK_WAVE_SCORES[rk] ?? 0;
      const cur = remoteCustomRules.round_wave_scores?.[rk] ?? def;
      const slotInfo = catalog?.default_round_wave_slots?.[rk];
      const slots = slotInfo?.slots ?? 0;
      const avg = slots > 0 ? Math.round(cur / slots) : null;
      const parts: string[] = [];
      if (r >= 14) parts.push("领袖波次小怪");
      if (slots > 0 && avg !== null) {
        parts.push(`${slots} 槽位 · 均分 ${formatWaveScoreExact(avg)} / 槽`);
      }
      return {
        key: rk,
        label: `R${r}`,
        value: cur,
        defaultValue: def,
        badge: r === 14 ? "领袖" : r === 15 ? "隐秘" : undefined,
        subInfo: parts.length > 0 ? parts.join(" · ") : undefined,
      };
    });
  }, [remoteCustomRules.round_wave_scores, defaultWaveScores, catalog?.default_round_wave_slots]);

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
        if (cand) return !isBondListBanned(cand.bond_ids);
        // When joining a remote host, never leak unshared local-only custom units
        if (isJoinRole && diyCandidateMap.size > 0) return false;
        return true;
      }),
    [diySelections, diyCandidateMap, isBondListBanned, isJoinRole]
  );

  // Live dependency & conflict resolution for explicit packs + Host & seated teammates' custom DIY units
  const diyOpIds = useMemo(
    () => Array.from(new Set(validDiySelections.map((d) => d.char_id))).sort(),
    [validDiySelections]
  );
  const lobbyGuestDiyOpIds = useMemo(() => {
    if (isJoinRole || status?.phase !== "lobby" || !status.lobby?.members) return [];
    const out: string[] = [];
    for (const m of status.lobby.members) {
      if (m.is_host) continue;
      for (const d of m.diy_selections || []) {
        const cid = String(d?.char_id || "").trim();
        if (cid && !out.includes(cid)) out.push(cid);
      }
    }
    return out;
  }, [isJoinRole, status?.phase, status?.lobby?.members]);
  const allLobbyDiyOpIds = useMemo(
    () => Array.from(new Set([...diyOpIds, ...lobbyGuestDiyOpIds])).sort(),
    [diyOpIds, lobbyGuestDiyOpIds]
  );
  const diyOpIdsKey = allLobbyDiyOpIds.join(",");
  useEffect(() => {
    if (selectedPackIds.length === 0 && allLobbyDiyOpIds.length === 0) {
      setPackMountPlan(null);
      return;
    }
    let cancelled = false;
    void editorApi
      .resolvePacks({
        mode: "autochess",
        pack_ids: selectedPackIds,
        operator_ids: allLobbyDiyOpIds,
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
  }, [packSelectionKey, diyOpIdsKey]);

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
      ep_rules:
        selectedPackIds.includes("mech.concurrent_ep") ||
        Boolean(packMountPlan?.pack_ids?.includes("mech.concurrent_ep"))
          ? { scope: concurrentEpScope }
          : undefined,
      sandbox_overrides: serializeCustomRulesObject(effectiveCustomRules),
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
      const packSummaries = Array.isArray(data.pack_summaries)
        ? (data.pack_summaries as AutoChessRemotePackSummary[])
        : (remoteInspect?.pack_summaries ?? []);
      const packFingerprint =
        typeof data.pack_fingerprint === "string"
          ? data.pack_fingerprint
          : (remoteInspect?.pack_fingerprint ?? "");
      const roomAddress =
        typeof data.room_address === "string" && data.room_address
          ? data.room_address
          : remoteInspect?.room_address || fallbackAddr;
      setPackTrustChallenge({
        roomAddress,
        packFingerprint,
        packSummaries,
        isMidLobbyChange: false,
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
        setPackTrustChallenge({
          roomAddress: insp.room_address,
          packFingerprint: insp.pack_fingerprint || "",
          packSummaries: insp.pack_summaries || [],
          isMidLobbyChange: false,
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
    if (!packTrustChallenge) return;
    const challenge = packTrustChallenge;
    setPackTrustChallenge(null);
    if (!challenge.isMidLobbyChange) {
      const addr = remoteAddress.trim();
      const nick = joinNickName.trim() || "队友";
      await executeJoinRemote(addr, nick, true, challenge.packFingerprint);
      return;
    }
    setLaunching(true);
    try {
      const res = await editorApi.confirmRemoteAutoChessPacks({
        trusted_pack_fingerprint: challenge.packFingerprint,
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
    const isMidLobby = Boolean(packTrustChallenge?.isMidLobbyChange);
    setPackTrustChallenge(null);
    if (isMidLobby) {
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
                  {effectiveCustomRulesEnabled && (
                    <span className="text-amber-300">
                      规则覆盖：{effectiveCustomRuleTags.length} 项
                    </span>
                  )}
                </div>
              </div>
            </section>
          </div>

          {/* Right: 5 Pre-Match Tabs (BAN / Band / DIY / Preset Squad / Custom Rules) + Packs & Advanced JSON */}
          <div className="lg:col-span-7 space-y-4">
            {/* Tab Bar */}
            <div className="grid grid-cols-5 gap-1 p-1 rounded-xl bg-[#121926] border border-[#233044] text-[11px] xl:text-xs">
              <button
                type="button"
                onClick={() => setRightTab("ban")}
                className={`h-9 px-1.5 rounded-lg font-medium flex items-center justify-center gap-1 whitespace-nowrap min-w-0 cursor-pointer transition-colors ${
                  rightTab === "ban"
                    ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Ban className="w-3.5 h-3.5 shrink-0" />
                <span>盟约禁用</span>
                <span className="text-[10px] px-1 py-0.2 rounded bg-slate-800/90 text-slate-300 shrink-0">
                  {bannedCoreCount}+{bannedSubCount}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setRightTab("band")}
                className={`h-9 px-1.5 rounded-lg font-medium flex items-center justify-center gap-1 whitespace-nowrap min-w-0 cursor-pointer transition-colors ${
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
                className={`h-9 px-1.5 rounded-lg font-medium flex items-center justify-center gap-1 whitespace-nowrap min-w-0 cursor-pointer transition-colors ${
                  rightTab === "diy"
                    ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Users className="w-3.5 h-3.5 shrink-0" />
                <span>自选编队</span>
                <span className="text-[10px] px-1 py-0.2 rounded bg-slate-800/90 text-slate-300 shrink-0">
                  {validDiySelections.length}/{diyLimit5 + diyLimit6}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setRightTab("squad")}
                className={`h-9 px-1.5 rounded-lg font-medium flex items-center justify-center gap-1 whitespace-nowrap min-w-0 cursor-pointer transition-colors ${
                  rightTab === "squad"
                    ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Sliders className="w-3.5 h-3.5 shrink-0" />
                <span>预设调配</span>
                {squadOverrideCount > 0 && (
                  <span className="text-[10px] px-1 py-0.2 rounded bg-sky-500/25 text-sky-200 shrink-0">
                    {squadOverrideCount}
                  </span>
                )}
              </button>

              <button
                type="button"
                onClick={() => setRightTab("rules")}
                className={`h-9 px-1.5 rounded-lg font-medium flex items-center justify-center gap-1 whitespace-nowrap min-w-0 cursor-pointer transition-colors ${
                  rightTab === "rules"
                    ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Coins className="w-3.5 h-3.5 shrink-0" />
                <span>自定义规则</span>
                {effectiveCustomRulesEnabled && (
                  <span className="text-[10px] px-1 py-0.2 rounded bg-amber-500/25 text-amber-200 shrink-0">
                    {effectiveCustomRuleTags.length > 0 ? effectiveCustomRuleTags.length : "开"}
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
                  Ⅴ阶 / Ⅵ阶各限 2 名；支持选择自制干员（开局自动加载其机制与资源）。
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
                                    <img
                                      src={
                                        cand?.avatar_url ||
                                        `/api/operators/avatar/${encodeURIComponent(sel.char_id)}`
                                      }
                                      alt={cand?.name || sel.char_id}
                                      loading="lazy"
                                      onError={(e) => {
                                        e.currentTarget.style.display = "none";
                                      }}
                                      className="w-6 h-6 rounded object-cover border border-[#2a3b57] bg-[#0b1019] shrink-0"
                                    />
                                    <span className="font-semibold text-slate-100 truncate">
                                      {cand?.name || sel.char_id}
                                    </span>
                                    {cand?.is_custom_unit && (
                                      <span
                                        title={formatCustomDiyTooltip(cand)}
                                        className="shrink-0 px-1 py-0.2 rounded bg-purple-500/20 border border-purple-400/45 text-purple-200 text-[10px] font-medium"
                                      >
                                        自制
                                      </span>
                                    )}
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
                        placeholder="搜索 6★ / 原型 / 自制干员名或盟约…"
                        className="w-full h-7 pl-8 pr-2.5 rounded bg-[#0c111b] border border-[#2a3952] text-xs text-slate-100"
                      />
                    </div>
                    <select
                      value={diyBondFilter}
                      onChange={(e) => setDiyBondFilter(e.target.value)}
                      className="h-7 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-xs text-slate-200"
                    >
                      <option value="ALL">全部候选 ({activeDiyCandidates.length})</option>
                      {customDiyCount > 0 && (
                        <option value="CUSTOM">自制干员 ({customDiyCount})</option>
                      )}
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
                            <img
                              src={
                                cand.avatar_url ||
                                `/api/operators/avatar/${encodeURIComponent(cand.char_id)}`
                              }
                              alt={cand.name}
                              loading="lazy"
                              onError={(e) => {
                                e.currentTarget.style.display = "none";
                              }}
                              className="w-7 h-7 rounded object-cover border border-[#2a3b57] bg-[#0b1019] shrink-0"
                            />
                            <span className="font-medium text-slate-100 truncate">{cand.name}</span>
                            {cand.is_custom_unit && (
                              <span
                                title={formatCustomDiyTooltip(cand)}
                                className="shrink-0 px-1 py-0.2 rounded bg-purple-500/20 border border-purple-400/45 text-purple-200 text-[10px] font-medium"
                              >
                                自制
                              </span>
                            )}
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

            {/* TAB 5: 自定义规则 */}
            {rightTab === "rules" && (
              <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-4">
                {isJoinRole ? (
                  !effectiveRemoteConfig ? (
                    <div className="p-4 rounded-lg bg-[#0b111c] border border-dashed border-[#263752] text-xs text-slate-400">
                      请先在左侧输入房间地址并点击「读取」，同步房主自定义规则配置。
                    </div>
                  ) : (
                    <div className="space-y-3 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-[#1f2c42]">
                        <div className="flex items-center gap-2">
                          <Coins className="w-4 h-4 text-amber-400" />
                          <span className="font-semibold text-slate-100">房主自定义规则</span>
                          <span
                            className={`text-[10px] px-1.5 py-0.5 rounded border ${
                              remoteCustomRules.enabled
                                ? "bg-amber-500/20 border-amber-500/45 text-amber-200"
                                : "bg-slate-800 border-slate-700 text-slate-400"
                            }`}
                          >
                            {remoteCustomRules.enabled ? `已启用 · ${remoteCustomRuleTags.length} 项` : "原版规则"}
                          </span>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="text-[11px] text-slate-400">由服务端同步（只读）</span>
                          {remoteCustomRules.enabled && (
                            <button
                              type="button"
                              onClick={() => setShowRemoteRulesJson((v) => !v)}
                              className="h-6 px-2 rounded bg-[#0c111b] hover:bg-slate-800 border border-[#263650] text-[11px] text-slate-300 flex items-center gap-1 cursor-pointer"
                            >
                              <Code2 className="w-3 h-3" />
                              <span>{showRemoteRulesJson ? "收起 JSON" : "查看 JSON"}</span>
                            </button>
                          )}
                        </div>
                      </div>

                      {!remoteCustomRules.enabled ? (
                        <div className="p-3 rounded-lg bg-[#0b111c] border border-[#223047] text-slate-400">
                          房主未启用自定义规则，本局按当前版本原版规则进行。
                        </div>
                      ) : (
                        <div className="space-y-3">
                          {/* Active tags */}
                          <div className="flex flex-wrap gap-1.5">
                            {remoteCustomRuleTags.length === 0 ? (
                              <span className="text-slate-400">已启用自定义规则（全部保持原版默认值）</span>
                            ) : (
                              remoteCustomRuleTags.map((tag) => (
                                <span
                                  key={tag}
                                  className="px-2 py-0.5 rounded bg-amber-500/15 border border-amber-500/35 text-[11px] text-amber-200"
                                >
                                  {tag}
                                </span>
                              ))
                            )}
                          </div>

                          {/* Round gold curve */}
                          {remoteCustomRules.round_gold_curve && remoteCustomRules.round_gold_curve.length > 0 && (
                            <div className="p-3 rounded-lg bg-[#0b111c] border border-[#223047] space-y-2">
                              <div className="text-[11px] font-semibold text-slate-300">每回合资金曲线</div>
                              <div className="grid grid-cols-5 sm:grid-cols-8 gap-1.5">
                                {remoteCustomRules.round_gold_curve.map((gold, idx) => (
                                  <div
                                    key={idx}
                                    className="px-2 py-1 rounded bg-[#111928] border border-[#24334b] flex items-center justify-between text-[11px] font-mono"
                                  >
                                    <span className="text-slate-400">R{idx + 1}</span>
                                    <span className="text-amber-200">{gold}</span>
                                  </div>
                                ))}
                              </div>
                            </div>
                          )}

                          {/* Boss HP overrides */}
                          {(remoteCustomRules.boss_hp_scale !== 1 ||
                            remoteCustomRules.hidden_boss_hp_scale !== null ||
                            remoteCustomRules.boss_hp_override !== null ||
                            remoteCustomRules.hidden_boss_hp_override !== null ||
                            (remoteCustomRules.boss_hp_overrides &&
                              Object.keys(remoteCustomRules.boss_hp_overrides).length > 0)) && (
                            <div className="p-3 rounded-lg bg-[#0b111c] border border-[#223047] space-y-2">
                              <div className="text-[11px] font-semibold text-slate-300">最终 Boss 血量覆盖</div>
                              <div className="grid grid-cols-2 gap-2 text-[11px]">
                                <div>
                                  <span className="text-slate-400">常规领袖倍率：</span>
                                  <span className="font-mono text-amber-200">
                                    ×{remoteCustomRules.boss_hp_scale}
                                  </span>
                                </div>
                                <div>
                                  <span className="text-slate-400">隐秘核心倍率：</span>
                                  <span className="font-mono text-amber-200">
                                    ×{remoteCustomRules.hidden_boss_hp_scale ?? remoteCustomRules.boss_hp_scale}
                                  </span>
                                </div>
                                {remoteCustomRules.boss_hp_override !== null && (
                                  <div>
                                    <span className="text-slate-400">常规单人基础血量：</span>
                                    <span className="font-mono text-amber-200">
                                      {formatHpCompact(remoteCustomRules.boss_hp_override)}
                                    </span>
                                  </div>
                                )}
                                {remoteCustomRules.hidden_boss_hp_override !== null && (
                                  <div>
                                    <span className="text-slate-400">隐秘单人基础血量：</span>
                                    <span className="font-mono text-amber-200">
                                      {formatHpCompact(remoteCustomRules.hidden_boss_hp_override)}
                                    </span>
                                  </div>
                                )}
                              </div>
                              {remoteCustomRules.boss_hp_overrides &&
                                Object.keys(remoteCustomRules.boss_hp_overrides).length > 0 && (
                                  <div className="flex flex-wrap gap-1.5 pt-1 border-t border-[#1e2a3d]">
                                    {Object.entries(remoteCustomRules.boss_hp_overrides).map(([bid, hp]) => (
                                      <span
                                        key={bid}
                                        className="px-2 py-0.5 rounded bg-rose-950/35 border border-rose-500/35 text-[11px] text-rose-200"
                                      >
                                        {bossNameMap.get(bid) || bid}：{formatHpCompact(hp)}
                                      </span>
                                    ))}
                                  </div>
                                )}
                            </div>
                          )}

                          {/* Difficulty curve read-only interactive chart */}
                          {remoteCustomRules.round_difficulty_curve &&
                            Object.keys(remoteCustomRules.round_difficulty_curve).length > 0 && (() => {
                              const rk = String(remoteDiffRound);
                              const def = defaultDifficultyCurve[rk] ?? {
                                hp: 1,
                                atk: 1,
                                aspd: 0,
                                mspd: 0,
                              };
                              const cur = remoteCustomRules.round_difficulty_curve?.[rk] ?? def;
                              return (
                                <div className="p-3 rounded-lg bg-[#0b111c] border border-[#223047] space-y-2.5">
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <span className="text-[11px] font-semibold text-slate-200">
                                      各回合敌人难度曲线（R1~R15）
                                    </span>
                                    <div className="flex flex-wrap items-center gap-1">
                                      {DIFF_METRICS.map((m) => {
                                        const isActive = remoteDiffMetric === m.key;
                                        const modCnt = remoteDiffModifiedCounts[m.key];
                                        return (
                                          <button
                                            key={m.key}
                                            type="button"
                                            onClick={() => setRemoteDiffMetric(m.key)}
                                            className={`h-6 px-2 rounded border text-[10px] flex items-center gap-1.5 cursor-pointer transition-colors ${
                                              isActive
                                                ? m.activeBtnClass
                                                : "bg-[#090e18] border-[#22314a] text-slate-400 hover:text-slate-200"
                                            }`}
                                          >
                                            <span
                                              className="w-1.5 h-1.5 rounded-full"
                                              style={{ backgroundColor: m.accent }}
                                            />
                                            <span>{m.label}</span>
                                            {modCnt > 0 && (
                                              <span className="px-1 rounded bg-black/30 font-mono text-[9px]">
                                                {modCnt}
                                              </span>
                                            )}
                                          </button>
                                        );
                                      })}
                                    </div>
                                  </div>

                                  <InteractiveCurveChart
                                    points={remoteDiffChartPoints}
                                    accentColor={remoteDiffMeta.accent}
                                    min={remoteDiffMeta.min}
                                    max={remoteDiffMeta.max}
                                    step={remoteDiffMeta.step}
                                    eps={remoteDiffMeta.eps}
                                    selectedKey={String(remoteDiffRound)}
                                    onSelectKey={(k) => setRemoteDiffRound(Number(k))}
                                    disabled
                                    height={196}
                                    formatValue={remoteDiffMeta.formatValue}
                                    formatAxisTick={remoteDiffMeta.formatTick}
                                    formatDelta={remoteDiffMeta.formatDelta}
                                    activeLabel={`房主 · ${remoteDiffMeta.label}`}
                                  />

                                  <div className="flex flex-wrap items-center justify-between gap-2 px-2.5 py-1.5 rounded bg-[#090e18] border border-[#1d2a40] text-[11px] font-mono">
                                    <div className="flex items-center gap-1.5">
                                      <span className="font-semibold text-slate-100">R{remoteDiffRound}</span>
                                      {remoteDiffRound === 14 && (
                                        <span className="text-[9px] px-1 rounded bg-rose-500/20 text-rose-200">
                                          领袖
                                        </span>
                                      )}
                                      {remoteDiffRound === 15 && (
                                        <span className="text-[9px] px-1 rounded bg-purple-500/20 text-purple-200">
                                          隐秘
                                        </span>
                                      )}
                                    </div>
                                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                                      {DIFF_METRICS.map((m) => (
                                        <span key={m.key} className="inline-flex items-center gap-1">
                                          <span className="text-slate-400">{m.shortLabel}</span>
                                          <span style={{ color: m.accent }}>
                                            {m.formatValue(m.toDisplay(cur))}
                                          </span>
                                          <span className="text-slate-500 text-[10px]">
                                            ({m.formatValue(m.toDisplay(def))})
                                          </span>
                                        </span>
                                      ))}
                                    </div>
                                  </div>
                                </div>
                              );
                            })()}

                          {/* Wave hidden score / slot capacity read-only */}
                          {(remoteCustomRules.min_replaced_enemy_count !== null ||
                            remoteCustomRules.max_replaced_enemy_count !== null ||
                            (remoteCustomRules.round_wave_scores &&
                              Object.keys(remoteCustomRules.round_wave_scores).length > 0)) && (() => {
                            const hasScores = Boolean(
                              remoteCustomRules.round_wave_scores &&
                                Object.keys(remoteCustomRules.round_wave_scores).length > 0
                            );
                            const rk = String(remoteWaveRound);
                            const def = defaultWaveScores[rk] ?? DEFAULT_FALLBACK_WAVE_SCORES[rk] ?? 0;
                            const cur = remoteCustomRules.round_wave_scores?.[rk] ?? def;
                            const slotInfo = catalog?.default_round_wave_slots?.[rk];
                            const slots = slotInfo?.slots ?? 0;
                            const avg = slots > 0 ? Math.round(cur / slots) : null;
                            return (
                              <div className="p-3 rounded-lg bg-[#0b111c] border border-[#223047] space-y-2.5">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <span className="text-[11px] font-semibold text-slate-200">
                                    波次隐藏分（出怪容量）
                                  </span>
                                  <div className="flex flex-wrap items-center gap-3 text-[11px]">
                                    {remoteCustomRules.min_replaced_enemy_count !== null && (
                                      <span>
                                        <span className="text-slate-400">单槽最少：</span>
                                        <span className="font-mono text-slate-100">
                                          {remoteCustomRules.min_replaced_enemy_count}
                                        </span>
                                      </span>
                                    )}
                                    {remoteCustomRules.max_replaced_enemy_count !== null && (
                                      <span>
                                        <span className="text-slate-400">单槽最多：</span>
                                        <span className="font-mono text-slate-100">
                                          {remoteCustomRules.max_replaced_enemy_count}
                                        </span>
                                      </span>
                                    )}
                                  </div>
                                </div>

                                {hasScores && (
                                  <>
                                    <InteractiveCurveChart
                                      points={remoteWaveChartPoints}
                                      accentColor="#a78bfa"
                                      min={0}
                                      max={50_000_000}
                                      step={5000}
                                      eps={0.5}
                                      selectedKey={String(remoteWaveRound)}
                                      onSelectKey={(k) => setRemoteWaveRound(Number(k))}
                                      disabled
                                      height={196}
                                      formatValue={formatWaveScoreExact}
                                      formatAxisTick={formatWaveScoreAxis}
                                      formatDelta={(d) =>
                                        `${d > 0 ? "+" : "-"}${formatWaveScoreExact(Math.abs(d))}`
                                      }
                                      activeLabel="房主 · 波次隐藏分"
                                    />
                                    <div className="flex flex-wrap items-center justify-between gap-2 px-2.5 py-1.5 rounded bg-[#090e18] border border-[#1d2a40] text-[11px] font-mono">
                                      <div className="flex items-center gap-1.5">
                                        <span className="font-semibold text-slate-100">
                                          R{remoteWaveRound}
                                        </span>
                                        {remoteWaveRound >= 14 && (
                                          <span className="text-[9px] px-1 rounded bg-purple-500/20 text-purple-200">
                                            领袖波次小怪
                                          </span>
                                        )}
                                      </div>
                                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-slate-300">
                                        <span>
                                          隐藏分{" "}
                                          <span className="text-violet-300 font-semibold">
                                            {formatWaveScoreExact(cur)}
                                          </span>
                                        </span>
                                        <span className="text-slate-400">
                                          默认 {formatWaveScoreExact(def)}
                                          {slots > 0 && avg !== null
                                            ? ` · ${slots} 槽位 · 均分 ${formatWaveScoreExact(avg)} / 槽`
                                            : ""}
                                        </span>
                                      </div>
                                    </div>
                                  </>
                                )}
                              </div>
                            );
                          })()}

                          {showRemoteRulesJson && (
                            <div className="space-y-1.5">
                              <div className="flex items-center justify-between">
                                <span className="text-[11px] text-slate-400">原始规则 JSON</span>
                                <button
                                  type="button"
                                  onClick={() =>
                                    void copyText(serializeCustomRulesJson(remoteCustomRules), "房主规则 JSON")
                                  }
                                  className="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-[11px] text-slate-200 cursor-pointer"
                                >
                                  复制 JSON
                                </button>
                              </div>
                              <pre className="p-2.5 rounded bg-[#090e17] border border-[#24324a] font-mono text-[11px] text-slate-300 overflow-x-auto max-h-64">
                                {serializeCustomRulesJson(remoteCustomRules)}
                              </pre>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )
                ) : (
                  <div className="space-y-3.5 text-xs">
                    {/* Top Control Bar */}
                    <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[#1f2c42]">
                      <div className="flex flex-wrap items-center gap-2.5">
                        <label className="flex items-center gap-2 cursor-pointer select-none">
                          <input
                            type="checkbox"
                            checked={customRules.enabled}
                            onChange={(e) => handleToggleRulesEnabled(e.target.checked)}
                            className="accent-amber-500"
                          />
                          <span
                            className={`text-xs font-semibold ${
                              customRules.enabled ? "text-amber-200" : "text-slate-300"
                            }`}
                          >
                            启用自定义规则
                          </span>
                        </label>
                        {customRules.enabled ? (
                          <span className="text-[11px] px-2 py-0.5 rounded bg-amber-500/15 border border-amber-500/35 text-amber-200">
                            已修改 {localCustomRuleTags.length} 项
                          </span>
                        ) : hasCustomRuleOverrides(customRules) ? (
                          <span className="text-[11px] px-2 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-400">
                            已配置（未启用）
                          </span>
                        ) : null}
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        {visibleRulePresets.length > 0 && (
                          <div className="flex items-center gap-1.5">
                            {visibleRulePresets.map((p) => {
                              const isActivePreset =
                                !rulesJsonDirty &&
                                serializeCustomRulesJson(customRules) ===
                                  serializeCustomRulesJson(
                                    normalizeCustomRules(p.sandbox_overrides, defaultWaveScores)
                                  );
                              return (
                                <button
                                  key={p.id}
                                  type="button"
                                  title={p.description}
                                  onClick={() => applyPreset(p)}
                                  className={`h-7 px-2.5 rounded border text-[11px] cursor-pointer transition-colors ${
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

                        <div className="flex items-center bg-[#090d16] border border-[#243249] rounded-md p-0.5">
                          <button
                            type="button"
                            onClick={() => {
                              if (rulesJsonMode) handleToggleRulesMode();
                            }}
                            className={`h-6 px-2.5 rounded text-[11px] transition-colors cursor-pointer ${
                              !rulesJsonMode
                                ? "bg-amber-500/20 border border-amber-400/55 text-amber-100 font-medium"
                                : "text-slate-400 hover:text-slate-200 border border-transparent"
                            }`}
                          >
                            可视化
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              if (!rulesJsonMode) handleToggleRulesMode();
                            }}
                            className={`h-6 px-2.5 rounded text-[11px] flex items-center gap-1 transition-colors cursor-pointer ${
                              rulesJsonMode
                                ? "bg-sky-500/20 border border-sky-400/60 text-sky-100 font-medium"
                                : "text-slate-400 hover:text-slate-200 border border-transparent"
                            }`}
                          >
                            <Code2 className="w-3 h-3" />
                            <span>纯 JSON</span>
                          </button>
                        </div>
                      </div>
                    </div>

                    {rulesJsonMode ? (
                      <div className="space-y-2.5">
                        <textarea
                          rows={18}
                          value={rulesJsonText}
                          onChange={(e) => {
                            setRulesJsonText(e.target.value);
                            setRulesJsonDirty(true);
                            setRulesJsonError(null);
                          }}
                          spellCheck={false}
                          className="w-full p-3 rounded-lg bg-[#090e17] border border-[#2a3952] font-mono text-[11px] text-slate-200 leading-relaxed focus:outline-none focus:border-sky-400/70"
                        />
                        {rulesJsonError && (
                          <div className="p-2.5 rounded-lg bg-rose-950/40 border border-rose-500/45 text-[11px] text-rose-200 flex items-center gap-1.5">
                            <AlertTriangle className="w-3.5 h-3.5 text-rose-400 shrink-0" />
                            <span>{rulesJsonError}</span>
                          </div>
                        )}
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-[11px] text-slate-400">
                            支持 round_gold_curve、boss_hp_override、hidden_boss_hp_scale、boss_hp_overrides、round_difficulty_curve、round_wave_scores、min_replaced_enemy_count、max_replaced_enemy_count 等全部字段
                          </span>
                          <div className="flex items-center gap-1.5 shrink-0">
                            <button
                              type="button"
                              onClick={() => void copyText(rulesJsonText, "规则 JSON")}
                              className="h-7 px-2.5 rounded bg-slate-800 hover:bg-slate-700 text-[11px] text-slate-200 flex items-center gap-1 cursor-pointer"
                            >
                              <Copy className="w-3 h-3" />
                              <span>复制 JSON</span>
                            </button>
                            <button
                              type="button"
                              onClick={handleFormatRulesJson}
                              className="h-7 px-2.5 rounded bg-slate-800 hover:bg-slate-700 text-[11px] text-slate-200 cursor-pointer"
                            >
                              格式化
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
                        className={`space-y-3 transition-opacity ${
                          customRules.enabled ? "" : "opacity-70"
                        }`}
                      >
                        {!customRules.enabled && (
                          <div className="text-[11px] text-slate-400">
                            当前未启用；修改任意选项将自动启用自定义规则。
                          </div>
                        )}

                        {/* A. 经济与商店 */}
                        <div className="p-3.5 rounded-lg bg-[#0d1421] border border-[#223047] space-y-3">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-semibold text-slate-200">经济与商店</span>
                            {customRules.round_gold_curve ? (
                              <div className="flex items-center gap-1.5">
                                <button
                                  type="button"
                                  onClick={() =>
                                    editCustomRule({
                                      round_gold_curve: [...defaultRoundGold],
                                      round_gold_override: null,
                                    })
                                  }
                                  className="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-[11px] text-slate-300 cursor-pointer"
                                >
                                  载入默认
                                </button>
                                <button
                                  type="button"
                                  onClick={() => patchCustomRules({ round_gold_curve: null })}
                                  className="px-2 py-0.5 rounded bg-amber-500/20 hover:bg-amber-500/30 text-[11px] text-amber-200 cursor-pointer"
                                >
                                  清除曲线
                                </button>
                              </div>
                            ) : (
                              <button
                                type="button"
                                onClick={() =>
                                  editCustomRule({
                                    round_gold_curve: [...defaultRoundGold],
                                    round_gold_override: null,
                                  })
                                }
                                className="px-2 py-0.5 rounded bg-[#141e30] hover:bg-[#1a2740] border border-[#2a3b57] text-[11px] text-sky-200 cursor-pointer"
                              >
                                按回合自定义
                              </button>
                            )}
                          </div>

                          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                            <label className="block space-y-1">
                              <span className="text-[11px] text-slate-400">每回合固定资金</span>
                              <NumericRuleInput
                                nullable
                                integer
                                min={0}
                                max={500}
                                placeholder={`原版 ${defaultRoundGold[0]}→${defaultRoundGold[defaultRoundGold.length - 1]}`}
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

                          <div className="flex flex-wrap gap-x-5 gap-y-1.5 text-[11px]">
                            <label className="flex items-center gap-1.5 cursor-pointer select-none">
                              <input
                                type="checkbox"
                                checked={customRules.coin_carry_over}
                                onChange={(e) => editCustomRule({ coin_carry_over: e.target.checked })}
                                className="accent-amber-500"
                              />
                              <span>资金保留</span>
                            </label>
                            <label className="flex items-center gap-1.5 cursor-pointer select-none">
                              <input
                                type="checkbox"
                                checked={customRules.infinite_refresh}
                                onChange={(e) => editCustomRule({ infinite_refresh: e.target.checked })}
                                className="accent-amber-500"
                              />
                              <span>免费刷新</span>
                            </label>
                            <label className="flex items-center gap-1.5 cursor-pointer select-none">
                              <input
                                type="checkbox"
                                checked={customRules.free_upgrade}
                                onChange={(e) => editCustomRule({ free_upgrade: e.target.checked })}
                                className="accent-amber-500"
                              />
                              <span>免费升本</span>
                            </label>
                          </div>

                          {customRules.round_gold_curve && (
                            <div className="pt-2 border-t border-[#1e2a3d] space-y-1.5">
                              <div className="text-[11px] text-amber-200/90">按回合资金曲线（R1~R15）</div>
                              <div className="grid grid-cols-3 sm:grid-cols-5 gap-1.5">
                                {ROUND_NUMBERS_15.map((r, idx) => {
                                  const val =
                                    customRules.round_gold_curve?.[idx] ??
                                    defaultRoundGold[idx] ??
                                    12;
                                  return (
                                    <div
                                      key={r}
                                      className="flex items-center gap-1.5 px-2 py-1 rounded bg-[#090e18] border border-[#23324b]"
                                    >
                                      <span className="text-[10px] font-mono text-slate-400 w-6 shrink-0">
                                        R{r}
                                      </span>
                                      <NumericRuleInput
                                        integer
                                        min={0}
                                        max={500}
                                        fallback={defaultRoundGold[idx] ?? 12}
                                        value={val}
                                        onCommit={(v) => updateRoundGoldCell(idx, v ?? defaultRoundGold[idx] ?? 12)}
                                        className="w-full h-6 px-1.5 rounded bg-[#0f1726] border border-[#2a3952] text-amber-100 font-mono text-[11px] text-center"
                                      />
                                    </div>
                                  );
                                })}
                              </div>
                            </div>
                          )}
                        </div>

                        {/* B. 盟约与阵容 */}
                        <div className="p-3.5 rounded-lg bg-[#0d1421] border border-[#223047] space-y-3">
                          <div className="text-xs font-semibold text-slate-200">盟约与阵容</div>

                          <label
                            className={`flex items-center justify-between gap-2 px-3 py-2 rounded-md border cursor-pointer select-none transition-colors ${
                              customRules.remove_bond_layer_cap
                                ? "bg-amber-500/15 border-amber-400/55 text-amber-100"
                                : "bg-[#090e18] border-[#23324b] text-slate-200 hover:border-[#324666]"
                            }`}
                          >
                            <span className="flex items-center gap-2 text-xs font-medium">
                              <input
                                type="checkbox"
                                checked={customRules.remove_bond_layer_cap}
                                onChange={(e) =>
                                  editCustomRule({ remove_bond_layer_cap: e.target.checked })
                                }
                                className="accent-amber-500"
                              />
                              <span>取消盟约叠层上限（无限叠层）</span>
                            </span>
                            <span className="text-[10px] text-slate-400 shrink-0">突破原版层数封顶</span>
                          </label>

                          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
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
                                  editCustomRule({
                                    bond_threshold_delta: parseInt(e.target.value, 10) || 0,
                                  })
                                }
                                className="w-full h-7 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100 text-[11px]"
                              >
                                {customRules.bond_threshold_delta < -2 && (
                                  <option value={customRules.bond_threshold_delta}>
                                    {customRules.bond_threshold_delta} 人
                                  </option>
                                )}
                                <option value={-2}>-2 人</option>
                                <option value={-1}>-1 人</option>
                                <option value={0}>原版</option>
                                <option value={1}>+1 人</option>
                                {customRules.bond_threshold_delta > 1 && (
                                  <option value={customRules.bond_threshold_delta}>
                                    +{customRules.bond_threshold_delta} 人
                                  </option>
                                )}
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
                                <option value={4}>4 合 1</option>
                                {customRules.char_merge_count !== null &&
                                  customRules.char_merge_count !== 2 &&
                                  customRules.char_merge_count !== 4 && (
                                    <option value={customRules.char_merge_count}>
                                      {customRules.char_merge_count} 合 1
                                    </option>
                                  )}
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
                        </div>

                        {/* C. 耐久与最终 Boss 血量 */}
                        <div className="p-3.5 rounded-lg bg-[#0d1421] border border-[#223047] space-y-3">
                          <div className="text-xs font-semibold text-slate-200">耐久与最终 Boss 血量</div>

                          <div className="flex flex-wrap items-end gap-4">
                            <label className="block space-y-1 w-40">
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
                            <label className="flex items-center gap-1.5 h-7 text-[11px] cursor-pointer select-none">
                              <input
                                type="checkbox"
                                checked={customRules.god_mode_no_hp_loss}
                                onChange={(e) =>
                                  editCustomRule({ god_mode_no_hp_loss: e.target.checked })
                                }
                                className="accent-amber-500"
                              />
                              <span>战败不扣耐久</span>
                            </label>
                          </div>

                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                            {/* R14 常规领袖 */}
                            <div className="p-2.5 rounded-md bg-[#090e18] border border-[#23324b] space-y-2">
                              <div className="text-[11px] font-semibold text-slate-200">常规领袖（R14）</div>
                              <div className="grid grid-cols-2 gap-2">
                                <label className="block space-y-1">
                                  <span className="text-[11px] text-slate-400">血量倍率</span>
                                  <NumericRuleInput
                                    integer={false}
                                    min={0.05}
                                    max={20}
                                    fallback={1}
                                    value={customRules.boss_hp_scale}
                                    onCommit={(v) => editCustomRule({ boss_hp_scale: v ?? 1 })}
                                  />
                                </label>
                                <label className="block space-y-1">
                                  <span className="text-[11px] text-slate-400">单人基础血量覆写</span>
                                  <NumericRuleInput
                                    nullable
                                    integer
                                    min={1}
                                    max={2147483647}
                                    placeholder={r14BossPreview.placeholder}
                                    value={customRules.boss_hp_override}
                                    onCommit={(v) => editCustomRule({ boss_hp_override: v })}
                                  />
                                </label>
                              </div>
                              <div className="text-[11px] text-amber-200/90 truncate" title={r14BossPreview.summary}>
                                {r14BossPreview.summary}
                              </div>
                            </div>

                            {/* R15 隐秘核心 */}
                            <div className="p-2.5 rounded-md bg-[#090e18] border border-[#23324b] space-y-2">
                              <div className="text-[11px] font-semibold text-slate-200">隐秘核心（R15）</div>
                              <div className="grid grid-cols-2 gap-2">
                                <label className="block space-y-1">
                                  <span className="text-[11px] text-slate-400">血量倍率</span>
                                  <NumericRuleInput
                                    nullable
                                    integer={false}
                                    min={0.05}
                                    max={20}
                                    placeholder={`沿用常规 (×${customRules.boss_hp_scale})`}
                                    value={customRules.hidden_boss_hp_scale}
                                    onCommit={(v) => editCustomRule({ hidden_boss_hp_scale: v })}
                                  />
                                </label>
                                <label className="block space-y-1">
                                  <span className="text-[11px] text-slate-400">单人基础血量覆写</span>
                                  <NumericRuleInput
                                    nullable
                                    integer
                                    min={1}
                                    max={2147483647}
                                    placeholder={r15BossPreview.placeholder}
                                    value={customRules.hidden_boss_hp_override}
                                    onCommit={(v) => editCustomRule({ hidden_boss_hp_override: v })}
                                  />
                                </label>
                              </div>
                              <div className="text-[11px] text-amber-200/90 truncate" title={r15BossPreview.summary}>
                                {r15BossPreview.summary}
                              </div>
                            </div>
                          </div>

                          {customRules.boss_hp_overrides &&
                            Object.keys(customRules.boss_hp_overrides).length > 0 && (
                              <div className="flex flex-wrap items-center justify-between gap-2 px-2.5 py-1.5 rounded-md bg-rose-950/30 border border-rose-500/35 text-[11px]">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span className="text-rose-200 font-medium">指定领袖覆写：</span>
                                  {Object.entries(customRules.boss_hp_overrides).map(([bid, hp]) => (
                                    <span
                                      key={bid}
                                      className="px-1.5 py-0.2 rounded bg-rose-500/15 text-rose-100 font-mono"
                                    >
                                      {bossNameMap.get(bid) || bid} {formatHpCompact(hp)}
                                    </span>
                                  ))}
                                </div>
                                <button
                                  type="button"
                                  onClick={() => patchCustomRules({ boss_hp_overrides: null })}
                                  className="text-rose-200 hover:text-rose-100 underline shrink-0 cursor-pointer"
                                >
                                  清除
                                </button>
                              </div>
                            )}
                        </div>

                        {/* D. 各回合敌人难度曲线（R1~R15） */}
                        {(() => {
                          const selRk = String(selectedDiffRound);
                          const selDef = defaultDifficultyCurve[selRk] ?? {
                            hp: 1,
                            atk: 1,
                            aspd: 0,
                            mspd: 0,
                          };
                          const selCur = customRules.round_difficulty_curve?.[selRk] ?? selDef;
                          const selModified = !isDiffEntryEqual(selCur, selDef);
                          const activeModCount = diffModifiedCounts[activeDiffMetric];
                          const diffRefByMetric: Record<
                            DifficultyMetricKey,
                            React.RefObject<HTMLInputElement | null>
                          > = {
                            hp: diffHpInputRef,
                            atk: diffAtkInputRef,
                            aspd: diffAspdInputRef,
                            mspd: diffMspdInputRef,
                          };

                          return (
                            <div className="p-3.5 rounded-lg bg-[#0d1421] border border-[#223047] space-y-3">
                              {/* Top bar */}
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex items-center gap-2">
                                  <span className="text-xs font-semibold text-slate-200">
                                    各回合敌人难度曲线（R1~R15）
                                  </span>
                                  {diffTotalModifiedRounds > 0 && (
                                    <span className="text-[10px] px-1.5 py-0.2 rounded bg-amber-500/20 border border-amber-500/35 text-amber-200">
                                      已修改 {diffTotalModifiedRounds} 波
                                    </span>
                                  )}
                                </div>
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <button
                                    type="button"
                                    disabled={activeModCount === 0}
                                    onClick={() => resetDifficultyMetric(activeDiffMetric)}
                                    className="h-6 px-2 rounded bg-[#141e30] hover:bg-[#1a2740] border border-[#263650] text-[11px] text-slate-300 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                                  >
                                    恢复当前指标默认
                                  </button>
                                  <button
                                    type="button"
                                    disabled={diffTotalModifiedRounds === 0}
                                    onClick={() => patchCustomRules({ round_difficulty_curve: null })}
                                    className="h-6 px-2 rounded bg-rose-950/45 hover:bg-rose-950/75 border border-rose-500/35 text-[11px] text-rose-200 flex items-center gap-1 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                                  >
                                    <RotateCcw className="w-3 h-3" />
                                    <span>全部恢复默认</span>
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => setShowDiffTable((v) => !v)}
                                    className={`h-6 px-2 rounded border text-[11px] flex items-center gap-1 cursor-pointer transition-colors ${
                                      showDiffTable
                                        ? "bg-sky-500/20 border-sky-400/55 text-sky-100"
                                        : "bg-[#0c111b] hover:bg-[#162033] border-[#263650] text-slate-300"
                                    }`}
                                  >
                                    <Table2 className="w-3 h-3" />
                                    <span>{showDiffTable ? "收起数值表" : "展开数值表"}</span>
                                  </button>
                                </div>
                              </div>

                              {/* 4 Metric Switcher Buttons */}
                              <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5">
                                {DIFF_METRICS.map((m) => {
                                  const isActive = activeDiffMetric === m.key;
                                  const modCnt = diffModifiedCounts[m.key];
                                  return (
                                    <button
                                      key={m.key}
                                      type="button"
                                      onClick={() => setActiveDiffMetric(m.key)}
                                      className={`h-8 px-2.5 rounded-md border text-[11px] flex items-center justify-between gap-2 transition-colors cursor-pointer ${
                                        isActive
                                          ? `${m.activeBtnClass} font-medium`
                                          : "bg-[#090e18] border-[#1f2c42] text-slate-300 hover:border-[#2e4161] hover:text-slate-100"
                                      }`}
                                    >
                                      <span className="flex items-center gap-1.5 truncate">
                                        <span
                                          className="w-2 h-2 rounded-full shrink-0"
                                          style={{ backgroundColor: m.accent }}
                                        />
                                        <span className="truncate">{m.label}</span>
                                      </span>
                                      {modCnt > 0 && (
                                        <span className="px-1.5 py-0.2 rounded bg-black/35 font-mono text-[10px] shrink-0">
                                          {modCnt}
                                        </span>
                                      )}
                                    </button>
                                  );
                                })}
                              </div>

                              {/* Interactive Draggable Curve Chart */}
                              <InteractiveCurveChart
                                points={diffChartPoints}
                                accentColor={activeDiffMeta.accent}
                                min={activeDiffMeta.min}
                                max={activeDiffMeta.max}
                                step={activeDiffMeta.step}
                                eps={activeDiffMeta.eps}
                                selectedKey={selRk}
                                onSelectKey={(k) => setSelectedDiffRound(Number(k))}
                                onChangePoint={(k, nextVal) =>
                                  updateDifficultyCell(Number(k), activeDiffMeta.fromDisplay(nextVal))
                                }
                                onPointClick={(k) => {
                                  setSelectedDiffRound(Number(k));
                                  focusDiffInput(activeDiffMetric);
                                }}
                                height={210}
                                formatValue={activeDiffMeta.formatValue}
                                formatAxisTick={activeDiffMeta.formatTick}
                                formatDelta={activeDiffMeta.formatDelta}
                                activeLabel={activeDiffMeta.label}
                                baselineLabel="原版默认"
                              />

                              {/* Selected-Round Direct Input Bar */}
                              <div className="p-2.5 rounded-md bg-[#090e18] border border-[#1f2d45] space-y-2">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <div className="flex items-center gap-1.5">
                                    <button
                                      type="button"
                                      disabled={selectedDiffRound <= 1}
                                      onClick={() => setSelectedDiffRound((r) => Math.max(1, r - 1))}
                                      title="上一波次"
                                      className="w-6 h-6 rounded bg-[#111928] hover:bg-[#19263d] border border-[#253550] flex items-center justify-center text-slate-300 disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer"
                                    >
                                      <ChevronLeft className="w-3.5 h-3.5" />
                                    </button>
                                    <span className="px-2 h-6 rounded bg-[#131d2f] border border-[#2a3c59] font-mono text-xs font-semibold text-slate-100 inline-flex items-center gap-1.5">
                                      <span>R{selectedDiffRound}</span>
                                      {selectedDiffRound === 14 && (
                                        <span className="text-[9px] text-rose-300 font-normal">领袖</span>
                                      )}
                                      {selectedDiffRound === 15 && (
                                        <span className="text-[9px] text-purple-300 font-normal">隐秘</span>
                                      )}
                                    </span>
                                    <button
                                      type="button"
                                      disabled={selectedDiffRound >= 15}
                                      onClick={() => setSelectedDiffRound((r) => Math.min(15, r + 1))}
                                      title="下一波次"
                                      className="w-6 h-6 rounded bg-[#111928] hover:bg-[#19263d] border border-[#253550] flex items-center justify-center text-slate-300 disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer"
                                    >
                                      <ChevronRight className="w-3.5 h-3.5" />
                                    </button>
                                    <button
                                      type="button"
                                      disabled={!selModified}
                                      onClick={() => resetDifficultyRound(selectedDiffRound)}
                                      className="h-6 px-2 rounded bg-[#111928] hover:bg-[#1a2740] border border-[#253550] text-[10px] text-slate-300 disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer"
                                    >
                                      恢复 R{selectedDiffRound} 默认
                                    </button>
                                  </div>
                                  <span className="text-[10px] text-slate-400">
                                    拖动圆点实时调曲线，或点击圆点直接输入精确数值
                                  </span>
                                </div>

                                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                                  {DIFF_METRICS.map((m) => {
                                    const isActive = activeDiffMetric === m.key;
                                    const curVal = m.toDisplay(selCur);
                                    const defVal = m.toDisplay(selDef);
                                    const isMod = Math.abs(curVal - defVal) > m.eps;
                                    return (
                                      <label key={m.key} className="block space-y-1">
                                        <div className="flex items-center justify-between text-[10px]">
                                          <span className="inline-flex items-center gap-1 text-slate-300">
                                            <span
                                              className="w-1.5 h-1.5 rounded-full"
                                              style={{ backgroundColor: m.accent }}
                                            />
                                            <span>{m.label}</span>
                                          </span>
                                          {isMod && (
                                            <span style={{ color: m.accent }} className="font-mono">
                                              已改
                                            </span>
                                          )}
                                        </div>
                                        <NumericRuleInput
                                          inputRef={diffRefByMetric[m.key]}
                                          resetKey={selectedDiffRound}
                                          integer={false}
                                          min={m.min}
                                          max={m.max}
                                          fallback={defVal}
                                          value={curVal}
                                          onCommit={(v) =>
                                            updateDifficultyCell(
                                              selectedDiffRound,
                                              m.fromDisplay(v ?? defVal)
                                            )
                                          }
                                          className={`w-full h-7 px-2 rounded bg-[#0c1322] border font-mono text-[11px] text-slate-100 focus:outline-none ${
                                            isActive
                                              ? m.activeInputClass
                                              : isMod
                                                ? "border-amber-500/45"
                                                : "border-[#253550]"
                                          }`}
                                        />
                                        <div className="text-[10px] font-mono text-slate-500">
                                          默认 {m.formatValue(defVal)}
                                        </div>
                                      </label>
                                    );
                                  })}
                                </div>
                              </div>

                              {/* Collapsible 15-row Table */}
                              {showDiffTable && (
                                <div className="pt-1 border-t border-[#1e2a3d] overflow-x-auto">
                                  <table className="w-full text-[11px] border-collapse">
                                    <thead>
                                      <tr className="text-slate-400 border-b border-[#1f2c42]">
                                        <th className="py-1.5 px-1.5 text-left font-medium w-20">波次</th>
                                        <th className="py-1.5 px-1 text-center font-medium">生命倍率</th>
                                        <th className="py-1.5 px-1 text-center font-medium">攻击倍率</th>
                                        <th className="py-1.5 px-1 text-center font-medium">攻速 (+)</th>
                                        <th className="py-1.5 px-1 text-center font-medium">移速 (+%)</th>
                                      </tr>
                                    </thead>
                                    <tbody>
                                      {ROUND_NUMBERS_15.map((r) => {
                                        const rk = String(r);
                                        const def = defaultDifficultyCurve[rk] ?? {
                                          hp: 1,
                                          atk: 1,
                                          aspd: 0,
                                          mspd: 0,
                                        };
                                        const cur = customRules.round_difficulty_curve?.[rk] ?? def;
                                        const isSelRow = r === selectedDiffRound;
                                        return (
                                          <tr
                                            key={r}
                                            onClick={() => setSelectedDiffRound(r)}
                                            className={`border-b border-[#162032] last:border-0 transition-colors cursor-pointer ${
                                              isSelRow ? "bg-[#142035]" : "hover:bg-[#111a2b]/60"
                                            }`}
                                          >
                                            <td className="py-1 px-1.5 font-mono text-slate-300 whitespace-nowrap">
                                              <span className={isSelRow ? "text-amber-200 font-semibold" : ""}>
                                                R{r}
                                              </span>
                                              {r === 14 && (
                                                <span className="ml-1 text-[10px] text-rose-300">领袖</span>
                                              )}
                                              {r === 15 && (
                                                <span className="ml-1 text-[10px] text-purple-300">隐秘</span>
                                              )}
                                            </td>
                                            {DIFF_METRICS.map((m) => {
                                              const curVal = m.toDisplay(cur);
                                              const defVal = m.toDisplay(def);
                                              const mod = Math.abs(curVal - defVal) > m.eps;
                                              return (
                                                <td key={m.key} className="py-1 px-1">
                                                  <NumericRuleInput
                                                    integer={false}
                                                    min={m.min}
                                                    max={m.max}
                                                    fallback={defVal}
                                                    value={curVal}
                                                    onCommit={(v) =>
                                                      updateDifficultyCell(r, m.fromDisplay(v ?? defVal))
                                                    }
                                                    className={`w-full h-6 px-1.5 rounded bg-[#090e18] border font-mono text-[11px] text-center ${
                                                      mod
                                                        ? "border-amber-500/55 text-amber-100"
                                                        : "border-[#23324b] text-slate-200"
                                                    }`}
                                                  />
                                                </td>
                                              );
                                            })}
                                          </tr>
                                        );
                                      })}
                                    </tbody>
                                  </table>
                                </div>
                              )}
                            </div>
                          );
                        })()}

                        {/* E. 波次隐藏分（出怪容量，R1~R15） */}
                        {(() => {
                          const selRk = String(selectedWaveRound);
                          const selDef =
                            defaultWaveScores[selRk] ?? DEFAULT_FALLBACK_WAVE_SCORES[selRk] ?? 0;
                          const selCur = customRules.round_wave_scores?.[selRk] ?? selDef;
                          const selModified = selCur !== selDef;
                          const selSlotInfo = catalog.default_round_wave_slots?.[selRk];
                          const selSlots = selSlotInfo?.slots ?? 0;
                          const selAvg = selSlots > 0 ? Math.round(selCur / selSlots) : null;

                          return (
                            <div className="p-3.5 rounded-lg bg-[#0d1421] border border-[#223047] space-y-3">
                              {/* Top bar */}
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex items-center gap-2">
                                  <span className="text-xs font-semibold text-slate-200">
                                    波次隐藏分（出怪容量）
                                  </span>
                                  {waveHasAnyCustom && (
                                    <span className="text-[10px] px-1.5 py-0.2 rounded bg-violet-500/20 border border-violet-400/35 text-violet-200">
                                      {waveModifiedCount > 0
                                        ? `已修改 ${waveModifiedCount} 波`
                                        : "已自定义出怪上下限"}
                                    </span>
                                  )}
                                </div>
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <button
                                    type="button"
                                    disabled={!waveHasAnyCustom}
                                    onClick={() =>
                                      patchCustomRules({
                                        round_wave_scores: null,
                                        min_replaced_enemy_count: null,
                                        max_replaced_enemy_count: null,
                                      })
                                    }
                                    className="h-6 px-2 rounded bg-rose-950/45 hover:bg-rose-950/75 border border-rose-500/35 text-[11px] text-rose-200 flex items-center gap-1 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                                  >
                                    <RotateCcw className="w-3 h-3" />
                                    <span>全部恢复默认</span>
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => setShowWaveTable((v) => !v)}
                                    className={`h-6 px-2 rounded border text-[11px] flex items-center gap-1 cursor-pointer transition-colors ${
                                      showWaveTable
                                        ? "bg-violet-500/20 border-violet-400/55 text-violet-100"
                                        : "bg-[#0c111b] hover:bg-[#162033] border-[#263650] text-slate-300"
                                    }`}
                                  >
                                    <Table2 className="w-3 h-3" />
                                    <span>{showWaveTable ? "收起数值表" : "展开数值表"}</span>
                                  </button>
                                </div>
                              </div>

                              {/* Inline Min/Max Replaced Enemy Count Controls */}
                              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 p-2.5 rounded-md bg-[#090e18] border border-[#1f2d45]">
                                <label className="flex items-center justify-between gap-3">
                                  <span className="text-[11px] text-slate-300 whitespace-nowrap">
                                    单槽最少出怪数
                                    <span className="ml-1 text-[10px] text-slate-500">(默认 1, 1~20)</span>
                                  </span>
                                  <NumericRuleInput
                                    nullable
                                    integer
                                    min={1}
                                    max={20}
                                    placeholder="原版 1"
                                    value={customRules.min_replaced_enemy_count}
                                    onCommit={(v) => editCustomRule({ min_replaced_enemy_count: v })}
                                    className="w-24 h-7 px-2 rounded bg-[#0c1322] border border-[#283956] text-slate-100 font-mono text-[11px] text-center"
                                  />
                                </label>
                                <label className="flex items-center justify-between gap-3">
                                  <span className="text-[11px] text-slate-300 whitespace-nowrap">
                                    单槽最多出怪数
                                    <span className="ml-1 text-[10px] text-slate-500">(默认 5, 1~30)</span>
                                  </span>
                                  <NumericRuleInput
                                    nullable
                                    integer
                                    min={1}
                                    max={30}
                                    placeholder="原版 5"
                                    value={customRules.max_replaced_enemy_count}
                                    onCommit={(v) => editCustomRule({ max_replaced_enemy_count: v })}
                                    className="w-24 h-7 px-2 rounded bg-[#0c1322] border border-[#283956] text-slate-100 font-mono text-[11px] text-center"
                                  />
                                </label>
                              </div>

                              {customRules.min_replaced_enemy_count !== null &&
                                customRules.max_replaced_enemy_count !== null &&
                                customRules.min_replaced_enemy_count >
                                  customRules.max_replaced_enemy_count && (
                                  <div className="text-[11px] text-amber-300 flex items-center gap-1.5">
                                    <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                                    <span>单槽最少出怪数大于最多出怪数，请调整为合理区间。</span>
                                  </div>
                                )}

                              {/* Interactive Draggable Wave Score Chart */}
                              <InteractiveCurveChart
                                points={waveChartPoints}
                                accentColor="#a78bfa"
                                min={0}
                                max={50_000_000}
                                step={waveChartStep}
                                eps={0.5}
                                selectedKey={selRk}
                                onSelectKey={(k) => setSelectedWaveRound(Number(k))}
                                onChangePoint={(k, nextVal) => updateWaveScore(Number(k), nextVal)}
                                onPointClick={(k) => {
                                  setSelectedWaveRound(Number(k));
                                  focusInputSoon(waveScoreInputRef);
                                }}
                                height={210}
                                formatValue={formatWaveScoreExact}
                                formatAxisTick={formatWaveScoreAxis}
                                formatDelta={(d) =>
                                  `${d > 0 ? "+" : "-"}${formatWaveScoreExact(Math.abs(d))}`
                                }
                                activeLabel="目标隐藏分"
                                baselineLabel="原版默认"
                              />

                              {/* Selected-Round Direct Score Input Bar */}
                              <div className="p-2.5 rounded-md bg-[#090e18] border border-[#1f2d45] flex flex-wrap items-center justify-between gap-2.5">
                                <div className="flex flex-wrap items-center gap-2">
                                  <div className="flex items-center gap-1">
                                    <button
                                      type="button"
                                      disabled={selectedWaveRound <= 1}
                                      onClick={() => setSelectedWaveRound((r) => Math.max(1, r - 1))}
                                      title="上一波次"
                                      className="w-6 h-6 rounded bg-[#111928] hover:bg-[#19263d] border border-[#253550] flex items-center justify-center text-slate-300 disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer"
                                    >
                                      <ChevronLeft className="w-3.5 h-3.5" />
                                    </button>
                                    <span className="px-2 h-6 rounded bg-[#131d2f] border border-[#2a3c59] font-mono text-xs font-semibold text-slate-100 inline-flex items-center gap-1.5">
                                      <span>R{selectedWaveRound}</span>
                                      {selectedWaveRound === 14 && (
                                        <span className="text-[9px] text-rose-300 font-normal">领袖</span>
                                      )}
                                      {selectedWaveRound === 15 && (
                                        <span className="text-[9px] text-purple-300 font-normal">隐秘</span>
                                      )}
                                    </span>
                                    <button
                                      type="button"
                                      disabled={selectedWaveRound >= 15}
                                      onClick={() => setSelectedWaveRound((r) => Math.min(15, r + 1))}
                                      title="下一波次"
                                      className="w-6 h-6 rounded bg-[#111928] hover:bg-[#19263d] border border-[#253550] flex items-center justify-center text-slate-300 disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer"
                                    >
                                      <ChevronRight className="w-3.5 h-3.5" />
                                    </button>
                                  </div>

                                  <label className="flex items-center gap-1.5">
                                    <span className="text-[11px] text-slate-400">本回合隐藏分</span>
                                    <NumericRuleInput
                                      inputRef={waveScoreInputRef}
                                      resetKey={selectedWaveRound}
                                      integer
                                      min={0}
                                      max={50_000_000}
                                      fallback={selDef}
                                      value={selCur}
                                      onCommit={(v) => updateWaveScore(selectedWaveRound, v ?? selDef)}
                                      className="w-32 h-7 px-2 rounded bg-[#0c1322] border border-violet-400/70 ring-1 ring-violet-400/25 font-mono text-xs text-slate-100 focus:outline-none"
                                    />
                                  </label>

                                  <button
                                    type="button"
                                    disabled={!selModified}
                                    onClick={() => updateWaveScore(selectedWaveRound, null)}
                                    className="h-7 px-2 rounded bg-[#111928] hover:bg-[#1a2740] border border-[#253550] text-[10px] text-slate-300 disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer"
                                  >
                                    恢复 R{selectedWaveRound} 默认
                                  </button>
                                </div>

                                <div className="text-[11px] font-mono text-slate-400 flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                                  <span>默认 {formatWaveScoreExact(selDef)}</span>
                                  {selSlots > 0 && selAvg !== null && (
                                    <>
                                      <span>·</span>
                                      <span>{selSlots} 槽位</span>
                                      <span>·</span>
                                      <span className="text-violet-200">
                                        均分 {formatWaveScoreExact(selAvg)} / 槽
                                      </span>
                                    </>
                                  )}
                                  {selectedWaveRound >= 14 && (
                                    <span className="text-purple-300/90">(领袖波次小怪)</span>
                                  )}
                                </div>
                              </div>

                              {/* Collapsible 15-Round Score Grid */}
                              {showWaveTable && (
                                <div className="pt-2 border-t border-[#1e2a3d] grid grid-cols-3 sm:grid-cols-5 gap-1.5">
                                  {ROUND_NUMBERS_15.map((r) => {
                                    const rk = String(r);
                                    const def =
                                      defaultWaveScores[rk] ?? DEFAULT_FALLBACK_WAVE_SCORES[rk] ?? 0;
                                    const cur = customRules.round_wave_scores?.[rk] ?? def;
                                    const mod = cur !== def;
                                    const isSel = r === selectedWaveRound;
                                    const slotInfo = catalog.default_round_wave_slots?.[rk];
                                    const slots = slotInfo?.slots ?? 0;
                                    const avg = slots > 0 ? Math.round(cur / slots) : null;
                                    return (
                                      <div
                                        key={r}
                                        onClick={() => setSelectedWaveRound(r)}
                                        title={
                                          slots > 0 && avg !== null
                                            ? `R${r}${r >= 14 ? " (领袖波次小怪)" : ""}：${slots} 槽位，均分 ${formatWaveScoreExact(avg)} / 槽，默认 ${formatWaveScoreExact(def)}`
                                            : `R${r} 默认 ${formatWaveScoreExact(def)}`
                                        }
                                        className={`p-1.5 rounded bg-[#090e18] border space-y-1 cursor-pointer transition-colors ${
                                          isSel
                                            ? "border-violet-400/70 bg-[#121a2d]"
                                            : mod
                                              ? "border-violet-500/45"
                                              : "border-[#23324b]"
                                        }`}
                                      >
                                        <div className="flex items-center justify-between text-[10px]">
                                          <span className="font-mono text-slate-200 font-medium">
                                            R{r}
                                            {r === 14 && (
                                              <span className="ml-1 text-[9px] text-rose-300">领袖</span>
                                            )}
                                            {r === 15 && (
                                              <span className="ml-1 text-[9px] text-purple-300">隐秘</span>
                                            )}
                                          </span>
                                          {slots > 0 && (
                                            <span className="text-slate-500 font-mono">{slots}槽</span>
                                          )}
                                        </div>
                                        <NumericRuleInput
                                          integer
                                          min={0}
                                          max={50_000_000}
                                          fallback={def}
                                          value={cur}
                                          onCommit={(v) => updateWaveScore(r, v ?? def)}
                                          className={`w-full h-6 px-1.5 rounded bg-[#0f1726] border font-mono text-[11px] text-center ${
                                            mod
                                              ? "border-violet-400/60 text-violet-100"
                                              : "border-[#2a3952] text-slate-200"
                                          }`}
                                        />
                                      </div>
                                    );
                                  })}
                                </div>
                              )}
                            </div>
                          );
                        })()}
                      </div>
                    )}
                  </div>
                )}
              </section>
            )}

            {/* Packs & Advanced JSON (Host / Solo only; in Join mode these are synced from Host) */}
            {!isJoinRole && (
              <>
            {/* Unified Pack Mount Picker (`ark-pack-v1`) — full-width card */}
            <ExtensionPackPicker
              title="扩展包"
              packs={availablePacks}
              selectedPackIds={selectedPackIds}
              onTogglePack={togglePackId}
              mountPlan={packMountPlan}
              loading={packsLoading}
              onRefresh={() => void loadAvailablePacks()}
              epScope={concurrentEpScope}
              onEpScopeChange={setConcurrentEpScope}
              hideUnitPacks={true}
              columns={2}
              emptyText="暂无可用扩展包"
            />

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
      <PackTrustModal
        challenge={packTrustChallenge}
        busy={launching || stopping}
        modeLabel="卫戍协议"
        onCancel={() => void handleCancelPackWarning()}
        onConfirm={() => void handleConfirmPackWarning()}
      />
    </div>
  );
};
