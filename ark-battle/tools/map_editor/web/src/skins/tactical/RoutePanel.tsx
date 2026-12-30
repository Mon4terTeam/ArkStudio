import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { getCheckpointTypeLabel, isPositionalCheckpoint, isWaitCheckpoint } from "../../engine/labels";
import { buildVisualStops, deleteVisualStopInPlace, setVisualStopTypeInPlace, setVisualStopWaitInPlace, type VisualStop } from "../../engine/routeStops";
import type { CheckpointModel, RouteModel } from "../../types/project";
import { Head } from "./Head";
import { EVENT_NAME, cellName, enemyOf, routeName, sameScope, waitText, type Pool, type Project } from "./model";
import { nodesOf, poolInfo } from "./sim";
import { focusCell, mutateRoute, select, setScope, toast, useParts, useStore, usersOf } from "./store";
import { Check, Fold, Num, Pick, Section, Seg } from "./ui";

type Change = (recipe: (draft: RouteModel) => void) => void;

const WAITS = [
  { value: "1", label: "原地停留" },
  { value: "3", label: "等到本片段第几秒" },
  { value: "4", label: "等到本波第几秒" },
  { value: "2", label: "等到全局第几秒" },
];
const POINT_NAME: Record<number, string> = {
  0: "移动经过", 1: "原地停留", 2: "等到全局时间", 3: "等到片段时间", 4: "等到本波时间", 5: "消失", 6: "在这里现身", 7: "警戒", 8: "巡逻经过",
};
const POINT_TYPES = Object.entries(POINT_NAME).map(([value, label]) => ({ value, label }));

function StopFields({ data, at, last, change }: { data: VisualStop; at: number; last: boolean; change: Change }) {
  const setHidden = (hidden: boolean) =>
    change((draft) => {
      const target = buildVisualStops(draft).stops[at];
      if (hidden) draft.checkpoints.splice(target.moveIdx + 1, 0, { type: 5, time: 0, position: target.position });
      else draft.checkpoints.splice(draft.checkpoints.findIndex((item, position) => position > target.moveIdx && item.type === 5), 1);
      setVisualStopTypeInPlace(draft, at + 1, hidden ? 6 : 0);
    });
  const remove = () => {
    if (data.disappearAfter || data.type === 6) {
      toast("先关掉瞬移，再删除这个路点");
      return;
    }
    change((draft) => deleteVisualStopInPlace(draft, at));
    useStore.setState({ stop: null });
  };
  return (
    <div className="stop-fields">
      <Pick label="停留方式" value={String(data.waitType)} options={WAITS} onChange={(value) => change((draft) => setVisualStopWaitInPlace(draft, at, Number(value), data.waitTime || 5))} />
      <Num label={data.waitType === 1 ? "停留时间" : "等到"} value={data.waitTime} max={9999} step={0.5} unit="s" onChange={(value) => change((draft) => setVisualStopWaitInPlace(draft, at, data.waitType, value))} />
      <Check label="从这里消失，到下一个路点现身" note={last && !data.disappearAfter ? "后面还要有一个路点才能设置" : undefined} checked={data.disappearAfter} disabled={last && !data.disappearAfter} onChange={setHidden} />
      <button type="button" className="btn small" onClick={remove}><Trash2 size={13} /> 删除路点</button>
    </div>
  );
}

