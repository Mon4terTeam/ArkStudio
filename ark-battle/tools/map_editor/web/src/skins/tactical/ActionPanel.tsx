import { Copy, GitBranchPlus, MousePointerClick, PenLine } from "lucide-react";
import { useMemo } from "react";
import { collectHiddenGroups } from "../../engine/affixes";
import { WAVE_ACTION_ADVANCED_OPTIONS, WAVE_ACTION_FIRST_CLASS_OPTIONS, isPassthroughActionType } from "../../engine/labels";
import { useCatalogStore } from "../../store/catalogStore";
import { useProjectStore } from "../../store/projectStore";
import type { WaveActionModel } from "../../types/project";
import { Head } from "./Head";
import { routeColor } from "./draw";
import { EVENT_NAME, actionAt, allActions, enemyOf, isMain, poolOf, routeName, sameRef, scopesOf, trapName, usesRoute, type ActionRef, type Pool, type Project } from "./model";
import { planOf, poolInfo } from "./sim";
import { duplicateAction, forkRoute, patchAction, run, select, startDraw, startPick, usersOf } from "./store";
import { Check, Combo, Num, Pick, Section, Seg, Txt, type Option } from "./ui";

/** 用一张小地图表示走法，比起止坐标更容易辨认。 */
export function RouteGlyph({ project, pool, index }: { project: Project; pool: Pool; index: number }) {
  const info = poolInfo(project, pool);
  const solved = info.solved.get(index);
  const shape = info.shapeOf.get(index);
  if (!solved || !shape) return null;
  const { width, height } = project;
  return (
    <svg className="glyph" viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
      {project.tiles.map((tile) =>
        tile.tile_key === "tile_empty" ? null : <rect key={`${tile.row},${tile.col}`} x={tile.col + 0.04} y={height - 1 - tile.row + 0.04} width={0.92} height={0.92} fill={tile.height_type === 0 && tile.passable_mask & 1 ? "#4a4e52" : "#26282b"} />,
      )}
      {solved.legs.filter((leg) => leg.kind !== "wait").map((leg, at) => (
        <polyline
          key={at} points={leg.points.map((point) => `${point.col + 0.5},${height - 0.5 - point.row}`).join(" ")}
          stroke={routeColor(shape.color)} strokeWidth={leg.kind === "teleport" ? 0.12 : 0.28} strokeDasharray={leg.kind === "teleport" ? "0.2 0.3" : undefined} fill="none" strokeLinejoin="round" strokeLinecap="round"
        />
      ))}
    </svg>
  );
}

function RouteBinding({ project, at, action }: { project: Project; at: ActionRef; action: WaveActionModel }) {
  const pool = poolOf(at.scope, action);
  const others = usersOf(project, pool, action.routeIndex).length - 1;
  const route = project[pool][action.routeIndex];
  const main = isMain(at.scope);
  const first = (target: Pool) => Math.max(0, project[target].findIndex(Boolean));
  const listed = project[pool].flatMap((item, index) => (item ? [{ value: String(index), label: `${routeName(pool, index)}，${Math.round(poolInfo(project, pool).solved.get(index)?.totalGridLength ?? 0)} 格${item.motionMode === 1 ? "，飞行" : ""}` }] : []));
  return (
    <Section title="走哪条路线">
      {route ? (
        <>
          <button type="button" className="route-pick" onClick={() => select({ kind: "route", pool, index: action.routeIndex })}>
            <RouteGlyph project={project} pool={pool} index={action.routeIndex} />
            <span>
              <b>{routeName(pool, action.routeIndex)}</b>
              <small>{Math.round(poolInfo(project, pool).solved.get(action.routeIndex)?.totalGridLength ?? 0)} 格，{route.motionMode === 1 ? "飞行" : "地面"}</small>
              <small>编辑这条路线</small>
            </span>
          </button>
          {others > 0 && (
            <p className="shared">
              另有 {others} 个动作也走这条，改线会一起变。
              <button type="button" className="link" onClick={() => forkRoute(at)}><GitBranchPlus size={13} /> 复制一条单独改</button>
            </p>
          )}
        </>
      ) : (
        <p className="empty tone-error">还没有绑定路线</p>
      )}
      <div className="pair">
        <button type="button" className="btn" onClick={() => startPick(at)}><MousePointerClick size={15} /> 点图选路</button>
        <button type="button" className="btn" onClick={() => startDraw(at)}><PenLine size={15} /> 现画一条</button>
      </div>
      {listed.length > 0 && (
        <Pick label="按编号选" value={route ? String(action.routeIndex) : ""} options={[...(route ? [] : [{ value: "", label: "选择路线" }]), ...listed]} onChange={(value) => value && patchAction(at, { routeIndex: Number(value) })} />
      )}
      {main && (project.extra_routes.some(Boolean) || pool === "extra_routes") && (
        <div className="field">
          <span>从哪里选</span>
          <Seg label="从哪里选" value={pool} options={[{ value: "routes", label: "主流程路线" }, { value: "extra_routes", label: "分支路线" }]} onChange={(next) => next !== pool && patchAction(at, { useExtraRoute: next === "extra_routes", routeIndex: first(next) })} />
        </div>
      )}
    </Section>
  );
}

