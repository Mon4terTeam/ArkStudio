import { Bell, Info, Music, Pause, PencilLine, Play, Plus, SkipBack, Trash2, Wrench, Zap } from "lucide-react";
import { memo, useEffect, useRef, useState } from "react";
import { useProjectStore } from "../../store/projectStore";
import { dropAt, rhythmTime, useCarry } from "./carry";
import { routeColor } from "./draw";
import { isHeld } from "./impact";
import { ADDABLE_EVENTS, EVENT_NAME, MAIN, enemyOf, fragmentsOf, isMain, poolOf, routeName, sameRef, triggerText, uid, usesRoute, type ActionRef, type Project, type Scope } from "./model";
import { planOf, poolInfo, spansOf, type Bar } from "./sim";
import { addAction, edit, endGroup, patchAction, run, select, setLayer, setScope, toast, togglePlay, useParts, useStore } from "./store";
import type { WaveActionModel } from "../../types/project";
import { Seg } from "./ui";

const seconds = (value: number) => `${Number(value.toFixed(1))}s`;
const EVENT_ICON: Record<number, typeof Bell> = { 1: Bell, 4: Music, 5: Info, 6: Wrench, 8: Zap, 10: Wrench };

function Transport() {
  const { playing, time, rate, project, scope } = useParts("playing", "time", "rate", "project", "scope");
  const { total } = planOf(project, scope);
  return (
    <div className="transport">
      <button type="button" className="btn icon play" aria-label={playing ? "暂停" : "播放推演"} title="播放推演（空格）" onClick={togglePlay}>
        {playing ? <Pause size={16} fill="currentColor" /> : <Play size={16} fill="currentColor" />}
      </button>
      <button type="button" className="btn icon ghost" aria-label="回到开头" title="回到开头" onClick={() => useStore.setState({ time: 0 })}>
        <SkipBack size={16} />
      </button>
      <span className="clock">
        <b>{time.toFixed(1)}</b> / {total}s
      </span>
      <button type="button" className="btn small ghost" title="推演倍速" onClick={() => useStore.setState({ rate: rate >= 4 ? 1 : rate * 2 })}>
        {rate}×
      </button>
    </div>
  );
}

/** 时间格只显示数字，点一下直接改。 */
function Cell({ label, title, value, onChange, min = 0 }: { label: string; title?: string; value: number; onChange: (value: number) => void; min?: number }) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const commit = () => {
    if (parseFloat(text) === value) return setText(String(value));
    const next = Math.max(min, Math.round((parseFloat(text) || 0) * 10) / 10);
    setText(String(next));
    if (next !== value) onChange(next);
  };
  return (
    <label className="cell" title={title}>
      {label}
      <input
        inputMode="decimal" value={text} style={{ width: `${Math.max(2, text.length) + 1.6}ch` }}
        onChange={(event) => setText(event.target.value)} onFocus={(event) => event.target.select()} onBlur={commit}
        onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
      />
      s
    </label>
  );
}

const filteredOut = (filter: string | null, at: ActionRef, action: WaveActionModel) =>
  filter !== null && !(usesRoute(action) && filter === `${poolOf(at.scope, action)}:${action.routeIndex}`);

const ActionCard = memo(function ActionCard({ project, action, scope, g, f, a, before }: { project: Project; action: WaveActionModel; scope: Scope; g: number; f: number; a: number; before: boolean }) {
  const at: ActionRef = { scope, g, f, a };
  const selected = useStore((state) => (state.selection?.kind === "action" && sameRef(state.selection.ref, at)) || sameRef(state.picking, at));
  const hovered = useStore((state) => sameRef(state.hover, at));
  const dimmed = useStore((state) => filteredOut(state.laneFilter, at, action));
  const pool = poolOf(at.scope, action);
  const enemy = enemyOf(action.key);
  const shape = usesRoute(action) ? poolInfo(project, pool).shapeOf.get(action.routeIndex) : undefined;
  const carry = useCarry({ kind: "action", ref: at }, () => select({ kind: "action", ref: at }));
  const held = isHeld(project, action);
  const Icon = EVENT_ICON[action.actionType] ?? Zap;
  return (
    <button
      type="button" className="act" data-event={action.actionType !== 0 || undefined} data-selected={selected || undefined}
      data-hover={hovered || undefined} data-dim={dimmed || undefined} data-held={held || undefined} title={held ? `隐藏组 ${action.hiddenGroup}，有词条启用它才会出场` : undefined} data-act={a} data-before={before || undefined}
      style={{ "--route": shape ? routeColor(shape.color) : "transparent" } as React.CSSProperties}
      onPointerEnter={() => useStore.setState({ hover: at })}
      onPointerLeave={() => useStore.setState({ hover: null })}
      {...carry}
    >
      {action.actionType === 0 ? <span className="act-face" data-level={enemy?.level}>{enemy?.icon && <img src={enemy.icon} alt="" draggable={false} />}</span> : <Icon size={14} />}
      <span className="act-name">{action.actionType === 0 ? enemy?.name ?? action.key : EVENT_NAME[action.actionType] ?? "动作"}</span>
      {action.actionType === 0 && <b>×{action.count}</b>}
      <em>{action.preDelay ? `+${seconds(action.preDelay)}` : "立即"}</em>
      {usesRoute(action) && <span className="act-route" data-missing={!shape || undefined}>{shape ? routeName(pool, action.routeIndex) : "无路线"}</span>}
    </button>
  );
});

