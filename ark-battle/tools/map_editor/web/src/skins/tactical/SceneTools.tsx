import { Eye, EyeOff, Plus, RotateCcw, Trash2 } from "lucide-react";
import { memo, useDeferredValue, useEffect, useMemo, useState } from "react";
import { surfaceThumbUrl } from "../../api/client";
import { MOOD_LABELS, SHADOW_PROFILE_LABELS, SURFACE_SLOTS, SURFACE_SLOT_LABEL, formatThemeDisplayName } from "../../engine/labels";
import { useCatalogStore } from "../../store/catalogStore";
import { useProjectStore } from "../../store/projectStore";
import { useWorkspaceStore } from "../../store/workspaceStore";
import type { LightPlacement, LightingSettings, SurfaceSlotKey } from "../../types/project";
import { brushUrl, cellName, propUrl, type Cell, type Project } from "./model";
import { edit, focusCell, run, select, toast, useParts, useStore } from "./store";
import { Check, Fold, Pick, SearchBox, Section, Seg, Slide, matches } from "./ui";

const SCANNED = "_scanned_decor";
const choose = (patch: Partial<ReturnType<typeof useStore.getState>["pick"]>) => useStore.setState((state) => ({ pick: { ...state.pick, ...patch } }));

export interface PlacedItem {
  key: string;
  name: string;
  cell: Cell;
  note?: string;
  active: boolean;
  pick: () => void;
}

export function PlacedList({ items, empty, title = "图上已有" }: { items: PlacedItem[]; empty: string; title?: string }) {
  const project = useStore((state) => state.project);
  const [query, setQuery] = useState("");
  const shown = items.filter((item) => matches(query, item.name));
  return (
    <Section title={items.length ? `${title}，${items.length}` : title}>
      {items.length > 12 && <SearchBox value={query} onChange={setQuery} label="按名称查找" />}
      {items.length ? (
        <div className="rows">
          {shown.map((item) => (
            <button key={item.key} type="button" aria-pressed={item.active} onClick={() => { item.pick(); focusCell(item.cell); }}>
              <span>{item.name}</span>
              {item.note && <em>{item.note}</em>}
              <em>{cellName(project, ...item.cell)}</em>
            </button>
          ))}
        </div>
      ) : (
        <p className="empty">{empty}</p>
      )}
    </Section>
  );
}

const Sprite = memo(function Sprite({ src, name, active, onPick }: { src: string; name: string; active: boolean; onPick: () => void }) {
  return (
    <button type="button" aria-label={name} title={name} aria-pressed={active} onClick={onPick}>
      <img src={src} alt="" draggable={false} loading="lazy" decoding="async" />
    </button>
  );
}, (before, after) => before.src === after.src && before.active === after.active && before.name === after.name);

interface SpriteItem {
  id: string;
  name: string;
  src: string;
  search: (string | undefined)[];
  review?: string;
}

function SpritePalette({ theme, kind }: { theme: string; kind: "brush" | "prop" }) {
  const project = useStore((state) => state.project);
  const picked = useStore((state) => state.pick[kind]);
  const detail = useCatalogStore((state) => state.themeDetails[theme]);
  const [query, setQuery] = useState("");
  const [review, setReview] = useState("all");
  const needle = useDeferredValue(query);
  const items = useMemo((): SpriteItem[] => {
    if (!detail) return [];
    if (kind === "brush") return detail.brushes.map((item) => ({ id: item.brush_id, name: item.name || item.brush_id, search: [item.brush_id], src: item.thumb_url || brushUrl(project, { row: 0, col: 0, brush_id: item.brush_id, theme }) }));
    return detail.props.filter((item) => theme === SCANNED || item.review_status !== "rejected").map((item) => ({
      id: item.prop_id, review: item.review_status, src: item.thumb_url || propUrl(project, { row: 0, col: 0, prop_id: item.prop_id, theme }),
      name: [item.name || item.prop_id, item.source_stage_code].filter(Boolean).join("，"),
      search: [item.prop_id, item.source_activity, item.source_stage_code, item.source_stage_name, item.source_go],
    }));
  }, [detail, kind, theme]);
  if (!detail) return <p className="empty">正在读取素材…</p>;
  const found = items.filter((item) => (review === "all" || (item.review === "rejected") === (review === "decor")) && matches(needle, item.name, ...item.search));
  return (
    <>
      <SearchBox value={query} onChange={setQuery} label={theme === SCANNED ? "名称、活动、关卡" : "按名称查找"} />
      {theme === SCANNED && (
        <div className="field">
          <Seg
            label="审核状态" value={review} onChange={setReview}
            options={[{ value: "all", label: "全部" }, { value: "decor", label: "纯装饰", title: "已确认没有功能" }, { value: "doubt", label: "待确认", title: "可能是功能地块的外观" }]}
          />
        </div>
      )}
      {found.length ? (
        <div className="sprites">
          {found.map((item) => <Sprite key={item.id} src={item.src} name={item.name} active={picked?.id === item.id && picked.theme === theme} onPick={() => choose({ [kind]: { theme, id: item.id } })} />)}
        </div>
      ) : (
        <p className="empty">{items.length ? "没有符合的。" : `这个主题没有${kind === "brush" ? "贴面" : "摆件"}，换一个素材主题。`}</p>
      )}
    </>
  );
}

