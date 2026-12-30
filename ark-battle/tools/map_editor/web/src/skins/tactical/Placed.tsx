import { useWorkspaceStore } from "../../store/workspaceStore";
import { useCatalogStore } from "../../store/catalogStore";
import { DIRECTION_LABELS } from "../../engine/labels";
import type { LightPlacement, PropPlacement, TrapPlacement, WaterPlacement } from "../../types/project";
import { Head } from "./Head";
import { cellName, moveProp, propUrl, regionCells, trapName, trapOf, type Project } from "./model";
import { LIGHT_NAME } from "./SceneTools";
import { edit, select, setTool, showRegion, useStore } from "./store";
import { Check, Num, Pick, Section, Seg, Txt } from "./ui";

type Vector = [number, number, number];
const AXES = ["X", "Y", "Z"];
const DIRECTIONS = (["UP", "RIGHT", "DOWN", "LEFT"] as TrapPlacement["direction"][]).map((value) => ({ value, label: DIRECTION_LABELS[value] }));

export function PropPanel({ project, index }: { project: Project; index: number }) {
  const item = project.props[index];
  if (!item) return null;
  const patch = (recipe: (draft: PropPlacement) => void) => edit((draft) => recipe(draft.props[index]));
  const triple = (title: string, field: "offset" | "rotation_deg" | "scale", fallback: Vector, step: number, labels = AXES) => {
    const value = item[field] ?? fallback;
    return (
      <Section title={title}>
        <div className="grid3">
          {labels.map((label, axis) => (
            <Num key={label} label={label} value={value[axis] ?? fallback[axis]} min={-9999} max={9999} step={step} onChange={(next) => patch((draft) => { draft[field] = value.map((old, at) => (at === axis ? next : old)) as Vector; })} />
          ))}
        </div>
      </Section>
    );
  };
  return (
    <>
      <Head title={item.name || item.prop_id} sub={`摆件，在 ${cellName(project, Math.round(item.row), Math.round(item.col))}，可拖动`} removable />
      <div className="portrait"><img src={propUrl(project, item)} alt="" /></div>
      <Section title="位置">
        <div className="grid2">
          <Num label="行" value={item.row} min={-99} max={99} onChange={(row) => patch((draft) => moveProp(draft, row, draft.col))} />
          <Num label="列" value={item.col} min={-99} max={99} onChange={(col) => patch((draft) => moveProp(draft, draft.row, col))} />
        </div>
        <Pick label="图层" value={item.layer ?? ""} options={[{ value: "", label: "不分图层，始终显示" }, ...[...new Set([...project.visual_layers.map((layer) => layer.name), ...(item.layer ? [item.layer] : [])])].map((name) => ({ value: name, label: name }))]} onChange={(layer) => patch((draft) => { draft.layer = layer || null; })} />
      </Section>
      {triple("微调，单位是格", "offset", [0, 0, 0], 0.1, ["左右", "上下", "高度"])}
      {triple("旋转，单位是度", "rotation_deg", [0, 0, 0], 15)}
      {triple("缩放", "scale", [1, 1, 1], 0.1)}
    </>
  );
}

export function TrapPanel({ project, index }: { project: Project; index: number }) {
  const trap = project.traps[index];
  if (!trap) return null;
  const info = trapOf(trap.trap_id);
  const patch = (value: Partial<TrapPlacement>, key: string | null = null) => edit((draft) => { Object.assign(draft.traps[index], value); }, key);
  return (
    <>
      <Head title={trapName(trap.trap_id)} sub={`装置，在 ${cellName(project, trap.row, trap.col)}，可拖动`} removable />
      <Section title="装置">
        <div className="grid2">
          <Num label="行" value={trap.row} max={project.height - 1} onChange={(row) => patch({ row })} />
          <Num label="列" value={trap.col} max={project.width - 1} onChange={(col) => patch({ col })} />
        </div>
        <div className="field">
          <span>朝向</span>
          <Seg label="朝向" value={trap.direction} options={DIRECTIONS} onChange={(direction) => patch({ direction })} />
        </div>
        <Txt label="别名，供编排、规则和词条引用" value={trap.alias ?? ""} placeholder="没有别名就引用不到它" onChange={(alias) => patch({ alias: alias || null }, `alias-${index}`)} />
        <Check label="开局隐藏" note="等事件、规则或词条激活" checked={Boolean(trap.hidden)} onChange={(hidden) => patch({ hidden })} />
      </Section>
      <Section title="技能">
        <div className="grid2">
          <Num label="第几个技能，从 0 数" value={trap.skill_index ?? 0} max={3} onChange={(skill_index) => patch({ skill_index })} />
          <Num label="技能等级" value={trap.main_skill_lvl ?? 1} min={1} max={10} onChange={(main_skill_lvl) => patch({ main_skill_lvl })} />
        </div>
      </Section>
      {trap.extra_bb && trap.extra_bb.length > 0 && (
        <Section title="附加参数">
          {trap.extra_bb.map((pair) => <p key={pair.key} className="line-row"><span>{pair.key}</span><em>{pair.valueStr ?? pair.value ?? 0}</em></p>)}
        </Section>
      )}
      {info?.desc && <p className="desc">{info.desc}</p>}
    </>
  );
}

