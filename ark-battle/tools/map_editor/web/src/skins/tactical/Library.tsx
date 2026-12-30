import { Ban, Brush, Cog, Eraser, Grid2x2, Layers, Lightbulb, ListTree, Mountain, MousePointer2, Package, Palette, Plus, RotateCcw, SquareDashed, Spline, Trash2, Video, Waves } from "lucide-react";
import { memo, useDeferredValue, useMemo, useState } from "react";
import { surfaceThumbUrl, tileThumbUrl } from "../../api/client";
import { AFFIX_CATEGORIES, AFFIX_CATEGORY_META, AFFIX_SOURCE_LABELS } from "../../engine/affixes";
import { DIRECTION_LABELS } from "../../engine/labels";
import { useCatalogStore } from "../../store/catalogStore";
import { useProjectStore } from "../../store/projectStore";
import type { AffixScope, TrapPlacement } from "../../types/project";
import { SCOPES } from "./contracts";
import { useCarry } from "./carry";
import { routeColor } from "./draw";
import { impactLines } from "./impact";
import { EnvPanel, RegionPanel, RulePanel } from "./MechTools";
import {
  LEVEL_NAME, TERRAIN_KEYS, allActions, enemyIndex, enemyOf, forbiddenCells, functionalTypes, poolOf, routeName, scopesOf, terrainTypes, tileType, trapIndex, trapName,
  type Enemy, type Layer, type TileType, type Tool,
  plain,
} from "./model";
import { DecorLayers, LightPanel, PlacedList, SurfacePanel, ThemeCard, ThemedPalette, WaterPanel, type PlacedItem } from "./SceneTools";
import { poolInfo } from "./sim";
import { bannedBy, clearForbidden, run, select, setTool, startDraw, toast, useParts, useStore, usersOf } from "./store";
import { Check, Fold, Pager, Pick, SearchBox, Section, Seg, matches } from "./ui";

interface ToolDef {
  id: Tool;
  name: string;
  key: string;
  icon: typeof Brush;
}

const SELECT: ToolDef = { id: "select", name: "选择", key: "V", icon: MousePointer2 };
export const TOOLS: Record<Layer, ToolDef[]> = {
  scene: [
    SELECT,
    { id: "terrain", name: "地形", key: "B", icon: Mountain },
    { id: "surface", name: "花纹", key: "N", icon: Palette },
    { id: "brush", name: "贴面", key: "M", icon: Brush },
    { id: "prop", name: "摆件", key: "P", icon: Package },
    { id: "water", name: "水面", key: "W", icon: Waves },
    { id: "light", name: "光源", key: "L", icon: Lightbulb },
    { id: "erase", name: "擦除", key: "E", icon: Eraser },
  ],
  mech: [
    SELECT,
    { id: "func", name: "功能格", key: "F", icon: Grid2x2 },
    { id: "trap", name: "装置", key: "G", icon: Cog },
    { id: "region", name: "选区", key: "Q", icon: SquareDashed },
    { id: "rule", name: "规则", key: "R", icon: ListTree },
    { id: "env", name: "环境", key: "C", icon: Video },
    { id: "erase", name: "擦除", key: "E", icon: Eraser },
  ],
  enemy: [SELECT, { id: "route", name: "画路线", key: "R", icon: Spline }],
  affix: [{ ...SELECT, name: "合约", icon: Layers }, { id: "forbid", name: "禁部署", key: "D", icon: Ban }],
};

export function ToolRail() {
  const { layer, tool } = useParts("layer", "tool");
  return (
    <nav className="rail" aria-label="工具">
      {TOOLS[layer].map(({ id, name, key, icon: Icon }) => (
        <button key={id} type="button" aria-pressed={tool === id} title={`${name}（${key}）`} onClick={() => (id === "route" ? startDraw(null) : setTool(id))}>
          <Icon size={20} strokeWidth={1.75} />
          <span>{name}</span>
        </button>
      ))}
    </nav>
  );
}

function TileButton({ item, kind }: { item: TileType; kind: "terrain" | "func" }) {
  const theme = useStore((state) => state.project.theme_id);
  const active = useStore((state) => state.pick[kind] === item.key);
  return (
    <button
      type="button" title={item.hint} aria-pressed={active}
      onClick={() => useStore.setState((state) => ({ pick: { ...state.pick, [kind]: item.key } }))}
    >
      <span className="chip" data-mark={item.key.slice(5)}>
        {kind === "terrain" ? <img src={surfaceThumbUrl(theme, item.slot)} alt="" loading="lazy" /> : <img src={tileThumbUrl(item.key)} alt="" loading="lazy" />}
      </span>
      <span>
        <b>{item.name}</b>
        <small>{item.hint}</small>
      </span>
    </button>
  );
}

