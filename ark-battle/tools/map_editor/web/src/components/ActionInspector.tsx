import React, { useMemo, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Crosshair,
  ExternalLink,
  PenTool,
  Trash2,
} from "lucide-react";
import { collectHiddenGroups } from "../engine/affixes";
import {
  WAVE_ACTION_ADVANCED_OPTIONS,
  WAVE_ACTION_FIRST_CLASS_OPTIONS,
  getWaveActionTypeLabel,
  isPassthroughActionType,
} from "../engine/labels";
import { useCatalogStore } from "../store/catalogStore";
import { useProjectStore } from "../store/projectStore";
import {
  useWorkspaceStore,
  type ActionSelectionRef,
} from "../store/workspaceStore";
import { WAVE_ACTION_TYPE, type WaveActionModel } from "../types/project";

export const ActionInspector: React.FC<{ refTarget: ActionSelectionRef }> = ({ refTarget }) => {
  const project = useProjectStore((s) => s.project);
  const enemiesCatalog = useCatalogStore((s) => s.enemiesCatalog);
  const trapsCatalog = useCatalogStore((s) => s.trapsCatalog);

  const updateWaveAction = useProjectStore((s) => s.updateWaveAction);
  const deleteWaveAction = useProjectStore((s) => s.deleteWaveAction);
  const updateBranchAction = useProjectStore((s) => s.updateBranchAction);
  const deleteBranchAction = useProjectStore((s) => s.deleteBranchAction);
  const addEnemyToStage = useProjectStore((s) => s.addEnemyToStage);

  const pickingRouteFor = useWorkspaceStore((s) => s.pickingRouteFor);
  const setPickingRouteFor = useWorkspaceStore((s) => s.setPickingRouteFor);
  const startRouteDrawing = useWorkspaceStore((s) => s.startRouteDrawing);
  const setActiveRoute = useWorkspaceStore((s) => s.setActiveRoute);
  const setSelection = useWorkspaceStore((s) => s.setSelection);
  const setHoveredRoute = useWorkspaceStore((s) => s.setHoveredRoute);
  const setHoveredTrapAlias = useWorkspaceStore((s) => s.setHoveredTrapAlias);

  const action: WaveActionModel | undefined =
    refTarget.scope === "main"
      ? project?.waves?.[refTarget.waveIdx]?.fragments?.[refTarget.fragIdx]?.actions?.[refTarget.actIdx]
      : project?.branches?.[refTarget.branchName]?.phases?.[refTarget.phaseIdx]?.actions?.[refTarget.actIdx];

  const hasAdvancedSet = Boolean(
    action &&
      (action.dontBlockWave ||
        action.blockFragment ||
        action.notCountInTotal ||
        action.isUnharmfulAndAlwaysCountAsKilled ||
        action.forceBlockWaveInBranch ||
        (action.hiddenGroup && action.hiddenGroup.trim()))
  );
  const [advOpen, setAdvOpen] = useState(hasAdvancedSet);

  const enemyMap = useMemo(() => {
    const m = new Map<string, (typeof enemiesCatalog)[number]>();
    for (const e of enemiesCatalog) m.set(e.id, e);
    return m;
  }, [enemiesCatalog]);

  const trapMap = useMemo(() => {
    const m = new Map<string, (typeof trapsCatalog)[number]>();
    for (const t of trapsCatalog) m.set(t.trap_id, t);
    return m;
  }, [trapsCatalog]);

  const enemyOptions = useMemo(() => {
    const seen = new Set<string>();
    const out: Array<{ id: string; label: string }> = [];
    for (const en of project?.enemies || []) {
      if (seen.has(en.id)) continue;
      seen.add(en.id);
      const info = enemyMap.get(en.id);
      out.push({ id: en.id, label: info?.name || en.id });
    }
    if (action?.key && !seen.has(action.key)) {
      const info = enemyMap.get(action.key);
      if (info) {
        seen.add(action.key);
        out.push({ id: action.key, label: info.name });
      }
    }
    for (const ce of enemiesCatalog) {
      if (!ce.is_custom || seen.has(ce.id)) continue;
      seen.add(ce.id);
      out.push({ id: ce.id, label: `[自定义] ${ce.name}` });
    }
    return out;
  }, [project?.enemies, enemiesCatalog, enemyMap, action?.key]);

  const trapAliasOptions = useMemo(() => {
    const out: Array<{ alias: string; label: string }> = [];
    const seen = new Set<string>();
    for (const tr of project?.traps || []) {
      const alias = (tr.alias || "").trim();
      if (!alias || seen.has(alias)) continue;
      seen.add(alias);
      const info = trapMap.get(tr.trap_id);
      out.push({
        alias,
        label: `${alias} · ${info?.name || tr.trap_id} (${tr.row},${tr.col})`,
      });
    }
    return out;
  }, [project?.traps, trapMap]);

  const hiddenGroupOptions = useMemo(() => {
    const set = new Set<string>(collectHiddenGroups(project?.affixes));
    for (const w of project?.waves || []) {
      for (const f of w.fragments || []) {
        for (const a of f.actions || []) {
          if (a.hiddenGroup && a.hiddenGroup.trim()) set.add(a.hiddenGroup.trim());
        }
      }
    }
    for (const br of Object.values(project?.branches || {})) {
      for (const ph of br.phases || []) {
        for (const a of ph.actions || []) {
          if (a.hiddenGroup && a.hiddenGroup.trim()) set.add(a.hiddenGroup.trim());
        }
      }
    }
    return Array.from(set).sort();
  }, [project?.affixes, project?.waves, project?.branches]);

  if (!project || !action) {
    return <div className="p-4 text-xs text-slate-500">选中的动作已不存在。</div>;
  }

  const isBranch = refTarget.scope === "branch";
  const aType = action.actionType ?? WAVE_ACTION_TYPE.SPAWN;
  const isPassthrough = isPassthroughActionType(aType);
  const isSpawn = aType === WAVE_ACTION_TYPE.SPAWN;
  const isPreviewCursor = aType === WAVE_ACTION_TYPE.PREVIEW_CURSOR;
  const isRouteAction = isSpawn || isPreviewCursor;
  const isDisplayEnemy = aType === WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO;
  const isPredefined =
    aType === WAVE_ACTION_TYPE.ACTIVATE_PREDEFINED ||
    aType === WAVE_ACTION_TYPE.TRIGGER_PREDEFINED ||
    aType === WAVE_ACTION_TYPE.WITHDRAW_PREDEFINED;
  const isBgmOrEvent = aType === WAVE_ACTION_TYPE.PLAY_BGM || aType === WAVE_ACTION_TYPE.BATTLE_EVENTS;

  const useExtra = isBranch ? true : Boolean(action.useExtraRoute);
  const routePool = useExtra ? project.extra_routes || [] : project.routes || [];
  const enemyInfo = enemyMap.get(action.key);

  const isPickingThis =
    pickingRouteFor !== null &&
    pickingRouteFor.scope === refTarget.scope &&
    pickingRouteFor.actIdx === refTarget.actIdx &&
    (refTarget.scope === "main"
      ? pickingRouteFor.scope === "main" &&
        pickingRouteFor.waveIdx === refTarget.waveIdx &&
        pickingRouteFor.fragIdx === refTarget.fragIdx
      : pickingRouteFor.scope === "branch" &&
        pickingRouteFor.branchName === refTarget.branchName &&
        pickingRouteFor.phaseIdx === refTarget.phaseIdx);

  const patch = (p: Partial<WaveActionModel>) => {
    if (refTarget.scope === "main") {
      updateWaveAction(refTarget.waveIdx, refTarget.fragIdx, refTarget.actIdx, p);
    } else {
      updateBranchAction(refTarget.branchName, refTarget.phaseIdx, refTarget.actIdx, p);
    }
  };

  const handleDelete = () => {
    if (refTarget.scope === "main") {
      deleteWaveAction(refTarget.waveIdx, refTarget.fragIdx, refTarget.actIdx);
    } else {
      deleteBranchAction(refTarget.branchName, refTarget.phaseIdx, refTarget.actIdx);
    }
    setSelection(null);
  };

  const contextLabel =
    refTarget.scope === "main"
      ? `W${refTarget.waveIdx + 1} · 片段${refTarget.fragIdx + 1} · #${refTarget.actIdx + 1}`
      : `分支 ${refTarget.branchName} · 阶段${refTarget.phaseIdx + 1} · #${refTarget.actIdx + 1}`;

  const datalistId = `act-hg-${refTarget.scope}-${refTarget.actIdx}`;

  return (
    <div className="p-3 space-y-3 text-xs">
      {/* Header */}
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="text-[11px] font-semibold text-sky-300 truncate">{contextLabel}</div>
          <div className="text-[10px] text-slate-400 mt-0.5">{getWaveActionTypeLabel(aType)}</div>
        </div>
        <button
          type="button"
          onClick={handleDelete}
          title="删除此动作"
          className="p-1 rounded text-slate-500 hover:text-rose-400 hover:bg-rose-500/10 cursor-pointer shrink-0"
        >
          <Trash2 className="w-3.5 h-3.5" />
        </button>
      </div>

      {/* Action Type Switcher (only for editable action types) */}
      {isPassthrough ? (
        <div className="px-2 py-1.5 rounded bg-[#141c2a] border border-[#243044] text-[11px] text-slate-300">
          原版事件透传：{getWaveActionTypeLabel(aType)}
          {action.key && <div className="mt-1 font-mono text-[10px] text-slate-400 break-all">{action.key}</div>}
        </div>
      ) : (
        <div>
          <label className="text-[10px] text-slate-400 block mb-0.5">动作类型</label>
          <select
            value={aType}
            onChange={(e) => {
              const nextType = Number(e.target.value);
              const p: Partial<WaveActionModel> = { actionType: nextType };
              if (nextType === WAVE_ACTION_TYPE.SPAWN) {
                p.count = Math.max(1, action.count || 1);
                p.interval = action.interval || 1.0;
                p.autoPreviewRoute = true;
                if (!action.key || !enemyMap.has(action.key)) {
                  p.key = project.enemies?.[0]?.id || enemiesCatalog[0]?.id || "";
                }
              } else if (nextType === WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO) {
                if (!action.key || !enemyMap.has(action.key)) {
                  p.key = project.enemies?.[0]?.id || enemiesCatalog[0]?.id || "";
                }
              } else if (
                nextType === WAVE_ACTION_TYPE.ACTIVATE_PREDEFINED ||
                nextType === WAVE_ACTION_TYPE.TRIGGER_PREDEFINED ||
                nextType === WAVE_ACTION_TYPE.WITHDRAW_PREDEFINED
              ) {
                p.key = trapAliasOptions[0]?.alias || "";
              }
              patch(p);
            }}
            className="w-full px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-200 text-xs"
          >
            {WAVE_ACTION_FIRST_CLASS_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
            {WAVE_ACTION_ADVANCED_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
      )}

      {/* Enemy selector for SPAWN & DISPLAY_ENEMY_INFO */}
      {(isSpawn || isDisplayEnemy) && (
        <div className="space-y-1">
          <div className="flex items-center justify-between">
            <label className="text-[10px] text-slate-400">目标敌人</label>
            {action.key && (
              <button
                type="button"
                onClick={() => setSelection({ kind: "enemy", id: action.key })}
                className="inline-flex items-center gap-0.5 text-[10px] text-sky-400 hover:text-sky-300 cursor-pointer"
              >
                查看属性
                <ExternalLink className="w-2.5 h-2.5" />
              </button>
            )}
          </div>
          <select
            value={action.key}
            onChange={(e) => {
              const id = e.target.value;
              addEnemyToStage(id);
              patch({ key: id });
            }}
            className="w-full px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-200 text-xs"
          >
            {action.key && !enemyOptions.some((o) => o.id === action.key) && (
              <option value={action.key}>{action.key}</option>
            )}
            {enemyOptions.map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
      )}

      {/* Route binding for SPAWN & PREVIEW_CURSOR */}
      {isRouteAction && (
        <div className="p-2 rounded-lg bg-[#141c2a] border border-[#232f42] space-y-2">
          <div className="flex items-center justify-between gap-1">
            <span className="text-[11px] font-medium text-slate-300">绑定路线</span>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => setPickingRouteFor(isPickingThis ? null : refTarget)}
                className={`px-1.5 py-0.5 rounded text-[10px] inline-flex items-center gap-1 cursor-pointer transition-colors ${
                  isPickingThis
                    ? "bg-amber-500 text-slate-950 font-medium"
                    : "bg-[#1a2436] hover:bg-[#23324d] text-slate-200"
                }`}
              >
                <Crosshair className="w-3 h-3" />
                {isPickingThis ? "取消点图" : "点图选路"}
              </button>
              <button
                type="button"
                onClick={() =>
                  startRouteDrawing({
                    isExtra: useExtra,
                    motionMode: enemyInfo?.motion === "FLY" ? 1 : 0,
                    bindToAction: refTarget,
                  })
                }
                className="px-1.5 py-0.5 rounded bg-sky-600/85 hover:bg-sky-500 text-white text-[10px] inline-flex items-center gap-1 cursor-pointer"
              >
                <PenTool className="w-3 h-3" />
                现画新路
              </button>
            </div>
          </div>

          <div
            className="flex items-center gap-1.5"
            onMouseEnter={() => setHoveredRoute({ isExtra: useExtra, index: action.routeIndex })}
            onMouseLeave={() => setHoveredRoute(null)}
          >
            <select
              value={action.routeIndex}
              onChange={(e) => {
                const nextIdx = Number(e.target.value);
                patch({ routeIndex: nextIdx });
                setActiveRoute(useExtra, nextIdx, false);
              }}
              className="flex-1 min-w-0 px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-200 text-xs"
            >
              {routePool.map((rt, idx) =>
                rt ? (
                  <option key={idx} value={idx}>
                    {useExtra ? `支#${idx + 1}` : `主#${idx + 1}`} ({rt.startPosition.row},{rt.startPosition.col})→(
                    {rt.endPosition.row},{rt.endPosition.col}) {rt.motionMode === 1 ? "飞" : "地"}
                  </option>
                ) : null
              )}
            </select>
            <button
              type="button"
              onClick={() => setActiveRoute(useExtra, action.routeIndex, true)}
              title="查看该路线详情"
              className="px-1.5 py-1 rounded bg-[#182234] hover:bg-[#22314a] text-slate-300 text-[10px] shrink-0 cursor-pointer"
            >
              路线
            </button>
          </div>

          {!isBranch && ((project.extra_routes || []).length > 0 || action.useExtraRoute) && (
            <label className="flex items-center gap-1.5 text-[10px] text-slate-400 cursor-pointer">
              <input
                type="checkbox"
                checked={Boolean(action.useExtraRoute)}
                onChange={(e) => patch({ useExtraRoute: e.target.checked, routeIndex: 0 })}
                className="accent-purple-400"
              />
              <span>改用分支路线池 (extra_routes)</span>
            </label>
          )}
        </div>
      )}

      {/* Predefined trap alias */}
      {isPredefined && (
        <div
          className="space-y-1.5"
          onMouseEnter={() => {
            if (action.key) setHoveredTrapAlias(action.key);
          }}
          onMouseLeave={() => setHoveredTrapAlias(null)}
        >
          <label className="text-[10px] text-slate-400 block">目标装置别名 (alias)</label>
          {trapAliasOptions.length > 0 && (
            <select
              value={trapAliasOptions.some((o) => o.alias === action.key) ? action.key : ""}
              onChange={(e) => {
                if (e.target.value) patch({ key: e.target.value });
              }}
              className="w-full px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-200 text-xs"
            >
              <option value="">选择地图中已命名的装置…</option>
              {trapAliasOptions.map((o) => (
                <option key={o.alias} value={o.alias}>
                  {o.label}
                </option>
              ))}
            </select>
          )}
          <input
            value={action.key}
            onChange={(e) => patch({ key: e.target.value })}
            placeholder="输入装置 alias"
            className="w-full px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-200 text-xs font-mono"
          />
        </div>
      )}

      {/* BGM / Battle Events key */}
      {isBgmOrEvent && (
        <div className="space-y-1">
          <label className="text-[10px] text-slate-400 block">
            {aType === WAVE_ACTION_TYPE.PLAY_BGM ? "BGM 键名" : "关卡事件键名"}
          </label>
          <input
            value={action.key}
            onChange={(e) => patch({ key: e.target.value })}
            placeholder={aType === WAVE_ACTION_TYPE.PLAY_BGM ? "例如 m_bat_act16side_01" : "事件 key"}
            className="w-full px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-200 text-xs font-mono"
          />
        </div>
      )}

      {/* Timing & Count */}
      <div className={`grid gap-2 ${isSpawn ? "grid-cols-3" : "grid-cols-1"}`}>
        <div>
          <label className="text-[10px] text-slate-400 block">延迟 (s)</label>
          <input
            type="number"
            step={0.5}
            min={0}
            value={action.preDelay}
            onChange={(e) => patch({ preDelay: Math.max(0, Number(e.target.value)) })}
            className="w-full mt-0.5 px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-200 font-mono"
          />
        </div>
        {isSpawn && (
          <>
            <div>
              <label className="text-[10px] text-slate-400 block">数量</label>
              <input
                type="number"
                step={1}
                min={1}
                value={action.count}
                onChange={(e) => patch({ count: Math.max(1, Math.round(Number(e.target.value))) })}
                className="w-full mt-0.5 px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-200 font-mono"
              />
            </div>
            <div>
              <label className="text-[10px] text-slate-400 block">间隔 (s)</label>
              <input
                type="number"
                step={0.5}
                min={0}
                value={action.interval}
                onChange={(e) => patch({ interval: Math.max(0, Number(e.target.value)) })}
                className="w-full mt-0.5 px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-200 font-mono"
              />
            </div>
          </>
        )}
      </div>

      {/* Tier-1 Presentation Toggles (SPAWN) */}
      {isSpawn && (
        <div className="p-2 rounded-lg bg-[#141c2a] border border-[#232f42] space-y-1.5">
          <div className="text-[10px] font-semibold text-slate-400">出场提示</div>
          <label className="flex items-center gap-2 text-[11px] text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={Boolean(action.autoPreviewRoute)}
              onChange={(e) => patch({ autoPreviewRoute: e.target.checked })}
              className="accent-rose-400"
            />
            <span>提前红线预警 (autoPreviewRoute)</span>
          </label>
          <label className="flex items-center gap-2 text-[11px] text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={Boolean(action.autoDisplayEnemyInfo)}
              onChange={(e) => patch({ autoDisplayEnemyInfo: e.target.checked })}
              className="accent-sky-400"
            />
            <span>首次登场弹窗介绍 (autoDisplayEnemyInfo)</span>
          </label>
        </div>
      )}

      {/* Collapsible Advanced Wave / Affix Controls */}
      <div className="rounded-lg border border-[#232f42] bg-[#131b29] overflow-hidden">
        <button
          type="button"
          onClick={() => setAdvOpen((v) => !v)}
          className="w-full px-2.5 py-1.5 bg-[#162032] hover:bg-[#1b273d] flex items-center justify-between text-[11px] font-medium text-slate-200 cursor-pointer"
        >
          <span className="inline-flex items-center gap-1.5">
            {advOpen ? (
              <ChevronDown className="w-3.5 h-3.5 text-slate-400" />
            ) : (
              <ChevronRight className="w-3.5 h-3.5 text-slate-400" />
            )}
            波次控制与隐藏组
          </span>
          {hasAdvancedSet && <span className="w-1.5 h-1.5 rounded-full bg-amber-400" />}
        </button>

        {advOpen && (
          <div className="p-2.5 space-y-2 border-t border-[#223047] text-[11px]">
            <label className="flex items-center gap-2 text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={Boolean(action.blockFragment)}
                onChange={(e) => patch({ blockFragment: e.target.checked })}
                className="accent-sky-400"
              />
              <span>阻塞后续片段 (blockFragment)</span>
            </label>

            {isSpawn && (
              <>
                <label className="flex items-center gap-2 text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(action.dontBlockWave)}
                    onChange={(e) => patch({ dontBlockWave: e.target.checked })}
                    className="accent-amber-400"
                  />
                  <span>不阻塞波次切换 (dontBlockWave)</span>
                </label>
                <label className="flex items-center gap-2 text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(action.notCountInTotal)}
                    onChange={(e) => patch({ notCountInTotal: e.target.checked })}
                    className="accent-slate-400"
                  />
                  <span>不计入敌方总数 (notCountInTotal)</span>
                </label>
                <label className="flex items-center gap-2 text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(action.isUnharmfulAndAlwaysCountAsKilled)}
                    onChange={(e) => patch({ isUnharmfulAndAlwaysCountAsKilled: e.target.checked })}
                    className="accent-emerald-400"
                  />
                  <span>无害且自动计为击杀</span>
                </label>
                {isBranch && (
                  <label className="flex items-center gap-2 text-slate-300 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(action.forceBlockWaveInBranch)}
                      onChange={(e) => patch({ forceBlockWaveInBranch: e.target.checked })}
                      className="accent-purple-400"
                    />
                    <span>分支内强制阻塞波次</span>
                  </label>
                )}
              </>
            )}

            <div className="space-y-1 pt-1 border-t border-[#1e293d]">
              <label className="text-[10px] text-slate-400 block">词条隐藏组 (hiddenGroup)</label>
              <input
                list={datalistId}
                value={action.hiddenGroup || ""}
                onChange={(e) => patch({ hiddenGroup: e.target.value.trim() || null })}
                placeholder="留空为常驻动作"
                className="w-full px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-200 text-xs font-mono"
              />
              <datalist id={datalistId}>
                {hiddenGroupOptions.map((g) => (
                  <option key={g} value={g} />
                ))}
              </datalist>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