export function WaterFields({ project, index }: { project: Project; index: number }) {
  const styles = useCatalogStore((state) => state.waters);
  const water = project.waters[index];
  if (!water) return null;
  const patch = (value: Partial<WaterPlacement>, key: string | null = null) => edit((draft) => { Object.assign(draft.waters[index], value); }, key);
  const surface = water.surface_z ?? -0.025;
  const depth = water.basin_depth ?? 0;
  const style = styles.find((item) => (item.water_key ?? item.water_id) === water.water);
  const form = surface === -0.025 && depth === 0 ? "shallow" : surface === 0.12 && depth === 0.5 ? "deep" : "own";
  return (
    <>
      <Head title={water.name || `水面 ${index + 1}`} sub={style?.label ?? water.water ?? "清澈浅水"} removable />
      <Section title="范围">
        <div className="grid2">
          <Num label="从第几行" value={water.r0} max={project.height - 1} onChange={(r0) => patch({ r0 })} />
          <Num label="到第几行" value={water.r1} max={project.height - 1} onChange={(r1) => patch({ r1 })} />
          <Num label="从第几列" value={water.c0} max={project.width - 1} onChange={(c0) => patch({ c0 })} />
          <Num label="到第几列" value={water.c1} max={project.width - 1} onChange={(c1) => patch({ c1 })} />
        </div>
      </Section>
      <Section title="形态">
        <Seg
          label="水面形态" value={form} options={[{ value: "shallow", label: "浅水漫过地面" }, { value: "deep", label: "深水凹池" }, ...(form === "own" ? [{ value: "own", label: "自定" }] : [])]}
          onChange={(value) => value !== "own" && patch(value === "shallow" ? { surface_z: -0.025, basin_depth: 0 } : { surface_z: 0.12, basin_depth: 0.5 })}
        />
        <p className="note">普通地面用浅水，深水区和地穴用凹池。</p>
        <div className="grid2 spaced">
          <Num label="水面高度" value={surface} min={-5} max={5} step={0.01} onChange={(surface_z) => patch({ surface_z })} />
          <Num label="池深" value={depth} max={5} step={0.05} onChange={(basin_depth) => patch({ basin_depth })} />
        </div>
      </Section>
    </>
  );
}

const toHex = (color: Vector) => `#${color.map((value) => Math.round(Math.max(0, Math.min(1, value)) * 255).toString(16).padStart(2, "0")).join("")}`;
const fromHex = (hex: string) => [1, 3, 5].map((at) => Math.round((parseInt(hex.slice(at, at + 2), 16) / 255) * 1000) / 1000) as Vector;

export function LightFields({ project, index }: { project: Project; index: number }) {
  const light = project.lights[index];
  if (!light) return null;
  const patch = (value: Partial<LightPlacement>, key: string | null = null) => edit((draft) => { Object.assign(draft.lights[index], value); }, key);
  return (
    <>
      <Head title={light.name || `光源 ${index + 1}`} sub={`${LIGHT_NAME[light.kind]}，在 ${cellName(project, Math.round(light.row), Math.round(light.col))}，可拖动`} removable />
      <Section title="光源">
        <label className="field"><span>颜色</span><input type="color" value={toHex(light.color)} onChange={(event) => patch({ color: fromHex(event.target.value) }, `light-color-${index}`)} /></label>
        <div className="grid2">
          <Num label="强度" value={light.intensity} max={50} step={0.2} onChange={(intensity) => patch({ intensity })} />
          <Num label="照射半径" value={light.range} max={99} step={0.5} unit="格" onChange={(range) => patch({ range })} />
          <Num label="悬空高度" value={light.height} max={50} step={0.2} onChange={(height) => patch({ height })} />
          {light.kind === "spot" && <Num label="张角" value={light.spot_angle ?? 55} min={1} max={179} step={5} unit="°" onChange={(spot_angle) => patch({ spot_angle })} />}
          <Num label="行" value={light.row} max={project.height - 1} onChange={(row) => patch({ row })} />
          <Num label="列" value={light.col} max={project.width - 1} onChange={(col) => patch({ col })} />
          {light.kind === "area_panel" && <Num label="到第几行" value={light.r1 ?? light.row} max={project.height - 1} onChange={(r1) => patch({ r1 })} />}
          {light.kind === "area_panel" && <Num label="到第几列" value={light.c1 ?? light.col} max={project.width - 1} onChange={(c1) => patch({ c1 })} />}
        </div>
      </Section>
    </>
  );
}

export function RegionFields({ project, name }: { project: Project; name: string }) {
  const tool = useStore((state) => state.tool);
  const visible = useWorkspaceStore((state) => state.showRegions2D && !state.hiddenRegions2D[name]);
  const region = project.regions[name];
  if (!region) return null;
  const users = project.director.map((rule, index) => ({ rule, index })).filter(({ rule }) => rule.do.some((action) => action.region === name));
  const count = regionCells(region).size;
  return (
    <>
      <Head title={name} sub={`选区，${count} 格`} removable />
      <Section title="范围">
        <p className="note top">{tool === "region" ? "在图上点击或拖动来增减格子。" : "用选区工具可以在图上增减格子。"}</p>
        <div className="pair">
          {tool !== "region" && <button type="button" className="btn" onClick={() => { setTool("region"); useStore.setState((state) => ({ pick: { ...state.pick, region: name }, selection: { kind: "region", name } })); }}>在图上涂</button>}
          <button type="button" className="btn" disabled={!count} onClick={() => edit((draft) => { draft.regions[name].tiles = []; draft.regions[name].rects = []; })}>清空</button>
        </div>
        <Check label="在图上显示" checked={visible} onChange={(checked) => showRegion(name, checked)} />
      </Section>
      <Section title="用到它的规则">
        {users.length ? (
          <div className="rows">{users.map(({ rule, index }) => <button key={index} type="button" onClick={() => { if (tool !== "rule") setTool("rule"); select({ kind: "rule", index }); }}><span>{rule.id}</span></button>)}</div>
        ) : (
          <p className="empty">还没有规则用到它。</p>
        )}
      </Section>
    </>
  );
}