function ScenePanel() {
  const { project, tool, selection } = useParts("project", "tool", "selection");
  if (tool === "terrain") return <Section title="地形"><div className="swatches">{terrainTypes().map((item) => <TileButton key={item.key} item={item} kind="terrain" />)}</div></Section>;
  if (tool === "surface") return <SurfacePanel />;
  if (tool === "brush") return <ThemedPalette key="brush" kind="brush" />;
  if (tool === "prop") return <><DecorLayers /><ThemedPalette key="prop" kind="prop" /></>;
  if (tool === "water") return <WaterPanel />;
  if (tool === "light") return <LightPanel />;
  if (tool === "erase") return <Section title="擦除"><p className="note top">点击或拖过格子，擦掉上面的花纹、贴面、摆件和光源。地形和水面不受影响，水面在水面工具的列表里选中后删除。</p></Section>;
  const placed = project.props.map((item, index): PlacedItem => ({
    key: `p${index}`, name: item.name || item.prop_id, cell: [Math.round(item.row), Math.round(item.col)], note: item.layer ?? undefined,
    active: selection?.kind === "prop" && selection.index === index, pick: () => select({ kind: "prop", index }),
  }));
  return (
    <>
      <ThemeCard />
      <PlacedList title="图上的摆件" items={placed} empty="还没有摆件。" />
    </>
  );
}

function CategoryFilter({ label, value, options, onChange }: { label: string; value: string; options: string[]; onChange: (value: string) => void }) {
  return (
    <select className="filter" aria-label={label} value={value} onChange={(event) => onChange(event.target.value)}>
      <option value="">全部类别</option>
      {options.map((option) => <option key={option}>{option}</option>)}
    </select>
  );
}

function FunctionalPalette() {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const all = functionalTypes();
  const items = all.filter((item) => (!category || item.category === category) && matches(query, item.name, item.key, item.hint));
  return (
    <Section title="功能地块" aside={<CategoryFilter label="功能地块类别" value={category} options={[...new Set(all.map((item) => item.category))]} onChange={setCategory} />}>
      <SearchBox value={query} onChange={setQuery} label="搜索功能地块" />
      {items.length ? <div className="swatches">{items.map((item) => <TileButton key={item.key} item={item} kind="func" />)}</div> : <p className="empty">没有符合的功能地块。</p>}
    </Section>
  );
}

function TrapPalette() {
  const pick = useStore((state) => state.pick);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [controllers, setControllers] = useState(false);
  const all = [...trapIndex().values()];
  const items = all.filter((item) => (!category || item.category === category) && (!controllers || item.controller) && matches(query, item.name, item.id, item.desc));
  return (
    <Section title="装置" aside={<CategoryFilter label="装置类别" value={category} options={[...new Set(all.map((item) => item.category))]} onChange={setCategory} />}>
      <SearchBox value={query} onChange={setQuery} label="搜索装置" />
      <div className="field">
        <span>放下时朝向</span>
        <Seg
          label="放下时朝向" value={pick.trapDir} options={(["UP", "RIGHT", "DOWN", "LEFT"] as TrapPlacement["direction"][]).map((value) => ({ value, label: DIRECTION_LABELS[value] }))}
          onChange={(trapDir) => useStore.setState({ pick: { ...pick, trapDir } })}
        />
      </div>
      <Check label="只看隐形控制器" note="在场上看不见，负责驱动关卡机制" checked={controllers} onChange={setControllers} />
      {items.length ? (
        <div className="kinds">
          {items.map((trap) => (
            <button key={trap.id} type="button" title={trap.desc || trap.id} aria-pressed={pick.trap === trap.id} onClick={() => useStore.setState({ pick: { ...pick, trap: trap.id } })}>
              {trap.icon ? <img src={trap.icon} alt="" loading="lazy" /> : <Cog size={16} />}
              <span>{trap.name}</span>
            </button>
          ))}
        </div>
      ) : (
        <p className="empty">没有符合的装置。</p>
      )}
    </Section>
  );
}