function RawPoint({ project, item, at, last, change }: { project: Project; item: CheckpointModel; at: number; last: boolean; change: Change }) {
  const known = item.type in POINT_NAME;
  const patch = (recipe: (draft: CheckpointModel) => void) => change((draft) => recipe(draft.checkpoints[at]));
  const shift = (by: number) => change((draft) => { draft.checkpoints.splice(at + by, 0, ...draft.checkpoints.splice(at, 1)); });
  const reach = item.reachOffset ?? { x: 0, y: 0 };
  return (
    <div className="card">
      <header>
        <b>{at + 1}{isPositionalCheckpoint(item.type) && ` · ${cellName(project, item.position.row, item.position.col)}`}</b>
        <button type="button" className="btn icon ghost tiny" aria-label="上移" disabled={at === 0} onClick={() => shift(-1)}><ArrowUp size={13} /></button>
        <button type="button" className="btn icon ghost tiny" aria-label="下移" disabled={last} onClick={() => shift(1)}><ArrowDown size={13} /></button>
        <button type="button" className="btn icon ghost tiny" aria-label="删除" onClick={() => change((draft) => { draft.checkpoints.splice(at, 1); })}><Trash2 size={13} /></button>
      </header>
      <Pick
        label="类型" value={String(item.type)} options={known ? POINT_TYPES : [...POINT_TYPES, { value: String(item.type), label: getCheckpointTypeLabel(item.type) }]}
        onChange={(value) => patch((draft) => {
          draft.type = Number(value);
          if (isWaitCheckpoint(draft.type) && !(draft.time > 0)) draft.time = draft.type === 1 ? 3 : 10;
        })}
      />
      {isWaitCheckpoint(item.type) && <Num label={item.type === 1 ? "停留时间" : "等到"} value={item.time} max={9999} step={0.5} unit="s" onChange={(time) => patch((draft) => { draft.time = time; })} />}
      {known && isPositionalCheckpoint(item.type) && (
        <div className="grid2">
          <Num label="行" value={item.position.row} max={project.height - 1} onChange={(row) => patch((draft) => { draft.position = { ...draft.position, row }; })} />
          <Num label="列" value={item.position.col} max={project.width - 1} onChange={(col) => patch((draft) => { draft.position = { ...draft.position, col }; })} />
        </div>
      )}
      {(item.type === 0 || item.type === 8) && (
        <>
          <div className="grid3">
            <Num label="偏移 X" value={reach.x} min={-9} max={9} step={0.1} onChange={(x) => patch((draft) => { draft.reachOffset = { ...reach, x }; })} />
            <Num label="偏移 Y" value={reach.y} min={-9} max={9} step={0.1} onChange={(y) => patch((draft) => { draft.reachOffset = { ...reach, y }; })} />
            <Num label="到达距离" value={item.reachDistance ?? 0} max={9} step={0.05} onChange={(reachDistance) => patch((draft) => { draft.reachDistance = reachDistance; })} />
          </div>
          <Check label="偏移随机" checked={Boolean(item.randomizeReachOffset)} onChange={(checked) => patch((draft) => { draft.randomizeReachOffset = checked; })} />
        </>
      )}
    </div>
  );
}