function Flow() {
  const { project, scope, carry } = useParts("project", "scope", "carry");
  const main = isMain(scope);
  const spans = spansOf(project, scope);
  const target = carry ? dropAt(carry.x, carry.y) : null;
  const groups = main ? project.waves.map((_, g) => g) : [0];
  const addFragment = (g: number) => edit((draft) => { fragmentsOf(draft, scope, g).push({ preDelay: 0, actions: [] }); });
  const removeFragment = (g: number, f: number) => {
    const { length } = fragmentsOf(project, scope, g)[f].actions;
    select(null);
    edit((draft) => { fragmentsOf(draft, scope, g).splice(f, 1); });
    if (length) toast(`已删除，连同里面的 ${length} 个动作，可撤销`);
  };
  return (
    <div className="flow">
      {groups.map((g) => {
        const wave = main ? project.waves[g] : null;
        const fragments = fragmentsOf(project, scope, g);
        const gate = wave?.maxTimeWaitingForNextWave ?? -1;
        return (
          <div key={g} className="flow-group">
            <section className="wave-box">
              <header>
                <b>{main ? `第 ${g + 1} 波` : "分支阶段"}</b>
                {wave && (
                  <>
                    <Cell label="前摇" value={wave.preDelay} onChange={(value) => edit((draft) => { draft.waves![g].preDelay = value; })} />
                    <Cell label="后摇" min={-1} value={wave.postDelay} onChange={(value) => edit((draft) => { draft.waves![g].postDelay = value; })} />
                    {project.waves.length > 1 && (
                      <button type="button" className="btn icon ghost tiny" aria-label={`删除第 ${g + 1} 波`} title="删除这一波" onClick={() => { select(null); edit((draft) => { draft.waves!.splice(g, 1); }); }}>
                        <Trash2 size={13} />
                      </button>
                    )}
                  </>
                )}
                {!main && <span>每触发一次，推进一个阶段</span>}
              </header>
              <div className="fragments">
                {fragments.map((fragment, f) => {
                  const span = spans.find((item) => item.g === g && item.f === f);
                  return (
                    <article key={f} className="fragment" data-frag={`${g}.${f}`} data-drop={(target?.g === g && target.f === f) || undefined}>
                      <header>
                        <b>{main ? `片段 ${f + 1}` : `阶段 ${f + 1}`}</b>
                        <Cell label={f ? "间隔" : "延迟"} title={f ? "上一片段结束后，再等几秒开始" : "这一波开始后，等几秒开始"} value={fragment.preDelay} onChange={(value) => edit((draft) => { fragmentsOf(draft, scope, g)[f].preDelay = value; })} />
                        {main && <span>约 {seconds(span?.start ?? 0)} 起</span>}
                        <select
                          aria-label="添加事件" value="" title="添加非出怪动作"
                          onChange={(event) => addAction(scope, g, f, Number(event.target.value))}
                        >
                          <option value="" disabled>＋事件</option>
                          {ADDABLE_EVENTS.map((id) => <option key={id} value={id}>{EVENT_NAME[id]}</option>)}
                        </select>
                        {fragments.length > 1 && (
                          <button type="button" className="btn icon ghost tiny" aria-label={`删除${main ? "片段" : "阶段"} ${f + 1}`} title="删除" onClick={() => removeFragment(g, f)}><Trash2 size={13} /></button>
                        )}
                      </header>
                      <div className="acts">
                        {fragment.actions.map((action, a) => <ActionCard key={a} project={project} action={action} scope={scope} g={g} f={f} a={a} before={carry !== null && target?.g === g && target.f === f && target.at === a} />)}
                        {!fragment.actions.length && <p className="empty">把敌人拖到这里</p>}
                      </div>
                    </article>
                  );
                })}
                <button type="button" className="add-fragment" onClick={() => addFragment(g)}>
                  <Plus size={15} /> {main ? "片段" : "阶段"}
                </button>
              </div>
            </section>
            {main && g < project.waves.length - 1 && (
              <div className="gate" data-kind={gate < 0 ? "clear" : gate === 0 ? "none" : "limit"}>
                <select
                  aria-label={`第 ${g + 1} 波结束条件`} value={gate < 0 ? "clear" : gate === 0 ? "none" : "limit"}
                  onChange={(event) => edit((draft) => { draft.waves![g].maxTimeWaitingForNextWave = { clear: -1, none: 0, limit: 15 }[event.target.value]!; })}
                >
                  <option value="clear">等清场</option>
                  <option value="limit">清场或限时</option>
                  <option value="none">不等清场</option>
                </select>
                {gate > 0 && <Cell label="最多" min={1} value={gate} onChange={(value) => edit((draft) => { draft.waves![g].maxTimeWaitingForNextWave = value; })} />}
              </div>
            )}
          </div>
        );
      })}
      {main && (
        <button
          type="button" className="add-wave"
          onClick={() => edit((draft) => { (draft.waves ??= []).push({ preDelay: 0, postDelay: 0, maxTimeWaitingForNextWave: -1, fragments: [{ preDelay: 0, actions: [] }] }); })}
        >
          <Plus size={16} /> 加一波
        </button>
      )}
    </div>
  );
}

