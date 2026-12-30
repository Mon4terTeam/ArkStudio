import { Plus, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { editorApi, tileSkinThumbUrl } from "../../api/client";
import { formatThemeDisplayName, SURFACE_SLOT_LABEL } from "../../engine/labels";
import { defaultSlotForTile } from "../../engine/coords";
import { useCatalogStore } from "../../store/catalogStore";
import { useProjectStore } from "../../store/projectStore";
import type { AmbiguousTileSkinItem, CrossThemeAssetItem, TileSkinVariantItem } from "../../types/catalog";
import type { BlackboardPair, CustomTileSkin, EditorTile } from "../../types/project";
import { Head } from "./Head";
import { impactOf } from "./impact";
import {
  BUILD_NAME, PASS_NAME, brushUrl, cellId, cellName, functionalTypes, propSpot, propUrl, regionCells, routeName, surfaceUrl, terrainTypes, tileAt, tileType, trapName, trapOf, waterUrl, type Pool, type Project,
} from "./model";
import { LIGHT_NAME } from "./SceneTools";
import { nodesOf } from "./sim";
import { edit, run, select, setLayer, setTool, toast, useStore, type Selection } from "./store";
import { Check, Combo, Fold, Num, Opt, Pick, SearchBox, Section, Seg } from "./ui";

type Skin = Extract<CustomTileSkin, { rotation_deg?: number }>;
type Mode = "default" | "variant" | "asset" | "hidden";
const TURNS = [0, 90, 180, 270].map((value) => ({ value, label: `${value}°` }));
const quarter = (value = 0) => ((Math.round(value / 90) * 90) % 360 + 360) % 360;

const change = (row: number, col: number, recipe: (tile: EditorTile) => void, key: string | null = null) =>
  edit((draft) => {
    const tile = draft.tiles.find((item) => item.row === row && item.col === col);
    if (tile) recipe(tile);
  }, key);

function setSkin(row: number, col: number, skin: CustomTileSkin | null) {
  edit((draft) => {
    const tile = draft.tiles.find((item) => item.row === row && item.col === col);
    if (!tile) return;
    if (!skin || skin.kind === "default") {
      delete tile.custom_skin;
      delete tile.hide_default_overlay;
      return;
    }
    tile.custom_skin = skin;
    tile.hide_default_overlay = true;
    if ((skin.kind === "brush" || skin.kind === "prop") && skin.theme_id !== draft.theme_id && skin.theme_id !== "_scanned_decor" && !draft.mounted_themes.includes(skin.theme_id)) draft.mounted_themes.push(skin.theme_id);
  });
}

const modeOf = (tile: EditorTile): Mode => {
  const kind = tile.custom_skin?.kind;
  if (kind === "variant" || kind === "hidden") return kind;
  if (kind === "brush" || kind === "prop") return "asset";
  return !kind && tile.hide_default_overlay ? "hidden" : "default";
};

function VariantPicker({ tile, choose }: { tile: EditorTile; choose: (skin: Skin) => void }) {
  const [found, setFound] = useState<{ sure: TileSkinVariantItem[]; maybe: AmbiguousTileSkinItem[] } | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    setFound(null);
    setFailed(false);
    editorApi.fetchTileSkins(tile.tile_key).then((data) => live && setFound({ sure: data.confirmed ?? [], maybe: data.ambiguous ?? [] }), () => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [tile.tile_key]);
  if (failed) return <p className="empty">外观列表没读到，切换一次模式重试。</p>;
  if (!found) return <p className="empty">正在读取外观…</p>;
  const current = tile.custom_skin?.kind === "variant" ? tile.custom_skin.variant_id : "";
  const turn = tile.custom_skin?.kind === "variant" ? tile.custom_skin.rotation_deg ?? 0 : 0;
  const button = (id: string, label: string, src: string, hide: boolean, title: string) => (
    <button key={id} type="button" title={title} aria-label={label} aria-pressed={current === id} onClick={() => choose({ kind: "variant", variant_id: id, label, thumb_url: src, rotation_deg: turn, z_offset: null, hide_base_cell: hide })}>
      <img src={src} alt="" loading="lazy" />
    </button>
  );
  return (
    <>
      {found.sure.length ? (
        <div className="sprites">
          {found.sure.map((item) => {
            const label = item.label || item.source_stage_name || item.source_activity || "官方变体";
            return button(item.variant_id, label, item.thumb_url || tileSkinThumbUrl(item.thumb_file || item.variant_id), Boolean(item.hide_base_cell), [label, item.source_stage_code, item.source_stage_name, item.also_seen_in?.length ? `也出现在 ${item.also_seen_in.join("、")}` : ""].filter(Boolean).join("，"));
          })}
        </div>
      ) : (
        <p className="empty">这种地块没有已确认的官方外观{found.maybe.length ? "，下面有疑似的" : "，可以改用自选模型"}。</p>
      )}
      {found.maybe.length > 0 && (
        <Fold title="疑似外观" note={`${found.maybe.length} 个`}>
          <div className="sprites">
            {found.maybe.map((item) => {
              const label = item.label || [item.source_activity, item.source_stage_name].filter(Boolean).join(" ") || "疑似外观";
              return button(item.candidate_id, `${label}（疑似）`, item.thumb_url || tileSkinThumbUrl(item.thumb_file || item.candidate_id), Boolean(item.hide_base_cell), `${label}，${item.reason}`);
            })}
          </div>
          <a className="link" href="/skin-review/" target="_blank" rel="noreferrer">打开审核页</a>
        </Fold>
      )}
    </>
  );
}

function AssetPicker({ tile, choose }: { tile: EditorTile; choose: (skin: Skin) => void }) {
  const themes = useCatalogStore((state) => state.themes);
  const [kind, setKind] = useState<"all" | "brush" | "prop">("all");
  const [theme, setTheme] = useState("");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<CrossThemeAssetItem[] | null>(null);
  useEffect(() => {
    let live = true;
    const timer = window.setTimeout(() => {
      editorApi.searchCrossThemeAssets({ kind, q: query.trim() || undefined, theme: theme || undefined, limit: 120 }).then((list) => live && setItems(list), () => live && setItems([]));
    }, 180);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [kind, theme, query]);
  const skin = tile.custom_skin;
  const current = skin?.kind === "brush" || skin?.kind === "prop" ? `${skin.kind}${skin.theme_id}${skin.asset_id}` : "";
  return (
    <>
      <SearchBox value={query} onChange={setQuery} label="搜全部主题：门、柱、灯、桥" />
      <Seg label="模型类型" value={kind} options={[{ value: "all", label: "全部" }, { value: "brush", label: "地砖" }, { value: "prop", label: "摆件" }]} onChange={setKind} />
      <div className="spaced"><Pick label="主题" value={theme} options={[{ value: "", label: "全部主题" }, ...themes.map((item) => ({ value: item.canonical_id, label: formatThemeDisplayName(item) }))]} onChange={setTheme} /></div>
      {items?.length ? (
        <div className="sprites">
          {items.map((item) => (
            <button
              key={`${item.kind}${item.theme_id}${item.asset_id}`} type="button" title={`${item.theme_label}，${item.name}`} aria-label={item.name} aria-pressed={current === `${item.kind}${item.theme_id}${item.asset_id}`}
              onClick={() => choose({ kind: item.kind, theme_id: item.theme_id, asset_id: item.asset_id, label: `${item.theme_label} · ${item.name}`, thumb_url: item.thumb_url, rotation_deg: skin && "rotation_deg" in skin && skin.kind !== "variant" ? skin.rotation_deg ?? 0 : 0, z_offset: null, hide_base_cell: item.kind === "brush" })}
            >
              <img src={item.thumb_url} alt="" loading="lazy" />
            </button>
          ))}
        </div>
      ) : (
        <p className="empty">{items ? "没有搜到。" : "正在搜索…"}</p>
      )}
      {items?.length === 120 && <p className="note">只列出最匹配的 120 个，输入名称或选主题缩小范围。</p>}
    </>
  );
}

function SkinFields({ tile }: { tile: EditorTile }) {
  const actual = modeOf(tile);
  const [mode, setMode] = useState<Mode>(actual);
  useEffect(() => setMode(actual), [actual, tile.tile_key]);
  const skin = tile.custom_skin && "rotation_deg" in tile.custom_skin ? (tile.custom_skin as Skin) : tile.custom_skin?.kind === "variant" || tile.custom_skin?.kind === "brush" || tile.custom_skin?.kind === "prop" ? tile.custom_skin : null;
  const choose = (next: CustomTileSkin | null) => setSkin(tile.row, tile.col, next);
  return (
    <Fold title="外观" open={actual !== "default"} note={{ default: "默认", variant: "官方变体", asset: "自选模型", hidden: "已隐藏" }[actual]}>
      <Seg
        label="外观" value={mode} options={[{ value: "default", label: "默认" }, { value: "variant", label: "变体" }, { value: "asset", label: "自选" }, { value: "hidden", label: "隐藏" }]}
        onChange={(next) => { setMode(next); if (next === "default") choose(null); if (next === "hidden") choose({ kind: "hidden" }); }}
      />
      {skin && mode === actual && (
        <div className="spaced">
          <p className="note top">{skin.label || "自定义外观"}</p>
          <div className="field"><span>旋转</span><Seg label="旋转" value={quarter(skin.rotation_deg)} options={TURNS} onChange={(rotation_deg) => choose({ ...skin, rotation_deg })} /></div>
          <Opt label="高度偏移" value={skin.z_offset} base="自动" step={0.02} onChange={(value) => choose({ ...skin, z_offset: typeof value === "number" ? value : null })} />
          <Check label="不画下面的地砖" checked={Boolean(skin.hide_base_cell)} onChange={(hide_base_cell) => choose({ ...skin, hide_base_cell })} />
        </div>
      )}
      <div className="spaced">
        {mode === "variant" && <VariantPicker tile={tile} choose={choose} />}
        {mode === "asset" && <AssetPicker tile={tile} choose={choose} />}
      </div>
    </Fold>
  );
}

const pairValue = (pair: BlackboardPair) => (pair.valueStr !== undefined && pair.valueStr !== null && pair.valueStr !== "" ? pair.valueStr : String(pair.value ?? 0));
const writePair = (pair: BlackboardPair, raw: string) => {
  const number = Number(raw);
  const numeric = raw.trim() !== "" && Number.isFinite(number);
  pair.value = numeric ? number : 0;
  pair.valueStr = numeric ? null : raw;
};

function Blackboard({ tile }: { tile: EditorTile }) {
  const defaults = useCatalogStore((state) => state.tilesCatalog.find((item) => item.tile_key === tile.tile_key)?.default_blackboard);
  const [key, setKey] = useState("");
  const [value, setValue] = useState("0");
  const pairs = tile.blackboard ?? [];
  const patch = (recipe: (draft: EditorTile) => void) => change(tile.row, tile.col, recipe);
  return (
    <Fold title="机关参数" open={pairs.length > 0} note={pairs.length ? `${pairs.length} 项` : "没有"}>
      {pairs.map((pair, index) => (
        <div key={index} className="bb-row">
          <input value={pair.key} aria-label="参数名" readOnly title={pair.key} />
          <input
            key={pairValue(pair)} defaultValue={pairValue(pair)} aria-label={`${pair.key} 的值`} onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
            onBlur={(event) => event.target.value !== pairValue(pair) && patch((draft) => writePair(draft.blackboard![index], event.target.value))}
          />
          <button type="button" className="btn icon ghost" aria-label={`删除 ${pair.key}`} onClick={() => patch((draft) => { draft.blackboard!.splice(index, 1); if (!draft.blackboard!.length) delete draft.blackboard; })}><Trash2 size={13} /></button>
        </div>
      ))}
      <form
        className="bb-row"
        onSubmit={(event) => {
          event.preventDefault();
          const name = key.trim();
          if (!name) return;
          patch((draft) => {
            const list = (draft.blackboard ??= []);
            let pair = list.find((item) => item.key === name);
            if (!pair) list.push((pair = { key: name, value: 0, valueStr: null }));
            writePair(list.find((item) => item.key === name)!, value);
          });
          setKey("");
        }}
      >
        <input value={key} placeholder="参数名" aria-label="新参数名" onChange={(event) => setKey(event.target.value)} />
        <input value={value} placeholder="值" aria-label="新参数的值" onChange={(event) => setValue(event.target.value)} />
        <button type="submit" className="btn icon" aria-label="添加参数" disabled={!key.trim()}><Plus size={14} /></button>
      </form>
      {defaults && defaults.length > 0 && <button type="button" className="btn small" onClick={() => patch((draft) => { draft.blackboard = defaults.map((pair) => ({ ...pair })); })}>载入默认参数</button>}
      {tile.effects && tile.effects.length > 0 && <p className="note">还带有 {tile.effects.length} 项地块特效，保存时原样保留。</p>}
    </Fold>
  );
}

const numberOf = (tile: EditorTile, key: string) => {
  const value = tile.blackboard?.find((pair) => pair.key === key)?.value;
  return value === undefined || value === null ? undefined : Number(value);
};

function Tunnel({ project, tile }: { project: Project; tile: EditorTile }) {
  const entrance = tile.tile_key === "tile_telin";
  if (!entrance && tile.tile_key !== "tile_telout") return null;
  const set = (values: Record<string, number>) =>
    change(tile.row, tile.col, (draft) => {
      const list = (draft.blackboard ??= []);
      for (const [key, value] of Object.entries(values)) {
        const pair = list.find((item) => item.key === key);
        if (pair) pair.value = value;
        else list.push({ key, value, valueStr: null });
      }
    });
  if (!entrance) {
    const sources = project.tiles.filter((item) => item.tile_key === "tile_telin" && numberOf(item, "target_row") === tile.row && numberOf(item, "target_col") === tile.col);
    return (
      <Section title="通道出口">
        {sources.length ? <div className="chip-row">{sources.map((item) => <button key={cellId(item.row, item.col)} type="button" onClick={() => select({ kind: "tile", row: item.row, col: item.col })}>入口 {cellName(project, item.row, item.col)}</button>)}</div> : <p className="empty">还没有入口指向这里。选中一个通道入口来绑定。</p>}
      </Section>
    );
  }
  const exits = project.tiles.filter((item) => item.tile_key === "tile_telout");
  const row = numberOf(tile, "target_row");
  const col = numberOf(tile, "target_col");
  const target = row !== undefined && col !== undefined ? cellId(row, col) : "";
  return (
    <Section title="通向哪里">
      <Pick
        label="出口" value={target}
        options={[
          ...(target && exits.some((item) => cellId(item.row, item.col) === target) ? [] : [{ value: target, label: target ? `${cellName(project, row!, col!)}（那里不是出口）` : "自动" }]),
          ...exits.map((item) => ({ value: cellId(item.row, item.col), label: `出口 ${cellName(project, item.row, item.col)}` })),
        ]}
        onChange={(value) => { const [target_row, target_col] = value.split(",").map(Number); if (value) set({ target_row, target_col }); }}
      />
      <Num label="通过用时" value={numberOf(tile, "wait_time") ?? 0.5} step={0.1} unit="s" onChange={(wait_time) => set({ wait_time })} />
      {!exits.length && <p className="note">图上还没有通道出口，先放一个。</p>}
    </Section>
  );
}

interface Thing {
  key: string;
  name: string;
  kind: string;
  icon?: string | null;
  go: Selection;
}

/** 选择工具只认格子，这一格上的东西从这里进入。 */
function Contents({ project, row, col }: { project: Project; row: number; col: number }) {
  const layer = useStore((state) => state.layer);
  const things = useMemo((): Thing[] => {
    const here = (item: { row: number; col: number }) => Math.round(item.row) === row && Math.round(item.col) === col;
    const list: Thing[] = [];
    project.traps.forEach((item, index) => here(item) && list.push({ key: `t${index}`, kind: "装置", name: trapName(item.trap_id), icon: trapOf(item.trap_id)?.icon, go: { kind: "trap", index } }));
    project.props.forEach((item, index) => {
      const spot = propSpot(project, item);
      if (here(item) || (Math.abs(spot.x - col) < 0.5 && Math.abs(spot.y - row) < 0.5)) list.push({ key: `p${index}`, kind: "摆件", name: item.name || item.prop_id, icon: propUrl(project, item), go: { kind: "prop", index } });
    });
    project.waters.forEach((item, index) => {
      const inside = row >= Math.min(item.r0, item.r1) && row <= Math.max(item.r0, item.r1) && col >= Math.min(item.c0, item.c1) && col <= Math.max(item.c0, item.c1);
      if (inside) list.push({ key: `w${index}`, kind: "水面", name: item.name || `水面 ${index + 1}`, icon: waterUrl(project, item), go: { kind: "water", index } });
    });
    project.lights.forEach((item, index) => here(item) && list.push({ key: `l${index}`, kind: "光源", name: item.name || LIGHT_NAME[item.kind], go: { kind: "light", index } }));
    Object.entries(project.regions).forEach(([name, region]) => regionCells(region).has(cellId(row, col)) && list.push({ key: `r${name}`, kind: "选区", name, go: { kind: "region", name } }));
    for (const pool of ["routes", "extra_routes"] as Pool[]) {
      project[pool].forEach((route, index) => {
        const roles = route ? nodesOf(route).filter((node) => here(node.position)).map((node) => (node.kind === "start" ? "起点" : node.kind === "end" ? "终点" : node.data?.type === 6 ? "现身点" : node.data?.disappearAfter ? "消失点" : "途经")) : [];
        if (roles.length) list.push({ key: `${pool}${index}`, kind: "路线", name: `${routeName(pool, index)}，${[...new Set(roles)].join("、")}`, go: { kind: "route", pool, index } });
      });
    }
    return list;
  }, [project, row, col]);
  const impacts = impactOf(project, null).cells.get(cellId(row, col)) ?? [];
  if (!things.length && !impacts.length) return null;
  const open = (thing: Thing) => {
    if (thing.go?.kind === "route" && layer !== "enemy") setLayer("enemy");
    select(thing.go);
  };
  return (
    <Section title="这一格上">
      <div className="rows">
        {things.map((thing) => (
          <button key={thing.key} type="button" onClick={() => open(thing)}>
            {thing.icon && <img src={thing.icon} alt="" loading="lazy" />}
            <span>{thing.name}</span>
            <em>{thing.kind}</em>
          </button>
        ))}
        {impacts.map((item) => {
          const affix = project.affixes.find((entry) => entry.name === item.names[0]);
          return (
            <button key={item.kind + item.text} type="button" title={item.names.join("、")} onClick={() => { if (!affix) return; if (layer !== "affix") setLayer("affix"); select({ kind: "affix", id: affix.id }); }}>
              <span>{item.names[0]}：{item.text}</span><em>词条</em>
            </button>
          );
        })}
      </div>
    </Section>
  );
}

function Looks({ project, tile }: { project: Project; tile: EditorTile }) {
  const { row, col } = tile;
  const key = `${row}_${col}`;
  const custom = project.tile_surface_overrides?.[key];
  const brushes = project.brushes.map((item, index) => ({ item, index })).filter(({ item }) => item.row === row && item.col === col);
  return (
    <Section title="花纹和贴面">
      <div className="line-row">
        <span className="slot"><img src={surfaceUrl(project, tile)} alt="" />{custom ? "单独换过花纹" : SURFACE_SLOT_LABEL[defaultSlotForTile(tile)]}</span>
        {custom && <button type="button" className="btn small ghost" onClick={() => run(() => useProjectStore.getState().paintCellSurface(row, col, null))}>还原</button>}
        <button
          type="button" className="btn small"
          onClick={() => { setLayer("scene"); setTool("surface"); if (custom) useStore.setState((state) => ({ pick: { ...state.pick, surface: { ...custom } } })); toast("在左侧选一种花纹，再点格子"); }}
        >
          更换
        </button>
      </div>
      {brushes.map(({ item, index }) => {
        const patch = (value: Partial<typeof item>) => edit((draft) => { Object.assign(draft.brushes[index], value); });
        return (
          <div key={index} className="card">
            <header>
              <img className="card-thumb" src={brushUrl(project, item)} alt="" />
              <b>{item.name || item.brush_id}</b>
              <button type="button" className="btn icon ghost tiny" aria-label="移除贴面" onClick={() => edit((draft) => { draft.brushes.splice(index, 1); })}><Trash2 size={13} /></button>
            </header>
            <div className="field"><span>旋转</span><Seg label="旋转" value={quarter(item.rotation_deg)} options={TURNS} onChange={(rotation_deg) => patch({ rotation_deg })} /></div>
            <Opt label="高度偏移" value={item.z_offset} base="自动" step={0.02} onChange={(value) => patch({ z_offset: typeof value === "number" ? value : null })} />
          </div>
        );
      })}
    </Section>
  );
}

export function TilePanel({ project, row, col }: { project: Project; row: number; col: number }) {
  const catalog = useCatalogStore((state) => state.tilesCatalog);
  const options = useMemo(
    () => [...terrainTypes().map((item) => ({ ...item, category: "地形" })), ...functionalTypes()].map((item) => ({ value: item.key, label: item.name, note: item.key.slice(5), group: item.category })),
    [catalog],
  );
  const tile = tileAt(project, row, col);
  if (!tile) return null;
  const info = tileType(tile.tile_key);
  const patch = (value: Partial<EditorTile>) => change(row, col, (draft) => Object.assign(draft, value));
  const setType = (key: string) => {
    const next = catalog.find((item) => item.tile_key === key);
    change(row, col, (draft) => {
      draft.tile_key = key;
      if (next) {
        draft.height_type = next.height_type;
        draft.buildable_type = next.buildable_type;
        draft.passable_mask = next.passable_mask;
        if (next.default_blackboard?.length) draft.blackboard = next.default_blackboard.map((pair) => ({ ...pair }));
        else delete draft.blackboard;
      }
      delete draft.hide_default_overlay;
      delete draft.custom_skin;
    });
  };
  return (
    <>
      <Head title={`${cellName(project, row, col)} ${info.name}`} sub={info.hint || undefined} />
      <Contents project={project} row={row} col={col} />
      <Section title="地块">
        <Combo label="类型" value={tile.tile_key} shown={info.name} options={options} onChange={setType} />
        <div className="field">
          <span>高度</span>
          <Seg label="高度" value={tile.height_type} options={[{ value: 0, label: "低地" }, { value: 1, label: "高台" }]} onChange={(height_type) => patch({ height_type })} />
        </div>
        <div className="field">
          <span>部署</span>
          <Seg label="部署" value={tile.buildable_type} options={["无", "近战", "远程", "全部"].map((label, value) => ({ value, label, title: BUILD_NAME[value] }))} onChange={(buildable_type) => patch({ buildable_type })} />
        </div>
        <div className="field">
          <span>通行</span>
          <Seg label="通行" value={tile.passable_mask} options={["无", "地面", "飞行", "全部"].map((label, value) => ({ value, label, title: PASS_NAME[value] }))} onChange={(passable_mask) => patch({ passable_mask })} />
        </div>
      </Section>
      <Tunnel project={project} tile={tile} />
      <Blackboard key={`b${tile.tile_key}`} tile={tile} />
      <Looks project={project} tile={tile} />
      <SkinFields key={`s${tile.tile_key}`} tile={tile} />
      <p className="code">脚本坐标 row {row}, col {col}</p>
    </>
  );
}
