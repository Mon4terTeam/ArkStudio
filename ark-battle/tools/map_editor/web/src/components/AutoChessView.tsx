import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Ban,
  Check,
  Coins,
  Copy,
  Crown,
  Dices,
  Heart,
  Loader2,
  Package,
  Play,
  RefreshCw,
  Search,
  Shield,
  Sliders,
  Sparkles,
  Square,
  Users,
  Wifi,
  Wrench,
  X,
} from "lucide-react";
import {
  editorApi,
  type AutoChessBandItem,
  type AutoChessBanPlanResponse,
  type AutoChessBondItem,
  type AutoChessCatalogResponse,
  type AutoChessDiyCandidateItem,
  type AutoChessDiySelection,
  type AutoChessPresetItem,
  type AutoChessStatusResponse,
  type MountPlanResponse,
  type PackSummaryItem,
} from "../api/client";
import { AutoChessMapPreview } from "./AutoChessMapPreview";
import { useSessionStore } from "../store/sessionStore";

function stripRichTags(text: string): string {
  return (text || "")
    .replace(/\\r\\n|\\n/g, "\n")
    .replace(/<\/?>|<[@$][^>]*>/g, "");
}

function randomSeed(): number {
  return Math.floor(Math.random() * 900000) + 1000;
}

type RightTab = "band" | "ban" | "diy" | "squad";
type BanMode = "standard" | "custom" | "none";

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

  const [catalog, setCatalog] = useState<AutoChessCatalogResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [versionSwitching, setVersionSwitching] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Core match config
  const [versionId, setVersionId] = useState<string>("");
  const [modeId, setModeId] = useState("mode_single_20");
  const [hostNickName, setHostNickName] = useState<string>("房主");
  const [dedicatedOnly, setDedicatedOnly] = useState<boolean>(false);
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

  // Sandbox overrides
  const [sandboxEnabled, setSandboxEnabled] = useState(false);
  const [bonusGold, setBonusGold] = useState(0);
  const [coinCarryOver, setCoinCarryOver] = useState(false);
  const [infiniteRefresh, setInfiniteRefresh] = useState(false);
  const [freeUpgrade, setFreeUpgrade] = useState(false);
  const [godMode, setGodMode] = useState(false);
  const [startShopLevel, setStartShopLevel] = useState(1);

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

  const loadCatalog = useCallback(
    async (requestedVersion?: string, requestedPackIds?: string[], silent = false) => {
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
        setCatalog(cat);
        setVersionId(cat.version_id);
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
        if (!silent) {
          setError(e instanceof Error ? e.message : String(e));
        }
      } finally {
        if (!silent) {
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

  const pollStatus = useCallback(async () => {
    try {
      const st = await editorApi.fetchAutoChessStatus();
      setStatus(st);
    } catch {
      /* ignore transient poll error */
    }
  }, []);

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

  useEffect(() => {
    if (!status?.running && status?.phase !== "lobby") return;
    const timer = window.setInterval(() => {
      void pollStatus();
    }, 1200);
    return () => window.clearInterval(timer);
  }, [status?.running, status?.phase, pollStatus]);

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

  const selectedMode = useMemo(
    () => catalog?.modes.find((m) => m.mode_id === modeId),
    [catalog?.modes, modeId]
  );

  const isMultiMode = useMemo(
    () => Boolean(selectedMode?.is_multi || modeId.startsWith("mode_multi_")),
    [selectedMode, modeId]
  );

  const singleModes = useMemo(
    () => (catalog?.modes ?? []).filter((m) => !m.is_multi && !m.mode_id.startsWith("mode_multi_")),
    [catalog?.modes]
  );

  const multiModes = useMemo(
    () => (catalog?.modes ?? []).filter((m) => Boolean(m.is_multi) || m.mode_id.startsWith("mode_multi_")),
    [catalog?.modes]
  );

  const visibleModes = isMultiMode && multiModes.length > 0 ? multiModes : singleModes;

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

  // Effective banned & active bond sets across all 3 ban modes
  const effectiveBannedBonds = useMemo<Set<string>>(() => {
    const s = new Set<string>(modeInactiveSet);
    if (banMode === "standard" && banPlan) {
      for (const b of banPlan.banned_bonds) s.add(b);
    } else if (banMode === "custom") {
      for (const b of customBannedBonds) {
        if (bondMap.get(b)?.bannable) s.add(b);
      }
    }
    return s;
  }, [banMode, banPlan, customBannedBonds, modeInactiveSet, bondMap]);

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

  const diyCandidateMap = useMemo(() => {
    const m = new Map<string, AutoChessDiyCandidateItem>();
    for (const c of catalog?.diy_candidates ?? []) m.set(c.char_id, c);
    return m;
  }, [catalog?.diy_candidates]);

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
    const list = catalog?.diy_candidates ?? [];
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
  }, [catalog?.diy_candidates, diySearch, diyBondFilter, bondMap]);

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
    setModeId(preset.mode_id);
    setStageId(preset.stage_id);
    setBandId(preset.band_id);
    const sb = preset.sandbox_overrides || {};
    setSandboxEnabled(Boolean(sb.enabled));
    setBonusGold(Number(sb.bonus_gold ?? 0));
    setCoinCarryOver(Boolean(sb.coin_carry_over));
    setInfiniteRefresh(Boolean(sb.infinite_refresh));
    setFreeUpgrade(Boolean(sb.free_upgrade));
    setGodMode(Boolean(sb.god_mode_no_hp_loss));
    setStartShopLevel(Number(sb.start_shop_level ?? 1));
    setRuleOverridesText(JSON.stringify(preset.rule_overrides || [], null, 2));
    setClientOverridesText(JSON.stringify(preset.client_overrides || {}, null, 2));
    if (
      (preset.rule_overrides && preset.rule_overrides.length > 0) ||
      (preset.client_overrides && Object.keys(preset.client_overrides).length > 0)
    ) {
      setShowAdvanced(true);
    }
    showToast(`已应用预设：${preset.name}`, "ok");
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

  const buildLaunchPayload = () => {
    let parsedRules: Record<string, unknown>[] = [];
    let parsedClient: Record<string, unknown> = {};
    try {
      const r = JSON.parse(ruleOverridesText || "[]");
      if (!Array.isArray(r)) throw new Error("服务端规则覆盖必须是 JSON 数组");
      parsedRules = r as Record<string, unknown>[];
    } catch (e) {
      showToast(`服务端规则 JSON 解析失败：${e instanceof Error ? e.message : String(e)}`, "err");
      return null;
    }
    try {
      const c = JSON.parse(clientOverridesText || "{}");
      if (typeof c !== "object" || c === null || Array.isArray(c)) {
        throw new Error("客户端数值覆盖必须是 JSON 对象");
      }
      parsedClient = c as Record<string, unknown>;
    } catch (e) {
      showToast(`客户端覆盖 JSON 解析失败：${e instanceof Error ? e.message : String(e)}`, "err");
      return null;
    }

    const bannedPayload: string[] =
      banMode === "none"
        ? []
        : Array.from(effectiveBannedBonds).filter((b) => bondMap.get(b)?.bannable);

    if (packMountPlan && !packMountPlan.ok) {
      showToast(packMountPlan.errors[0]?.message || "扩展包存在依赖或冲突问题", "err");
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
        enabled: sandboxEnabled,
        bonus_gold: bonusGold,
        coin_carry_over: coinCarryOver,
        infinite_refresh: infiniteRefresh,
        free_upgrade: freeUpgrade,
        god_mode_no_hp_loss: godMode,
        start_shop_level: startShopLevel,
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
      setStatus(res);
      showToast("卫戍协议已启动，本地对局窗口加载中", "ok");
    } catch (e) {
      showToast(`启动失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setLaunching(false);
    }
  };

  const handleOpenLobby = async () => {
    setLaunching(true);
    try {
      const res = await editorApi.openAutoChessLobby({
        mode_id: modeId,
        stage_id: stageId,
        band_id: bandId,
        nick_name: hostNickName.trim() || "房主",
        dedicated_only: dedicatedOnly,
      });
      setStatus(res);
      showToast("局域网房间已开放，队友加入后随时可点开始", "ok");
    } catch (e) {
      showToast(`开放房间失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setLaunching(false);
    }
  };

  const handleStartLobby = async () => {
    const payload = buildLaunchPayload();
    if (!payload) return;
    setLaunching(true);
    try {
      const res = await editorApi.startAutoChessLobby(payload);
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
    setStopping(true);
    try {
      const wasLobby = status?.phase === "lobby";
      const res = await editorApi.stopAutoChess();
      setStatus(res);
      showToast(wasLobby ? "已关闭局域网联机房间" : "已停止卫戍协议对局与本地服务", "info");
    } catch (e) {
      showToast(`停止失败：${e instanceof Error ? e.message : String(e)}`, "err");
    } finally {
      setStopping(false);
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
        <button
          type="button"
          onClick={() => void loadCatalog()}
          className="px-3 py-1.5 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-100 text-xs cursor-pointer"
        >
          重试
        </button>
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
              {catalog.version_id}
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
            ) : status?.running ? (
              <button
                type="button"
                onClick={() => void handleStop()}
                disabled={stopping}
                className="h-9 px-4 rounded-md bg-rose-600 hover:bg-rose-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
              >
                {stopping ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Square className="w-3.5 h-3.5" />}
                <span>停止当前对局</span>
              </button>
            ) : isMultiMode ? (
              <button
                type="button"
                onClick={() => void handleOpenLobby()}
                disabled={launching}
                className="h-9 px-5 rounded-md bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
              >
                {launching ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Wifi className="w-3.5 h-3.5" />}
                <span>{dedicatedOnly ? "开放独立服务端房间" : "开放局域网房间"}</span>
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

        {/* Presets */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
          {catalog.presets.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => applyPreset(p)}
              className="text-left p-3 rounded-lg bg-[#121926] hover:bg-[#182235] border border-[#233044] hover:border-amber-500/40 transition-colors cursor-pointer"
            >
              <div className="text-xs font-semibold text-amber-200 flex items-center gap-1.5">
                <Sparkles className="w-3.5 h-3.5 shrink-0 text-amber-400" />
                <span className="truncate">{p.name}</span>
              </div>
              <div className="mt-1 text-[11px] text-slate-400 line-clamp-2">{p.description}</div>
            </button>
          ))}
        </div>

        {/* Dynamic LAN Waiting Lobby Card */}
        {status?.phase === "lobby" && status.lobby && (
          <div className="p-4 rounded-xl bg-[#0e1a2b] border border-sky-500/45 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-sky-300">
                <span className="w-2 h-2 rounded-full bg-sky-400 animate-pulse" />
                <span>
                  局域网联机等待大厅 · 已加入 {status.lobby.member_count} / {status.lobby.max_players} 人（几人加入就几人开局）
                </span>
              </div>
              <div className="flex items-center gap-1.5">
                {status.lobby.join_url && (
                  <button
                    type="button"
                    onClick={() => void copyText(status.lobby!.join_url!, "Join URL")}
                    className="px-2 py-1 rounded bg-sky-500/15 hover:bg-sky-500/25 border border-sky-500/35 text-[11px] text-sky-200 flex items-center gap-1 cursor-pointer"
                  >
                    <Copy className="w-3 h-3" />
                    <span>复制 Join URL</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => void pollStatus()}
                  className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-[11px] text-slate-200 flex items-center gap-1 cursor-pointer"
                >
                  <RefreshCw className="w-3 h-3" />
                  <span>刷新</span>
                </button>
              </div>
            </div>

            {status.lobby.windows_join_cmd && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-xs">
                <div className="p-2.5 rounded bg-[#080d17] border border-[#1d2b40] space-y-1">
                  <div className="flex items-center justify-between text-[10px] text-slate-400">
                    <span>Windows 队友加入命令（运行后自动进入大厅等待开局）</span>
                    <button
                      type="button"
                      onClick={() => void copyText(status.lobby!.windows_join_cmd!, "Windows 加入命令")}
                      className="text-sky-300 hover:text-sky-200 flex items-center gap-0.5 cursor-pointer"
                    >
                      <Copy className="w-3 h-3" />
                      <span>复制</span>
                    </button>
                  </div>
                  <div className="font-mono text-[11px] text-emerald-200 break-all select-all">
                    {status.lobby.windows_join_cmd}
                  </div>
                </div>
                {status.lobby.mac_join_cmd && (
                  <div className="p-2.5 rounded bg-[#080d17] border border-[#1d2b40] space-y-1">
                    <div className="flex items-center justify-between text-[10px] text-slate-400">
                      <span>Mac / Linux 队友加入命令</span>
                      <button
                        type="button"
                        onClick={() => void copyText(status.lobby!.mac_join_cmd!, "Mac/Linux 加入命令")}
                        className="text-sky-300 hover:text-sky-200 flex items-center gap-0.5 cursor-pointer"
                      >
                        <Copy className="w-3 h-3" />
                        <span>复制</span>
                      </button>
                    </div>
                    <div className="font-mono text-[11px] text-amber-200 break-all select-all">
                      {status.lobby.mac_join_cmd}
                    </div>
                  </div>
                )}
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
                    <div className="text-[10px] text-slate-400 font-mono truncate">
                      {m.is_host ? "房主（本机）" : m.remote_ip || `UID ${m.uid}`}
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
                  等待更多队友加入…（最多 {status.lobby.max_players} 人）
                </div>
              )}
            </div>
          </div>
        )}

        {/* Live Telemetry Card when running */}
        {status?.running && status.match && (
          <div className="p-4 rounded-xl bg-[#111c2b] border border-emerald-500/40 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-emerald-300">
                <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                <span>
                  运行中 · {status.match.version_id || catalog.version_id} · {status.match.state} · 第{" "}
                  {status.match.round} / {status.match.max_rounds} 回合
                </span>
                <span className="text-slate-400 font-normal">
                  ({status.server_address}
                  {status.pid ? ` / PID ${status.pid}` : " / 独立服务端"})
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
                      局域网联机房间（在线 {status.lan.online_count}/{status.lan.player_count} · 加载完成{" "}
                      {status.lan.loading_ready_count}/{status.lan.player_count}）
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 font-mono text-[11px] text-slate-300">
                    <span>TCP: {status.lan.tcp_address}</span>
                    {status.lan.join_url && (
                      <button
                        type="button"
                        onClick={() => void copyText(status.lan!.join_url!, "Join URL")}
                        className="px-1.5 py-0.5 rounded bg-sky-500/15 hover:bg-sky-500/25 border border-sky-500/30 text-sky-200 flex items-center gap-1 cursor-pointer"
                      >
                        <Copy className="w-3 h-3" />
                        <span>复制 Join URL</span>
                      </button>
                    )}
                  </div>
                </div>

                {status.lan.windows_join_cmd && (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                    <div className="p-2 rounded bg-[#080d17] border border-[#1d2b40] space-y-1">
                      <div className="flex items-center justify-between text-[10px] text-slate-400">
                        <span>Windows 队友加入命令（ArkTest 极简客户端）</span>
                        <button
                          type="button"
                          onClick={() => void copyText(status.lan!.windows_join_cmd!, "Windows 加入命令")}
                          className="text-sky-300 hover:text-sky-200 flex items-center gap-0.5 cursor-pointer"
                        >
                          <Copy className="w-3 h-3" />
                          <span>复制</span>
                        </button>
                      </div>
                      <div className="font-mono text-[11px] text-emerald-200 break-all select-all">
                        {status.lan.windows_join_cmd}
                      </div>
                    </div>

                    {status.lan.mac_join_cmd && (
                      <div className="p-2 rounded bg-[#080d17] border border-[#1d2b40] space-y-1">
                        <div className="flex items-center justify-between text-[10px] text-slate-400">
                          <span>Mac / Linux 队友加入命令</span>
                          <button
                            type="button"
                            onClick={() => void copyText(status.lan!.mac_join_cmd!, "Mac/Linux 加入命令")}
                            className="text-sky-300 hover:text-sky-200 flex items-center gap-0.5 cursor-pointer"
                          >
                            <Copy className="w-3 h-3" />
                            <span>复制</span>
                          </button>
                        </div>
                        <div className="font-mono text-[11px] text-amber-200 break-all select-all">
                          {status.lan.mac_join_cmd}
                        </div>
                      </div>
                    )}
                  </div>
                )}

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
              <div className="max-h-28 overflow-y-auto rounded bg-[#0a0f18] border border-[#1b273b] p-2 font-mono text-[11px] text-slate-400 space-y-0.5">
                {status.audit_tail.slice(-8).map((ev, i) => (
                  <div key={i} className="truncate">
                    [{ev.ts.toFixed(1)}s] {ev.dir} #{ev.msg_id} R{ev.round} {ev.state}: {ev.summary}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Main 2-column configuration */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Left: Mode, Stage, Boss, Enemy Types, Potential, Sandbox & Overrides */}
          <div className="lg:col-span-5 space-y-4">
            <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-3">
              <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                <Sliders className="w-3.5 h-3.5 text-sky-400" />
                <span>对局参数</span>
              </div>

              <div className="space-y-2.5 text-xs">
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
                          {v.label} ({v.version_id})
                        </option>
                      ))}
                    </select>
                  </label>
                )}

                {multiModes.length > 0 && (
                  <div className="space-y-2 p-2.5 rounded-lg bg-[#0b111c] border border-[#223048]">
                    <div className="grid grid-cols-2 gap-1.5">
                      <button
                        type="button"
                        onClick={() => {
                          if (isMultiMode) {
                            const target =
                              singleModes.find((m) => m.mode_id === "mode_single_20") || singleModes[0];
                            if (target) setModeId(target.mode_id);
                          }
                        }}
                        className={`h-7 rounded text-xs font-medium flex items-center justify-center gap-1.5 cursor-pointer transition-colors ${
                          !isMultiMode
                            ? "bg-amber-500/20 border border-amber-400/60 text-amber-200"
                            : "bg-[#111927] border border-[#24324a] text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        <Shield className="w-3.5 h-3.5" />
                        <span>单人模式</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          if (!isMultiMode) {
                            const target =
                              multiModes.find((m) => m.mode_id === "mode_multi_abyss") ||
                              multiModes.find((m) => m.mode_id === "mode_multi_hard") ||
                              multiModes.find((m) => m.mode_id === "mode_multi_normal") ||
                              multiModes[0];
                            if (target) setModeId(target.mode_id);
                          }
                        }}
                        className={`h-7 rounded text-xs font-medium flex items-center justify-center gap-1.5 cursor-pointer transition-colors ${
                          isMultiMode
                            ? "bg-sky-500/20 border border-sky-400/60 text-sky-200"
                            : "bg-[#111927] border border-[#24324a] text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        <Wifi className="w-3.5 h-3.5" />
                        <span>多人联机 (LAN)</span>
                      </button>
                    </div>

                    {isMultiMode && (
                      <div className="space-y-2 pt-1 border-t border-[#1e2a3d]">
                        <div className="grid grid-cols-1 gap-2">
                          <label className="block space-y-1">
                            <span className="text-[11px] text-slate-400 flex items-center justify-between">
                              <span>房主昵称</span>
                              <span className="text-[10px] text-sky-300/80">
                                开放房间后按实际加入人数（1~4人）直接开局
                              </span>
                            </span>
                            <input
                              type="text"
                              value={hostNickName}
                              onChange={(e) => setHostNickName(e.target.value)}
                              placeholder="房主"
                              className="w-full h-7 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100 text-[11px]"
                            />
                          </label>
                        </div>
                        <label className="flex items-center gap-2 text-[11px] text-slate-300 cursor-pointer select-none">
                          <input
                            type="checkbox"
                            checked={dedicatedOnly}
                            onChange={(e) => setDedicatedOnly(e.target.checked)}
                            className="accent-sky-400"
                          />
                          <span>仅开启局域网独立服务端（不启动本机游戏窗口）</span>
                        </label>
                      </div>
                    )}
                  </div>
                )}

                <div className="grid grid-cols-2 gap-2.5">
                  <label className="block space-y-1">
                    <span className="text-slate-400">{isMultiMode ? "联机难度" : "单人模式 / 难度"}</span>
                    <select
                      value={modeId}
                      onChange={(e) => setModeId(e.target.value)}
                      className="w-full h-8 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100"
                    >
                      {visibleModes.map((m) => (
                        <option key={m.mode_id} value={m.mode_id}>
                          {m.name} ({m.max_rounds}回合)
                        </option>
                      ))}
                    </select>
                  </label>

                  <label className="block space-y-1">
                    <span className="text-slate-400">作战地图</span>
                    <select
                      value={stageId}
                      onChange={(e) => setStageId(e.target.value)}
                      className="w-full h-8 px-2 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100"
                    >
                      {catalog.stages.map((s) => (
                        <option key={s.stage_id} value={s.stage_id}>
                          {s.name || s.stage_id} ({s.stage_id.replace("act3autochess_", "")})
                          {s.preview?.feature_summary ? ` · ${s.preview.feature_summary}` : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>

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
                      <span>特训敌人类型（不选则按种子随机）</span>
                      {selectedEnemyTypes.length > 0 && (
                        <button
                          type="button"
                          onClick={() => setSelectedEnemyTypes([])}
                          className="text-[11px] text-amber-400 hover:underline cursor-pointer"
                        >
                          重置随机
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

                <div className="pt-1 text-[11px] text-slate-400 flex flex-wrap gap-x-3 gap-y-0.5 border-t border-[#1e2a3d]">
                  <span>养成加成：全员 +10% 攻防血</span>
                  <span>
                    盟约：可用 {effectiveActiveBonds.size} / 禁用 {bannedCoreCount}核+{bannedSubCount}副
                  </span>
                  <span>自编：{validDiySelections.length}/4</span>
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
                className={`h-9 px-2 rounded-lg font-medium flex items-center justify-center gap-1.5 cursor-pointer transition-colors ${
                  rightTab === "ban"
                    ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Ban className="w-3.5 h-3.5" />
                <span>盟约禁用</span>
                <span className="text-[10px] px-1.5 py-0.2 rounded bg-slate-800/90 text-slate-300">
                  {bannedCoreCount}+{bannedSubCount}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setRightTab("band")}
                className={`h-9 px-2 rounded-lg font-medium flex items-center justify-center gap-1.5 cursor-pointer transition-colors ${
                  rightTab === "band"
                    ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Shield className="w-3.5 h-3.5" />
                <span>开局策略</span>
              </button>

              <button
                type="button"
                onClick={() => setRightTab("diy")}
                className={`h-9 px-2 rounded-lg font-medium flex items-center justify-center gap-1.5 cursor-pointer transition-colors ${
                  rightTab === "diy"
                    ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Users className="w-3.5 h-3.5" />
                <span>自选编队</span>
                <span className="text-[10px] px-1.5 py-0.2 rounded bg-slate-800/90 text-slate-300">
                  {validDiySelections.length}/{diyLimit5 + diyLimit6}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setRightTab("squad")}
                className={`h-9 px-2 rounded-lg font-medium flex items-center justify-center gap-1.5 cursor-pointer transition-colors ${
                  rightTab === "squad"
                    ? "bg-amber-500/20 text-amber-200 border border-amber-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Sliders className="w-3.5 h-3.5" />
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
                      当前模式（{selectedMode?.name}）采用官方简化盟约池，仅固定关闭以下 {banPlan.mode_inactive.length} 个高阶盟约，不额外叠加随机 5+5 禁用。若需完整盟约池与标准 5+5 禁用，请切换到险境 / 绝境 / 终极模拟（或单人规程 5~20）。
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
                        附加盟约（已禁 {banPlan.banned_sub.length} 个，点击可切换自选）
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
                        当前所有核心盟约均已禁用，请至少点选 1 个核心盟约出战，否则商店中核心干员会被全部清空。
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

                {/* Banned Preset Operators Preview */}
                <div className="pt-2 border-t border-[#1f2c42] space-y-2">
                  <button
                    type="button"
                    onClick={() => setShowBannedOps((v) => !v)}
                    className="w-full flex items-center justify-between text-xs text-slate-300 cursor-pointer"
                  >
                    <span>
                      本局不会进入调配池的预设干员：
                      <strong className="text-rose-300 ml-1">{bannedPresetOps.length}</strong> /{" "}
                      {catalog.preset_operators.length} 名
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
                <div className="text-xs text-slate-400 leading-relaxed">
                  Ⅴ阶（每名 8 张）与 Ⅵ阶（每名 5 张）各可选 0~2 名，所属盟约按势力自动匹配。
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
                          第 {TIER_ROMAN[tier]} 阶自选（{list.length} / {limit}）
                        </span>
                        <span className="text-[10px] text-slate-400 font-normal">
                          每人独立 {tier === 5 ? 8 : 5} 张
                        </span>
                      </div>
                      {list.length === 0 ? (
                        <div className="text-[11px] text-slate-500 py-2">
                          未选择（从下方候选列表点「+Ⅴ」或「+Ⅵ」加入）
                        </div>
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
                      <option value="ALL">全部候选 ({catalog.diy_candidates.length})</option>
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

            {/* Packs & Sandbox Rules (moved to right column for balanced height) */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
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
                    title="重新扫描 packs 目录"
                    onClick={() => void loadAvailablePacks()}
                    className="text-[11px] text-slate-400 hover:text-slate-200 flex items-center gap-1 cursor-pointer"
                  >
                    <RefreshCw className="w-3 h-3" />
                    <span>刷新</span>
                  </button>
                </div>

                {availablePacks.length === 0 ? (
                  <div className="text-[11px] text-slate-500">
                    未发现可用扩展包（可将 .pack.json 放入 ark-battle/packs/autochess/）。
                  </div>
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

              {/* Sandbox toggles */}
              <section className="p-4 rounded-xl bg-[#121926] border border-[#233044] space-y-3">
                <div className="flex items-center justify-between">
                  <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                    <Coins className="w-3.5 h-3.5 text-amber-400" />
                    <span>沙盒规则开关</span>
                  </div>
                  <label className="flex items-center gap-1.5 text-xs cursor-pointer">
                    <input
                      type="checkbox"
                      checked={sandboxEnabled}
                      onChange={(e) => setSandboxEnabled(e.target.checked)}
                      className="accent-amber-500"
                    />
                    <span className={sandboxEnabled ? "text-amber-300 font-medium" : "text-slate-400"}>
                      启用
                    </span>
                  </label>
                </div>

                <div className={`space-y-2.5 text-xs ${sandboxEnabled ? "" : "opacity-45 pointer-events-none"}`}>
                  <div className="grid grid-cols-2 gap-2">
                    <label className="flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={coinCarryOver}
                        onChange={(e) => setCoinCarryOver(e.target.checked)}
                        className="accent-amber-500"
                      />
                      <span>资金跨回合保留</span>
                    </label>
                    <label className="flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={infiniteRefresh}
                        onChange={(e) => setInfiniteRefresh(e.target.checked)}
                        className="accent-amber-500"
                      />
                      <span>免费无限刷新</span>
                    </label>
                    <label className="flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={freeUpgrade}
                        onChange={(e) => setFreeUpgrade(e.target.checked)}
                        className="accent-amber-500"
                      />
                      <span>免费升级商店</span>
                    </label>
                    <label className="flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={godMode}
                        onChange={(e) => setGodMode(e.target.checked)}
                        className="accent-amber-500"
                      />
                      <span>战败不扣耐久</span>
                    </label>
                  </div>

                  <div className="grid grid-cols-2 gap-2.5 pt-1">
                    <label className="block space-y-1">
                      <span className="text-slate-400">每回合额外资金</span>
                      <input
                        type="number"
                        min={0}
                        max={200}
                        value={bonusGold}
                        onChange={(e) => setBonusGold(Math.max(0, parseInt(e.target.value, 10) || 0))}
                        className="w-full h-8 px-2.5 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100"
                      />
                    </label>
                    <label className="block space-y-1">
                      <span className="text-slate-400">初始商店等级 (1-6)</span>
                      <input
                        type="number"
                        min={1}
                        max={6}
                        value={startShopLevel}
                        onChange={(e) =>
                          setStartShopLevel(Math.max(1, Math.min(6, parseInt(e.target.value, 10) || 1)))
                        }
                        className="w-full h-8 px-2.5 rounded bg-[#0c111b] border border-[#2a3952] text-slate-100"
                      />
                    </label>
                  </div>
                </div>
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
                  <span>高级覆盖 (JSON)</span>
                </span>
                <span className="text-[11px] text-slate-400">{showAdvanced ? "收起" : "展开"}</span>
              </button>

              {showAdvanced && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1 text-xs">
                  <label className="block space-y-1">
                    <span className="text-slate-400">规则覆盖 (JSON 数组)</span>
                    <textarea
                      rows={5}
                      value={ruleOverridesText}
                      onChange={(e) => setRuleOverridesText(e.target.value)}
                      spellCheck={false}
                      className="w-full p-2 rounded bg-[#0a0f18] border border-[#2a3952] font-mono text-[11px] text-slate-200"
                    />
                  </label>

                  <label className="block space-y-1">
                    <span className="text-slate-400">数值覆盖 (JSON 对象)</span>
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
          </div>
        </div>
      </div>
    </div>
  );
};