const Playhead = ({ place, className = "playhead" }: { place: (time: number) => number | string; className?: string }) => <i className={className} style={{ left: place(useStore((state) => state.time)) }} />;

const LABEL = 168;
interface Lane {
  key: string;
  name: string;
  icon?: string | null;
  color?: string;
  count: number;
  rows: Bar[][];
}

function lanesOf(project: Project, scope: Scope, by: "enemy" | "route"): Lane[] {
  const lanes = new Map<string, Lane>();
  for (const bar of planOf(project, scope).bars) {
    if (bar.action.actionType !== 0) continue;
    const pool = poolOf(scope, bar.action);
    const shape = poolInfo(project, pool).shapeOf.get(bar.action.routeIndex);
    const enemy = enemyOf(bar.action.key);
    const key = by === "enemy" ? bar.action.key : shape ? `${pool}${shape.key}` : "none";
    const lane = lanes.get(key) ?? {
      key, count: 0, rows: [],
      ...(by === "enemy" ? { name: enemy?.name ?? key, icon: enemy?.icon } : { name: shape ? routeName(pool, shape.members[0]) + (shape.members.length > 1 ? ` 等 ${shape.members.length} 条` : "") : "无路线", color: shape && routeColor(shape.color) }),
    };
    lane.count += bar.action.count;
    const row = lane.rows.find((items) => items.at(-1)!.endSec + 1.5 < bar.startSec);
    if (row) row.push(bar);
    else lane.rows.push([bar]);
    lanes.set(key, lane);
  }
  return [...lanes.values()];
}