const FLAGS: { key: "autoPreviewRoute" | "autoDisplayEnemyInfo" | "dontBlockWave" | "notCountInTotal" | "isUnharmfulAndAlwaysCountAsKilled"; name: string }[] = [
  { key: "autoPreviewRoute", name: "出场前显示红线预警" },
  { key: "autoDisplayEnemyInfo", name: "首次登场弹窗介绍" },
  { key: "dontBlockWave", name: "没被清掉也能进下一波" },
  { key: "notCountInTotal", name: "不计入敌人总数" },
  { key: "isUnharmfulAndAlwaysCountAsKilled", name: "漏掉不扣生命，算作击败" },
];
const TYPES = [...WAVE_ACTION_FIRST_CLASS_OPTIONS, ...WAVE_ACTION_ADVANCED_OPTIONS].map(({ value }) => ({ value: String(value), label: EVENT_NAME[value] }));
const TRAP_ACTIONS = [6, 8, 10];

export function ActionPanel({ project, at }: { project: Project; at: ActionRef }) {
  const catalog = useCatalogStore((state) => state.enemiesCatalog);
  const roster = useMemo((): Option[] => {
    const here = new Set([...project.enemies.map((item) => item.id), ...scopesOf(project).flatMap((scope) => allActions(project, scope)).filter(({ action }) => action.actionType === 0).map(({ action }) => action.key)]);
    const options = catalog.map((item): Option => ({ value: item.id, label: item.name || item.id, icon: item.icon_url, group: here.has(item.id) ? "本关敌人" : "全部敌人" }));
    return [...options.filter((item) => here.has(item.value)), ...options.filter((item) => !here.has(item.value))];
  }, [catalog, project.enemies, project.waves, project.branches]);
  const groups = useMemo(
    () => [...new Set([...collectHiddenGroups(project.affixes), ...scopesOf(project).flatMap((scope) => allActions(project, scope)).map(({ action }) => action.hiddenGroup ?? "")])].filter(Boolean),
    [project.affixes, project.waves, project.branches],
  );
  const action = actionAt(project, at);
  if (!action) return null;
  const type = action.actionType;
  const spawn = type === 0;
  const main = isMain(at.scope);
  const locked = isPassthroughActionType(type);
  const enemy = enemyOf(action.key);
  const plan = planOf(project, at.scope);
  const bar = plan.bars.find((item) => sameRef(item.ref, at));
  const travel = bar && plan.travel.get(bar.id);
  const patch = (value: Partial<WaveActionModel>, key: string | null = null) => patchAction(at, value, key);
  const traps = project.traps.filter((trap) => trap.alias);
  const setType = (next: number) => {
    const wantsEnemy = next === 0 || next === 5;
    const key = wantsEnemy ? (enemy ? action.key : roster[0]?.value ?? "") : TRAP_ACTIONS.includes(next) ? (traps.some((trap) => trap.alias === action.key) ? action.key : traps[0]?.alias ?? "") : "";
    patch({ actionType: next, key, ...(next === 0 && { count: Math.max(1, action.count), interval: action.interval || 1, autoPreviewRoute: true }) });
  };
  const setEnemy = (key: string) =>
    run(() => {
      patch({ key });
      if (spawn && !project.enemies.some((item) => item.id === key)) useProjectStore.getState().addEnemyToStage(key);
    });
  return (
    <>
      <Head title={spawn ? enemy?.name ?? (action.key || "未选敌人") : EVENT_NAME[type] ?? "动作"} sub={`${main ? `第 ${at.g + 1} 波片段 ${at.f + 1}` : `阶段 ${at.f + 1}`}，约 ${bar?.startSec.toFixed(1) ?? 0}s ${spawn ? "出场" : "执行"}`} removable />
      {usesRoute(action) && <RouteBinding project={project} at={at} action={action} />}
      <Section title={spawn ? "出场" : "参数"} aside={<button type="button" className="btn small" onClick={() => duplicateAction(at)}><Copy size={13} /> 复制</button>}>
        {locked ? (
          <p className="note top">这是原版剧情类事件，内容{action.key ? `“${action.key}”` : ""}原样保留，只能改延迟。</p>
        ) : (
          <Pick label="动作类型" value={String(type)} options={TYPES.some((item) => item.value === String(type)) ? TYPES : [...TYPES, { value: String(type), label: EVENT_NAME[type] ?? `类型 ${type}` }]} onChange={(value) => setType(Number(value))} />
        )}
        {(spawn || type === 5) && (
          <>
            <Combo label="敌人" value={action.key} options={roster} custom="使用编号" onChange={setEnemy} />
            {enemy && <button type="button" className="btn small stretch" onClick={() => select({ kind: "enemy", id: action.key })}>看它的数值，或在本关改掉</button>}
          </>
        )}
        {TRAP_ACTIONS.includes(type) && (
          <Combo label="装置" value={action.key} options={traps.map((trap) => ({ value: trap.alias!, label: trapName(trap.trap_id), note: trap.alias! }))} custom="使用别名" onChange={(key) => patch({ key })} />
        )}
        {TRAP_ACTIONS.includes(type) && !traps.length && <p className="note top">图上的装置还没有别名，先选中装置填一个。</p>}
        {type === 4 && <Txt label="BGM" value={action.key} placeholder="BGM 事件名" onChange={(key) => patch({ key }, "bgm")} />}
        {type === 9 && <Txt label="事件名" value={action.key} placeholder="关卡脚本里的事件名" onChange={(key) => patch({ key }, "event")} />}
        <div className="grid2">
          {spawn && <Num label="数量" value={action.count} min={1} max={999} onChange={(count) => patch({ count })} />}
          {spawn && <Num label="每个间隔" value={action.interval} step={0.5} unit="s" onChange={(interval) => patch({ interval })} />}
          <Num label="片段内延迟" value={action.preDelay} max={9999} step={0.5} unit="s" onChange={(preDelay) => patch({ preDelay })} />
        </div>
      </Section>
      {spawn && travel !== undefined && (
        <dl className="facts compact">
          <div><dt>单个走完</dt><dd>{Math.round(travel)}s</dd></div>
          <div><dt>最后离场</dt><dd>{Math.round((bar?.startSec ?? 0) + (action.count - 1) * action.interval + travel)}s</dd></div>
        </dl>
      )}
      {!locked && (
        <Section title="行为">
          {spawn && FLAGS.map((flag) => <Check key={flag.key} label={flag.name} checked={Boolean(action[flag.key])} onChange={(checked) => patch({ [flag.key]: checked })} />)}
          <Check label="等它结束才进下一片段" checked={Boolean(action.blockFragment)} onChange={(blockFragment) => patch({ blockFragment })} />
          {spawn && !main && <Check label="清掉它之前不进下一波" checked={Boolean(action.forceBlockWaveInBranch)} onChange={(forceBlockWaveInBranch) => patch({ forceBlockWaveInBranch })} />}
          <div className="spaced">
            <Txt label="词条隐藏组，由词条决定出不出场" value={action.hiddenGroup ?? ""} list={groups} placeholder="留空则始终出场" onChange={(value) => patch({ hiddenGroup: value || null }, "hidden")} />
          </div>
        </Section>
      )}
    </>
  );
}
