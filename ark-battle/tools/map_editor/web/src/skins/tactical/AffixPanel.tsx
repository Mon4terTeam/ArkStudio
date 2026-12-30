import { Copy, Plus, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import {
  AFFIX_CATEGORIES, AFFIX_CATEGORY_META, AFFIX_SOURCE_LABELS, BUILDABLE_MASK_OPTIONS, ENEMY_LEVEL_TYPE_OPTIONS, HEIGHT_TYPE_MASK_OPTIONS, PROFESSION_BITMASK_OPTIONS, getForbidLocationKey, parseForbidLocations,
} from "../../engine/affixes";
import { useCatalogStore } from "../../store/catalogStore";
import { useProjectStore } from "../../store/projectStore";
import type { RuneKeyMeta, RuneKeyParamMeta } from "../../types/catalog";
import type { AffixCategory, AtomicRuneSpec, RuneSelectorSpec } from "../../types/project";
import { Head } from "./Head";
import { SCOPES, addTier, mutexOptions, patchAffix, setMutex } from "./contracts";
import { impactLines } from "./impact";
import { plain, type Project } from "./model";
import { edit, run, select, setTool, startForbid, useParts } from "./store";
import { Check, Chips, Combo, Fold, Num, Opt, Pick, Section, Seg, Txt, type Option } from "./ui";

type ListField = { [Key in keyof RuneSelectorSpec]-?: NonNullable<RuneSelectorSpec[Key]> extends string[] ? Key : never }[keyof RuneSelectorSpec];
type MaskField = Exclude<keyof RuneSelectorSpec, ListField>;

const PEOPLE: { key: ListField; label: string; from: "enemies" | "operators" | "tiles" }[] = [
  { key: "enemyIdFilter", label: "只对这些敌人", from: "enemies" },
  { key: "enemyIdExcludeFilter", label: "排除这些敌人", from: "enemies" },
  { key: "charIdFilter", label: "只对这些干员", from: "operators" },
  { key: "charIdExcludeFilter", label: "排除这些干员", from: "operators" },
  { key: "tileKeyFilter", label: "只对这些地块", from: "tiles" },
];
const WORDS: { key: ListField; label: string; hint: string }[] = [
  { key: "enemyActionHiddenGroupFilter", label: "只对这些隐藏组", hint: "隐藏组名，回车添加" },
  { key: "skillIdFilter", label: "只对这些技能", hint: "如 skchr_amiya_2" },
  { key: "groupTagFilter", label: "分组标签", hint: "回车添加" },
  { key: "filterTagFilter", label: "单位标签", hint: "回车添加" },
  { key: "filterTagExcludeFilter", label: "排除单位标签", hint: "回车添加" },
  { key: "subProfessionExcludeFilter", label: "排除职业分支", hint: "如 physician" },
  { key: "mapTagFilter", label: "地图标签", hint: "回车添加" },
];
const NUMBERS: { key: MaskField; label: string }[] = [
  { key: "sideType", label: "阵营编号" },
  { key: "playerSideMask", label: "玩家侧掩码" },
  { key: "mapLayerMask", label: "地图层掩码" },
];
const splitIds = (value: unknown) => (typeof value === "string" ? value.split("|").map((item) => item.trim()).filter(Boolean) : []);

const holdsCells = (rune: AtomicRuneSpec, param: RuneKeyParamMeta, meta?: RuneKeyMeta) =>
  param.type === "locations" || (rune.key === "global_forbid_location" && param.key === getForbidLocationKey(rune, meta));

const changeRune = (id: string, index: number, recipe: (rune: AtomicRuneSpec) => void, key: string | null = null) =>
  edit((draft) => {
    const rune = draft.affixes.find((item) => item.id === id)?.runes[index];
    if (rune) recipe(rune);
  }, key);

function useOptions(): Record<"enemies" | "operators" | "tiles", Option[]> {
  const enemies = useCatalogStore((state) => state.enemiesCatalog);
  const operators = useCatalogStore((state) => state.operatorsCatalog);
  const tiles = useCatalogStore((state) => state.tilesCatalog);
  return useMemo(() => ({
    enemies: enemies.map((item) => ({ value: item.id, label: item.name || item.id, note: item.id.replace(/^enemy_/, ""), icon: item.icon_url })),
    operators: operators.map((item) => ({ value: item.id, label: item.name, note: item.profession_cn })),
    tiles: tiles.map((item) => ({ value: item.tile_key, label: item.name, note: item.tile_key.slice(5) })),
  }), [enemies, operators, tiles]);
}

function Selector({ id, index, rune, options, groups }: { id: string; index: number; rune: AtomicRuneSpec; options: ReturnType<typeof useOptions>; groups: Option[] }) {
  const selector = rune.selector ?? {};
  const set = (field: keyof RuneSelectorSpec, value: number | string[] | undefined) =>
    changeRune(id, index, (draft) => {
      const next: Record<string, unknown> = { ...draft.selector };
      if (value === undefined || (Array.isArray(value) && !value.length)) delete next[field];
      else next[field] = value;
      if (Object.keys(next).length) draft.selector = next as RuneSelectorSpec;
      else delete draft.selector;
    });
  const mask = selector.professionMask ?? 0;
  const count = Object.keys(selector).length;
  const levels = selector.enemyLevelTypeFilter ?? [];
  return (
    <Fold title="限定对象" note={count ? `${count} 项限定` : "不限"} open={count > 0}>
      <div className="field chips">
        <span>敌人级别，都不选就是不限</span>
        <div className="chip-row">
          {ENEMY_LEVEL_TYPE_OPTIONS.map((item) => {
            const on = levels.includes(item.value);
            return <button key={item.value} type="button" aria-pressed={on} onClick={() => set("enemyLevelTypeFilter", on ? levels.filter((value) => value !== item.value) : [...levels, item.value])}>{item.label}</button>;
          })}
        </div>
      </div>
      <div className="field chips">
        <span>干员职业，都不选就是不限</span>
        <div className="chip-row">
          {PROFESSION_BITMASK_OPTIONS.map((item) => <button key={item.bit} type="button" aria-pressed={(mask & item.bit) !== 0} onClick={() => set("professionMask", (mask ^ item.bit) || undefined)}>{item.label}</button>)}
        </div>
        <div className="chip-row">
          <button type="button" onClick={() => set("professionMask", 639)}>选八个职业</button>
          <button type="button" onClick={() => set("professionMask", 1023)}>全选</button>
          {mask > 0 && <button type="button" onClick={() => set("professionMask", undefined)}>清空</button>}
        </div>
      </div>
      <div className="field"><span>部署位</span><Seg label="部署位" value={selector.buildableMask ?? 0} options={BUILDABLE_MASK_OPTIONS} onChange={(value) => set("buildableMask", value || undefined)} /></div>
      <div className="field"><span>所在高度</span><Seg label="所在高度" value={selector.heightTypeMask ?? 0} options={HEIGHT_TYPE_MASK_OPTIONS} onChange={(value) => set("heightTypeMask", value || undefined)} /></div>
      {PEOPLE.map((field) => <Chips key={field.key} label={field.label} values={selector[field.key] ?? []} options={options[field.from]} placeholder="搜索名称后添加" onChange={(values) => set(field.key, values)} />)}
      <Fold title="更多限定" open={[...WORDS, ...NUMBERS].some((field) => selector[field.key] !== undefined)}>
        {WORDS.map((field) => <Chips key={field.key} label={field.label} values={selector[field.key] ?? []} options={field.key === "enemyActionHiddenGroupFilter" ? groups : undefined} placeholder={field.hint} onChange={(values) => set(field.key, values)} />)}
        <div className="grid2">{NUMBERS.map((field) => <Opt key={field.key} label={field.label} base="不限" value={selector[field.key]} onChange={(value) => set(field.key, value as number | undefined)} />)}</div>
      </Fold>
    </Fold>
  );
}

function RawBoard({ id, index, rune }: { id: string; index: number; rune: AtomicRuneSpec }) {
  const [key, setKey] = useState("");
  const [value, setValue] = useState("");
  const [text, setText] = useState(false);
  const write = (name: string, raw: string, asText: boolean) =>
    changeRune(id, index, (draft) => { draft.blackboard[name] = asText ? raw : Number(raw) || 0; });
  return (
    <Fold title="全部参数" note={`${Object.keys(rune.blackboard).length} 个`}>
      <p className="note top">这里能加目录里没有列出的参数。“数”和“文”是数值还是文本，点一下切换。</p>
      {Object.entries(rune.blackboard).map(([name, current]) => {
        const isText = typeof current === "string";
        return (
          <div key={name} className="raw-row">
            <span title={name}>{name}</span>
            <button type="button" className="btn small" title="切换数值和文本" onClick={() => write(name, String(current), !isText)}>{isText ? "文" : "数"}</button>
            <input
              key={String(current)} defaultValue={String(current)} aria-label={`${name} 的值`} onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
              onBlur={(event) => event.target.value !== String(current) && write(name, event.target.value, isText)}
            />
            <button type="button" className="btn icon ghost tiny" aria-label={`删除 ${name}`} onClick={() => changeRune(id, index, (draft) => { delete draft.blackboard[name]; })}><Trash2 size={13} /></button>
          </div>
        );
      })}
      <form className="raw-row" onSubmit={(event) => { event.preventDefault(); if (!key.trim()) return; write(key.trim(), value, text); setKey(""); setValue(""); }}>
        <input value={key} placeholder="参数名" aria-label="新参数名" onChange={(event) => setKey(event.target.value)} />
        <button type="button" className="btn small" title="切换数值和文本" onClick={() => setText(!text)}>{text ? "文" : "数"}</button>
        <input value={value} placeholder="值" aria-label="新参数的值" onChange={(event) => setValue(event.target.value)} />
        <button type="submit" className="btn icon tiny" aria-label="添加参数" disabled={!key.trim()}><Plus size={13} /></button>
      </form>
    </Fold>
  );
}

function Locations({ id, index, rune, name, label }: { id: string; index: number; rune: AtomicRuneSpec; name: string; label: string }) {
  const { tool, forbidAffix } = useParts("tool", "forbidAffix");
  const raw = String(rune.blackboard[name] ?? "");
  const count = parseForbidLocations(raw).length;
  const painting = tool === "forbid" && forbidAffix === id;
  const forbid = rune.key === "global_forbid_location";
  return (
    <div className="locations">
      {forbid && (
        <button type="button" className="btn stretch" aria-pressed={painting} onClick={() => { if (painting) setTool("select"); else startForbid(id); }}>{painting ? "正在涂，点这里结束" : "在图上涂"}</button>
      )}
      <Opt label={`${label}，${count} 格`} text base="(行,列)|(行,列)" value={raw || undefined} onChange={(value) => changeRune(id, index, (draft) => { draft.blackboard[name] = String(value ?? ""); })} />
    </div>
  );
}

function Param({ id, index, rune, param, options, aliases, groups }: { id: string; index: number; rune: AtomicRuneSpec; param: RuneKeyParamMeta; options: ReturnType<typeof useOptions>; aliases: string[]; groups: Option[] }) {
  const value = rune.blackboard[param.key];
  const set = (next: number | string | undefined) =>
    changeRune(id, index, (draft) => {
      if (next === undefined && param.type === "number") delete draft.blackboard[param.key];
      else draft.blackboard[param.key] = next ?? "";
    });
  if (holdsCells(rune, param)) return <Locations id={id} index={index} rune={rune} name={param.key} label={param.label} />;
  const setIds = (values: string[]) => set(values.join("|"));
  if (param.type === "enemy_ids" || param.key === "enemy") return <Chips label={`${param.label}，空着就是不限`} values={splitIds(value)} options={options.enemies} placeholder="搜索敌人后添加" onChange={setIds} />;
  if (param.type === "char_ids" || param.key === "char") return <Chips label={`${param.label}，空着就是不限`} values={splitIds(value)} options={options.operators} placeholder="搜索干员后添加" onChange={setIds} />;
  if (param.key === "tile") return <Chips label={param.label} values={splitIds(value)} options={options.tiles} placeholder="搜索地块后添加" onChange={setIds} />;
  if (param.key === "key" && rune.key.startsWith("level_hidden_group")) return <Chips label={param.label} values={splitIds(value)} options={groups} placeholder="隐藏组名，回车添加" onChange={setIds} />;
  if (param.key === "key" && rune.key.startsWith("level_predefine")) return <Txt label={param.label} value={String(value ?? "")} list={aliases} placeholder="装置别名" onChange={(next) => changeRune(id, index, (draft) => { draft.blackboard[param.key] = next; }, `rune-${id}-${index}-${param.key}`)} />;
  return (
    <>
      <Opt label={param.label} title={[param.key, param.hint].filter(Boolean).join("，")} text={param.type === "string" || typeof value === "string"} base={param.default === "" ? "空" : param.default} value={value} step={0.1} onChange={set} />
    </>
  );
}

function Rune({ id, index, rune, meta, types, options, aliases, groups }: { id: string; index: number; rune: AtomicRuneSpec; meta?: RuneKeyMeta; types: Option[]; options: ReturnType<typeof useOptions>; aliases: string[]; groups: Option[] }) {
  const catalog = useCatalogStore((state) => state.affixCatalog);
  const change = (key: string) =>
    changeRune(id, index, (draft) => {
      draft.key = key;
      for (const param of catalog?.rune_keys.find((item) => item.key === key)?.params ?? []) {
        if (!(param.key in draft.blackboard) && param.default !== undefined) draft.blackboard[param.key] = param.default;
      }
    });
  const params = meta?.params ?? [];
  const extra = Object.keys(rune.blackboard).filter((key) => !params.some((param) => param.key === key));
  const wide = (param: RuneKeyParamMeta) => param.type !== "number" || holdsCells(rune, param, meta) || typeof rune.blackboard[param.key] === "string";
  const draw = (param: RuneKeyParamMeta) => <Param key={param.key} id={id} index={index} rune={rune} param={param} options={options} aliases={aliases} groups={groups} />;
  const covered = params.some((param) => holdsCells(rune, param, meta));
  return (
    <div className="card rune-card">
      <header>
        <b>{meta?.label ?? rune.key}</b>
        {meta?.affects_map && <em className="tag">影响地图</em>}
        <button type="button" className="btn icon ghost tiny" aria-label={`删除效果 ${meta?.label ?? rune.key}`} onClick={() => edit((draft) => { draft.affixes.find((item) => item.id === id)?.runes.splice(index, 1); })}><Trash2 size={13} /></button>
      </header>
      {meta?.description && <p className="note top">{meta.description}</p>}
      <Combo label="效果类型" value={rune.key} options={types} custom="使用自定义效果" onChange={change} />
      {params.filter(wide).map(draw)}
      {rune.key === "global_forbid_location" && !covered && <Locations id={id} index={index} rune={rune} name={getForbidLocationKey(rune, meta)} label="禁部署坐标" />}
      <div className="grid2">
        {params.filter((param) => !wide(param)).map(draw)}
        {!meta && extra.map((key) => draw({ key, label: key, type: typeof rune.blackboard[key] === "number" ? "number" : "string" }))}
      </div>
      <Selector id={id} index={index} rune={rune} options={options} groups={groups} />
      <RawBoard id={id} index={index} rune={rune} />
    </div>
  );
}

export function AffixPanel({ project, id }: { project: Project; id: string }) {
  const catalog = useCatalogStore((state) => state.affixCatalog);
  const options = useOptions();
  const types = useMemo(
    () => AFFIX_CATEGORIES.flatMap((category) => (catalog?.rune_keys ?? []).filter((item) => item.category === category).map((item): Option => ({ value: item.key, label: item.label, note: item.affects_map ? "影响地图" : undefined, group: AFFIX_CATEGORY_META[category].label }))),
    [catalog],
  );
  const { aliases, groups } = useMemo(() => {
    const actions = [...project.waves.flatMap((wave) => wave.fragments), ...Object.values(project.branches).flatMap((branch) => branch.phases)].flatMap((fragment) => fragment.actions);
    return {
      aliases: [...new Set(project.traps.map((trap) => trap.alias).filter((alias): alias is string => Boolean(alias)))],
      groups: [...new Set(actions.map((action) => action.hiddenGroup).filter((group): group is string => Boolean(group)))].map((group): Option => ({ value: group, label: group })),
    };
  }, [project.waves, project.branches, project.traps]);
  const affix = project.affixes.find((item) => item.id === id);
  if (!affix) return null;
  const optional = affix.scope === "optional";
  const mutexes = mutexOptions(project, id);
  const group = affix.mutex_group ? `g:${affix.mutex_group}` : "";
  const lines = impactLines(project, affix);
  const addRune = () => {
    const [first] = catalog?.rune_keys ?? [];
    const blackboard = Object.fromEntries((first?.params ?? []).filter((param) => param.default !== undefined).map((param) => [param.key, param.default!]));
    edit((draft) => { draft.affixes.find((item) => item.id === id)?.runes.push({ key: first?.key ?? "enemy_attribute_mul", blackboard }); });
  };
  const duplicate = () => {
    const copy = run(() => useProjectStore.getState().duplicateAffix(id));
    if (copy) select({ kind: "affix", id: copy });
  };
  return (
    <>
      <Head title={plain(affix.name)} sub={`${AFFIX_SOURCE_LABELS[affix.source] ?? affix.source}，${affix.enabled ? "已启用" : "未启用"}`} removable />
      {lines.length > 0 && (
        <Section title="对地图的影响">
          <ul className="lines">{lines.map((line) => <li key={line}>{line}</li>)}</ul>
          {!affix.enabled && <p className="note">还没启用，图上显示的是预览。</p>}
        </Section>
      )}
      <Section title="词条" aside={<button type="button" className="btn small" onClick={duplicate}><Copy size={13} /> 复制</button>}>
        <Check label="启用" checked={affix.enabled} onChange={(enabled) => patchAffix(id, { enabled })} />
        <Txt label="名称" value={affix.name} onChange={(name) => patchAffix(id, { name }, `affix-name-${id}`)} />
        <label className="field"><span>说明</span><textarea rows={3} value={affix.description} onChange={(event) => patchAffix(id, { description: event.target.value }, `affix-text-${id}`)} /></label>
        <div className="field"><span>什么时候生效</span><Seg label="什么时候生效" value={affix.scope} options={SCOPES} onChange={(scope) => patchAffix(id, { scope })} /></div>
        <Pick label="分类" value={affix.category} options={AFFIX_CATEGORIES.map((value) => ({ value, label: AFFIX_CATEGORY_META[value].label }))} onChange={(category) => patchAffix(id, { category: category as AffixCategory })} />
      </Section>
      {optional && (
        <Section title="合约" aside={<button type="button" className="btn small" onClick={() => addTier(id)}><Copy size={13} /> 加一档</button>}>
          <Num label="风险等级" value={affix.score} onChange={(score) => patchAffix(id, { score })} />
          <Pick label="互斥，同组只能选一条" value={mutexes.some((item) => item.value === group) ? group : ""} options={mutexes} onChange={(value) => setMutex(id, value)} />
          <Check label="必选" note="没选就不能出战" checked={affix.essential} onChange={(essential) => patchAffix(id, { essential })} />
        </Section>
      )}
      <Section title="效果" aside={<button type="button" className="btn small" onClick={addRune}><Plus size={13} /> 加效果</button>}>
        {affix.runes.length ? (
          affix.runes.map((rune, index) => <Rune key={`${index}${rune.key}`} id={id} index={index} rune={rune} meta={catalog?.rune_keys.find((item) => item.key === rune.key)} types={types} options={options} aliases={aliases} groups={groups} />)
        ) : (
          <p className="empty">这个词条还没有效果，加一个才会生效。</p>
        )}
      </Section>
    </>
  );
}
