import { RotateCcw } from "lucide-react";
import { useEffect, useMemo } from "react";
import { ENEMY_APPLY_WAY_LABELS, ENEMY_IMMUNITY_OPTIONS } from "../../engine/labels";
import { enemyDetailCacheKey, useCatalogStore } from "../../store/catalogStore";
import { useProjectStore } from "../../store/projectStore";
import type { EnemyDetailResponse, EnemySkillMeta } from "../../types/catalog";
import type { EnemyEntryModel, EnemyOverrides, EnemySkillOverride, EnemySpData } from "../../types/project";
import { Head } from "./Head";
import { LEVEL_NAME, allActions, enemyOf, isMain, routeName, poolOf, sameScope, scopesOf, type Enemy, type Project } from "./model";
import { edit, run, select, setLayer, setScope, toast, useStore } from "./store";
import { Check, Chips, Fold, Opt, Pick, Section } from "./ui";

type Attribute = keyof EnemyDetailResponse["attributes"];
type Stat = Attribute | "rangeRadius" | "lifePointReduce";
type Value = number | string | undefined;

const STATS: { key: Stat; label: string; step?: number }[] = [
  { key: "maxHp", label: "生命上限", step: 100 },
  { key: "atk", label: "攻击力", step: 10 },
  { key: "def", label: "防御力", step: 10 },
  { key: "magicResistance", label: "法术抗性", step: 5 },
  { key: "moveSpeed", label: "移动速度", step: 0.1 },
  { key: "massLevel", label: "重量" },
];
const MORE: typeof STATS = [
  { key: "baseAttackTime", label: "攻击间隔（秒）", step: 0.1 },
  { key: "attackSpeed", label: "攻击速度", step: 10 },
  { key: "rangeRadius", label: "攻击半径（格）", step: 0.1 },
  { key: "lifePointReduce", label: "漏怪扣几点生命" },
  { key: "blockVolume", label: "占几个阻挡数" },
  { key: "hpRecoveryPerSec", label: "每秒回血", step: 10 },
  { key: "epResistance", label: "元素抗性", step: 5 },
  { key: "epDamageResistance", label: "损伤抗性", step: 5 },
  { key: "tauntLevel", label: "嘲讽等级" },
];
const SKILL_FIELDS = [
  { key: "initCooldown", label: "首次释放前（秒）", step: 0.5 },
  { key: "cooldown", label: "冷却（秒）", step: 0.5 },
  { key: "spCost", label: "技力消耗", step: 1 },
  { key: "priority", label: "优先级", step: 1 },
] as const;
const SP_FIELDS: { key: "maxSp" | "initSp" | "increment"; label: string; step: number }[] = [
  { key: "maxSp", label: "最大技力", step: 1 },
  { key: "initSp", label: "初始技力", step: 1 },
  { key: "increment", label: "每秒回复", step: 0.1 },
];

const isBlank = (value: unknown) => value === undefined || value === null || (typeof value === "object" && !Array.isArray(value) && Object.keys(value as object).length === 0);

/** 清空的字段从工程里删掉，避免留下空壳被当成改动。 */
function put<Target extends object>(target: Target, key: keyof Target, value: unknown) {
  if (isBlank(value)) delete target[key];
  else target[key] = value as Target[keyof Target];
}

function change(id: string, recipe: (overrides: EnemyOverrides, entry: EnemyEntryModel) => void) {
  edit((draft) => {
    const list = (draft.enemies ??= []);
    let entry = list.find((item) => item.id === id);
    if (!entry) {
      list.push({ id, level: 0, overrides: {} });
      entry = list[list.length - 1];
      const manifest = useCatalogStore.getState().enemiesCatalog.find((item) => item.id === id)?.manifest_path;
      if (enemyOf(id)?.custom && manifest && !draft.custom_manifests.includes(manifest)) draft.custom_manifests.push(manifest);
    }
    recipe((entry.overrides ??= {}), entry);
  });
}