export function RoutePanel({ project, pool, index }: { project: Project; pool: Pool; index: number }) {
  const { stop, laneFilter } = useParts("stop", "laneFilter");
  const route = project[pool][index];
  const info = poolInfo(project, pool);
  const solved = info.solved.get(index);
  const shape = info.shapeOf.get(index);
  if (!route || !solved || !shape) return null;
  const users = usersOf(project, pool, index);
  const change: Change = (recipe) => mutateRoute(pool, index, recipe);
  const filter = `${pool}:${index}`;
  const offset = route.spawnOffset ?? { x: 0, y: 0 };
  const spread = route.spawnRandomRange ?? { x: 0, y: 0 };
  const centered = route.visitEveryTileCenter ? "tile" : route.visitEveryNodeCenter ? "node" : "none";
  const precise = centered !== "none" || route.visitEveryCheckPoint || [offset.x, offset.y, spread.x, spread.y].some(Boolean);
  const [first] = route.checkpoints;
  const risky = first && ![0, 8, 10].includes(first.type);
  return (
    <>
      <Head title={`路线 ${routeName(pool, index)}`} sub={solved.reachable ? `全程 ${Math.round(solved.totalGridLength)} 格` : "中间有一段走不通，检查红色虚线"} removable />
      {shape.members.length > 1 && (
        <Section title="同形路线">
          <div className="members">
            {shape.members.map((member) => (
              <button key={member} type="button" aria-pressed={member === index} onClick={() => select({ kind: "route", pool, index: member })}>{member}</button>
            ))}
          </div>
          <p className="note">走法相同，停留时间可能不同。拖线只改当前这条。</p>
        </Section>
      )}
      <Section
        title="谁在走"
        aside={users.length > 0 && <button type="button" className="btn small" aria-pressed={laneFilter === filter} onClick={() => useStore.setState({ laneFilter: laneFilter === filter ? null : filter })}>{laneFilter === filter ? "取消标出" : "在编排里标出"}</button>}
      >
        {users.length ? (
          <ul className="rows">
            {users.map(({ ref, action }) => (
              <li key={`${ref.scope.branch ?? ""}:${ref.g}.${ref.f}.${ref.a}`}>
                <button type="button" onClick={() => { if (!sameScope(useStore.getState().scope, ref.scope)) setScope(ref.scope); select({ kind: "action", ref }); }}>
                  {action.actionType === 0 && <img src={enemyOf(action.key)?.icon ?? undefined} alt="" />}
                  <span>{action.actionType === 0 ? enemyOf(action.key)?.name ?? action.key : EVENT_NAME[action.actionType]}</span>
                  <em>{action.actionType === 0 ? `×${action.count}` : ""}</em>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="empty">还没有动作引用它。在出怪动作里点“点图选路”就能绑定。</p>
        )}
      </Section>
      <Section title="路点">
        <ol className="points">
          {nodesOf(route).map((node) => (
            <li key={node.stop} data-active={(node.kind === "stop" && node.stop === stop) || undefined}>
              <button
                type="button"
                onClick={() => {
                  useStore.setState({ stop: node.kind === "stop" && node.stop !== stop ? node.stop : null });
                  focusCell([node.position.row, node.position.col]);
                }}
              >
                <b>{cellName(project, node.position.row, node.position.col)}</b>
                <span>{node.kind === "start" ? "起点" : node.kind === "end" ? "终点" : node.data?.type === 6 ? "现身" : "途经"}</span>
                <em>
                  {[node.data?.disappearAfter ? "消失" : "", node.data && node.data.waitTime > 0 ? waitText(node.data.waitType, node.data.waitTime) : ""].filter(Boolean).join(" ")}
                </em>
              </button>
              {node.kind === "stop" && node.stop === stop && node.data && (
                <StopFields data={node.data} at={node.stop} last={node.stop === buildVisualStops(route).stops.length - 1} change={change} />
              )}
            </li>
          ))}
        </ol>
        <p className="note">拖圆点改线，点段中的加号插入路点，点圆点设置停留和瞬移。</p>
      </Section>
      <Section title="移动">
        <div className="field">
          <span>方式</span>
          <Seg label="移动方式" value={route.motionMode} options={[{ value: 0, label: "地面" }, { value: 1, label: "飞行" }]} onChange={(value) => change((draft) => { draft.motionMode = value; })} />
        </div>
        {route.motionMode === 0 && <Check label="允许斜走" checked={route.allowDiagonalMove} onChange={(checked) => change((draft) => { draft.allowDiagonalMove = checked; })} />}
      </Section>
      <Fold title="坐标和走位精度" note={precise ? "改过" : undefined}>
        <div className="grid2">
          <Num label="起点行" value={route.startPosition.row} max={project.height - 1} onChange={(row) => change((draft) => { draft.startPosition = { ...draft.startPosition, row }; })} />
          <Num label="起点列" value={route.startPosition.col} max={project.width - 1} onChange={(col) => change((draft) => { draft.startPosition = { ...draft.startPosition, col }; })} />
          <Num label="终点行" value={route.endPosition.row} max={project.height - 1} onChange={(row) => change((draft) => { draft.endPosition = { ...draft.endPosition, row }; })} />
          <Num label="终点列" value={route.endPosition.col} max={project.width - 1} onChange={(col) => change((draft) => { draft.endPosition = { ...draft.endPosition, col }; })} />
          <Num label="出生点左右偏移" value={offset.x} min={-9} max={9} step={0.1} unit="格" onChange={(x) => change((draft) => { draft.spawnOffset = { ...offset, x }; })} />
          <Num label="出生点上下偏移" value={offset.y} min={-9} max={9} step={0.1} unit="格" onChange={(y) => change((draft) => { draft.spawnOffset = { ...offset, y }; })} />
          <Num label="左右随机范围" value={spread.x} max={9} step={0.1} unit="格" onChange={(x) => change((draft) => { draft.spawnRandomRange = { ...spread, x }; })} />
          <Num label="上下随机范围" value={spread.y} max={9} step={0.1} unit="格" onChange={(y) => change((draft) => { draft.spawnRandomRange = { ...spread, y }; })} />
        </div>
        <Pick
          label="贴着格子中心走" value={centered} options={[{ value: "none", label: "不要求，走得平滑" }, { value: "node", label: "拐弯处经过中心" }, { value: "tile", label: "每一格都经过中心" }]}
          onChange={(value) => change((draft) => { draft.visitEveryTileCenter = value === "tile"; draft.visitEveryNodeCenter = value === "node"; })}
        />
        <Check label="每个路点都必须走到" checked={Boolean(route.visitEveryCheckPoint)} onChange={(checked) => change((draft) => { draft.visitEveryCheckPoint = checked; })} />
      </Fold>
      <Fold title="原始路点" note={`${route.checkpoints.length} 个`}>
        <p className="note top">上面的路点是整理过的，这里是存进关卡的原样，停留、消失、现身各占一条。</p>
        {risky && <p className="shared">第一个路点不是移动，2.8.01 客户端可能报错。把一个“移动经过”挪到最前面。</p>}
        {route.checkpoints.map((item, at) => <RawPoint key={at} project={project} item={item} at={at} last={at === route.checkpoints.length - 1} change={change} />)}
        <button type="button" className="btn small" onClick={() => change((draft) => { draft.checkpoints.push({ type: 0, time: 0, position: { ...draft.endPosition } }); })}><Plus size={13} /> 加一条</button>
      </Fold>
    </>
  );
}
