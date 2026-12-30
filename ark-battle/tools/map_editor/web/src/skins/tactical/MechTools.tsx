import { Eye, EyeOff, Plus, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { computeLocalComponentHints } from "../../engine/hints";
import {
  CAMERA_FOV_MAX, CAMERA_FOV_MIN, CAMERA_MODE_OPTIONS, CAMERA_VIEW_LEVELS, CAMERA_VIEW_MODE_OPTIONS, DEFAULT_CAMERA_FOV, DEFAULT_CUSTOM_CAMERA_VIEW_POS, DIRECTOR_TRIGGER_LABELS, REGION_PALETTE, VISION_MODE_OPTIONS,
  formatThemeDisplayName,
} from "../../engine/labels";
import { useCatalogStore } from "../../store/catalogStore";
import { useProjectStore } from "../../store/projectStore";
import { useWorkspaceStore } from "../../store/workspaceStore";
import type { CameraComponentSpec, CameraViewMode } from "../../types/project";
import { regionCells } from "./model";
import { addRegion, edit, run, select, showRegion, toast, useParts, useStore } from "./store";
import { Check, Chips, Num, Pick, Section } from "./ui";

export const autoValue = (raw: string): string | number | boolean =>
  raw === "true" ? true : raw === "false" ? false : raw.trim() === "" || Number.isNaN(Number(raw)) ? raw : Number(raw);

export function RegionPanel() {
  const { project, pick, selection } = useParts("project", "pick", "selection");
  const shown = useWorkspaceStore((state) => state.showRegions2D);
  const hidden = useWorkspaceStore((state) => state.hiddenRegions2D);
  const [name, setName] = useState("");
  const names = Object.keys(project.regions);
  const active = selection?.kind === "region" ? selection.name : pick.region;
  return (
    <Section title="选区" aside={names.length > 1 && <Check label="显示" checked={shown} onChange={() => useWorkspaceStore.getState().toggleShowRegions2D()} />}>
      <p className="note top">给一片格子起名字，阶段规则可以整片开关、清场。选中一个选区后在图上涂，从已选的格子起笔就是擦除。</p>
      {names.map((item, index) => {
        const visible = shown && !hidden[item];
        return (
          <div key={item} className="line-row" data-active={active === item || undefined}>
            <i className="swatch" style={{ background: REGION_PALETTE[index % REGION_PALETTE.length] }} />
            <button type="button" onClick={() => { useStore.setState((state) => ({ pick: { ...state.pick, region: item } })); select({ kind: "region", name: item }); }}>{item}</button>
            <em>{regionCells(project.regions[item]).size} 格</em>
            <button type="button" className="btn icon ghost tiny" aria-label={visible ? `隐藏 ${item}` : `显示 ${item}`} onClick={() => showRegion(item, !visible)}>{visible ? <Eye size={14} /> : <EyeOff size={14} />}</button>
          </div>
        );
      })}
      <form className="add-row" onSubmit={(event) => { event.preventDefault(); addRegion(name); setName(""); }}>
        <input value={name} placeholder="新选区名称" aria-label="新选区名称" onChange={(event) => setName(event.target.value)} />
        <button type="submit" className="btn"><Plus size={14} /> 新建</button>
      </form>
    </Section>
  );
}

export function RulePanel() {
  const { project, selection } = useParts("project", "selection");
  const [key, setKey] = useState("");
  const [value, setValue] = useState("0");
  const add = () => {
    let count = project.director.length + 1;
    while (project.director.some((rule) => rule.id === `阶段规则_${count}`)) count++;
    edit((draft) => {
      draft.director.push({
        id: `阶段规则_${count}`, once: true, on: { event: "time", at: 15 },
        do: [{ delay: 0, action: "tile.set_state", region: Object.keys(draft.regions)[0] ?? "", buildable: "ALL", passable: true, visible: true, transition: { type: "dissolve", duration: 1 } }],
      });
    });
    select({ kind: "rule", index: project.director.length });
  };
  const vars = Object.entries(project.vars);
  return (
    <>
      <Section title="阶段规则" aside={<button type="button" className="btn small" onClick={add}><Plus size={14} /> 新建</button>}>
        {project.director.length ? (
          <div className="rows">
            {project.director.map((rule, index) => (
              <button key={index} type="button" className="two-line" aria-pressed={selection?.kind === "rule" && selection.index === index} onClick={() => select({ kind: "rule", index })}>
                <span>{rule.id}<small>{DIRECTOR_TRIGGER_LABELS[rule.on.event] ?? rule.on.event}</small></span>
                <em>{rule.do.length} 步</em>
              </button>
            ))}
          </div>
        ) : (
          <p className="empty">还没有规则。规则能在战斗中途改地形、清场、推镜头、触发分支出怪。</p>
        )}
      </Section>
      <Section title="阶段变量">
        {vars.map(([name, current]) => (
          <div key={name} className="line-row">
            <span title={name}>{name}</span>
            <input
              className="short" key={String(current)} defaultValue={String(current)} aria-label={`${name}的初值`}
              onBlur={(event) => { const next = autoValue(event.target.value); if (next !== current) edit((draft) => { draft.vars[name] = next; }); }}
              onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
            />
            <button type="button" className="btn icon ghost tiny" aria-label={`删除变量 ${name}`} onClick={() => edit((draft) => { delete draft.vars[name]; })}><Trash2 size={13} /></button>
          </div>
        ))}
        <form className="add-row" onSubmit={(event) => { event.preventDefault(); if (!key.trim()) return; edit((draft) => { draft.vars[key.trim()] = autoValue(value); }); setKey(""); }}>
          <input value={key} placeholder="变量名" aria-label="变量名" onChange={(event) => setKey(event.target.value)} />
          <input className="short" value={value} placeholder="初值" aria-label="初值" onChange={(event) => setValue(event.target.value)} />
          <button type="submit" className="btn icon" aria-label="添加变量" disabled={!key.trim()}><Plus size={14} /></button>
        </form>
      </Section>
    </>
  );
}

const Vector = ({ labels, value, step, onChange }: { labels: string[]; value: [number, number, number]; step: number; onChange: (value: [number, number, number]) => void }) => (
  <div className="grid3">
    {labels.map((label, axis) => <Num key={label} label={label} value={value[axis] ?? 0} min={-999} max={999} step={step} onChange={(next) => onChange(value.map((old, at) => (at === axis ? next : old)) as [number, number, number])} />)}
  </div>
);

function CameraFields() {
  const project = useStore((state) => state.project);
  const { camera } = project.components;
  const set = (patch: Partial<CameraComponentSpec>, drop: (keyof CameraComponentSpec)[] = []) => {
    const next: CameraComponentSpec = { ...camera, ...patch };
    drop.forEach((key) => delete next[key]);
    run(() => useProjectStore.getState().setCameraComponent(next));
  };
  const mode = camera.view_mode ?? "auto";
  const start: [number, number] = camera.start_grid ?? [Math.floor(project.height / 2), Math.floor(project.width / 2)];
  const setMode = (view_mode: CameraViewMode) => {
    if (view_mode !== "custom") return set({ view_mode }, ["view_pos", "fov"]);
    set({ view_mode, view_pos: camera.view_pos ?? CAMERA_VIEW_MODE_OPTIONS.find((item) => item.value === mode)?.pos ?? DEFAULT_CUSTOM_CAMERA_VIEW_POS });
  };
  return (
    <Section title="镜头">
      <Pick
        label="方式" value={camera.type} options={CAMERA_MODE_OPTIONS}
        onChange={(value) => set({ type: value as CameraComponentSpec["type"], ...(value === "draggable" && { view_level: camera.view_level ?? 2 }), ...(value === "scripted_move" && { move_time: camera.move_time ?? 1.2 }) })}
      />
      <p className="note top">{CAMERA_MODE_OPTIONS.find((item) => item.value === camera.type)?.desc}</p>
      {camera.type === "draggable" && (
        <>
          <Pick label="镜头远近" value={String(camera.view_level ?? 2)} options={CAMERA_VIEW_LEVELS.map((item) => ({ value: String(item.value), label: item.label }))} onChange={(value) => set({ view_level: Number(value) })} />
          <div className="grid2">
            <Num label="开局看向第几行" value={start[0]} max={project.height - 1} onChange={(row) => set({ start_grid: [row, start[1]] })} />
            <Num label="开局看向第几列" value={start[1]} max={project.width - 1} onChange={(col) => set({ start_grid: [start[0], col] })} />
          </div>
        </>
      )}
      {camera.type === "scripted_move" && (
        <>
          <Num label="默认推镜时间" value={camera.move_time ?? 1.2} step={0.1} unit="s" onChange={(move_time) => set({ move_time })} />
          <Vector labels={["开局偏移 X", "Y", "Z"]} value={camera.origin_offset ?? [0, 0, 0]} step={0.5} onChange={(origin_offset) => set({ origin_offset })} />
        </>
      )}
      {camera.type !== "draggable" && (
        <>
          <Pick label="取景范围" value={mode} options={CAMERA_VIEW_MODE_OPTIONS} onChange={(value) => setMode(value as CameraViewMode)} />
          {mode === "custom" && (
            <>
              <Vector labels={["镜头 X", "Y", "Z"]} value={camera.view_pos ?? DEFAULT_CUSTOM_CAMERA_VIEW_POS} step={0.1} onChange={(view_pos) => set({ view_pos })} />
              <Num label="视角（FOV）" value={camera.fov ?? DEFAULT_CAMERA_FOV} min={CAMERA_FOV_MIN} max={CAMERA_FOV_MAX} onChange={(fov) => (fov === DEFAULT_CAMERA_FOV ? set({}, ["fov"]) : set({ fov }))} />
            </>
          )}
        </>
      )}
    </Section>
  );
}

export function EnvPanel() {
  const project = useStore((state) => state.project);
  const themes = useCatalogStore((state) => state.themes);
  const dismissed = useWorkspaceStore((state) => state.dismissedHintIds);
  const hints = useMemo(() => computeLocalComponentHints(project, themes).filter((hint) => !dismissed.includes(hint.id)), [project, themes, dismissed]);
  const extras = project.imported_level_extras ?? {};
  const count = (key: string) => (Array.isArray(extras[key]) ? (extras[key] as unknown[]).length : 0);
  const named = (key: string) => typeof extras[key] === "string" && Boolean((extras[key] as string).trim());
  const scripts = count("runes") + count("global_buffs");
  const cameraScript = named("camera_plugin") || named("opera_config");
  const vision = VISION_MODE_OPTIONS.find((item) => item.value === project.components.vision.mode);
  return (
    <>
      {hints.length > 0 && (
        <Section title="建议">
          {hints.map((hint) => (
            <div key={hint.id} className="hint-card">
              {hint.message}
              <div>
                <button type="button" className="btn small" onClick={() => { if (run(() => useProjectStore.getState().applyHintPatch(hint))) toast("已启用，可撤销"); }}>{hint.action_label}</button>
                <button type="button" className="btn small ghost" onClick={() => useWorkspaceStore.getState().dismissHint(hint.id)}>忽略</button>
              </div>
            </div>
          ))}
        </Section>
      )}
      <CameraFields />
      <Section title="视野">
        <Pick label="特殊视野" value={project.components.vision.mode} options={VISION_MODE_OPTIONS} onChange={(mode) => run(() => useProjectStore.getState().setVisionComponent({ mode: mode as (typeof VISION_MODE_OPTIONS)[number]["value"] }))} />
        <p className="note top">{vision?.desc}</p>
      </Section>
      <Section title="叠加活动机制">
        <Chips
          label="把别的活动的机制一起加载进来" values={project.stacked_mechanics} placeholder="搜索活动名"
          options={themes.map((item) => ({ value: item.canonical_id, label: formatThemeDisplayName(item), note: item.official_code }))}
          onChange={(values) => edit((draft) => { draft.stacked_mechanics = values; })}
        />
      </Section>
      {(scripts > 0 || cameraScript) && (
        <Section title="原关自带脚本">
          {scripts > 0 && <Check label="停用环境脚本" note={`${count("runes")} 条环境规则，${count("global_buffs")} 条全局效果`} checked={Boolean(project.options.disable_imported_runes)} onChange={(checked) => edit((draft) => { draft.options.disable_imported_runes = checked; })} />}
          {cameraScript && <Check label="停用镜头演出" checked={Boolean(project.options.disable_imported_camera_plugin)} onChange={(checked) => edit((draft) => { draft.options.disable_imported_camera_plugin = checked; })} />}
        </Section>
      )}
    </>
  );
}