const changeSkill = (id: string, prefabKey: string, recipe: (skill: EnemySkillOverride) => void) =>
  change(id, (overrides) => {
    const list = (overrides.skills ??= []);
    let skill = list.find((item) => item.prefabKey === prefabKey);
    if (!skill) {
      list.push({ prefabKey });
      skill = list[list.length - 1];
    }
    recipe(skill);
    const kept = list.filter((item) => Object.entries(item).some(([key, value]) => key !== "prefabKey" && !isBlank(value)));
    if (kept.length) overrides.skills = kept;
    else delete overrides.skills;
  });

type Board = EnemySkillMeta["blackboard"];
function BoardFields({ base, values, onChange }: { base: Board; values?: Record<string, number | string>; onChange: (key: string, value: Value) => void }) {
  const extra = Object.keys(values ?? {}).filter((key) => !base.some((item) => item.key === key));
  const items = [...base, ...extra.map((key) => ({ key, value: 0, valueStr: typeof values![key] === "string" ? "" : null }))];
  return (
    <div className="grid2">
      {items.map((item) => {
        const text = item.valueStr !== null && item.valueStr !== undefined;
        return <Opt key={item.key} label={item.key} title={item.key} text={text} base={text ? item.valueStr! : item.value} value={values?.[item.key]} step={0.1} onChange={(value) => onChange(item.key, value)} />;
      })}
    </div>
  );
}

function Skill({ id, meta, own }: { id: string; meta: EnemySkillMeta; own?: EnemySkillOverride }) {
  return (
    <div className="card">
      <header>
        <b>{meta.prefabKey}</b>
        {own && <button type="button" className="btn small ghost" onClick={() => changeSkill(id, meta.prefabKey, (skill) => { Object.keys(skill).forEach((key) => key !== "prefabKey" && delete skill[key as keyof EnemySkillOverride]); })}>还原</button>}
      </header>
      <div className="grid2">
        {SKILL_FIELDS.map((field) => (
          <Opt key={field.key} label={field.label} base={meta[field.key]} step={field.step} value={own?.[field.key]} onChange={(value) => changeSkill(id, meta.prefabKey, (skill) => put(skill, field.key, value))} />
        ))}
      </div>
      {meta.blackboard.length > 0 && (
        <BoardFields
          base={meta.blackboard} values={own?.blackboard}
          onChange={(key, value) => changeSkill(id, meta.prefabKey, (skill) => {
            const board = { ...skill.blackboard };
            put(board, key, value);
            put(skill, "blackboard", board);
          })}
        />
      )}
    </div>
  );
}

function Immunities({ id, own, detail }: { id: string; own: EnemyOverrides; detail?: EnemyDetailResponse }) {
  return (
    <Fold title="异常免疫" note={Object.keys(own.immunities ?? {}).length ? `改了 ${Object.keys(own.immunities!).length} 项` : undefined} open={Boolean(own.immunities)}>
      <p className="note top">点一下切换：原值、改成免疫、改成不免疫。</p>
      <div className="tri">
        {ENEMY_IMMUNITY_OPTIONS.map(({ key, label }) => {
          const set = own.immunities?.[key];
          const base = detail?.immunities[key];
          return (
            <button
              key={key} type="button" data-set={set ?? undefined}
              onClick={() => change(id, (overrides) => {
                const next = { ...overrides.immunities };
                if (set === false) delete next[key];
                else next[key] = set === undefined;
                put(overrides, "immunities", next);
              })}
            >
              {label}
              <small>{set === undefined ? (base === undefined ? "原值" : base ? "原本免疫" : "不免疫") : set ? "改成免疫" : "改成不免疫"}</small>
            </button>
          );
        })}
      </div>
    </Fold>
  );
}

function Appearances({ project, id }: { project: Project; id: string }) {
  const found = useMemo(() => scopesOf(project).flatMap((scope) => allActions(project, scope)).filter(({ action }) => action.actionType === 0 && action.key === id), [project, id]);
  return (
    <Section title="本关出场">
      {found.length ? (
        <div className="rows">
          {found.map(({ ref, action }) => (
            <button
              key={`${ref.scope.branch ?? ""}:${ref.g}.${ref.f}.${ref.a}`} type="button"
              onClick={() => {
                if (useStore.getState().layer !== "enemy") setLayer("enemy");
                if (!sameScope(useStore.getState().scope, ref.scope)) setScope(ref.scope);
                select({ kind: "action", ref });
              }}
            >
              <span>{isMain(ref.scope) ? `第 ${ref.g + 1} 波片段 ${ref.f + 1}` : `分支 ${ref.scope.branch} 阶段 ${ref.f + 1}`}</span>
              <em>×{action.count}，{routeName(poolOf(ref.scope, action), action.routeIndex)}</em>
            </button>
          ))}
        </div>
      ) : (
        <p className="empty">还没有安排出场。把图鉴里的头像拖到下方的片段里。</p>
      )}
    </Section>
  );
}