function MechPanel() {
  const { project, selection, tool } = useParts("project", "selection", "tool");
  if (tool === "region") return <RegionPanel />;
  if (tool === "rule") return <RulePanel />;
  if (tool === "env") return <EnvPanel />;
  if (tool === "func") return <FunctionalPalette />;
  if (tool === "trap") return <TrapPalette />;
  if (tool === "erase") return <Section title="擦除"><p className="note top">点击或拖过格子，擦掉上面的装置。功能地块用场景层的地形工具改回去。</p></Section>;
  const placed: PlacedItem[] = [
    ...project.traps.map((trap, index): PlacedItem => ({
      key: `t${index}`, name: trapName(trap.trap_id), cell: [trap.row, trap.col], note: trap.hidden ? "隐藏" : undefined,
      active: selection?.kind === "trap" && selection.index === index, pick: () => select({ kind: "trap", index }),
    })),
    ...project.tiles.filter((tile) => !TERRAIN_KEYS.has(tile.tile_key)).map((tile): PlacedItem => ({
      key: `${tile.row},${tile.col}`, name: tileType(tile.tile_key).name, cell: [tile.row, tile.col],
      active: selection?.kind === "tile" && selection.row === tile.row && selection.col === tile.col, pick: () => select({ kind: "tile", row: tile.row, col: tile.col }),
    })),
  ];
  return <PlacedList items={placed} empty="还没有功能地块和装置。用左边的功能格、装置工具添加。" />;
}