function Rhythm() {
  const { project, scope, lanes: by, carry } = useParts("project", "scope", "lanes", "carry");
  const plan = planOf(project, scope);
  const track = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(700);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width - LABEL - 16));
    observer.observe(track.current!);
    return () => observer.disconnect();
  }, []);
  const scale = Math.max(1, width) / plan.total;
  const peak = Math.max(1, ...plan.pressure);
  const step = [1, 2, 5, 10, 20, 30, 60, 120].find((value) => value * scale >= 44) ?? 120;
  const x = (value: number) => LABEL + value * scale;
  const landing = carry ? dropAt(carry.x, carry.y)?.time : undefined;
  const spans = spansOf(project, scope);
  const scrub = (event: React.PointerEvent) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    useStore.setState({ time: rhythmTime(track.current!, event.clientX), playing: false });
  };
  return (
    <div className="rhythm" ref={track} data-label={LABEL}>
      <div className="ruler" onPointerDown={scrub} onPointerMove={(event) => event.buttons === 1 && scrub(event)}>
        <span className="lane-label">同场敌人，最多 {Math.max(0, ...plan.pressure)}</span>
        <svg className="pressure" style={{ left: LABEL, width: Math.max(0, width) }} viewBox={`0 0 ${plan.total} 30`} preserveAspectRatio="none" aria-hidden="true">
          <path d={`M0 30 ${plan.pressure.map((count, second) => `L${second} ${30 - (count / peak) * 26}`).join(" ")} L${plan.total} 30Z`} />
        </svg>
        {Array.from({ length: Math.floor(plan.total / step) + 1 }, (_, index) => <span key={index} className="tick" style={{ left: x(index * step) }}>{index * step}</span>)}
      </div>
      <div className="lanes">
        <div className="bands" aria-hidden="true">
          {spans.map((span) => (
            <span key={`${span.g}.${span.f}`} data-wave={span.f === 0 && span.g > 0 || undefined} style={{ left: x(span.start), width: Math.max(1, (span.end - span.start) * scale) }}>
              {(span.end - span.start) * scale > 46 && (isMain(scope) ? `${project.waves.length > 1 ? `${span.g + 1} 波 ` : ""}片段 ${span.f + 1}` : `阶段 ${span.f + 1}`)}
            </span>
          ))}
        </div>
        {lanesOf(project, scope, by).map((lane) => (
          <div key={lane.key} className="lane" style={{ height: lane.rows.length * 20 + 6 }}>
            <span className="lane-label">
              {lane.icon ? <img src={lane.icon} alt="" /> : <i style={{ background: lane.color }} />}
              <span>{lane.name}</span>
              <em>×{lane.count}</em>
            </span>
            {lane.rows.flatMap((row, index) => row.map((bar) => <RhythmBar key={bar.id} bar={bar} top={index * 20 + 4} left={x(bar.startSec)} scale={scale} />))}
          </div>
        ))}
        {!plan.bars.length && <p className="empty rhythm-empty">把敌人拖到时间轴上安排出场。</p>}
      </div>
      {landing !== undefined && <span className="landing" style={{ left: x(landing) }}>{landing} 秒出场</span>}
      <Playhead place={x} />
    </div>
  );
}

function RhythmBar({ bar, top, left, scale }: { bar: Bar; top: number; left: number; scale: number }) {
  const { project, selection, hover, scope, laneFilter } = useParts("project", "selection", "hover", "scope", "laneFilter");
  const { action, ref } = bar;
  const drag = useRef<{ x: number; delay: number; group: string } | null>(null);
  const shape = poolInfo(project, poolOf(scope, action)).shapeOf.get(action.routeIndex);
  const gap = Math.max(0, action.interval) * scale;
  const release = () => {
    drag.current = null;
    endGroup();
  };
  return (
    <button
      type="button" className="bar" title={`${enemyOf(action.key)?.name ?? action.key} ×${action.count}，第 ${bar.startSec.toFixed(1)} 秒，${routeName(poolOf(scope, action), action.routeIndex)}`}
      data-selected={(selection?.kind === "action" && sameRef(selection.ref, ref)) || undefined} data-hover={sameRef(hover, ref) || undefined} data-dim={filteredOut(laneFilter, ref, action) || undefined}
      style={{ left: left - 4, top, width: (action.count - 1) * gap + 8, "--route": shape ? routeColor(shape.color) : "#888" } as React.CSSProperties}
      onPointerEnter={() => useStore.setState({ hover: ref })}
      onPointerLeave={() => useStore.setState({ hover: null })}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        drag.current = { x: event.clientX, delay: action.preDelay, group: uid("d") };
        select({ kind: "action", ref });
      }}
      onPointerMove={(event) => {
        if (!drag.current) return;
        const next = Math.max(0, Math.round((drag.current.delay + (event.clientX - drag.current.x) / scale) * 2) / 2);
        if (Math.abs(event.clientX - drag.current.x) > 3 && next !== action.preDelay) patchAction(ref, { preDelay: next }, drag.current.group);
      }}
      onPointerUp={release}
      onPointerCancel={release}
    >
      {Array.from({ length: action.count }, (_, index) => <i key={index} style={{ left: index * gap }} />)}
    </button>
  );
}

