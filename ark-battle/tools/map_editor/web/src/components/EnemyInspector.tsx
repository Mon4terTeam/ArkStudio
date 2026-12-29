import React, { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Loader2,
  RefreshCw,
  RotateCcw,
  X,
} from "lucide-react";
import { ENEMY_APPLY_WAY_LABELS, ENEMY_IMMUNITY_OPTIONS } from "../engine/labels";
import { enemyDetailCacheKey, useCatalogStore } from "../store/catalogStore";
import { useProjectStore } from "../store/projectStore";
import { useSessionStore } from "../store/sessionStore";
import { useWorkspaceStore, type ActionSelectionRef } from "../store/workspaceStore";
import {
  WAVE_ACTION_TYPE,
  type EnemyApplyWay,
  type EnemyEntryModel,
  type EnemyImmunityKey,
  type EnemyLevelType,
  type EnemyMotionType,
  type EnemyOverrides,
  type EnemySkillOverride,
  type EnemySpData,
} from "../types/project";

const LEVEL_TYPE_LABEL: Record<EnemyLevelType, string> = {
  NORMAL: "普通",
  ELITE: "精英",
  BOSS: "领袖",
};

type NumericOverrideKey =
  | "maxHp"
  | "atk"
  | "def"
  | "magicResistance"
  | "moveSpeed"
  | "baseAttackTime"
  | "attackSpeed"
  | "massLevel"
  | "rangeRadius"
  | "lifePointReduce"
  | "blockVolume"
  | "hpRecoveryPerSec"
  | "epResistance"
  | "epDamageResistance"
  | "tauntLevel";

function isSkillOverrideEmpty(sk: EnemySkillOverride): boolean {
  const hasBb = sk.blackboard && Object.keys(sk.blackboard).length > 0;
  return (
    sk.priority === undefined &&
    sk.cooldown === undefined &&
    sk.initCooldown === undefined &&
    sk.spCost === undefined &&
    !hasBb
  );
}

