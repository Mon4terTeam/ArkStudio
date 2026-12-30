import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { useMemo } from "react";
import { DIRECTOR_ACTION_LABELS, DIRECTOR_OP_LABELS, DIRECTOR_TRIGGER_LABELS } from "../../engine/labels";
import { useCatalogStore } from "../../store/catalogStore";
import type { DirectorAction, DirectorCondition, DirectorRule, DirectorTrigger, EnemyLevelType } from "../../types/project";
import { Head } from "./Head";
import { autoValue } from "./MechTools";
import { LEVEL_NAME, routeName, trapName, type Project } from "./model";
import { edit } from "./store";
import { Check, Combo, Num, Opt, Pick, Section, Seg, Txt, type Option } from "./ui";

type Event = DirectorTrigger["event"];
type Kind = DirectorAction["action"];
const listed = (labels: Record<string, string>) => Object.entries(labels).map(([value, label]) => ({ value, label }));

const STARTERS: Record<Event, (project: Project) => Partial<DirectorTrigger>> = {
  battle_start: () => ({}),
  time: () => ({ at: 15 }),
  periodic: () => ({ interval: 10, start_delay: 5 }),
  wave_start: () => ({ wave: 1 }),
  wave_clear: () => ({ wave: 1 }),
  unit_hp_below: () => ({ unit: "", ratio: 0.5 }),
  unit_phase_change: () => ({ unit: "", phase: 1 }),
  unit_dead: () => ({ unit: "", count: 1 }),
  var_changed: (project) => ({ key: Object.keys(project.vars)[0] ?? "阶段", equals: 1 }),
  custom_event: () => ({ name: "阶段切换" }),
};
const BUILDABLE = [{ value: "NONE", label: "无" }, { value: "MELEE", label: "近战" }, { value: "RANGED", label: "远程" }, { value: "ALL", label: "全部" }] as const;

interface Lists {
  enemies: Option[];
  tiles: Option[];
}
interface PartProps<Item> {
  project: Project;
  item: Item;
  change: (recipe: (draft: Item) => void, key?: string) => void;
  lists: Lists;
}

const EnemyField = ({ label, value, lists, onChange }: { label: string; value: string; lists: Lists; onChange: (value: string) => void }) => (
  <Combo label={label} value={value} options={lists.enemies} custom="使用编号" onChange={onChange} />
);

function TriggerFields({ project, item: on, change, lists }: PartProps<DirectorTrigger>) {
  const set = (patch: Partial<DirectorTrigger>, key?: string) => change((draft) => { Object.assign(draft, patch); }, key);
  const unit = on.event === "unit_hp_below" || on.event === "unit_phase_change" || on.event === "unit_dead";
  return (
    <>
      <Pick
        label="触发时机" value={on.event} options={listed(DIRECTOR_TRIGGER_LABELS)}
        onChange={(value) => change((draft) => {
          for (const key of Object.keys(draft) as (keyof DirectorTrigger)[]) if (key !== "event") delete draft[key];
          Object.assign(draft, { event: value }, STARTERS[value as Event](project));
        })}
      />
      {on.event === "time" && <Num label="战斗开始后" value={on.at ?? 0} max={9999} step={0.5} unit="s" onChange={(at) => set({ at })} />}
      {on.event === "periodic" && (
        <div className="grid2">
          <Num label="每隔" value={on.interval ?? 10} min={0.1} max={9999} step={0.5} unit="s" onChange={(interval) => set({ interval })} />
          <Num label="首次等待" value={on.start_delay ?? 0} max={9999} step={0.5} unit="s" onChange={(start_delay) => set({ start_delay })} />
          <Opt label="最多几次" value={on.max_count} base="不限" min={1} onChange={(value) => change((draft) => { if (value === undefined) delete draft.max_count; else draft.max_count = Number(value); })} />
        </div>
      )}
      {(on.event === "wave_start" || on.event === "wave_clear") && <Num label="第几波" value={on.wave ?? 1} min={1} onChange={(wave) => set({ wave })} />}
      {unit && <EnemyField label="哪个敌人" value={on.unit ?? ""} lists={lists} onChange={(value) => set({ unit: value })} />}
      {on.event === "unit_hp_below" && <Num label="生命低于" value={Math.round((on.ratio ?? 0.5) * 10000) / 100} max={100} step={5} unit="%" onChange={(value) => set({ ratio: Math.round(value * 100) / 10000 })} />}
      {on.event === "unit_phase_change" && <Num label="进入第几阶段" value={on.phase ?? 1} onChange={(phase) => set({ phase })} />}
      {on.event === "unit_dead" && <Num label="击败几个" value={on.count ?? 1} min={1} onChange={(count) => set({ count })} />}
      {on.event === "var_changed" && (
        <div className="grid2">
          <Txt label="变量" value={on.key ?? ""} list={Object.keys(project.vars)} onChange={(key) => set({ key }, "on-key")} />
          <Opt label="变成" text value={on.equals === undefined || on.equals === null ? undefined : String(on.equals)} base="任意值" onChange={(value) => set({ equals: value === undefined ? null : autoValue(String(value)) })} />
        </div>
      )}
      {on.event === "custom_event" && <Txt label="信号名" value={on.name ?? ""} onChange={(name) => set({ name }, "on-name")} />}
    </>
  );
}

