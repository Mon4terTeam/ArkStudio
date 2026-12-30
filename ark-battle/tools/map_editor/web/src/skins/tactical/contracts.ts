import { AFFIX_CATEGORIES, AFFIX_CATEGORY_META, findUnsatisfiedEssentialGroups, generateAffixId } from "../../engine/affixes";
import type { AffixEntry, AffixScope } from "../../types/project";
import { plain, type Project } from "./model";
import { edit, select, toast, useStore } from "./store";

export interface Fork {
  key: string;
  title: string;
  items: AffixEntry[];
  essential: boolean;
  missing: boolean;
}

const sum = (items: AffixEntry[]) => items.reduce((total, item) => total + (Number(item.score) || 0), 0);

/** 组名在数据里是内部编号，用成员名称的公共开头当标题更好认。 */
export function forkTitle(items: AffixEntry[]): string {
  const names = items.map((item) => item.name);
  let size = 0;
  while (names.every((name) => name[size] !== undefined && name[size] === names[0][size])) size++;
  const shared = names[0].slice(0, size).replace(/[<>]/g, "").replace(/[\sIVX：:·，,\-_]+$/, "");
  const count = `${"二三四五六七八九"[items.length - 2] ?? items.length}选一`;
  if (shared.length > 1) return `${shared}，${count}`;
  const series = [...new Set(names.map((name) => name.replace(/^[^：:]*[：:]/, "").replace(/\s*[IVX]+$/, "")))];
  return series.length < 4 && series.every((name) => name.length < 9) ? `${series.join("、")}，${count}` : count;
}

export function contractsOf(project: Project) {
  const pool = project.affixes.filter((affix) => affix.scope === "optional");
  const active = pool.filter((affix) => affix.enabled);
  const unmet = findUnsatisfiedEssentialGroups(pool, new Set(active.map((affix) => affix.id)));
  const groups = new Map<string, AffixEntry[]>();
  for (const affix of pool) {
    const key = affix.mutex_group ?? (affix.essential ? `__solo:${affix.id}` : null);
    if (key) groups.set(key, [...(groups.get(key) ?? []), affix]);
  }
  const forks: Fork[] = [];
  const loose = pool.filter((affix) => !affix.mutex_group && !affix.essential);
  for (const [key, members] of groups) {
    const items = [...members].sort((a, b) => a.score - b.score);
    const essential = items.some((item) => item.essential);
    if (items.length === 1 && !essential) loose.push(items[0]);
    else forks.push({ key, items, essential, title: items.length === 1 ? items[0].name : forkTitle(items), missing: unmet.some((group) => group.groupKey === key) });
  }
  return {
    pool, active, risk: sum(active),
    required: forks.filter((fork) => fork.essential),
    forks: forks.filter((fork) => !fork.essential),
    loose: AFFIX_CATEGORIES.map((category) => ({ category, title: AFFIX_CATEGORY_META[category].label, items: loose.filter((affix) => affix.category === category) })).filter((group) => group.items.length),
  };
}

const settle = (list: AffixEntry[], winner: AffixEntry) => {
  if (!winner.enabled || winner.scope !== "optional" || !winner.mutex_group) return;
  for (const other of list) {
    if (other !== winner && other.scope === "optional" && other.mutex_group === winner.mutex_group) other.enabled = false;
  }
};

export const patchAffix = (id: string, patch: Partial<AffixEntry>, key: string | null = null) =>
  edit((draft) => {
    const list = draft.affixes ?? [];
    const affix = list.find((item) => item.id === id);
    if (!affix) return;
    Object.assign(affix, patch);
    settle(list, affix);
  }, key);

const freshGroup = (list: AffixEntry[]) => {
  const used = new Set(list.map((item) => item.mutex_group));
  let index = 1;
  while (used.has(`mutex_${index}`)) index++;
  return `mutex_${index}`;
};

/** target 为空表示退出互斥，"g:" 加入已有的组，"a:" 与另一条单独的合约新组一组。 */
export function setMutex(id: string, target: string) {
  edit((draft) => {
    const list = draft.affixes ?? [];
    const affix = list.find((item) => item.id === id);
    if (!affix) return;
    affix.mutex_group = null;
    if (target.startsWith("g:")) affix.mutex_group = target.slice(2);
    if (target.startsWith("a:")) {
      const partner = list.find((item) => item.id === target.slice(2));
      if (!partner) return;
      partner.mutex_group = affix.mutex_group = freshGroup(list);
    }
    settle(list, affix);
  });
}

export function mutexOptions(project: Project, id: string): { value: string; label: string }[] {
  const groups = new Map<string, AffixEntry[]>();
  const alone: AffixEntry[] = [];
  for (const affix of project.affixes) {
    if (affix.scope !== "optional" || affix.id === id) continue;
    if (affix.mutex_group) groups.set(affix.mutex_group, [...(groups.get(affix.mutex_group) ?? []), affix]);
    else alone.push(affix);
  }
  return [
    { value: "", label: "可以叠加" },
    ...[...groups].map(([key, items]) => ({ value: `g:${key}`, label: `与 ${items.map((item) => plain(item.name)).join("、")}` })),
    ...alone.map((affix) => ({ value: `a:${affix.id}`, label: `与 ${plain(affix.name)}` })),
  ];
}

const ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"];
function nextTierName(name: string): string {
  const numeral = name.match(/[IVX]+$/)?.[0] ?? "";
  const next = ROMAN[ROMAN.indexOf(numeral) + 1];
  return numeral && next ? name.slice(0, -numeral.length) + next : `${name} II`;
}

/** 复制出更高一档，与原来的合约互斥。 */
export function addTier(id: string) {
  const { affixes } = useStore.getState().project;
  const source = affixes.find((item) => item.id === id);
  if (!source) return;
  const added = generateAffixId(affixes, source.id);
  edit((draft) => {
    const list = draft.affixes ?? [];
    const at = list.findIndex((item) => item.id === id);
    const group = (list[at].mutex_group ??= freshGroup(list));
    list.splice(at + 1, 0, { ...structuredClone(source), id: added, name: nextTierName(source.name), score: source.score + 1, enabled: false, mutex_group: group });
  });
  select({ kind: "affix", id: added });
  toast("已加一档，效果先照抄了原来的，在右侧改数值");
}

export const SCOPES: { value: AffixScope; label: string; title: string }[] = [
  { value: "optional", label: "自选合约", title: "放进合约板，选中才生效" },
  { value: "always", label: "常驻", title: "普通和突袭模式都生效" },
  { value: "challenge", label: "突袭", title: "只在突袭模式生效" },
];