export function EnemyPanel({ project, id }: { project: Project; id: string }) {
  const enemy: Enemy | undefined = enemyOf(id);
  const entry = project.enemies.find((item) => item.id === id);
  const level = entry?.level ?? 0;
  const cacheKey = enemyDetailCacheKey(id, level);
  const detail = useCatalogStore((state) => state.enemyDetails[cacheKey]);
  const failed = useCatalogStore((state) => state.enemyDetailErrors[cacheKey]);
  const load = (force = false) => useCatalogStore.getState().fetchEnemyDetail(id, level, force).catch(() => undefined);
  useEffect(() => { void load(); }, [id, level]);
  const own = entry?.overrides ?? {};
  const changed = Object.values(own).some((value) => !isBlank(value));
  const base = (key: Stat): number | undefined => {
    if (key === "rangeRadius" || key === "lifePointReduce") return detail?.[key];
    const listed = { maxHp: enemy?.hp, atk: enemy?.atk, def: enemy?.def, magicResistance: enemy?.res, moveSpeed: enemy?.speed, massLevel: enemy?.weight } as Partial<Record<Stat, number>>;
    return detail?.attributes[key] ?? listed[key];
  };
  const stat = ({ key, label, step }: (typeof STATS)[number]) => (
    <Opt key={key} label={label} base={base(key)} value={own[key]} step={step} onChange={(value) => change(id, (overrides) => put(overrides, key, value))} />
  );
  const choice = (label: string, key: "levelType" | "motion" | "applyWay", names: Record<string, string>, fallback?: string) => (
    <Pick
      label={label} value={own[key] ?? ""}
      options={[{ value: "", label: fallback ? `原值，${names[fallback] ?? fallback}` : "原值" }, ...Object.entries(names).map(([value, name]) => ({ value, label: name }))]}
      onChange={(value) => change(id, (overrides) => put(overrides, key, value || undefined))}
    />
  );
  const levels = detail?.levels.length ? detail.levels : [level];
  const tags = own.enemyTags ?? detail?.enemyTags ?? [];
  const users = scopesOf(project).flatMap((scope) => allActions(project, scope)).filter(({ action }) => action.key === id && (action.actionType === 0 || action.actionType === 5)).length;
  const talents = (detail?.talentBlackboard ?? []).filter((item) => item.key !== "enemy_talent_disabled");
  const { enemy_talent_disabled: disabled, ...ownTalents } = own.talentBlackboard ?? {};
  const patchTalent = (key: string, value: Value) => change(id, (overrides) => {
    const board = { ...overrides.talentBlackboard };
    put(board, key, value);
    put(overrides, "talentBlackboard", board);
  });
  const patchSp = (key: keyof EnemySpData, value: Value) => change(id, (overrides) => {
    const data = { ...overrides.spData };
    put(data, key, value);
    put(overrides, "spData", data);
  });
  const missing = (own.skills ?? []).filter((skill) => detail && !detail.skills.some((meta) => meta.prefabKey === skill.prefabKey));
  return (
    <>
      <Head title={enemy?.name ?? id} sub={enemy ? `${LEVEL_NAME[enemy.level]}，${enemy.motion === "FLY" ? "飞行" : "地面"}${enemy.custom ? "，自定义" : ""}` : "图鉴里没有这个敌人"} />
      {enemy?.icon && <div className="portrait" data-level={enemy.level}><img src={enemy.icon} alt={enemy.name} /></div>}
      {enemy?.desc && <p className="desc">{enemy.desc.replace(/<[^>]+>/g, "")}</p>}
      <div className="pair padded">
        {entry ? (
          <button type="button" className="btn" disabled={users > 0} title={users ? `还有 ${users} 个动作用到它` : undefined} onClick={() => { edit((draft) => { draft.enemies = draft.enemies?.filter((item) => item.id !== id); }); toast(`已把${enemy?.name ?? id}移出本关`); }}>移出本关</button>
        ) : (
          <button type="button" className="btn" onClick={() => run(() => useProjectStore.getState().addEnemyToStage(id))}>加入本关</button>
        )}
        <button type="button" className="btn" disabled={!changed} onClick={() => change(id, (_, item) => { item.overrides = {}; })}><RotateCcw size={14} /> 全部还原</button>
      </div>
      {failed && (
        <Section title="原始数值没读到" aside={<button type="button" className="btn small" onClick={() => void load(true)}>重试</button>}>
          <p className="note top">{failed}</p>
        </Section>
      )}
      <Section title="本关数值">
        <p className="note top">留空就用原值，灰字是原值。{entry ? "" : "改任意一项会自动把它加入本关。"}</p>
        {(levels.length > 1 || level > 0) && (
          <Pick label="等级" value={String(level)} options={[...new Set([...levels, level])].map((item) => ({ value: String(item), label: `${item} 级` }))} onChange={(value) => change(id, (_, item) => { item.level = Number(value); })} />
        )}
        <div className="grid2">{STATS.map(stat)}</div>
      </Section>
      <Fold title="更多数值" open={MORE.some(({ key }) => !isBlank(own[key]))}>
        <div className="grid2">{MORE.map(stat)}</div>
      </Fold>
      <Fold title="类别和标签" open={Boolean(own.levelType || own.motion || own.applyWay || own.enemyTags || !isBlank(own.notCountInTotal))}>
        {choice("级别", "levelType", LEVEL_NAME, detail?.levelType)}
        {choice("行动方式", "motion", { WALK: "地面", FLY: "飞行" }, detail?.motion)}
        {choice("攻击方式", "applyWay", ENEMY_APPLY_WAY_LABELS, detail?.applyWay)}
        <Check
          label="不计入敌人总数" checked={own.notCountInTotal ?? detail?.notCountInTotal ?? false}
          onChange={(checked) => change(id, (overrides) => put(overrides, "notCountInTotal", detail && checked === detail.notCountInTotal ? undefined : checked))}
        />
        <Chips label="标签" values={tags} placeholder="输入后回车" onChange={(values) => change(id, (overrides) => { overrides.enemyTags = values; })} />
        {own.enemyTags && <button type="button" className="btn small" onClick={() => change(id, (overrides) => { delete overrides.enemyTags; })}>标签恢复原值</button>}
      </Fold>
      <Immunities id={id} own={own} detail={detail} />
      <Fold title="技能和天赋" note={detail ? `${detail.skills.length} 个技能` : undefined} open={Boolean(own.skills || own.spData || own.talentBlackboard)}>
        {(detail?.spData || own.spData) && (
          <div className="grid2">{SP_FIELDS.map((field) => <Opt key={field.key} label={field.label} base={detail?.spData?.[field.key]} step={field.step} value={own.spData?.[field.key]} onChange={(value) => patchSp(field.key, value)} />)}</div>
        )}
        <Check label="关掉它的天赋" checked={Number(disabled) === 1} onChange={(checked) => patchTalent("enemy_talent_disabled", checked ? 1 : undefined)} />
        {(talents.length > 0 || Object.keys(ownTalents).length > 0) && <BoardFields base={talents} values={ownTalents} onChange={patchTalent} />}
        {detail?.skills.map((meta) => <Skill key={meta.prefabKey} id={id} meta={meta} own={own.skills?.find((skill) => skill.prefabKey === meta.prefabKey)} />)}
        {missing.map((skill) => <Skill key={skill.prefabKey} id={id} meta={{ prefabKey: skill.prefabKey, priority: 0, cooldown: 0, initCooldown: 0, spCost: 0, blackboard: [] }} own={skill} />)}
        {detail && !detail.skills.length && <p className="empty">它没有技能。</p>}
      </Fold>
      <Appearances project={project} id={id} />
    </>
  );
}