function Branches({ project, names, scope }: { project: Project; names: string[]; scope: Scope }) {
  const [typing, setTyping] = useState<"new" | "rename" | null>(null);
  const [text, setText] = useState("");
  const current = scope.branch;
  const start = (mode: "new" | "rename") => {
    let count = names.length + 1;
    while (names.includes(`branch_${count}`)) count++;
    setText(mode === "new" ? `branch_${count}` : current ?? "");
    setTyping(mode);
  };
  const commit = () => {
    const name = text.trim();
    if (!name || (typing === "rename" && name === current)) return setTyping(null);
    const { addBranch, renameBranch } = useProjectStore.getState();
    if (!run(() => (typing === "new" ? addBranch(name) : renameBranch(current!, name)))) return toast("已经有同名的分支");
    setTyping(null);
    setScope({ branch: name });
  };
  const remove = () => {
    const users = project.director.filter((rule) => rule.do.some((action) => action.action === "waves.trigger_branch" && action.branch === current)).length;
    if (users) return toast(`还有 ${users} 条规则会触发这个分支，先在机制层的规则里改掉`);
    setScope(MAIN);
    run(() => useProjectStore.getState().deleteBranch(current!));
    toast("分支已删除，可撤销");
  };
  if (typing) {
    return (
      <form className="branch-name" onSubmit={(event) => { event.preventDefault(); commit(); }}>
        <input autoFocus value={text} aria-label="分支名称" onFocus={(event) => event.target.select()} onChange={(event) => setText(event.target.value)} onKeyDown={(event) => { if (event.key === "Escape") { event.stopPropagation(); setTyping(null); } }} />
        <button type="submit" className="btn small">{typing === "new" ? "新建分支" : "改名"}</button>
        <button type="button" className="btn small ghost" onClick={() => setTyping(null)}>取消</button>
      </form>
    );
  }
  return (
    <div className="branch-name">
      <select className="scope" aria-label="编排范围" value={current === null ? "" : `b:${current}`} onChange={(event) => setScope(event.target.value ? { branch: event.target.value.slice(2) } : MAIN)}>
        <option value="">主流程</option>
        {names.map((name) => <option key={name} value={`b:${name}`}>分支 {name}</option>)}
      </select>
      <button type="button" className="btn icon ghost tiny" aria-label="新建分支" title="新建分支，由阶段规则触发的额外出怪" onClick={() => start("new")}><Plus size={14} /></button>
      {current !== null && <button type="button" className="btn icon ghost tiny" aria-label="分支改名" title="改名" onClick={() => start("rename")}><PencilLine size={13} /></button>}
      {current !== null && <button type="button" className="btn icon ghost tiny" aria-label="删除分支" title="删除分支" onClick={remove}><Trash2 size={13} /></button>}
    </div>
  );
}

export function Timeline() {
  const { project, layer, scope, view, lanes, laneFilter } = useParts("project", "layer", "scope", "view", "lanes", "laneFilter");
  const plan = planOf(project, scope);
  const names = Object.keys(project.branches);
  const trigger = scope.branch === null ? "" : triggerText(project, scope.branch);

  if (layer !== "enemy") {
    const peak = Math.max(1, ...plan.pressure);
    return (
      <div className="timeline slim">
        <Transport />
        <button type="button" className="mini" aria-label="打开出怪编排" title="打开出怪编排" onClick={() => setLayer("enemy")}>
          <svg viewBox={`0 0 ${plan.total} 20`} preserveAspectRatio="none" aria-hidden="true">
            <path d={`M0 20 ${plan.pressure.map((count, second) => `L${second} ${20 - (count / peak) * 17}`).join(" ")} L${plan.total} 20Z`} />
          </svg>
          <Playhead className="mini-head" place={(time) => `${(time / plan.total) * 100}%`} />
        </button>
        <span className="dim">同场最多 {Math.max(0, ...plan.pressure)} 敌</span>
      </div>
    );
  }

  return (
    <div className="timeline">
      <header>
        <Transport />
        <Branches names={names} scope={scope} project={project} />
        <span className="dim scope-note" title={trigger || undefined}>{trigger}</span>
        {laneFilter && <button type="button" className="btn small" onClick={() => useStore.setState({ laneFilter: null })}>取消标出路线</button>}
        {view === "rhythm" && (
          <Seg label="合轨方式" value={lanes} options={[{ value: "enemy", label: "按敌人" }, { value: "route", label: "按路线" }]} onChange={(value) => useStore.setState({ lanes: value })} />
        )}
        <Seg
          label="编排视图" value={view}
          options={[{ value: "flow", label: "编排", title: "波次、片段、动作，用来编辑" }, { value: "rhythm", label: "节奏", title: "时间轴，用来看压力和间隔" }]}
          onChange={(value) => useStore.setState({ view: value })}
        />
      </header>
      {view === "flow" ? <Flow /> : <Rhythm />}
    </div>
  );
}
