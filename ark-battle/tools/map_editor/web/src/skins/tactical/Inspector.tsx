import { useLayoutEffect, useRef } from "react";
import { formatThemeDisplayName } from "../../engine/labels";
import { useCatalogStore } from "../../store/catalogStore";
import { useProjectStore } from "../../store/projectStore";
import { useSessionStore } from "../../store/sessionStore";
import { ActionPanel } from "./ActionPanel";
import { AffixPanel } from "./AffixPanel";
import { RuleEditor } from "./Director";
import { EnemyPanel } from "./EnemyPanel";
import { isHeld } from "./impact";
import { LEVEL_DEFAULTS, MAIN, type Project } from "./model";
import { LightFields, PropPanel, RegionFields, TrapPanel, WaterFields } from "./Placed";
import { RoutePanel } from "./RoutePanel";
import { planOf } from "./sim";
import { edit, run, toast, useParts, type Selection } from "./store";
import { TilePanel } from "./TilePanel";
import { Num, Section, Txt } from "./ui";

function LevelPanel({ project }: { project: Project }) {
  const errors = useSessionStore((state) => state.validationErrors);
  const warnings = useSessionStore((state) => state.warnings);
  const check = async () => {
    await useSessionStore.getState().compileCurrentProject();
    const found = useSessionStore.getState();
    if (found.toast?.tone !== "err") toast(found.validationErrors.length ? `校验完，有 ${found.validationErrors.length} 个错误` : "校验完，没有错误");
  };
  const themes = useCatalogStore((state) => state.themes);
  const theme = themes.find((item) => item.canonical_id === project.theme_id);
  const level = { ...LEVEL_DEFAULTS, ...project.level_options };
  const patch = (value: Partial<Project["level_options"]>) => edit((draft) => { draft.level_options = { ...level, ...value }; });
  const resize = (width: number, height: number) => run(() => useProjectStore.getState().resizeMap(width, height));
  const { bars, total } = planOf(project, MAIN);
  const enemies = bars.reduce((sum, { action }) => sum + (action.actionType === 0 && !action.notCountInTotal && !isHeld(project, action) ? action.count : 0), 0);
  return (
    <>
      <header className="head">
        <div>
          <h2>关卡参数</h2>
          <p>{theme ? formatThemeDisplayName(theme) : project.theme_id}</p>
        </div>
      </header>
      <dl className="facts">
        <div><dt>敌人</dt><dd>{enemies}</dd></div>
        <div><dt>编排时长</dt><dd>{bars.length ? `${total}s` : "无"}</dd></div>
      </dl>
      <Section title="地图尺寸">
        <div className="grid2">
          <Num label="宽（列）" value={project.width} min={4} max={64} onChange={(width) => resize(Math.round(width), project.height)} />
          <Num label="高（行）" value={project.height} min={4} max={48} onChange={(height) => resize(project.width, Math.round(height))} />
        </div>
      </Section>
      <Section title="部署">
        <div className="grid2">
          <Num label="初始费用" value={level.initialCost} max={99} onChange={(initialCost) => patch({ initialCost })} />
          <Num label="费用上限" value={level.maxCost} max={999} onChange={(maxCost) => patch({ maxCost })} />
          <Num label="可部署人数" value={level.characterLimit} min={1} max={20} onChange={(characterLimit) => patch({ characterLimit })} />
          <Num label="目标生命" value={level.maxLifePoint} min={1} max={99} onChange={(maxLifePoint) => patch({ maxLifePoint })} />
        </div>
      </Section>
      <Section title="节奏">
        <Num label="敌人移速倍率" value={level.moveMultiplier} min={0.1} max={3} step={0.1} unit="×" onChange={(moveMultiplier) => patch({ moveMultiplier })} />
        <Txt label="背景音乐" value={level.bgmEvent ?? ""} placeholder="留空用主题自带的 BGM" onChange={(bgmEvent) => edit((draft) => { draft.level_options = { ...level, bgmEvent }; }, "bgm-event")} />
      </Section>
      <Section title="校验" aside={<button type="button" className="btn small" onClick={() => void check()}>重新校验</button>}>
        <p className="note top">{errors.length + warnings.length ? `后端报了 ${errors.length} 个错误、${warnings.length} 个提醒，在右上角的待查里看。` : "后端没有报问题。"}</p>
      </Section>
    </>
  );
}

function Panel({ project, selection }: { project: Project; selection: Selection }) {
  if (!selection) return <LevelPanel project={project} />;
  switch (selection.kind) {
    case "tile": return <TilePanel key={`${selection.row},${selection.col}`} project={project} row={selection.row} col={selection.col} />;
    case "prop": return <PropPanel key={selection.index} project={project} index={selection.index} />;
    case "trap": return <TrapPanel key={selection.index} project={project} index={selection.index} />;
    case "water": return <WaterFields key={selection.index} project={project} index={selection.index} />;
    case "light": return <LightFields key={selection.index} project={project} index={selection.index} />;
    case "region": return <RegionFields key={selection.name} project={project} name={selection.name} />;
    case "rule": return <RuleEditor key={selection.index} project={project} index={selection.index} />;
    case "enemy": return <EnemyPanel key={selection.id} project={project} id={selection.id} />;
    case "action": return <ActionPanel key={JSON.stringify(selection.ref)} project={project} at={selection.ref} />;
    case "route": return <RoutePanel key={`${selection.pool}${selection.index}`} project={project} pool={selection.pool} index={selection.index} />;
    case "affix": return <AffixPanel key={selection.id} project={project} id={selection.id} />;
  }
}

export function Inspector() {
  const { project, selection } = useParts("project", "selection");
  const panel = useRef<HTMLDivElement>(null);
  const shown = selection?.kind === "tile" ? "tile" : JSON.stringify(selection);
  useLayoutEffect(() => { panel.current!.scrollTop = 0; }, [shown]);
  return (
    <aside className="side" aria-label="属性">
      <div ref={panel} className="inspector"><Panel project={project} selection={selection} /></div>
    </aside>
  );
}