function RegionField({ project, item, change }: Omit<PartProps<DirectorAction>, "lists">) {
  const names = Object.keys(project.regions);
  const custom = item.region && typeof item.region === "object";
  const value = custom ? "*" : (item.region as string | undefined) ?? "";
  const options = [
    ...(custom ? [{ value: "*", label: "规则自带的范围" }] : []),
    ...(value === "" ? [{ value: "", label: names.length ? "选择选区" : "还没有选区" }] : []),
    ...[...new Set([...names, ...(custom || !value ? [] : [value])])].map((name) => ({ value: name, label: names.includes(name) ? name : `${name}（已不存在）` })),
  ];
  return (
    <>
      <Pick label="哪个选区" value={value} options={options} onChange={(next) => next !== "*" && change((draft) => { draft.region = next; })} />
      {!names.length && <p className="note top">先用选区工具在图上圈一片格子。</p>}
    </>
  );
}

function ActionFields({ project, item, change, lists }: PartProps<DirectorAction>) {
  const set = (patch: Partial<DirectorAction>, key?: string) => change((draft) => { Object.assign(draft, patch); }, key);
  const text = (label: string, field: "bgm" | "signal" | "name", placeholder: string) => <Txt label={label} value={item[field] ?? ""} placeholder={placeholder} onChange={(value) => set({ [field]: value }, field)} />;
  const duration = (label: string, fallback: number) => <Num label={label} value={item.duration ?? fallback} max={99} step={0.1} unit="s" onChange={(value) => set({ duration: value })} />;
  const grid = item.target_grid ?? [Math.floor(project.height / 2), Math.floor(project.width / 2)];
  const deploy = (fallback: NonNullable<DirectorAction["buildable"]>) => (
    <>
      <div className="field"><span>部署</span><Seg label="部署" value={item.buildable ?? fallback} options={[...BUILDABLE]} onChange={(buildable) => set({ buildable })} /></div>
      <Check label="敌人可以通过" checked={item.passable ?? true} onChange={(passable) => set({ passable })} />
    </>
  );
  switch (item.action) {
    case "tile.set_state":
      return (
        <>
          <RegionField project={project} item={item} change={change} />
          {deploy("MELEE")}
          <Check label="选区可见" note="取消就是塌掉、消失" checked={item.visible ?? true} onChange={(visible) => set({ visible })} />
          <div className="grid2">
            <Pick label="过渡" value={item.transition?.type ?? "dissolve"} options={[{ value: "dissolve", label: "渐变" }, { value: "instant", label: "立即" }]} onChange={(type) => set({ transition: { duration: 1, ...item.transition, type: type as "dissolve" | "instant" } })} />
            <Num label="过渡时间" value={item.transition?.duration ?? 1} max={99} step={0.1} unit="s" onChange={(value) => set({ transition: { type: "dissolve", ...item.transition, duration: value } })} />
          </div>
        </>
      );
    case "tile.set_tile_type":
      return (
        <>
          <RegionField project={project} item={item} change={change} />
          <Combo label="变成什么地块" value={item.tile_key ?? "tile_hole"} options={lists.tiles} onChange={(tile_key) => set({ tile_key })} />
          <div className="field"><span>高度</span><Seg label="高度" value={item.height_type ?? "LOWLAND"} options={[{ value: "LOWLAND", label: "低地" }, { value: "HIGHLAND", label: "高台" }]} onChange={(height_type) => set({ height_type })} /></div>
          {deploy("MELEE")}
        </>
      );
    case "visual_layer.set_active":
      return (
        <>
          <Pick label="图层" value={item.layer ?? ""} options={[{ value: "", label: project.visual_layers.length ? "选择图层" : "还没有图层，在摆件里新建" }, ...[...new Set([...project.visual_layers.map((layer) => layer.name), ...(item.layer ? [item.layer] : [])])].map((name) => ({ value: name, label: name }))]} onChange={(layer) => set({ layer })} />
          <Check label="显示这一层" checked={item.visible ?? true} onChange={(visible) => set({ visible })} />
        </>
      );
    case "camera.move":
      return (
        <div className="grid3">
          <Num label="看向行" value={grid[0]} max={project.height - 1} onChange={(row) => set({ target_grid: [row, grid[1]] })} />
          <Num label="看向列" value={grid[1]} max={project.width - 1} onChange={(col) => set({ target_grid: [grid[0], col] })} />
          {duration("用时", 1.2)}
        </div>
      );
    case "camera.shake":
      return <div className="grid2"><Num label="强度" value={item.intensity ?? 0.5} max={20} step={0.1} onChange={(intensity) => set({ intensity })} />{duration("持续", 0.5)}</div>;
    case "units.clear": {
      const mode = item.characters?.mode ?? "force_withdraw";
      const mask = item.enemies?.enemy_level_mask ?? [];
      return (
        <>
          <div className="field"><span>场上干员</span><Seg label="场上干员" value={mode} options={[{ value: "none", label: "不动" }, { value: "force_withdraw", label: "撤退" }, { value: "kill", label: "击倒" }]} onChange={(value) => set({ characters: { respawn_ratio: 0.5, ...item.characters, mode: value } })} /></div>
          {mode !== "none" && <Num label="再部署时间倍率" value={item.characters?.respawn_ratio ?? 0.5} max={10} step={0.1} unit="×" onChange={(respawn_ratio) => set({ characters: { mode, respawn_ratio } })} />}
          <div className="field"><span>场上敌人</span><Seg label="场上敌人" value={item.enemies?.mode ?? "none"} options={[{ value: "none", label: "不动" }, { value: "kill", label: "清除" }]} onChange={(value) => set({ enemies: value === "none" ? { mode: "none" } : { ...item.enemies, mode: value } })} /></div>
          {item.enemies?.mode === "kill" && (
            <div className="field chips">
              <span>只清除这些级别，都不选就是全部</span>
              <div className="chip-row">
                {(Object.keys(LEVEL_NAME) as EnemyLevelType[]).map((level) => (
                  <button
                    key={level} type="button" aria-pressed={mask.includes(level)}
                    onClick={() => change((draft) => {
                      const next = mask.includes(level) ? mask.filter((value) => value !== level) : [...mask, level];
                      if (next.length) draft.enemies!.enemy_level_mask = next;
                      else delete draft.enemies!.enemy_level_mask;
                    })}
                  >
                    {LEVEL_NAME[level]}
                  </button>
                ))}
              </div>
            </div>
          )}
        </>
      );
    }
    case "waves.trigger_branch": {
      const names = Object.keys(project.branches);
      return <Pick label="哪个分支" value={item.branch ?? ""} options={[...(item.branch && names.includes(item.branch) ? [] : [{ value: item.branch ?? "", label: item.branch ? `${item.branch}（已不存在）` : names.length ? "选择分支" : "还没有分支，在编排里新建" }]), ...names.map((name) => ({ value: name, label: name }))]} onChange={(branch) => set({ branch })} />;
    }
    case "routes.redirect":
      return (
        <>
          <EnemyField label="哪种敌人，不选就是全部" value={item.enemy ?? ""} lists={lists} onChange={(enemy) => set({ enemy })} />
          <Pick
            label="改走哪条路线" value={String(item.route_index ?? 0)}
            options={[...(project.routes[item.route_index ?? 0] ? [] : [{ value: String(item.route_index ?? 0), label: `${routeName("routes", item.route_index ?? 0)}（已不存在）` }]), ...project.routes.flatMap((route, index) => (route ? [{ value: String(index), label: routeName("routes", index) }] : []))]}
            onChange={(value) => set({ route_index: Number(value) })}
          />
        </>
      );
    case "predefined.activate":
    case "predefined.withdraw": {
      const traps = project.traps.filter((trap) => trap.alias);
      return <Combo label="哪个装置" value={item.alias ?? ""} options={traps.map((trap) => ({ value: trap.alias!, label: trapName(trap.trap_id), note: trap.alias! }))} custom="使用别名" onChange={(alias) => set({ alias })} />;
    }
    case "audio.play_bgm":
      return text("BGM 名称", "bgm", "BGM 事件名");
    case "audio.play_se":
      return text("音效信号", "signal", "音效事件名");
    case "lighting.set":
      return <div className="grid2"><Num label="曝光" value={item.exposure ?? 0.85} max={10} step={0.05} onChange={(exposure) => set({ exposure })} />{duration("过渡", 1.5)}</div>;
    case "var.set":
      return (
        <div className="grid2">
          <Txt label="变量" value={item.key ?? ""} list={Object.keys(project.vars)} onChange={(key) => set({ key }, "var")} />
          <Opt label="改成" text base="填一个值" value={item.value === undefined ? undefined : String(item.value)} onChange={(value) => change((draft) => { if (value === undefined) delete draft.value; else draft.value = autoValue(String(value)); })} />
        </div>
      );
    case "event.emit":
      return text("信号名", "name", "其他规则用这个名字接收");
    default:
      return null;
  }
}