export function ThemedPalette({ kind }: { kind: "brush" | "prop" }) {
  const home = useStore((state) => state.project.theme_id);
  const layers = useStore((state) => state.project.visual_layers);
  const propLayer = useStore((state) => state.pick.propLayer);
  const themes = useCatalogStore((state) => state.themes);
  const [theme, setTheme] = useState(home);
  const [failed, setFailed] = useState(false);
  useEffect(() => setTheme(home), [home]);
  const load = () => {
    setFailed(false);
    useCatalogStore.getState().ensureThemeDetail(theme).catch(() => setFailed(true));
  };
  useEffect(load, [theme]);
  const options = [
    ...(themes.some((item) => item.canonical_id === theme) || theme === SCANNED ? [] : [{ value: theme, label: theme }]),
    ...(kind === "prop" ? [{ value: SCANNED, label: "全部官方关卡里扫描出的装饰" }] : []),
    ...themes.map((item) => ({ value: item.canonical_id, label: `${formatThemeDisplayName(item)}${item.canonical_id === home ? "（当前地图）" : ""}` })),
  ];
  return (
    <>
      <Section title={kind === "brush" ? "贴面" : "摆件"}>
        <Pick label="素材主题" value={theme} options={options} onChange={setTheme} />
        {kind === "prop" && layers.length > 0 && (
          <Pick label="放进图层" value={propLayer} options={[{ value: "", label: "不分图层，始终显示" }, ...layers.map((layer) => ({ value: layer.name, label: layer.name }))]} onChange={(value) => choose({ propLayer: value })} />
        )}
        {failed ? <button type="button" className="btn" onClick={load}><RotateCcw size={14} /> 素材没读到，重试</button> : <SpritePalette key={theme} theme={theme} kind={kind} />}
      </Section>
    </>
  );
}

export function SurfacePanel() {
  const { project, pick } = useParts("project", "pick");
  const surfaces = useCatalogStore((state) => state.surfaces);
  const [target, setTarget] = useState<SurfaceSlotKey | "">("");
  const [query, setQuery] = useState("");
  const [slot, setSlot] = useState<SurfaceSlotKey | "">("");
  const needle = useDeferredValue(query);
  const found = surfaces.filter((item) => (!slot || item.slot === slot) && matches(needle, item.activity_name, item.official_name, item.official_code, item.slot_label));
  const current = target ? project.surface_overrides?.[target] : pick.surface;
  const apply = (item: (typeof surfaces)[number]) => {
    const ref = { theme_id: item.theme_id, slot: item.slot, texture_url: item.url };
    if (target) run(() => useProjectStore.getState().setGlobalSurfaceOverride(target, ref));
    else choose({ surface: ref });
  };
  const aim = (next: SurfaceSlotKey) => {
    const same = next === target;
    setTarget(same ? "" : next);
    setSlot(same ? "" : next);
  };
  return (
    <>
      <Section title="整图花纹">
        {SURFACE_SLOTS.slice(0, 6).map(({ key, label, desc }) => {
          const custom = project.surface_overrides?.[key];
          return (
            <div key={key} className="line-row" data-active={target === key || undefined}>
              <button type="button" className="slot" title={desc} aria-pressed={target === key} onClick={() => aim(key)}>
                <img src={custom ? custom.texture_url || surfaceThumbUrl(custom.theme_id, custom.slot) : surfaceThumbUrl(project.theme_id, key)} alt="" />
                <span>{label}</span>
              </button>
              {custom && <button type="button" className="btn small ghost" onClick={() => run(() => useProjectStore.getState().setGlobalSurfaceOverride(key, null))}>还原</button>}
            </div>
          );
        })}
      </Section>
      <Section title={target ? `换掉整图的${SURFACE_SLOT_LABEL[target]}` : "刷单格花纹"}>
        <p className="note top">{target ? "点一种花纹，整图同类地块一起换。再点一次上面那一行，回到刷单格。" : "选一种花纹，再到图上点击或拖过格子。"}</p>
        <SearchBox value={query} onChange={setQuery} label="活动或主题名" />
        <Pick label="花纹类型" value={slot} options={[{ value: "", label: "全部" }, ...SURFACE_SLOTS.map((item) => ({ value: item.key, label: item.label }))]} onChange={(value) => setSlot(value as SurfaceSlotKey | "")} />
        <div className="sprites">
          {found.map((item) => (
            <Sprite
              key={`${item.theme_id}:${item.slot}`} src={item.url} name={`${item.activity_name || item.official_name || item.theme_id}，${item.slot_label ?? SURFACE_SLOT_LABEL[item.slot]}`}
              active={current?.theme_id === item.theme_id && current.slot === item.slot} onPick={() => apply(item)}
            />
          ))}
        </div>
        {!found.length && <p className="empty">没有符合的花纹。</p>}
      </Section>
    </>
  );
}

