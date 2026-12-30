import { ChevronDown, ChevronRight, Search, X } from "lucide-react";
import { useEffect, useId, useState, type ReactNode } from "react";

interface SegProps<T extends string | number> {
  value: T;
  options: { value: T; label: ReactNode; title?: string }[];
  onChange: (value: T) => void;
  label: string;
}

export function Seg<T extends string | number>({ value, options, onChange, label }: SegProps<T>) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((option) => (
        <button key={option.value} type="button" aria-pressed={option.value === value} title={option.title} onClick={() => onChange(option.value)}>
          {option.label}
        </button>
      ))}
    </div>
  );
}

interface NumProps {
  label: string;
  value: number;
  onChange: (value: number) => void;
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
}

export function Num({ label, value, onChange, min = 0, max = 999, step = 1, unit }: NumProps) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const commit = (raw: number) => {
    if (raw === value) return setText(String(value));
    const next = Number.isFinite(raw) ? Math.round(Math.min(max, Math.max(min, raw)) * 10000) / 10000 : value;
    setText(String(next));
    if (next !== value) onChange(next);
  };
  return (
    <label className="field">
      <span>{label}</span>
      <span className="num">
        <input
          inputMode="decimal"
          value={text}
          onChange={(event) => setText(event.target.value)}
          onFocus={(event) => event.target.select()}
          onBlur={() => commit(parseFloat(text))}
          onKeyDown={(event) => {
            if (event.key === "Enter") event.currentTarget.blur();
            if (event.key === "ArrowUp" || event.key === "ArrowDown") {
              event.preventDefault();
              commit((parseFloat(text) || 0) + (event.key === "ArrowUp" ? step : -step));
            }
          }}
        />
        {unit && <i>{unit}</i>}
      </span>
    </label>
  );
}

