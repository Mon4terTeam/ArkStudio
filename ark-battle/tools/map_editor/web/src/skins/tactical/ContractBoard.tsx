import { Check, Cog, Globe, Map as MapIcon, MapPin, Pencil, Shield, Skull, Sparkles, TriangleAlert } from "lucide-react";
import { memo, useMemo } from "react";
import { useProjectStore } from "../../store/projectStore";
import type { AffixCategory, AffixEntry } from "../../types/project";
import { contractsOf, type Fork } from "./contracts";
import { impactLines } from "./impact";
import { plain } from "./model";
import { run, select, useStore } from "./store";

const ICONS: Record<AffixCategory, typeof Skull> = { enemy: Skull, ally: Shield, global: Globe, map: MapIcon, mechanic: Cog, custom: Sparkles };

const hover = (id: string | null) => useStore.setState({ hoverAffix: id });

const Tile = memo(function Tile({ affix, rival, single, impact }: { affix: AffixEntry; rival?: AffixEntry; single: boolean; impact: string }) {
  const open = useStore((state) => state.selection?.kind === "affix" && state.selection.id === affix.id);
  const Icon = ICONS[affix.category] ?? Sparkles;
  const name = plain(affix.name);
  const description = plain(affix.description);
  return (
    <div className="contract" data-on={affix.enabled || undefined} data-rival={rival ? true : undefined} data-open={open || undefined}
      onPointerEnter={() => hover(affix.id)} onPointerLeave={() => hover(null)}
    >
      <button
        type="button" aria-pressed={affix.enabled} title={rival ? `改选这条，会换下“${plain(rival.name)}”` : undefined}
        onClick={() => {
          run(() => useProjectStore.getState().toggleAffix(affix.id));
          select({ kind: "affix", id: affix.id });
        }}
      >
        <span className="contract-rank"><Icon size={18} strokeWidth={1.75} /><b>{affix.score}</b></span>
        <span className="contract-text">
          <b>{name}</b>
          {description && description !== name && <small>{description}</small>}
          {impact && <small className="contract-map" title={impact}><MapPin size={12} />{impact}</small>}
        </span>
        <i className="contract-mark" data-single={single || undefined}>{affix.enabled && !single && <Check size={12} strokeWidth={3} />}</i>
      </button>
      <button type="button" className="contract-edit" aria-label={`编辑${name}`} title="只看详情，不改变选择" onClick={() => select({ kind: "affix", id: affix.id })}><Pencil size={13} /></button>
    </div>
  );
});

function ForkBlock({ fork, impacts }: { fork: Fork; impacts: Map<string, string> }) {
  const chosen = fork.items.find((item) => item.enabled);
  const single = fork.items.length > 1;
  return (
    <section className="fork" data-missing={fork.missing || undefined} style={{ "--n": fork.items.length } as React.CSSProperties}>
      <header>
        <h3>{plain(fork.title)}</h3>
        {fork.missing && <span>必选，还没选</span>}
      </header>
      <div className="fork-items" data-count={fork.items.length}>
        {fork.items.map((affix) => <Tile key={affix.id} affix={affix} single={single} impact={impacts.get(affix.id) ?? ""} rival={chosen && chosen !== affix ? chosen : undefined} />)}
      </div>
    </section>
  );
}

export function ContractBoard() {
  const project = useStore((state) => state.project);
  const { affixes, tiles, traps, waves, branches } = project;
  const { pool, required, forks, loose } = useMemo(() => contractsOf(project), [affixes]);
  const impacts = useMemo(() => new Map(affixes.map((affix) => [affix.id, impactLines(project, affix).join("；")])), [affixes, tiles, traps, waves, branches]);
  if (!pool.length) {
    return (
      <div className="contracts contracts-empty">
        <h2>还没有自选合约</h2>
        <p>从左侧模板加一条，或者导入官方危机合约关卡，会连同整套合约一起带进来。</p>
      </div>
    );
  }
  return (
    <div className="contracts">
      {required.length > 0 && <div className="forks">{required.map((fork) => <ForkBlock key={fork.key} fork={fork} impacts={impacts} />)}</div>}
      {forks.length > 0 && <div className="forks">{forks.map((fork) => <ForkBlock key={fork.key} fork={fork} impacts={impacts} />)}</div>}
      {loose.map((group) => (
        <section key={group.category} className="loose">
          <header><h3>{group.title}，可叠加</h3></header>
          <div className="loose-items">{group.items.map((affix) => <Tile key={affix.id} affix={affix} single={false} impact={impacts.get(affix.id) ?? ""} />)}</div>
        </section>
      ))}
    </div>
  );
}

export function RiskBar() {
  const project = useStore((state) => state.project);
  const { pool, active, risk, required } = useMemo(() => contractsOf(project), [project.affixes]);
  const missing = required.filter((fork) => fork.missing).length;
  return (
    <div className="timeline slim risk">
      <span>风险等级</span>
      <b className="risk-total">{risk}</b>
      <span className="dim">已选 {active.length} 条，共 {pool.length} 条</span>
      {missing > 0 && <span className="risk-missing"><TriangleAlert size={15} /> 还有 {missing} 组必选没选，选完才能出战</span>}
      <button type="button" className="btn small" disabled={!active.length} onClick={() => run(() => useProjectStore.getState().clearOptionalAffixes())}>清空已选</button>
    </div>
  );
}