export function WaterPanel() {
  const { project, pick, selection } = useParts("project", "pick", "selection");
  const styles = useCatalogStore((state) => state.waters);
  const showWaters = useWorkspaceStore((state) => state.showWaters2D);
  const [query, setQuery] = useState("");
  return (
    <>
      <Section title="水面">
        <p className="note top">选样式，再到图上拖出一块矩形范围。</p>
        <SearchBox value={query} onChange={setQuery} label="活动或样式名" />
        <div className="sprites">
          {matches(query, "清澈浅水") && (
            <button type="button" className="plain-water" aria-pressed={!pick.water} title="清澈浅水，不依赖任何主题" aria-label="清澈浅水" onClick={() => choose({ water: null })}>默认</button>
          )}
          {styles.filter((item) => matches(query, item.label, item.activity_name, item.canonical_theme_id)).map((item) => {
            const key = item.water_key ?? `${item.canonical_theme_id}:${item.water_id}`;
            const label = item.label || item.water_id;
            return <Sprite key={key} src={item.thumb_url ?? ""} name={label} active={pick.water?.water_key === key} onPick={() => choose({ water: { water_key: key, theme_id: item.canonical_theme_id, label } })} />;
          })}
        </div>
      </Section>
      <Section title="图上已有" aside={project.waters.length > 0 && <Check label="俯视图里显示" checked={showWaters} onChange={() => useWorkspaceStore.getState().toggleShowWaters2D()} />}>
        {project.waters.map((water, index) => (
          <div key={index} className="line-row" data-active={(selection?.kind === "water" && selection.index === index) || undefined}>
            <button type="button" onClick={() => { select({ kind: "water", index }); focusCell([water.r0, water.c0]); }}>{water.name || `水面 ${index + 1}`}</button>
            <em>{Math.abs(water.c1 - water.c0) + 1}×{Math.abs(water.r1 - water.r0) + 1}</em>
            <button
              type="button" className="btn icon ghost tiny" aria-label={water.hidden_2d ? "在俯视图里显示" : "在俯视图里隐藏"} title="只影响俯视图，不影响实际关卡"
              onClick={() => useProjectStore.getState().toggleWaterItemHidden2D(index)}
            >
              {water.hidden_2d ? <EyeOff size={14} /> : <Eye size={14} />}
            </button>
          </div>
        ))}
        {!project.waters.length && <p className="empty">还没有水面。</p>}
      </Section>
    </>
  );
}

export const LIGHT_NAME: Record<LightPlacement["kind"], string> = { point: "点光", spot: "聚光", area_panel: "面光" };
const num = (value: unknown) => (typeof value === "number" ? value : undefined);