const EnemyInspectorInner: React.FC<{ enemyId: string }> = ({ enemyId }) => {
  const project = useProjectStore((s) => s.project);
  const mutateProject = useProjectStore((s) => s.mutateProject);
  const addEnemyToStage = useProjectStore((s) => s.addEnemyToStage);
  const setSelection = useWorkspaceStore((s) => s.setSelection);
  const setDeckScope = useWorkspaceStore((s) => s.setDeckScope);
  const setBottomOpen = useWorkspaceStore((s) => s.setBottomOpen);
  const enemiesCatalog = useCatalogStore((s) => s.enemiesCatalog);
  const enemyDetails = useCatalogStore((s) => s.enemyDetails);
  const enemyDetailLoading = useCatalogStore((s) => s.enemyDetailLoading);
  const enemyDetailErrors = useCatalogStore((s) => s.enemyDetailErrors);
  const fetchEnemyDetail = useCatalogStore((s) => s.fetchEnemyDetail);
  const showToast = useSessionStore((s) => s.showToast);

  const idx = (project?.enemies || []).findIndex((e) => e.id === enemyId);
  const entry = idx >= 0 ? project!.enemies![idx] : null;
  const info = useMemo(
    () => enemiesCatalog.find((e) => e.id === enemyId),
    [enemiesCatalog, enemyId]
  );

  const curLevel = entry?.level ?? 0;
  const cacheKey = enemyDetailCacheKey(enemyId, curLevel);
  const detail = enemyDetails[cacheKey];
  const loading = Boolean(enemyDetailLoading[cacheKey]);
  const loadError = enemyDetailErrors[cacheKey] || null;

  const ov: EnemyOverrides = entry?.overrides || {};
  const initialImmunityOverrideCount = Object.keys(ov.immunities || {}).length;

  const [sec1Open, setSec1Open] = useState(true);
  const [sec2Open, setSec2Open] = useState(initialImmunityOverrideCount > 0);
  const [sec3Open, setSec3Open] = useState(false);
  const [tagDraft, setTagDraft] = useState("");

  useEffect(() => {
    const key = enemyDetailCacheKey(enemyId, curLevel);
    const st = useCatalogStore.getState();
    if (st.enemyDetails[key] || st.enemyDetailLoading[key] || st.enemyDetailErrors[key]) {
      return;
    }
    void fetchEnemyDetail(enemyId, curLevel).catch((err: unknown) => {
      showToast(`敌人详情加载失败：${err instanceof Error ? err.message : String(err)}`, "err");
    });
  }, [enemyId, curLevel, fetchEnemyDetail, showToast]);

  const appearances = useMemo(() => {
    const list: Array<{
      label: string;
      sub: string;
      ref: ActionSelectionRef;
    }> = [];
    if (!project) return list;
    (project.waves || []).forEach((w, wi) => {
      (w.fragments || []).forEach((f, fi) => {
        (f.actions || []).forEach((a, ai) => {
          if (a.actionType === WAVE_ACTION_TYPE.SPAWN && a.key === enemyId) {
            list.push({
              label: `W${wi + 1}·F${fi + 1} +${a.preDelay}s ×${a.count}`,
              sub: `${a.useExtraRoute ? "支" : "主"}#${a.routeIndex + 1}`,
              ref: { scope: "main", waveIdx: wi, fragIdx: fi, actIdx: ai },
            });
          }
        });
      });
    });
    for (const [bn, br] of Object.entries(project.branches || {})) {
      (br.phases || []).forEach((ph, pi) => {
        (ph.actions || []).forEach((a, ai) => {
          if (a.actionType === WAVE_ACTION_TYPE.SPAWN && a.key === enemyId) {
            list.push({
              label: `分支 ${bn}·P${pi + 1} +${a.preDelay}s ×${a.count}`,
              sub: `支#${a.routeIndex + 1}`,
              ref: { scope: "branch", branchName: bn, phaseIdx: pi, actIdx: ai },
            });
          }
        });
      });
    }
    return list;
  }, [project, enemyId]);

  if (!project) return null;

  const mutateEnemy = (fn: (target: EnemyEntryModel) => void) => {
    mutateProject((draft) => {
      if (!draft.enemies) draft.enemies = [];
      let target = draft.enemies.find((e) => e.id === enemyId);
      if (!target) {
        target = { id: enemyId, level: 0, overrides: {} };
        draft.enemies.push(target);
        if (info?.is_custom && info.manifest_path) {
          if (!draft.custom_manifests) draft.custom_manifests = [];
          if (!draft.custom_manifests.includes(info.manifest_path)) {
            draft.custom_manifests.push(info.manifest_path);
          }
        }
      }
      if (!target.overrides) target.overrides = {};
      fn(target);
    });
  };

  const setNumOv = (key: NumericOverrideKey, raw: string) => {
    mutateEnemy((target) => {
      const o = target.overrides!;
      const trimmed = raw.trim();
      if (trimmed === "") {
        delete o[key];
      } else {
        const parsed = Number(trimmed);
        if (Number.isFinite(parsed)) {
          o[key] = parsed;
        }
      }
    });
  };

  const cycleImmunity = (key: EnemyImmunityKey) => {
    mutateEnemy((target) => {
      const o = target.overrides!;
      const cur = o.immunities?.[key];
      if (cur === undefined) {
        o.immunities = { ...(o.immunities || {}), [key]: true };
      } else if (cur === true) {
        o.immunities = { ...(o.immunities || {}), [key]: false };
      } else if (o.immunities) {
        delete o.immunities[key];
        if (Object.keys(o.immunities).length === 0) {
          delete o.immunities;
        }
      }
    });
  };

  const updateSkillField = (
    prefabKey: string,
    field: "initCooldown" | "cooldown" | "spCost" | "priority",
    raw: string
  ) => {
    mutateEnemy((target) => {
      const o = target.overrides!;
      const list = o.skills ? [...o.skills] : [];
      let item = list.find((s) => s.prefabKey === prefabKey);
      const trimmed = raw.trim();
      if (trimmed === "") {
        if (item) {
          delete item[field];
        }
      } else {
        const parsed = Number(trimmed);
        if (!Number.isFinite(parsed)) return;
        if (!item) {
          item = { prefabKey };
          list.push(item);
        }
        item[field] = parsed;
      }
      const pruned = list.filter((s) => !isSkillOverrideEmpty(s));
      if (pruned.length === 0) delete o.skills;
      else o.skills = pruned;
    });
  };

  const updateSkillBlackboard = (
    prefabKey: string,
    bbKey: string,
    raw: string,
    isStringVal: boolean
  ) => {
    mutateEnemy((target) => {
      const o = target.overrides!;
      const list = o.skills ? [...o.skills] : [];
      let item = list.find((s) => s.prefabKey === prefabKey);
      const trimmed = raw.trim();
      if (trimmed === "") {
        if (item?.blackboard) {
          delete item.blackboard[bbKey];
          if (Object.keys(item.blackboard).length === 0) delete item.blackboard;
        }
      } else {
        const val: number | string = isStringVal ? raw : Number(trimmed);
        if (!isStringVal && !Number.isFinite(val as number)) return;
        if (!item) {
          item = { prefabKey };
          list.push(item);
        }
        if (!item.blackboard) item.blackboard = {};
        item.blackboard[bbKey] = val;
      }
      const pruned = list.filter((s) => !isSkillOverrideEmpty(s));
      if (pruned.length === 0) delete o.skills;
      else o.skills = pruned;
    });
  };

  const resetSkillOverride = (prefabKey: string) => {
    mutateEnemy((target) => {
      const o = target.overrides!;
      if (!o.skills) return;
      const next = o.skills.filter((s) => s.prefabKey !== prefabKey);
      if (next.length === 0) delete o.skills;
      else o.skills = next;
    });
  };

  const updateTalentBb = (bbKey: string, raw: string, isStringVal: boolean) => {
    mutateEnemy((target) => {
      const o = target.overrides!;
      const trimmed = raw.trim();
      if (trimmed === "") {
        if (o.talentBlackboard) {
          delete o.talentBlackboard[bbKey];
          if (Object.keys(o.talentBlackboard).length === 0) delete o.talentBlackboard;
        }
      } else {
        const val: number | string = isStringVal ? raw : Number(trimmed);
        if (!isStringVal && !Number.isFinite(val as number)) return;
        if (!o.talentBlackboard) o.talentBlackboard = {};
        o.talentBlackboard[bbKey] = val;
      }
    });
  };

  const toggleTalentDisabled = (disabled: boolean) => {
    mutateEnemy((target) => {
      const o = target.overrides!;
      if (disabled) {
        if (!o.talentBlackboard) o.talentBlackboard = {};
        o.talentBlackboard.enemy_talent_disabled = 1;
      } else if (o.talentBlackboard) {
        delete o.talentBlackboard.enemy_talent_disabled;
        if (Object.keys(o.talentBlackboard).length === 0) delete o.talentBlackboard;
      }
    });
  };

  const updateSpField = (field: keyof Pick<EnemySpData, "maxSp" | "initSp" | "increment">, raw: string) => {
    mutateEnemy((target) => {
      const o = target.overrides!;
      const trimmed = raw.trim();
      if (trimmed === "") {
        if (o.spData) {
          delete o.spData[field];
          if (Object.keys(o.spData).length === 0) delete o.spData;
        }
      } else {
        const parsed = Number(trimmed);
        if (!Number.isFinite(parsed)) return;
        if (!o.spData) o.spData = {};
        o.spData[field] = parsed;
      }
    });
  };

  const coreStats: Array<{
    k: NumericOverrideKey;
    label: string;
    step: number;
    def: number | undefined;
  }> = [
    { k: "maxHp", label: "生命上限", step: 1, def: detail?.attributes.maxHp ?? info?.maxHp },
    { k: "atk", label: "攻击力", step: 1, def: detail?.attributes.atk ?? info?.atk },
    { k: "def", label: "防御力", step: 1, def: detail?.attributes.def ?? info?.def },
    {
      k: "magicResistance",
      label: "法术抗性",
      step: 1,
      def: detail?.attributes.magicResistance ?? info?.magicResistance,
    },
    { k: "moveSpeed", label: "移动速度", step: 0.1, def: detail?.attributes.moveSpeed ?? info?.moveSpeed },
    {
      k: "baseAttackTime",
      label: "攻击间隔",
      step: 0.1,
      def: detail?.attributes.baseAttackTime ?? info?.baseAttackTime,
    },
    { k: "attackSpeed", label: "攻击速度", step: 1, def: detail?.attributes.attackSpeed },
    { k: "massLevel", label: "重量等级", step: 1, def: detail?.attributes.massLevel ?? info?.massLevel },
    { k: "rangeRadius", label: "攻击半径", step: 0.1, def: detail?.rangeRadius ?? info?.rangeRadius },
    {
      k: "lifePointReduce",
      label: "扣血量",
      step: 1,
      def: detail?.lifePointReduce ?? info?.lifePointReduce,
    },
    { k: "blockVolume", label: "阻挡需求", step: 1, def: detail?.attributes.blockVolume },
    { k: "hpRecoveryPerSec", label: "每秒回血", step: 1, def: detail?.attributes.hpRecoveryPerSec },
    { k: "epResistance", label: "元素抗性", step: 1, def: detail?.attributes.epResistance },
    { k: "epDamageResistance", label: "损伤抗性", step: 1, def: detail?.attributes.epDamageResistance },
    { k: "tauntLevel", label: "嘲讽等级", step: 1, def: detail?.attributes.tauntLevel },
  ];

  const effectiveTags = ov.enemyTags ?? detail?.enemyTags ?? info?.enemy_tags ?? [];
  const tagsOverridden = ov.enemyTags !== undefined && ov.enemyTags !== null;

  const commitAddTags = (raw: string) => {
    const pieces = raw
      .split(/[,，;\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (pieces.length === 0) return;
    const next = Array.from(new Set([...effectiveTags, ...pieces]));
    mutateEnemy((target) => {
      target.overrides!.enemyTags = next;
    });
    setTagDraft("");
  };

  const removeTag = (tag: string) => {
    const next = effectiveTags.filter((t) => t !== tag);
    mutateEnemy((target) => {
      target.overrides!.enemyTags = next;
    });
  };

  const dbNotCount = detail?.notCountInTotal ?? false;
  const effectiveNotCount =
    ov.notCountInTotal !== undefined && ov.notCountInTotal !== null ? ov.notCountInTotal : dbNotCount;
  const notCountOverridden = ov.notCountInTotal !== undefined && ov.notCountInTotal !== null;

  const immunityOverrideCount = Object.keys(ov.immunities || {}).length;
  const hasDetailSection3 = Boolean(
    detail && (detail.skills.length > 0 || detail.talentBlackboard.length > 0 || detail.spData !== null)
  );
  const hasOverrideSection3 = Boolean(
    (ov.skills && ov.skills.length > 0) ||
      (ov.talentBlackboard && Object.keys(ov.talentBlackboard).length > 0) ||
      (ov.spData && Object.keys(ov.spData).length > 0)
  );
  const showSection3 = hasDetailSection3 || hasOverrideSection3;

  const section3OverrideCount =
    (ov.skills?.length || 0) +
    Object.keys(ov.talentBlackboard || {}).length +
    Object.keys(ov.spData || {}).length;

  const levelChoices =
    detail && detail.levels.length > 0
      ? detail.levels
      : Array.from({ length: Math.max(curLevel + 1, detail?.level_count ?? 1) }, (_, i) => i);

  const talentDisabled = Number(ov.talentBlackboard?.enemy_talent_disabled) === 1;
  const dbTalentEntries = (detail?.talentBlackboard || []).filter(
    (b) => b.key !== "enemy_talent_disabled"
  );

  return (
    <div className="p-3 space-y-3 text-xs">
      {/* Header */}
      <div className="flex items-center gap-2.5">
        {info?.icon_url ? (
          <img
            src={info.icon_url}
            alt=""
            className="w-11 h-11 rounded border border-[#2f3d56] object-cover bg-[#0b0f17] shrink-0"
          />
        ) : (
          <div className="w-11 h-11 rounded border border-[#2f3d56] bg-[#0b0f17] flex items-center justify-center text-sm font-semibold text-rose-300 shrink-0">
            {(detail?.name || info?.name || "敌").slice(0, 1)}
          </div>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="font-semibold text-slate-100 truncate">
              {detail?.name || info?.name || enemyId}
            </span>
            {(detail?.is_custom || info?.is_custom) && (
              <span className="px-1 py-0.2 rounded bg-cyan-500/20 text-cyan-300 text-[10px] shrink-0">
                自定义
              </span>
            )}
            {loading && <Loader2 className="w-3 h-3 animate-spin text-sky-400 shrink-0" />}
          </div>
          <div className="text-[11px] text-slate-400 truncate">
            {info?.appellation ? `${info.appellation} · ` : ""}
            {enemyId}
          </div>
        </div>
        {entry ? (
          <button
            type="button"
            onClick={() =>
              mutateProject((draft) => {
                if (draft.enemies?.[idx]) draft.enemies[idx].overrides = {};
              })
            }
            title="清除全部属性覆写"
            className="p-1 text-slate-400 hover:text-amber-300 cursor-pointer shrink-0"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
        ) : (
          <button
            type="button"
            onClick={() => addEnemyToStage(enemyId)}
            className="px-2 py-1 rounded bg-sky-600/85 hover:bg-sky-500 text-white text-[10px] font-medium shrink-0 cursor-pointer"
          >
            加入本关
          </button>
        )}
      </div>

      {!entry && (
        <div className="px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-[10px] text-slate-400">
          图鉴预览 · 拖入底部编排区出怪，直接修改下方任意数值将自动加入本关覆写
        </div>
      )}

      {info?.is_custom && info.manifest_path && (
        <div
          className="px-2 py-1 rounded bg-[#141c2a] border border-cyan-500/30 text-[10px] text-cyan-200 font-mono truncate"
          title={info.manifest_path}
        >
          清单：{info.manifest_path}
        </div>
      )}

      {loadError && (
        <div className="p-2 rounded-lg bg-rose-950/60 border border-rose-500/45 text-rose-200 text-[11px] flex items-start justify-between gap-2">
          <div className="flex items-start gap-1.5 min-w-0">
            <AlertCircle className="w-3.5 h-3.5 text-rose-400 shrink-0 mt-0.5" />
            <span className="break-words">详情接口失败：{loadError}</span>
          </div>
          <button
            type="button"
            onClick={() =>
              void fetchEnemyDetail(enemyId, curLevel, true).catch((err: unknown) => {
                showToast(`敌人详情重试失败：${err instanceof Error ? err.message : String(err)}`, "err");
              })
            }
            className="px-1.5 py-0.5 rounded bg-rose-800/70 hover:bg-rose-700 text-rose-50 text-[10px] shrink-0 inline-flex items-center gap-1 cursor-pointer"
          >
            <RefreshCw className="w-2.5 h-2.5" />
            重试
          </button>
        </div>
      )}

      {info?.description && (
        <div className="text-[11px] text-slate-400 leading-relaxed">{info.description}</div>
      )}

      {/* Section 1 — 等级与核心面板 */}
      <section className="rounded-lg border border-[#243044] bg-[#131b29] overflow-hidden">
        <button
          type="button"
          onClick={() => setSec1Open((v) => !v)}
          className="w-full px-2.5 py-1.5 bg-[#162032] hover:bg-[#1a263b] flex items-center justify-between gap-2 text-left cursor-pointer"
        >
          <span className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-200">
            {sec1Open ? <ChevronDown className="w-3.5 h-3.5 text-slate-400" /> : <ChevronRight className="w-3.5 h-3.5 text-slate-400" />}
            等级与核心面板
          </span>
          <span className="text-[10px] font-mono text-sky-300">Lv{curLevel}</span>
        </button>

        {sec1Open && (
          <div className="p-2.5 space-y-2.5 border-t border-[#223047]">
            {/* Level Selector */}
            {(levelChoices.length > 1 || curLevel > 0) && (
              <div className="flex items-center justify-between gap-2">
                <label className="text-[11px] text-slate-400 shrink-0">敌人等级 (level)</label>
                <select
                  value={curLevel}
                  onChange={(e) => {
                    const nextLvl = Math.max(0, Number(e.target.value));
                    mutateEnemy((target) => {
                      target.level = nextLvl;
                    });
                  }}
                  className="w-28 px-2 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200 text-[11px]"
                >
                  {levelChoices.map((lvl) => (
                    <option key={lvl} value={lvl}>
                      Lv{lvl}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Full Core Stat Grid */}
            <div className="grid grid-cols-2 gap-1.5">
              {coreStats.map((f) => {
                const val = ov[f.k];
                const isOverridden = val !== undefined && val !== null;
                return (
                  <div key={f.k}>
                    <label className="text-[10px] text-slate-400 flex items-center justify-between">
                      <span>{f.label}</span>
                      {isOverridden && <span className="text-[9px] text-amber-300">覆写</span>}
                    </label>
                    <input
                      type="number"
                      step={f.step}
                      placeholder={f.def !== undefined ? `默认 ${f.def}` : "默认"}
                      value={val ?? ""}
                      onChange={(e) => setNumOv(f.k, e.target.value)}
                      className={`w-full mt-0.5 px-1.5 py-1 rounded bg-[#0e141f] border text-[11px] text-slate-200 placeholder:text-slate-500 ${
                        isOverridden ? "border-amber-500/60" : "border-[#243044]"
                      }`}
                    />
                  </div>
                );
              })}
            </div>

            {/* Compact selects: levelType / motion / applyWay */}
            <div className="grid grid-cols-3 gap-1.5 pt-1 border-t border-[#1f2b3f]">
              <div>
                <label className="text-[10px] text-slate-400 block">敌方层级</label>
                <select
                  value={ov.levelType ?? ""}
                  onChange={(e) => {
                    const v = e.target.value as EnemyLevelType | "";
                    mutateEnemy((target) => {
                      if (!v) delete target.overrides!.levelType;
                      else target.overrides!.levelType = v;
                    });
                  }}
                  className={`w-full mt-0.5 px-1 py-0.5 rounded bg-[#0e141f] border text-[10px] text-slate-200 ${
                    ov.levelType ? "border-amber-500/60" : "border-[#243044]"
                  }`}
                >
                  <option value="">
                    默认 ({detail ? LEVEL_TYPE_LABEL[detail.levelType] : "DB"})
                  </option>
                  <option value="NORMAL">普通</option>
                  <option value="ELITE">精英</option>
                  <option value="BOSS">领袖</option>
                </select>
              </div>

              <div>
                <label className="text-[10px] text-slate-400 block">行动模式</label>
                <select
                  value={ov.motion ?? ""}
                  onChange={(e) => {
                    const v = e.target.value as EnemyMotionType | "";
                    mutateEnemy((target) => {
                      if (!v) delete target.overrides!.motion;
                      else target.overrides!.motion = v;
                    });
                  }}
                  className={`w-full mt-0.5 px-1 py-0.5 rounded bg-[#0e141f] border text-[10px] text-slate-200 ${
                    ov.motion ? "border-amber-500/60" : "border-[#243044]"
                  }`}
                >
                  <option value="">
                    默认 ({detail ? (detail.motion === "FLY" ? "飞行" : "地面") : "DB"})
                  </option>
                  <option value="WALK">地面</option>
                  <option value="FLY">飞行</option>
                </select>
              </div>

              <div>
                <label className="text-[10px] text-slate-400 block">攻击方式</label>
                <select
                  value={ov.applyWay ?? ""}
                  onChange={(e) => {
                    const v = e.target.value as EnemyApplyWay | "";
                    mutateEnemy((target) => {
                      if (!v) delete target.overrides!.applyWay;
                      else target.overrides!.applyWay = v;
                    });
                  }}
                  className={`w-full mt-0.5 px-1 py-0.5 rounded bg-[#0e141f] border text-[10px] text-slate-200 ${
                    ov.applyWay ? "border-amber-500/60" : "border-[#243044]"
                  }`}
                >
                  <option value="">
                    默认 ({detail ? ENEMY_APPLY_WAY_LABELS[detail.applyWay] : "DB"})
                  </option>
                  <option value="NONE">无攻击</option>
                  <option value="MELEE">近战</option>
                  <option value="RANGED">远程</option>
                  <option value="ALL">近战与远程</option>
                </select>
              </div>
            </div>

            {/* notCountInTotal toggle */}
            <label className="flex items-center justify-between gap-2 text-[11px] text-slate-300 cursor-pointer">
              <span className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={effectiveNotCount}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    mutateEnemy((target) => {
                      if (detail && checked === detail.notCountInTotal) {
                        delete target.overrides!.notCountInTotal;
                      } else {
                        target.overrides!.notCountInTotal = checked;
                      }
                    });
                  }}
                  className="accent-sky-400"
                />
                <span>不计入击杀总数 (notCountInTotal)</span>
              </span>
              {notCountOverridden && <span className="text-[9px] text-amber-300">覆写</span>}
            </label>

            {/* enemyTags chip editor */}
            <div className="space-y-1 pt-1 border-t border-[#1f2b3f]">
              <div className="flex items-center justify-between text-[10px]">
                <span className="text-slate-400">
                  敌人标签 (enemyTags)
                  {tagsOverridden && <span className="ml-1 text-amber-300">· 已覆写</span>}
                </span>
                {tagsOverridden && (
                  <button
                    type="button"
                    onClick={() =>
                      mutateEnemy((target) => {
                        delete target.overrides!.enemyTags;
                      })
                    }
                    className="text-sky-400 hover:text-sky-300 cursor-pointer"
                  >
                    恢复默认
                  </button>
                )}
              </div>
              {effectiveTags.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {effectiveTags.map((tag) => (
                    <span
                      key={tag}
                      className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded border text-[10px] ${
                        tagsOverridden
                          ? "bg-amber-500/15 border-amber-500/40 text-amber-200"
                          : "bg-[#0e141f] border-[#26354d] text-slate-300"
                      }`}
                    >
                      <span>{tag}</span>
                      <button
                        type="button"
                        onClick={() => removeTag(tag)}
                        className="text-slate-400 hover:text-rose-300 cursor-pointer"
                      >
                        <X className="w-2.5 h-2.5" />
                      </button>
                    </span>
                  ))}
                </div>
              )}
              <input
                value={tagDraft}
                onChange={(e) => setTagDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === ",") {
                    e.preventDefault();
                    commitAddTags(tagDraft);
                  }
                }}
                onBlur={() => {
                  if (tagDraft.trim()) commitAddTags(tagDraft);
                }}
                placeholder="输入标签后回车（逗号分隔）…"
                className="w-full px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[10px] text-slate-200 placeholder:text-slate-500"
              />
            </div>
          </div>
        )}
      </section>

      {/* Section 2 — 异常免疫覆写 */}
      <section className="rounded-lg border border-[#243044] bg-[#131b29] overflow-hidden">
        <button
          type="button"
          onClick={() => setSec2Open((v) => !v)}
          className="w-full px-2.5 py-1.5 bg-[#162032] hover:bg-[#1a263b] flex items-center justify-between gap-2 text-left cursor-pointer"
        >
          <span className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-200">
            {sec2Open ? <ChevronDown className="w-3.5 h-3.5 text-slate-400" /> : <ChevronRight className="w-3.5 h-3.5 text-slate-400" />}
            异常免疫覆写
          </span>
          {immunityOverrideCount > 0 ? (
            <span className="px-1.5 py-0.2 rounded bg-amber-500/20 text-amber-300 text-[10px]">
              已覆写 {immunityOverrideCount}
            </span>
          ) : (
            <span className="text-[10px] text-slate-500">全部默认</span>
          )}
        </button>

        {sec2Open && (
          <div className="p-2.5 space-y-2 border-t border-[#223047]">
            <div className="text-[10px] text-slate-500">
              点击切换：默认（圆点示 DB 基准）→ 强制免疫 → 强制取消免疫
            </div>
            <div className="grid grid-cols-3 gap-1">
              {ENEMY_IMMUNITY_OPTIONS.map(({ key, label }) => {
                const state = ov.immunities?.[key];
                const dbVal = detail?.immunities?.[key];
                const stateLabel =
                  state === true ? "强制免疫" : state === false ? "取消免疫" : "默认";
                const dbText = dbVal === undefined ? "未知" : dbVal ? "免疫" : "不免疫";
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => cycleImmunity(key)}
                    title={`${label} (${key}) · 当前：${stateLabel} · DB基准：${dbText}`}
                    className={`px-1.5 py-1 rounded border text-[10px] flex items-center justify-between gap-1 cursor-pointer transition-colors ${
                      state === true
                        ? "bg-emerald-500/20 border-emerald-400/70 text-emerald-200 font-medium"
                        : state === false
                        ? "bg-rose-500/20 border-rose-400/70 text-rose-200 line-through"
                        : "bg-[#0e141f] border-[#243044] text-slate-300 hover:border-slate-500"
                    }`}
                  >
                    <span className="truncate">{label}</span>
                    {state === true ? (
                      <span className="text-[9px] text-emerald-300 shrink-0">✓</span>
                    ) : state === false ? (
                      <span className="text-[9px] text-rose-300 shrink-0">✕</span>
                    ) : (
                      <span
                        className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                          dbVal === true
                            ? "bg-emerald-400/80"
                            : dbVal === false
                            ? "bg-slate-600"
                            : "bg-slate-700"
                        }`}
                      />
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </section>

      {/* Section 3 — 技能与天赋参数 */}
      {showSection3 && (
        <section className="rounded-lg border border-[#243044] bg-[#131b29] overflow-hidden">
          <button
            type="button"
            onClick={() => setSec3Open((v) => !v)}
            className="w-full px-2.5 py-1.5 bg-[#162032] hover:bg-[#1a263b] flex items-center justify-between gap-2 text-left cursor-pointer"
          >
            <span className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-200">
              {sec3Open ? <ChevronDown className="w-3.5 h-3.5 text-slate-400" /> : <ChevronRight className="w-3.5 h-3.5 text-slate-400" />}
              技能与天赋参数
            </span>
            {section3OverrideCount > 0 ? (
              <span className="px-1.5 py-0.2 rounded bg-amber-500/20 text-amber-300 text-[10px]">
                已覆写 {section3OverrideCount}
              </span>
            ) : (
              <span className="text-[10px] text-slate-500">
                {detail ? `${detail.skills.length} 技能` : "默认"}
              </span>
            )}
          </button>

          {sec3Open && (
            <div className="p-2.5 space-y-3 border-t border-[#223047]">
              {/* spData */}
              {(detail?.spData !== null && detail?.spData !== undefined) ||
              (ov.spData && Object.keys(ov.spData).length > 0) ? (
                <div className="space-y-1.5">
                  <div className="text-[10px] font-semibold text-sky-300">技力配置 (spData)</div>
                  <div className="grid grid-cols-3 gap-1.5">
                    {(
                      [
                        { k: "maxSp", label: "最大技力", step: 1, def: detail?.spData?.maxSp },
                        { k: "initSp", label: "初始技力", step: 1, def: detail?.spData?.initSp },
                        { k: "increment", label: "回复/s", step: 0.1, def: detail?.spData?.increment },
                      ] as const
                    ).map((sp) => {
                      const val = ov.spData?.[sp.k];
                      return (
                        <div key={sp.k}>
                          <label className="text-[10px] text-slate-400 block">{sp.label}</label>
                          <input
                            type="number"
                            step={sp.step}
                            placeholder={sp.def !== undefined ? `${sp.def}` : "默认"}
                            value={val ?? ""}
                            onChange={(e) => updateSpField(sp.k, e.target.value)}
                            className={`w-full mt-0.5 px-1.5 py-0.5 rounded bg-[#0e141f] border text-[11px] text-slate-200 ${
                              val !== undefined ? "border-amber-500/60" : "border-[#243044]"
                            }`}
                          />
                        </div>
                      );
                    })}
                  </div>
                </div>
              ) : null}

              {/* talentBlackboard + 1-click enemy_talent_disabled */}
              <div className="space-y-1.5">
                <div className="text-[10px] font-semibold text-purple-300">天赋黑板 (talentBlackboard)</div>
                <label className="flex items-center gap-1.5 p-1.5 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={talentDisabled}
                    onChange={(e) => toggleTalentDisabled(e.target.checked)}
                    className="accent-rose-400"
                  />
                  <span>禁用敌方天赋 (enemy_talent_disabled)</span>
                </label>

                {dbTalentEntries.length > 0 && (
                  <div className="space-y-1">
                    {dbTalentEntries.map((bb) => {
                      const isStr = bb.valueStr !== null && bb.valueStr !== undefined;
                      const ovVal = ov.talentBlackboard?.[bb.key];
                      return (
                        <div key={bb.key} className="flex items-center gap-1.5">
                          <span
                            title={bb.key}
                            className="text-[10px] font-mono text-slate-300 truncate w-28 shrink-0"
                          >
                            {bb.key}
                          </span>
                          <input
                            type={isStr ? "text" : "number"}
                            step="any"
                            placeholder={isStr ? String(bb.valueStr) : String(bb.value)}
                            value={ovVal ?? ""}
                            onChange={(e) => updateTalentBb(bb.key, e.target.value, isStr)}
                            className={`flex-1 min-w-0 px-1.5 py-0.5 rounded bg-[#0e141f] border text-[11px] text-slate-200 placeholder:text-slate-500 ${
                              ovVal !== undefined ? "border-amber-500/60" : "border-[#243044]"
                            }`}
                          />
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Per-skill mini-cards keyed strictly by existing DB prefabKey */}
              {detail && detail.skills.length > 0 && (
                <div className="space-y-2">
                  <div className="text-[10px] font-semibold text-amber-300">
                    技能覆写（{detail.skills.length}）
                  </div>
                  {detail.skills.map((sk) => {
                    const skOv = ov.skills?.find((s) => s.prefabKey === sk.prefabKey);
                    return (
                      <div
                        key={sk.prefabKey}
                        className={`p-2 rounded bg-[#0e141f] border space-y-2 ${
                          skOv ? "border-amber-500/45" : "border-[#233046]"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span
                            className="text-[10px] font-mono font-semibold text-slate-200 truncate"
                            title={sk.prefabKey}
                          >
                            {sk.prefabKey}
                          </span>
                          {skOv && (
                            <button
                              type="button"
                              onClick={() => resetSkillOverride(sk.prefabKey)}
                              className="text-[10px] text-slate-400 hover:text-amber-300 cursor-pointer shrink-0"
                              title="还原该技能默认参数"
                            >
                              还原
                            </button>
                          )}
                        </div>

                        <div className="grid grid-cols-2 gap-1.5">
                          {(
                            [
                              { k: "initCooldown", label: "初动冷却", step: 0.5, def: sk.initCooldown },
                              { k: "cooldown", label: "冷却时间", step: 0.5, def: sk.cooldown },
                              { k: "spCost", label: "技力消耗", step: 1, def: sk.spCost },
                              { k: "priority", label: "优先级", step: 1, def: sk.priority },
                            ] as const
                          ).map((f) => {
                            const val = skOv?.[f.k];
                            return (
                              <div key={f.k}>
                                <label className="text-[9px] text-slate-400 block">{f.label}</label>
                                <input
                                  type="number"
                                  step={f.step}
                                  placeholder={`${f.def}`}
                                  value={val ?? ""}
                                  onChange={(e) => updateSkillField(sk.prefabKey, f.k, e.target.value)}
                                  className={`w-full mt-0.5 px-1.5 py-0.5 rounded bg-[#141c2a] border text-[10px] text-slate-200 placeholder:text-slate-500 ${
                                    val !== undefined ? "border-amber-500/60" : "border-[#243044]"
                                  }`}
                                />
                              </div>
                            );
                          })}
                        </div>

                        {sk.blackboard.length > 0 && (
                          <div className="space-y-1 pt-1 border-t border-[#1e2a3f]">
                            <div className="text-[9px] text-slate-500">技能黑板参数</div>
                            {sk.blackboard.map((bb) => {
                              const isStr = bb.valueStr !== null && bb.valueStr !== undefined;
                              const ovVal = skOv?.blackboard?.[bb.key];
                              return (
                                <div key={bb.key} className="flex items-center gap-1.5">
                                  <span
                                    title={bb.key}
                                    className="text-[10px] font-mono text-slate-400 truncate w-24 shrink-0"
                                  >
                                    {bb.key}
                                  </span>
                                  <input
                                    type={isStr ? "text" : "number"}
                                    step="any"
                                    placeholder={isStr ? String(bb.valueStr) : String(bb.value)}
                                    value={ovVal ?? ""}
                                    onChange={(e) =>
                                      updateSkillBlackboard(sk.prefabKey, bb.key, e.target.value, isStr)
                                    }
                                    className={`flex-1 min-w-0 px-1.5 py-0.5 rounded bg-[#141c2a] border text-[10px] text-slate-200 placeholder:text-slate-500 ${
                                      ovVal !== undefined ? "border-amber-500/60" : "border-[#243044]"
                                    }`}
                                  />
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {/* Compact Stage Appearances (read-only jump list) */}
      {appearances.length > 0 && (
        <section className="rounded-lg border border-[#243044] bg-[#131b29] p-2.5 space-y-1.5">
          <div className="text-[11px] font-semibold text-slate-300">
            本关登场记录（{appearances.length}）
          </div>
          <div className="space-y-1 max-h-36 overflow-y-auto">
            {appearances.map((ap, i) => (
              <button
                key={i}
                type="button"
                onClick={() => {
                  setDeckScope(ap.ref.scope === "branch" ? "branches" : "main");
                  setBottomOpen(true);
                  setSelection({ kind: "action", ref: ap.ref });
                }}
                className="w-full px-2 py-1 rounded bg-[#0e141f] hover:bg-[#182336] border border-[#223047] flex items-center justify-between text-[10px] text-slate-200 cursor-pointer"
              >
                <span className="truncate font-mono">{ap.label}</span>
                <span className="text-sky-300 shrink-0 ml-2">{ap.sub}</span>
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
};

export const EnemyInspector: React.FC<{ enemyId: string }> = ({ enemyId }) => {
  return <EnemyInspectorInner key={enemyId} enemyId={enemyId} />;
};