const STEPS: Partial<Record<Kind, (project: Project) => Partial<DirectorAction>>> = {
  "tile.set_state": (project) => ({ region: Object.keys(project.regions)[0] ?? "" }),
  "tile.set_tile_type": (project) => ({ region: Object.keys(project.regions)[0] ?? "", tile_key: "tile_hole", height_type: "LOWLAND", buildable: "NONE", passable: true }),
  "waves.trigger_branch": (project) => ({ branch: Object.keys(project.branches)[0] ?? "" }),
  "routes.redirect": (project) => ({ route_index: Math.max(0, project.routes.findIndex(Boolean)) }),
};

export function RuleEditor({ project, index }: { project: Project; index: number }) {
  const enemies = useCatalogStore((state) => state.enemiesCatalog);
  const tiles = useCatalogStore((state) => state.tilesCatalog);
  const lists = useMemo((): Lists => {
    const here = new Set([...project.enemies.map((item) => item.id), ...project.waves.flatMap((wave) => wave.fragments.flatMap((fragment) => fragment.actions.filter((action) => action.actionType === 0).map((action) => action.key)))]);
    const option = (item: (typeof enemies)[number]): Option => ({ value: item.id, label: item.name || item.id, icon: item.icon_url, group: here.has(item.id) ? "本关敌人" : "全部敌人" });
    const options = enemies.map(option);
    return { enemies: [...options.filter((item) => here.has(item.value)), ...options.filter((item) => !here.has(item.value))], tiles: tiles.map((item) => ({ value: item.tile_key, label: item.name, note: item.tile_key.slice(5) })) };
  }, [enemies, tiles, project.enemies, project.waves]);
  const rule = project.director[index];
  if (!rule) return null;
  const change = (recipe: (draft: DirectorRule) => void, key: string | null = null) => edit((draft) => recipe(draft.director[index]), key && `rule-${index}-${key}`);
  const conditions = rule.if ?? [];
  const move = (from: number, to: number) => change((draft) => { draft.do.splice(to, 0, ...draft.do.splice(from, 1)); });
  return (
    <>
      <Head title={rule.id || "未命名规则"} sub="阶段规则" removable />
      <Section title="规则">
        <Txt label="名称" value={rule.id} onChange={(id) => change((draft) => { draft.id = id; }, "id")} />
        <Check label="只触发一次" checked={rule.once} onChange={(once) => change((draft) => { draft.once = once; })} />
      </Section>
      <Section title="什么时候">
        <TriggerFields project={project} item={rule.on} lists={lists} change={(recipe, key) => change((draft) => recipe(draft.on), key)} />
      </Section>
      <Section title="还要满足" aside={<button type="button" className="btn small" onClick={() => change((draft) => { (draft.if ??= []).push({ var: Object.keys(project.vars)[0] ?? "阶段", op: "eq", value: 1 }); })}><Plus size={13} /> 加条件</button>}>
        {conditions.map((condition, at) => (
          <div key={at} className="condition">
            <Txt label="变量" value={condition.var} list={Object.keys(project.vars)} onChange={(value) => change((draft) => { draft.if![at].var = value; }, `if-${at}`)} />
            <Pick label="比较" value={condition.op} options={listed(DIRECTOR_OP_LABELS)} onChange={(op) => change((draft) => { draft.if![at].op = op as DirectorCondition["op"]; })} />
            <Opt label="值" text value={String(condition.value)} onChange={(value) => change((draft) => { draft.if![at].value = autoValue(String(value ?? "")); })} />
            <button type="button" className="btn icon ghost tiny" aria-label="删除条件" onClick={() => change((draft) => { draft.if!.splice(at, 1); })}><Trash2 size={13} /></button>
          </div>
        ))}
        {!conditions.length && <p className="empty">没有附加条件。</p>}
      </Section>
      <Section title="做什么" aside={<button type="button" className="btn small" onClick={() => change((draft) => { draft.do.push({ action: "tile.set_tile_type", ...STEPS["tile.set_tile_type"]!(project) }); })}><Plus size={13} /> 加一步</button>}>
        {rule.do.map((item, at) => (
          <div key={`${at}${item.action}`} className="card">
            <header>
              <b>第 {at + 1} 步</b>
              <button type="button" className="btn icon ghost tiny" aria-label="上移" disabled={at === 0} onClick={() => move(at, at - 1)}><ArrowUp size={13} /></button>
              <button type="button" className="btn icon ghost tiny" aria-label="下移" disabled={at === rule.do.length - 1} onClick={() => move(at, at + 1)}><ArrowDown size={13} /></button>
              <button type="button" className="btn icon ghost tiny" aria-label={`删除第 ${at + 1} 步`} onClick={() => change((draft) => { draft.do.splice(at, 1); })}><Trash2 size={13} /></button>
            </header>
            <Pick label="动作" value={item.action} options={listed(DIRECTOR_ACTION_LABELS)} onChange={(action) => change((draft) => { draft.do[at] = { action: action as Kind, delay: item.delay ?? 0, ...STEPS[action as Kind]?.(project) }; })} />
            <Num label="触发后等待" value={item.delay ?? 0} max={9999} step={0.5} unit="s" onChange={(delay) => change((draft) => { draft.do[at].delay = delay; })} />
            <ActionFields project={project} item={item} lists={lists} change={(recipe, key) => change((draft) => recipe(draft.do[at]), key && `${at}-${key}`)} />
          </div>
        ))}
        {!rule.do.length && <p className="empty">还没有动作，触发了也不会发生什么。</p>}
      </Section>
    </>
  );
}