export function LightPanel() {
  const { project, pick, selection } = useParts("project", "pick", "selection");
  const moods = useCatalogStore((state) => state.moods);
  const profiles = useCatalogStore((state) => state.shadowProfiles);
  const { lighting } = project;
  const patch = (value: Partial<LightingSettings>, key: string | null = null) => edit((draft) => { Object.assign(draft.lighting, value); }, key);
  const slide = (label: string, key: "exposure" | "sun_intensity" | "shadow_strength" | "point_scale" | "area_scale", min: number, max: number) => (
    <Slide label={label} value={lighting[key]} min={min} max={max} step={0.05} onChange={(value) => patch({ [key]: value }, `light-${key}`)} />
  );
  return (
    <>
      <Section title="放一盏灯">
        <Seg label="光源类型" value={pick.light} options={(["point", "spot", "area_panel"] as const).map((value) => ({ value, label: LIGHT_NAME[value] }))} onChange={(light) => choose({ light })} />
        <p className="note">点图上的格子放置，放好后在右侧调颜色和强度。</p>
      </Section>
      <PlacedList
        empty="还没有单独的光源，只有环境光。"
        items={project.lights.map((light, index) => ({
          key: String(index), name: light.name || `光源 ${index + 1}`, note: LIGHT_NAME[light.kind], cell: [Math.round(light.row), Math.round(light.col)] as Cell,
          active: selection?.kind === "light" && selection.index === index, pick: () => select({ kind: "light", index }),
        }))}
      />
      <Section title="环境光">
        <Pick
          label="氛围" value={lighting.mood ?? ""} options={[{ value: "", label: "跟随场景主题" }, ...Object.keys(moods).map((key) => ({ value: key, label: MOOD_LABELS[key] ?? key }))]}
          onChange={(key) => {
            const preset = moods[key];
            patch({ mood: key || null, ...(num(preset?.exposure) !== undefined && { exposure: num(preset.exposure) }), ...(num(preset?.sun_intensity) !== undefined && { sun_intensity: num(preset.sun_intensity) }) });
          }}
        />
        <Pick
          label="阴影" value={lighting.shadow_profile ?? ""} options={[...(lighting.shadow_profile ? [] : [{ value: "", label: "跟随场景主题" }]), ...Object.keys(profiles).map((key) => ({ value: key, label: SHADOW_PROFILE_LABELS[key] ?? key }))]}
          onChange={(key) => patch({ shadow_profile: key || null })}
        />
        {slide("曝光", "exposure", 0.4, 1.8)}
        {slide("主光强度", "sun_intensity", 0, 2.5)}
        {slide("阴影深浅", "shadow_strength", 0, 1)}
        {slide("点光总倍率", "point_scale", 0, 2)}
        {slide("面光总倍率", "area_scale", 0, 2)}
        <Check label="外围景物也投影" checked={lighting.cast_from_backdrop} onChange={(cast_from_backdrop) => patch({ cast_from_backdrop })} />
      </Section>
    </>
  );
}

const usersOfLayer = (project: Project, name: string) => ({
  props: project.props.filter((item) => item.layer === name).length,
  rules: project.director.filter((rule) => rule.do.some((action) => action.layer === name)).length,
});

export function DecorLayers() {
  const project = useStore((state) => state.project);
  const [name, setName] = useState("");
  const add = () => {
    const next = name.trim();
    if (!next) return;
    if (project.visual_layers.some((layer) => layer.name === next)) return toast("已经有同名图层");
    edit((draft) => { draft.visual_layers.push({ name: next, initial_visible: true }); });
    choose({ propLayer: next });
    setName("");
  };
  const remove = (layer: string) => {
    const users = usersOfLayer(project, layer);
    if (users.rules) return toast(`还有 ${users.rules} 条阶段规则在切换这个图层，先改掉再删`);
    edit((draft) => {
      draft.visual_layers = draft.visual_layers.filter((item) => item.name !== layer);
      draft.props.forEach((item) => { if (item.layer === layer) item.layer = null; });
    });
    if (useStore.getState().pick.propLayer === layer) choose({ propLayer: "" });
    toast(users.props ? `已删除图层，里面 ${users.props} 个摆件改为始终显示` : "已删除图层");
  };
  return (
    <Fold title="装饰图层" note={project.visual_layers.length ? `${project.visual_layers.length} 个` : "没有"}>
      <p className="note top">把摆件归进图层，阶段规则就能让它们一起出现或消失。</p>
      {project.visual_layers.map((layer, index) => (
        <div key={layer.name} className="line-row">
          <span title={layer.name}>{layer.name}</span>
          <em>{usersOfLayer(project, layer.name).props} 件</em>
          <button
            type="button" className="btn icon ghost tiny" aria-label={layer.initial_visible === false ? "改为开局显示" : "改为开局隐藏"} title={layer.initial_visible === false ? "开局隐藏" : "开局显示"}
            onClick={() => edit((draft) => { draft.visual_layers[index].initial_visible = layer.initial_visible === false; })}
          >
            {layer.initial_visible === false ? <EyeOff size={14} /> : <Eye size={14} />}
          </button>
          <button type="button" className="btn icon ghost tiny" aria-label={`删除图层 ${layer.name}`} onClick={() => remove(layer.name)}><Trash2 size={13} /></button>
        </div>
      ))}
      <form className="add-row" onSubmit={(event) => { event.preventDefault(); add(); }}>
        <input value={name} placeholder="新图层名称" aria-label="新图层名称" onChange={(event) => setName(event.target.value)} />
        <button type="submit" className="btn" disabled={!name.trim()}><Plus size={14} /> 新建</button>
      </form>
    </Fold>
  );
}

export function ThemeCard() {
  const id = useStore((state) => state.project.theme_id);
  const theme = useCatalogStore((state) => state.themes.find((item) => item.canonical_id === id));
  return (
    <Section title="场景主题">
      <button type="button" className="route-pick" onClick={() => useStore.setState({ dialog: "theme" })}>
        {theme?.thumbnail_url && <img className="theme-thumb" src={theme.thumbnail_url} alt="" />}
        <span><b>{theme ? formatThemeDisplayName(theme) : id}</b><small>更换主题</small></span>
      </button>
    </Section>
  );
}