export function Pick({ label, value, options, onChange }: { label: string; value: string; options: { value: string; label: string }[]; onChange: (value: string) => void }) {
  return (
    <label className="field">
      <span>{label}</span>
      <select value={value} onChange={(event) => onChange(event.target.value)}>
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}

export function Section({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="section">
      <header>
        <h3>{title}</h3>
        {aside}
      </header>
      {children}
    </section>
  );
}

interface OptProps {
  label: string;
  value: number | string | null | undefined;
  onChange: (value: number | string | undefined) => void;
  base?: number | string;
  text?: boolean;
  step?: number;
  min?: number;
  title?: string;
}

/** 可留空的字段：留空沿用原值，填了才算改动。 */
export function Opt({ label, value, onChange, base, text = false, step = 1, min = -Infinity, title }: OptProps) {
  const shown = value === undefined || value === null ? "" : String(value);
  const [draft, setDraft] = useState(shown);
  useEffect(() => setDraft(shown), [shown]);
  const commit = (raw: string) => {
    if (raw === shown) return;
    if (!raw.trim()) return onChange(undefined);
    if (text) return onChange(raw);
    const next = Number(raw);
    if (Number.isFinite(next)) onChange(Math.max(min, Math.round(next * 10000) / 10000));
    else setDraft(shown);
  };
  return (
    <label className="field" data-changed={shown !== "" || undefined} title={title}>
      <span>{label}</span>
      <input
        inputMode={text ? undefined : "decimal"} value={draft} placeholder={base === undefined ? "默认" : String(base)}
        onChange={(event) => setDraft(event.target.value)} onFocus={(event) => event.target.select()} onBlur={() => commit(draft)}
        onKeyDown={(event) => {
          if (event.key === "Enter") event.currentTarget.blur();
          if (!text && (event.key === "ArrowUp" || event.key === "ArrowDown")) {
            event.preventDefault();
            const from = Number(draft || base) || 0;
            const next = String(Math.max(min, Math.round((from + (event.key === "ArrowUp" ? step : -step)) * 10000) / 10000));
            setDraft(next);
            commit(next);
          }
        }}
      />
    </label>
  );
}

export function Txt({ label, value, onChange, placeholder, list }: { label: string; value: string; onChange: (value: string) => void; placeholder?: string; list?: string[] }) {
  const id = useId();
  return (
    <label className="field">
      <span>{label}</span>
      <input value={value} placeholder={placeholder} list={list?.length ? id : undefined} onChange={(event) => onChange(event.target.value)} />
      {list && list.length > 0 && <datalist id={id}>{list.map((item) => <option key={item} value={item} />)}</datalist>}
    </label>
  );
}

export function Check({ label, note, checked, onChange, disabled }: { label: string; note?: string; checked: boolean; onChange: (checked: boolean) => void; disabled?: boolean }) {
  return (
    <label className="check">
      <input type="checkbox" checked={checked} disabled={disabled} onChange={(event) => onChange(event.target.checked)} />
      <span>{label}{note && <small>{note}</small>}</span>
    </label>
  );
}

export function Fold({ title, note, open = false, children }: { title: string; note?: ReactNode; open?: boolean; children: ReactNode }) {
  const [shown, setShown] = useState(open);
  return (
    <section className="section fold">
      <button type="button" className="fold-head" aria-expanded={shown} onClick={() => setShown(!shown)}>
        <ChevronRight size={14} />
        <h3>{title}</h3>
        {note && <em>{note}</em>}
      </button>
      {shown && <div className="fold-body">{children}</div>}
    </section>
  );
}

export function Slide({ label, value, min, max, step, onChange }: { label: string; value: number; min: number; max: number; step: number; onChange: (value: number) => void }) {
  return (
    <label className="field slide">
      <span>{label}<b>{Number(value.toFixed(2))}</b></span>
      <input type="range" min={min} max={max} step={step} value={value} onChange={(event) => onChange(Number(event.target.value))} />
    </label>
  );
}

export function SearchBox({ value, onChange, label, autoFocus, onEnter }: { value: string; onChange: (value: string) => void; label: string; autoFocus?: boolean; onEnter?: () => void }) {
  return (
    <label className="search">
      <Search size={15} />
      <input autoFocus={autoFocus} placeholder={label} aria-label={label} value={value} onChange={(event) => onChange(event.target.value)} onKeyDown={(event) => event.key === "Enter" && onEnter?.()} />
    </label>
  );
}

export const matches = (query: string, ...texts: (string | undefined | null)[]) => {
  const needle = query.trim().toLowerCase();
  return !needle || texts.some((text) => text?.toLowerCase().includes(needle));
};

export interface Option {
  value: string;
  label: string;
  note?: string;
  group?: string;
  icon?: string | null;
}

/** 名称或编号完全一致的排最前，回车时选的就是第一个。 */
function searchOptions(options: Option[], query: string) {
  const found = options.filter((option) => matches(query, option.label, option.value, option.note));
  const typed = query.trim();
  const exact = typed ? found.filter((option) => option.label === typed || option.value === typed) : [];
  return exact.length ? [...exact, ...found.filter((option) => !exact.includes(option))] : found;
}

function OptionList({ options, query, onPick, custom }: { options: Option[]; query: string; onPick: (value: string) => void; custom?: string }) {
  const found = searchOptions(options, query);
  const typed = query.trim();
  let group: string | undefined;
  return (
    <div className="combo-list">
      {found.map((option) => {
        const head = option.group !== group ? option.group : undefined;
        group = option.group;
        return [
          head && <h4 key={`h${head}${option.value}`}>{head}</h4>,
          <button key={option.value} type="button" title={option.value} onClick={() => onPick(option.value)}>
            {option.icon && <img src={option.icon} alt="" loading="lazy" />}
            <span>{option.label}</span>
            {option.note && <em>{option.note}</em>}
          </button>,
        ];
      })}
      {custom && typed && !options.some((option) => option.value === typed) && <button type="button" onClick={() => onPick(typed)}><span>{custom} {typed}</span></button>}
      {!found.length && !(custom && typed) && <p className="empty">没有符合的。</p>}
    </div>
  );
}

/** 选项多到需要搜索的下拉，就地展开，不会被滚动容器裁掉。 */
export function Combo({ label, value, shown, options, onChange, custom }: { label: string; value: string; shown?: string; options: Option[]; onChange: (value: string) => void; custom?: string }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const current = options.find((option) => option.value === value);
  return (
    <div className="field combo" onKeyDown={(event) => { if (event.key === "Escape" && open) { event.stopPropagation(); setOpen(false); } }}>
      <span>{label}</span>
      <button type="button" className="combo-value" aria-expanded={open} onClick={() => { setOpen(!open); setQuery(""); }}>
        {current?.icon && <img src={current.icon} alt="" />}
        <span>{shown ?? current?.label ?? (value || "未选择")}</span>
        <ChevronDown size={14} />
      </button>
      {open && (
        <>
          <SearchBox autoFocus value={query} onChange={setQuery} label="输入名称或编号" onEnter={() => {
            const next = query.trim() && (searchOptions(options, query)[0]?.value ?? (custom && query.trim()));
            if (next) { onChange(next); setOpen(false); }
          }} />
          <OptionList options={options} query={query} custom={custom} onPick={(next) => { onChange(next); setOpen(false); }} />
        </>
      )}
    </div>
  );
}

/** 一组编号，用搜索添加，点叉移除。 */
export function Chips({ label, values, options = [], onChange, placeholder = "搜索后添加" }: { label: string; values: string[]; options?: Option[]; onChange: (values: string[]) => void; placeholder?: string }) {
  const [query, setQuery] = useState("");
  const open = query.trim() ? options.filter((option) => !values.includes(option.value)) : [];
  const add = (raw: string) => {
    const next = raw.split(/[,，|;\s]+/).map((item) => item.trim()).filter((item) => item && !values.includes(item));
    if (next.length) onChange([...values, ...new Set(next)]);
    setQuery("");
  };
  return (
    <div className="field chips">
      <span>{label}</span>
      {values.length > 0 && (
        <div className="chip-row">
          {values.map((value) => (
            <button key={value} type="button" title={`移除 ${value}`} onClick={() => onChange(values.filter((item) => item !== value))}>
              {options.find((option) => option.value === value)?.label ?? value}<X size={12} />
            </button>
          ))}
        </div>
      )}
      <input
        value={query} placeholder={placeholder} aria-label={label} onChange={(event) => setQuery(event.target.value)}
        onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); add(searchOptions(open, query)[0]?.value ?? query); } }}
        onBlur={() => !options.length && add(query)}
      />
      {options.length > 0 && query.trim() && <OptionList options={open} query={query} custom="直接添加" onPick={add} />}
    </div>
  );
}

export function Pager({ page, pages, onChange }: { page: number; pages: number; onChange: (page: number) => void }) {
  if (pages < 2) return null;
  const go = (next: number) => onChange(Math.min(pages - 1, Math.max(0, next)));
  return (
    <nav className="pager" aria-label="翻页">
      <button type="button" className="btn small" disabled={page === 0} onClick={() => go(page - 1)}>上一页</button>
      <label>
        <input
          key={page} defaultValue={page + 1} inputMode="numeric" aria-label="页码" onFocus={(event) => event.target.select()}
          onBlur={(event) => { const next = parseInt(event.target.value, 10); if (next) go(next - 1); event.target.value = String(Math.min(pages, Math.max(1, next || page + 1))); }}
          onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
        />
        / {pages}
      </label>
      <button type="button" className="btn small" disabled={page === pages - 1} onClick={() => go(page + 1)}>下一页</button>
    </nav>
  );
}