function RouteList() {
  const { project, scope, selection, routeView } = useParts("project", "scope", "selection", "routeView");
  const pool = poolOf(scope);
  const { shapes } = poolInfo(project, pool);
  return (
    <Section
      title={pool === "routes" ? "主流程路线" : "分支路线"}
      aside={<button type="button" className="btn small" onClick={() => startDraw(null)}><Plus size={14} /> 画一条</button>}
    >
      <div className="field">
        <Seg
          label="图上显示哪些路线" value={routeView} onChange={(value) => useStore.setState({ routeView: value })}
          options={[{ value: "all", label: "全部显示" }, { value: "focus", label: "只看选中" }, { value: "none", label: "不显示" }]}
        />
      </div>
      {shapes.length ? (
        <ul className="rows route-rows">
          {shapes.map((shape) => {
            const users = shape.members.flatMap((index) => usersOf(project, pool, index)).filter(({ action }) => action.actionType === 0);
            const active = selection?.kind === "route" && selection.pool === pool && shape.members.includes(selection.index);
            return (
              <li key={shape.key}>
                <button
                  type="button" aria-pressed={active}
                  onPointerEnter={() => useStore.setState({ hoverRoute: shape.members[0] })}
                  onPointerLeave={() => useStore.setState({ hoverRoute: null })}
                  onClick={() => { useStore.setState({ hoverRoute: null }); select({ kind: "route", pool, index: shape.members[0] }); }}
                >
                  <i className="line" data-fly={shape.fly || undefined} style={{ "--route": routeColor(shape.color) } as React.CSSProperties} />
                  <span>{routeName(pool, shape.members[0])}{shape.members.length > 1 && <small> 等 {shape.members.length} 条同形</small>}</span>
                  <em>{shape.solved.reachable ? users.length ? `${users.reduce((sum, { action }) => sum + action.count, 0)} 敌` : "未引用" : "不通"}</em>
                </button>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="empty">还没有路线。画好后，出怪动作就能引用它。</p>
      )}
    </Section>
  );
}

const EnemyTile = memo(function EnemyTile({ enemy, count, changed }: { enemy: Enemy; count?: number; changed?: boolean }) {
  const active = useStore((state) => state.selection?.kind === "enemy" && state.selection.id === enemy.id);
  const carry = useCarry({ kind: "enemy", id: enemy.id }, () => select({ kind: "enemy", id: enemy.id }));
  return (
    <button type="button" aria-pressed={active} title={`${enemy.name}${changed ? "（本关改过数值）" : ""}：点击看详情，拖到下方片段里安排出场`} {...carry}>
      <span className="face" data-level={enemy.level}>
        {enemy.icon && <img src={enemy.icon} alt="" draggable={false} loading="lazy" />}
        {enemy.level !== "NORMAL" && <b>{LEVEL_NAME[enemy.level]}</b>}
        {count !== undefined && <i className="face-count">{count ? `×${count}` : "未出场"}</i>}
        {changed && <i className="face-changed" />}
      </span>
      <span className="name">{enemy.name}</span>
    </button>
  );
});

const PAGE = 24;

function EnemyDex() {
  const catalog = useCatalogStore((state) => state.enemiesCatalog);
  const [query, setQuery] = useState("");
  const [level, setLevel] = useState("ALL");
  const [motion, setMotion] = useState("ALL");
  const [source, setSource] = useState("");
  const [page, setPage] = useState(0);
  const needle = useDeferredValue(query);
  const list = useMemo(
    () => [...enemyIndex().values()].filter((enemy) =>
      (level === "ALL" || enemy.level === level) && (motion === "ALL" || enemy.motion === motion) && (!source || enemy.custom === (source === "custom")) && matches(needle, enemy.name, enemy.id)),
    [catalog, needle, level, motion, source],
  );
  const pages = Math.ceil(list.length / PAGE);
  const at = Math.min(page, Math.max(0, pages - 1));
  const reset = <Value,>(set: (value: Value) => void) => (value: Value) => {
    set(value);
    setPage(0);
  };
  return (
    <Section
      title={`敌人图鉴，${list.length}`}
      aside={
        <select className="filter" aria-label="来源" value={source} onChange={(event) => reset(setSource)(event.target.value)}>
          <option value="">全部来源</option>
          <option value="official">官方</option>
          <option value="custom">自定义</option>
        </select>
      }
    >
      <SearchBox value={query} onChange={reset(setQuery)} label="搜索敌人" />
      <Seg label="敌人层级" value={level} options={[{ value: "ALL", label: "全部" }, { value: "NORMAL", label: "普通" }, { value: "ELITE", label: "精英" }, { value: "BOSS", label: "领袖" }]} onChange={reset(setLevel)} />
      <Seg label="行动方式" value={motion} options={[{ value: "ALL", label: "全部" }, { value: "WALK", label: "地面" }, { value: "FLY", label: "飞行" }]} onChange={reset(setMotion)} />
      {list.length ? <div className="enemies">{list.slice(at * PAGE, (at + 1) * PAGE).map((enemy) => <EnemyTile key={enemy.id} enemy={enemy} />)}</div> : <p className="empty">没有符合的敌人。</p>}
      <Pager page={at} pages={pages} onChange={setPage} />
    </Section>
  );
}

function Manifests() {
  const used = useStore((state) => state.project.custom_manifests);
  const catalog = useCatalogStore((state) => state.enemiesCatalog);
  const known = useMemo(() => [...new Set(catalog.flatMap((item) => item.manifest_path ?? []))], [catalog]);
  if (!used.length && !known.length) return null;
  const rest = known.filter((item) => !used.includes(item));
  const short = (item: string) => item.split("/").at(-1)!.replace(/\.manifest\.json$/, "");
  return (
    <Fold title="自定义敌人清单" note={`${used.length} 份`}>
      {used.map((item) => (
        <div key={item} className="line-row">
          <span title={item}>{short(item)}</span>
          <button type="button" className="btn icon ghost tiny" aria-label={`移除 ${short(item)}`} onClick={() => run(() => useProjectStore.getState().removeCustomManifest(item))}><Trash2 size={13} /></button>
        </div>
      ))}
      {rest.length > 0 && <Pick label="加入清单" value="" options={[{ value: "", label: "选择一份" }, ...rest.map((item) => ({ value: item, label: short(item) }))]} onChange={(item) => item && run(() => useProjectStore.getState().addCustomManifest(item))} />}
    </Fold>
  );
}

function EnemyPanel() {
  const { project, tool } = useParts("project", "tool");
  useCatalogStore((state) => state.enemiesCatalog);
  const counts = useMemo(() => {
    const total = new Map<string, number>();
    for (const scope of scopesOf(project)) for (const { action } of allActions(project, scope)) if (action.actionType === 0) total.set(action.key, (total.get(action.key) ?? 0) + action.count);
    return total;
  }, [project.waves, project.branches]);
  if (tool === "route") return <RouteList />;
  return (
    <>
      <RouteList />
      {project.enemies.length > 0 && (
        <Section title={`本关敌人，${project.enemies.length}`}>
          <div className="enemies">
            {project.enemies.map((entry) => {
              const enemy = enemyOf(entry.id);
              return enemy && <EnemyTile key={entry.id} enemy={enemy} count={counts.get(entry.id) ?? 0} changed={entry.level > 0 || Object.keys(entry.overrides ?? {}).length > 0} />;
            })}
          </div>
        </Section>
      )}
      <EnemyDex />
      <Manifests />
    </>
  );
}

function AffixTemplates() {
  const { affixCatalog, affixCatalogLoading, refreshAffixCatalog } = useCatalogStore();
  const [scope, setScope] = useState<AffixScope>("optional");
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  if (!affixCatalog) {
    return affixCatalogLoading ? <p className="empty">正在读取模板…</p> : (
      <button type="button" className="btn" onClick={() => void refreshAffixCatalog().catch(() => toast("词条模板还是没读到"))}><RotateCcw size={14} /> 模板没读到，重试</button>
    );
  }
  return (
    <>
    <div className="field"><span>加到哪里</span><Seg label="加到哪里" value={scope} options={SCOPES} onChange={setScope} /></div>
    <button type="button" className="btn stretch" onClick={() => select({ kind: "affix", id: run(() => useProjectStore.getState().addAffix({ scope, enabled: scope !== "optional" })) })}><Plus size={14} /> 新建空白词条</button>
    <SearchBox value={query} onChange={setQuery} label="搜索模板" />
    <Pick label="分类" value={category} options={[{ value: "", label: "全部" }, ...AFFIX_CATEGORIES.map((value) => ({ value, label: AFFIX_CATEGORY_META[value].label }))]} onChange={setCategory} />
    <div className="rows">
      {affixCatalog.templates.filter((preset) => (!category || preset.category === category) && matches(query, preset.name, preset.description, AFFIX_SOURCE_LABELS[preset.source])).map((preset) => (
        <button
          key={preset.preset_id} type="button" title={preset.description}
          onClick={() => {
            const id = run(() => useProjectStore.getState().addAffixFromPreset(preset, scope));
            select({ kind: "affix", id });
          }}
        >
          <Plus size={14} />
          <span>{preset.name}</span>
          <em>{AFFIX_CATEGORY_META[preset.category]?.label}</em>
        </button>
      ))}
    </div>
    </>
  );
}

function AffixPanel() {
  const { project, tool, selection, forbidAffix } = useParts("project", "tool", "selection", "forbidAffix");
  if (tool === "forbid") {
    const target = project.affixes.find((affix) => affix.id === forbidAffix);
    const count = (target ? bannedBy(target) : forbiddenCells(project)).size;
    const holders = project.affixes.filter((affix) => affix.runes.some((rune) => rune.key === "global_forbid_location"));
    return (
      <Section title="禁部署格" aside={count > 0 && <button type="button" className="btn small" onClick={clearForbidden}><Trash2 size={13} /> 清空</button>}>
        <Pick
          label="写进哪个词条" value={target?.id ?? ""} options={[{ value: "", label: "已启用的第一个，没有就新建" }, ...holders.map((affix) => ({ value: affix.id, label: plain(affix.name) }))]}
          onChange={(id) => useStore.setState({ forbidAffix: id || null, selection: id ? { kind: "affix", id } : null })}
        />
        <p className="note top">{count ? `已标记 ${count} 格，再点一次取消。` : "点击或拖过格子，禁止干员部署在那里。"}</p>
      </Section>
    );
  }
  return (
    <>
      {SCOPES.filter(({ value }) => value !== "optional").map(({ value, label }) => {
        const items = project.affixes.filter((affix) => affix.scope === value);
        return (
          <Section key={value} title={`${label}词条`}>
            {items.length ? (
              <ul className="affixes">
                {items.map((affix) => (
                  <li key={affix.id} onPointerEnter={() => useStore.setState({ hoverAffix: affix.id })} onPointerLeave={() => useStore.setState({ hoverAffix: null })} title={impactLines(project, affix).join("；") || undefined} data-selected={(selection?.kind === "affix" && selection.id === affix.id) || undefined}>
                    <input type="checkbox" checked={affix.enabled} aria-label={`启用${affix.name}`} onChange={() => run(() => useProjectStore.getState().toggleAffix(affix.id))} />
                    <button type="button" onClick={() => select({ kind: "affix", id: affix.id })}>{plain(affix.name)}</button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="empty">{value === "always" ? "还没有。常驻词条在普通和突袭模式下都生效。" : "还没有。突袭词条只在突袭模式下生效。"}</p>
            )}
          </Section>
        );
      })}
      <Section title="添加词条"><AffixTemplates /></Section>
    </>
  );
}

export function Library() {
  const layer = useStore((state) => state.layer);
  return (
    <aside className="library" key={layer}>
      {layer === "scene" && <ScenePanel />}
      {layer === "mech" && <MechPanel />}
      {layer === "enemy" && <EnemyPanel />}
      {layer === "affix" && <AffixPanel />}
    </aside>
  );
}
