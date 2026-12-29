import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Ban,
  ChevronDown,
  ChevronRight,
  Copy,
  Plus,
  Search,
  Sliders,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import {
  AFFIX_CATEGORIES,
  AFFIX_CATEGORY_META,
  AFFIX_SCOPE_META,
  AFFIX_SOURCE_LABELS,
  BUILDABLE_MASK_OPTIONS,
  ENEMY_LEVEL_TYPE_OPTIONS,
  HEIGHT_TYPE_MASK_OPTIONS,
  PROFESSION_BITMASK_OPTIONS,
  formatForbidLocations,
  getForbidLocationKey,
  parseForbidLocations,
} from "../engine/affixes";
import { useCatalogStore } from "../store/catalogStore";
import { useProjectStore } from "../store/projectStore";
import { useWorkspaceStore } from "../store/workspaceStore";
import type { RuneKeyMeta } from "../types/catalog";
import type {
  AffixCategory,
  AffixScope,
  AtomicRuneSpec,
  RuneSelectorSpec,
} from "../types/project";

interface PickerOption {
  id: string;
  label: string;
  sub?: string;
}

const RuneKeyCombobox: React.FC<{
  value: string;
  runeKeys: RuneKeyMeta[];
  onChange: (nextKey: string, meta?: RuneKeyMeta) => void;
}> = ({ value, runeKeys, onChange }) => {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    inputRef.current?.focus();
    const onDocDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDocDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const currentMeta = useMemo(() => runeKeys.find((r) => r.key === value), [runeKeys, value]);

  const grouped = useMemo(() => {
    const q = query.trim().toLowerCase();
    const buckets = new Map<AffixCategory, RuneKeyMeta[]>();
    for (const rk of runeKeys) {
      if (q) {
        const hit =
          rk.key.toLowerCase().includes(q) ||
          rk.label.toLowerCase().includes(q) ||
          rk.description.toLowerCase().includes(q);
        if (!hit) continue;
      }
      const list = buckets.get(rk.category) || [];
      list.push(rk);
      buckets.set(rk.category, list);
    }
    return buckets;
  }, [runeKeys, query]);

  const trimmedQuery = query.trim();
  const hasExactMatch = runeKeys.some((r) => r.key === trimmedQuery);

  return (
    <div ref={rootRef} className="relative flex-1 min-w-0">
      <button
        type="button"
        onClick={() => {
          setOpen((v) => !v);
          setQuery("");
        }}
        className="w-full px-2 py-1 rounded bg-[#0e141f] hover:bg-[#141d2e] border border-[#26354d] text-xs text-left flex items-center justify-between gap-1.5 cursor-pointer"
      >
        <div className="min-w-0 flex-1">
          <div className="text-slate-100 font-medium truncate">
            {currentMeta ? currentMeta.label : value || "选择符文类型…"}
          </div>
          {value && (
            <div className="text-[10px] font-mono text-slate-400 truncate">{value}</div>
          )}
        </div>
        <ChevronDown
          className={`w-3.5 h-3.5 text-slate-400 shrink-0 transition-transform ${open ? "rotate-180" : ""}`}
        />
      </button>

      {open && (
        <div className="absolute left-0 right-0 mt-1 z-40 rounded-lg bg-[#101724] border border-[#2f4260] shadow-2xl overflow-hidden">
          <div className="p-2 border-b border-[#1f2b3f]">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2 top-2" />
              <input
                ref={inputRef}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索 83 种官方符文键 / 中文名…"
                className="w-full pl-7 pr-6 py-1 rounded bg-[#0a0f18] border border-[#26354d] text-xs text-slate-100 outline-none focus:border-violet-400"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => setQuery("")}
                  className="absolute right-1.5 top-1.5 text-slate-400 hover:text-white cursor-pointer"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
          </div>

          <div className="max-h-60 overflow-y-auto">
            {trimmedQuery && !hasExactMatch && (
              <button
                type="button"
                onClick={() => {
                  onChange(trimmedQuery, undefined);
                  setOpen(false);
                }}
                className="w-full px-2.5 py-1.5 text-left text-[11px] bg-violet-950/40 hover:bg-violet-900/50 border-b border-[#1f2b3f] text-violet-200 cursor-pointer"
              >
                使用自定义符文键：<span className="font-mono font-semibold">{trimmedQuery}</span>
              </button>
            )}
            {grouped.size === 0 ? (
              <div className="py-4 text-center text-[11px] text-slate-500">未找到匹配符文</div>
            ) : (
              AFFIX_CATEGORIES.filter((cat) => grouped.has(cat)).map((cat) => (
                <div key={cat}>
                  <div className="px-2.5 py-1 text-[10px] font-semibold text-slate-400 bg-[#0b1019] sticky top-0 border-y border-[#1b2537]">
                    {AFFIX_CATEGORY_META[cat].label}（{grouped.get(cat)!.length}）
                  </div>
                  {grouped.get(cat)!.map((rk) => {
                    const active = rk.key === value;
                    return (
                      <button
                        key={rk.key}
                        type="button"
                        onClick={() => {
                          onChange(rk.key, rk);
                          setOpen(false);
                        }}
                        className={`w-full px-2.5 py-1.5 text-left border-b border-[#182233] cursor-pointer ${
                          active ? "bg-violet-500/20 text-violet-100" : "hover:bg-[#172235] text-slate-200"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="text-[11px] font-medium truncate">{rk.label}</span>
                          {rk.affects_map && (
                            <span className="px-1 py-0.2 rounded bg-amber-500/20 text-amber-300 text-[9px] shrink-0">
                              影响地图
                            </span>
                          )}
                        </div>
                        <div className="text-[10px] font-mono text-slate-400 truncate">{rk.key}</div>
                      </button>
                    );
                  })}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
};

const EntityIdPicker: React.FC<{
  values: string[];
  options: PickerOption[];
  placeholder: string;
  onChange: (next: string[]) => void;
}> = ({ values, options, placeholder, onChange }) => {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);

  const labelById = useMemo(() => {
    const m = new Map<string, string>();
    for (const o of options) m.set(o.id, o.label);
    return m;
  }, [options]);

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    const selected = new Set(values);
    const out: PickerOption[] = [];
    for (const o of options) {
      if (selected.has(o.id)) continue;
      if (
        !q ||
        o.id.toLowerCase().includes(q) ||
        o.label.toLowerCase().includes(q) ||
        (o.sub && o.sub.toLowerCase().includes(q))
      ) {
        out.push(o);
        if (out.length >= 24) break;
      }
    }
    return out;
  }, [options, query, values]);

  const addValue = (id: string) => {
    const clean = id.trim();
    if (!clean || values.includes(clean)) return;
    onChange([...values, clean]);
    setQuery("");
  };

  return (
    <div className="space-y-1">
      {values.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {values.map((id) => (
            <span
              key={id}
              title={id}
              className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[#182336] border border-[#2a3b57] text-[10px] text-slate-200 max-w-full"
            >
              <span className="truncate max-w-[140px]">
                {labelById.get(id) ? `${labelById.get(id)} (${id})` : id}
              </span>
              <button
                type="button"
                onClick={() => onChange(values.filter((v) => v !== id))}
                className="text-slate-400 hover:text-rose-400 cursor-pointer shrink-0"
              >
                <X className="w-3 h-3" />
              </button>
            </span>
          ))}
        </div>
      )}
      <div className="relative">
        <input
          value={query}
          onFocus={() => setOpen(true)}
          onBlur={() => window.setTimeout(() => setOpen(false), 160)}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && query.trim()) {
              e.preventDefault();
              addValue(query);
            }
          }}
          placeholder={placeholder}
          className="w-full px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200 outline-none focus:border-violet-400"
        />
        {open && (matches.length > 0 || query.trim()) && (
          <div className="absolute left-0 right-0 mt-1 z-30 max-h-40 overflow-y-auto rounded bg-[#101724] border border-[#2f4260] shadow-xl">
            {query.trim() && !options.some((o) => o.id === query.trim()) && (
              <button
                type="button"
                onMouseDown={(e) => {
                  e.preventDefault();
                  addValue(query);
                }}
                className="w-full px-2 py-1 text-left text-[10px] text-violet-300 hover:bg-[#19253a] border-b border-[#1d283b] cursor-pointer"
              >
                + 添加原始 ID：{query.trim()}
              </button>
            )}
            {matches.map((o) => (
              <button
                key={o.id}
                type="button"
                onMouseDown={(e) => {
                  e.preventDefault();
                  addValue(o.id);
                }}
                className="w-full px-2 py-1 text-left text-[11px] text-slate-200 hover:bg-[#19253a] flex items-center justify-between gap-2 cursor-pointer"
              >
                <span className="truncate">{o.label}</span>
                <span className="text-[9px] font-mono text-slate-500 truncate max-w-[110px]">{o.id}</span>
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

const StringListInput: React.FC<{
  values: string[];
  placeholder: string;
  onChange: (next: string[]) => void;
}> = ({ values, placeholder, onChange }) => {
  const [draft, setDraft] = useState(values.join(", "));
  const serialized = values.join(", ");

  useEffect(() => {
    setDraft(serialized);
  }, [serialized]);

  const commit = (raw: string) => {
    const items = raw
      .split(/[,|;\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const dedup = Array.from(new Set(items));
    onChange(dedup);
  };

  return (
    <input
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => commit(draft)}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          commit(draft);
        }
      }}
      placeholder={placeholder}
      className="w-full px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200 outline-none focus:border-violet-400"
    />
  );
};

function cleanSelector(sel: RuneSelectorSpec | undefined): RuneSelectorSpec | undefined {
  if (!sel) return undefined;
  const cleaned: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(sel)) {
    if (v === undefined || v === null) continue;
    if (Array.isArray(v) && v.length === 0) continue;
    cleaned[k] = v;
  }
  return Object.keys(cleaned).length > 0 ? (cleaned as RuneSelectorSpec) : undefined;
}

const STRING_ARRAY_SELECTOR_FIELDS: Array<{
  key: keyof RuneSelectorSpec;
  label: string;
  placeholder: string;
}> = [
  { key: "enemyActionHiddenGroupFilter", label: "隐藏波次组过滤", placeholder: "如：g1, g2" },
  { key: "skillIdFilter", label: "技能 ID 过滤", placeholder: "如：skchr_amiya_2" },
  { key: "groupTagFilter", label: "分组标签过滤", placeholder: "逗号分隔" },
  { key: "filterTagFilter", label: "单位标签过滤", placeholder: "逗号分隔" },
  { key: "filterTagExcludeFilter", label: "排除单位标签", placeholder: "逗号分隔" },
  { key: "subProfessionExcludeFilter", label: "排除分支职业", placeholder: "如：physician, lord" },
  { key: "mapTagFilter", label: "地图标签过滤", placeholder: "逗号分隔" },
];

export const AffixInspector: React.FC<{ affixId: string }> = ({ affixId }) => {
  const project = useProjectStore((s) => s.project);
  const updateAffix = useProjectStore((s) => s.updateAffix);
  const toggleAffix = useProjectStore((s) => s.toggleAffix);
  const deleteAffix = useProjectStore((s) => s.deleteAffix);
  const duplicateAffix = useProjectStore((s) => s.duplicateAffix);

  const affixCatalog = useCatalogStore((s) => s.affixCatalog);
  const enemiesCatalog = useCatalogStore((s) => s.enemiesCatalog);
  const operatorsCatalog = useCatalogStore((s) => s.operatorsCatalog);
  const tilesCatalog = useCatalogStore((s) => s.tilesCatalog);

  const activeTool = useWorkspaceStore((s) => s.activeTool);
  const setActiveTool = useWorkspaceStore((s) => s.setActiveTool);
  const setSelection = useWorkspaceStore((s) => s.setSelection);

  const [expandedAdv, setExpandedAdv] = useState<Record<number, boolean>>({});
  const [newBbKeys, setNewBbKeys] = useState<Record<number, string>>({});
  const [newBbVals, setNewBbVals] = useState<Record<number, string>>({});
  const [newBbTypes, setNewBbTypes] = useState<Record<number, "number" | "string">>({});

  const runeKeys = affixCatalog?.rune_keys || [];
  const runeMetaMap = useMemo(() => {
    const m = new Map<string, RuneKeyMeta>();
    for (const rk of runeKeys) m.set(rk.key, rk);
    return m;
  }, [runeKeys]);

  const enemyOptions = useMemo<PickerOption[]>(
    () =>
      enemiesCatalog.map((e) => ({
        id: e.id,
        label: e.name,
        sub: e.appellation || e.levelType,
      })),
    [enemiesCatalog]
  );

  const operatorOptions = useMemo<PickerOption[]>(
    () =>
      operatorsCatalog.map((o) => ({
        id: o.id,
        label: o.name,
        sub: o.profession_cn,
      })),
    [operatorsCatalog]
  );

  const tileOptions = useMemo<PickerOption[]>(
    () =>
      tilesCatalog.map((t) => ({
        id: t.tile_key,
        label: t.name,
        sub: t.category,
      })),
    [tilesCatalog]
  );

  const affix = (project?.affixes || []).find((a) => a.id === affixId);
  if (!project || !affix) {
    return (
      <div className="p-4 text-xs text-slate-400">
        未找到该词条，可能已被删除。
      </div>
    );
  }

  const updateRune = (rIdx: number, fn: (rune: AtomicRuneSpec) => void) => {
    updateAffix(affix.id, (draft) => {
      const target = draft.runes[rIdx];
      if (!target) return;
      fn(target);
      target.selector = cleanSelector(target.selector);
    });
  };

  const setSelectorField = <K extends keyof RuneSelectorSpec>(
    rIdx: number,
    field: K,
    val: RuneSelectorSpec[K]
  ) => {
    updateRune(rIdx, (rune) => {
      if (!rune.selector) rune.selector = {};
      if (val === undefined || (Array.isArray(val) && val.length === 0)) {
        delete rune.selector[field];
      } else {
        rune.selector[field] = val;
      }
    });
  };

  const toggleProfessionBit = (rIdx: number, bit: number) => {
    updateRune(rIdx, (rune) => {
      if (!rune.selector) rune.selector = {};
      const cur = rune.selector.professionMask ?? 0;
      const next = (cur & bit) !== 0 ? cur & ~bit : cur | bit;
      if (next === 0) delete rune.selector.professionMask;
      else rune.selector.professionMask = next;
    });
  };

  const addAtomicRune = () => {
    const defaultMeta = runeKeys[0];
    const defaultBb: Record<string, number | string> = {};
    if (defaultMeta) {
      for (const p of defaultMeta.params) {
        if (p.default !== undefined) defaultBb[p.key] = p.default;
      }
    }
    updateAffix(affix.id, (draft) => {
      draft.runes.push({
        key: defaultMeta?.key || "enemy_attribute_mul",
        blackboard: defaultBb,
      });
    });
  };

  const renderProfessionMaskControl = (rIdx: number, maskValue: number) => (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-1">
        <span className="text-[10px] text-slate-400">
          职业掩码 (professionMask: <span className="font-mono text-slate-300">{maskValue}</span>)
        </span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setSelectorField(rIdx, "professionMask", 1023)}
            className="px-1 py-0.2 rounded bg-[#182336] hover:bg-[#23324d] text-[9px] text-sky-300 cursor-pointer"
          >
            全选
          </button>
          <button
            type="button"
            onClick={() => setSelectorField(rIdx, "professionMask", 639)}
            className="px-1 py-0.2 rounded bg-[#182336] hover:bg-[#23324d] text-[9px] text-slate-300 cursor-pointer"
          >
            8干员
          </button>
          <button
            type="button"
            onClick={() => setSelectorField(rIdx, "professionMask", undefined)}
            className="px-1 py-0.2 rounded bg-[#182336] hover:bg-[#23324d] text-[9px] text-slate-400 cursor-pointer"
          >
            不限
          </button>
        </div>
      </div>
      <div className="grid grid-cols-5 gap-1">
        {PROFESSION_BITMASK_OPTIONS.map((opt) => {
          const checked = (maskValue & opt.bit) !== 0;
          return (
            <button
              key={opt.bit}
              type="button"
              onClick={() => toggleProfessionBit(rIdx, opt.bit)}
              className={`py-0.5 rounded border text-[10px] cursor-pointer transition-colors ${
                checked
                  ? "bg-sky-500/25 border-sky-400/70 text-sky-100 font-medium"
                  : "bg-[#0e141f] border-[#223045] text-slate-400 hover:text-slate-200"
              }`}
            >
              {opt.label}
            </button>
          );
        })}
      </div>
    </div>
  );

  const renderBuildableMaskControl = (rIdx: number, maskValue: number) => (
    <div className="space-y-1">
      <span className="text-[10px] text-slate-400">部署位掩码 (buildableMask)</span>
      <div className="grid grid-cols-4 gap-1">
        {BUILDABLE_MASK_OPTIONS.map((opt) => {
          const active = maskValue === opt.value;
          return (
            <button
              key={opt.value}
              type="button"
              onClick={() =>
                setSelectorField(rIdx, "buildableMask", opt.value === 0 ? undefined : opt.value)
              }
              className={`py-0.5 rounded border text-[10px] cursor-pointer ${
                active
                  ? "bg-sky-500/25 border-sky-400/70 text-sky-100 font-medium"
                  : "bg-[#0e141f] border-[#223045] text-slate-400 hover:text-slate-200"
              }`}
            >
              {opt.label}
            </button>
          );
        })}
      </div>
    </div>
  );

  const renderLocationsEditor = (rIdx: number, rune: AtomicRuneSpec, paramKey: string, label: string) => {
    const raw = typeof rune.blackboard[paramKey] === "string" ? String(rune.blackboard[paramKey]) : "";
    const coords = parseForbidLocations(raw);
    const paintingThis = activeTool === "forbid_tile";

    return (
      <div className="space-y-1.5 p-2 rounded bg-[#0f1522] border border-rose-500/30">
        <div className="flex items-center justify-between gap-1">
          <span className="text-[11px] font-medium text-rose-200">
            {label}（{coords.length} 格）
          </span>
          {coords.length > 0 && (
            <button
              type="button"
              onClick={() =>
                updateRune(rIdx, (r) => {
                  r.blackboard[paramKey] = "";
                })
              }
              className="text-[10px] text-slate-400 hover:text-rose-300 cursor-pointer"
            >
              清空
            </button>
          )}
        </div>

        <button
          type="button"
          onClick={() => {
            setSelection({ kind: "affix", id: affix.id });
            setActiveTool(paintingThis ? "select" : "forbid_tile");
          }}
          className={`w-full py-1.5 px-2 rounded-md border text-[11px] font-medium flex items-center justify-center gap-1.5 cursor-pointer transition-colors ${
            paintingThis
              ? "bg-rose-600/35 border-rose-400 text-rose-100"
              : "bg-rose-600/20 hover:bg-rose-600/30 border-rose-500/45 text-rose-200"
          }`}
        >
          <Ban className="w-3.5 h-3.5" />
          <span>{paintingThis ? "画布禁格点选中（点击退出）" : "在画布上点选禁格"}</span>
        </button>

        {coords.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {coords.map((pt) => (
              <span
                key={`${pt.row}_${pt.col}`}
                className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-rose-950/70 border border-rose-500/40 text-[10px] font-mono text-rose-200"
              >
                ({pt.row},{pt.col})
                <button
                  type="button"
                  onClick={() => {
                    const next = coords.filter((c) => !(c.row === pt.row && c.col === pt.col));
                    updateRune(rIdx, (r) => {
                      r.blackboard[paramKey] = formatForbidLocations(next);
                    });
                  }}
                  className="text-rose-300/80 hover:text-white cursor-pointer"
                >
                  <X className="w-2.5 h-2.5" />
                </button>
              </span>
            ))}
          </div>
        )}

        <input
          value={raw}
          onChange={(e) =>
            updateRune(rIdx, (r) => {
              r.blackboard[paramKey] = e.target.value;
            })
          }
          placeholder="(2,3)|(2,4)"
          className="w-full px-2 py-1 rounded bg-[#0a0f18] border border-[#243044] font-mono text-[10px] text-slate-300 outline-none focus:border-rose-400"
        />
      </div>
    );
  };

  return (
    <div className="p-3 space-y-3 text-xs">
      {/* Header */}
      <div className="flex items-center justify-between gap-2 pb-2 border-b border-[#1f2a3c]">
        <div className="flex items-center gap-1.5 min-w-0">
          <Sparkles className="w-4 h-4 text-violet-400 shrink-0" />
          <span className="font-semibold text-slate-100 truncate">词条配置</span>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={() => duplicateAffix(affix.id)}
            title="复制词条"
            className="p-1 rounded bg-[#182233] hover:bg-[#223149] text-slate-300 cursor-pointer"
          >
            <Copy className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => deleteAffix(affix.id)}
            title="删除词条"
            className="p-1 rounded bg-[#182233] hover:bg-rose-600/30 text-slate-300 hover:text-rose-300 cursor-pointer"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Metadata Form */}
      <div className="space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <label className="flex items-center gap-1.5 text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={affix.enabled}
              onChange={() => toggleAffix(affix.id)}
              className="accent-violet-400"
            />
            <span>启用此词条</span>
          </label>
          <span className="text-[10px] text-slate-500 font-mono truncate max-w-[140px]" title={affix.id}>
            {AFFIX_SOURCE_LABELS[affix.source] || affix.source}
          </span>
        </div>

        <div>
          <label className="text-[11px] text-slate-400">词条名称</label>
          <input
            value={affix.name}
            onChange={(e) =>
              updateAffix(affix.id, (d) => {
                d.name = e.target.value;
              })
            }
            className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-100 outline-none focus:border-violet-400"
          />
        </div>

        <div>
          <label className="text-[11px] text-slate-400">效果说明</label>
          <textarea
            rows={2}
            value={affix.description}
            onChange={(e) =>
              updateAffix(affix.id, (d) => {
                d.description = e.target.value;
              })
            }
            placeholder="简述此词条在实战中的效果…"
            className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200 outline-none focus:border-violet-400 resize-y"
          />
        </div>

        {/* Scope selector */}
        <div>
          <label className="text-[11px] text-slate-400">生效范围</label>
          <div className="grid grid-cols-3 gap-1 mt-1">
            {(["always", "challenge", "optional"] as AffixScope[]).map((sc) => {
              const active = affix.scope === sc;
              return (
                <button
                  key={sc}
                  type="button"
                  onClick={() =>
                    updateAffix(affix.id, (d) => {
                      d.scope = sc;
                    })
                  }
                  title={AFFIX_SCOPE_META[sc].desc}
                  className={`py-1 rounded border text-[11px] font-medium cursor-pointer transition-colors ${
                    active
                      ? AFFIX_SCOPE_META[sc].badgeClass
                      : "bg-[#141c2a] border-[#243044] text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {AFFIX_SCOPE_META[sc].shortLabel}
                </button>
              );
            })}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="text-[11px] text-slate-400">词条分类</label>
            <select
              value={affix.category}
              onChange={(e) =>
                updateAffix(affix.id, (d) => {
                  d.category = e.target.value as AffixCategory;
                })
              }
              className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200"
            >
              {AFFIX_CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {AFFIX_CATEGORY_META[c].label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-[11px] text-slate-400">风险等级 / 合约分</label>
            <input
              type="number"
              min={0}
              step={1}
              value={affix.score}
              onChange={(e) =>
                updateAffix(affix.id, (d) => {
                  const n = Number(e.target.value);
                  d.score = Number.isFinite(n) ? Math.max(0, Math.round(n)) : 0;
                })
              }
              className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200 tabular-nums"
            />
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2 items-end">
          <div>
            <label className="text-[11px] text-slate-400">互斥组 (mutex_group)</label>
            <input
              value={affix.mutex_group ?? ""}
              onChange={(e) =>
                updateAffix(affix.id, (d) => {
                  const v = e.target.value.trim();
                  d.mutex_group = v ? v : null;
                })
              }
              placeholder="留空不互斥"
              className="w-full mt-0.5 px-2 py-1 rounded bg-[#141c2a] border border-[#243044] text-slate-200 outline-none focus:border-violet-400"
            />
          </div>
          <label className="flex items-center gap-1.5 pb-1.5 text-[11px] text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={affix.essential}
              onChange={(e) =>
                updateAffix(affix.id, (d) => {
                  d.essential = e.target.checked;
                })
              }
              className="accent-rose-400"
            />
            <span>必选 / 分支必选</span>
          </label>
        </div>
      </div>

      {/* Atomic Runes Section */}
      <div className="pt-2 border-t border-[#1f2a3c] space-y-2">
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold text-slate-200">
            原子符文（{affix.runes.length}）
          </span>
          <button
            type="button"
            onClick={addAtomicRune}
            className="px-2 py-0.5 rounded bg-violet-600 hover:bg-violet-500 text-white text-[11px] flex items-center gap-1 cursor-pointer"
          >
            <Plus className="w-3 h-3" />
            <span>添加符文</span>
          </button>
        </div>

        {affix.runes.length === 0 ? (
          <div className="p-3 rounded-lg bg-[#141c2a] border border-dashed border-[#27354d] text-center text-[11px] text-slate-500">
            尚未添加原子符文，点击上方「添加符文」配置生效逻辑。
          </div>
        ) : (
          affix.runes.map((rune, rIdx) => {
            const meta = runeMetaMap.get(rune.key);
            const sel = rune.selector || {};
            const selFieldCount = Object.keys(sel).length;
            const bbEntries = Object.entries(rune.blackboard || {});
            const advOpen = Boolean(expandedAdv[rIdx]);
            const showQuickMasks =
              meta?.category === "ally" ||
              rune.key.startsWith("char_") ||
              rune.key.startsWith("skill_") ||
              sel.professionMask !== undefined ||
              sel.buildableMask !== undefined;

            const hasLocationsParam = Boolean(meta?.params.some((p) => p.type === "locations"));

            return (
              <div
                key={`${rIdx}_${rune.key}`}
                className="p-2.5 rounded-lg bg-[#141c2a] border border-[#26344a] space-y-2.5"
              >
                {/* Rune Key Picker Row */}
                <div className="flex items-start gap-1.5">
                  <span className="mt-1 px-1.5 py-0.2 rounded bg-[#0c111b] text-[10px] font-mono text-slate-400 shrink-0">
                    #{rIdx + 1}
                  </span>
                  <RuneKeyCombobox
                    value={rune.key}
                    runeKeys={runeKeys}
                    onChange={(nextKey, nextMeta) => {
                      updateRune(rIdx, (r) => {
                        r.key = nextKey;
                        if (nextMeta) {
                          for (const p of nextMeta.params) {
                            if (!(p.key in r.blackboard) && p.default !== undefined) {
                              r.blackboard[p.key] = p.default;
                            }
                          }
                        }
                      });
                    }}
                  />
                  <button
                    type="button"
                    onClick={() =>
                      updateAffix(affix.id, (d) => {
                        d.runes.splice(rIdx, 1);
                      })
                    }
                    title="移除此符文"
                    className="mt-1 p-1 rounded text-slate-500 hover:text-rose-400 hover:bg-[#1e293d] cursor-pointer shrink-0"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>

                {meta && (
                  <div className="flex items-center gap-1.5 text-[10px] text-slate-400">
                    <span className="leading-relaxed flex-1">{meta.description}</span>
                    {meta.affects_map && (
                      <span className="px-1 py-0.2 rounded bg-amber-500/20 border border-amber-500/40 text-amber-200 text-[9px] shrink-0">
                        影响地图
                      </span>
                    )}
                  </div>
                )}

                {/* Smart Meta-Driven Parameter Editors */}
                {meta && meta.params.length > 0 && (
                  <div className="space-y-2">
                    {meta.params.map((param) => {
                      const val = rune.blackboard[param.key];

                      if (param.type === "locations") {
                        return (
                          <React.Fragment key={param.key}>
                            {renderLocationsEditor(rIdx, rune, param.key, param.label)}
                          </React.Fragment>
                        );
                      }

                      if (param.type === "enemy_ids" || param.type === "char_ids") {
                        const rawStr = typeof val === "string" ? val : "";
                        const list = rawStr
                          .split("|")
                          .map((s) => s.trim())
                          .filter(Boolean);
                        return (
                          <div key={param.key} className="space-y-1">
                            <div className="flex items-center justify-between">
                              <label className="text-[11px] text-slate-300">{param.label}</label>
                              <span className="text-[9px] font-mono text-slate-500">{param.key}</span>
                            </div>
                            <EntityIdPicker
                              values={list}
                              options={param.type === "enemy_ids" ? enemyOptions : operatorOptions}
                              placeholder={
                                param.type === "enemy_ids" ? "搜索并添加敌人 ID…" : "搜索并添加干员 ID…"
                              }
                              onChange={(nextList) =>
                                updateRune(rIdx, (r) => {
                                  r.blackboard[param.key] = nextList.join("|");
                                })
                              }
                            />
                            {param.hint && <div className="text-[10px] text-slate-500">{param.hint}</div>}
                          </div>
                        );
                      }

                      if (param.type === "number") {
                        const displayVal =
                          val !== undefined && val !== ""
                            ? String(val)
                            : param.default !== undefined
                            ? String(param.default)
                            : "";
                        return (
                          <div key={param.key} className="space-y-0.5">
                            <div className="flex items-center justify-between gap-1">
                              <label className="text-[11px] text-slate-300">{param.label}</label>
                              <span className="text-[9px] font-mono text-slate-500">{param.key}</span>
                            </div>
                            <input
                              type="number"
                              step="any"
                              value={displayVal}
                              placeholder={param.default !== undefined ? `默认 ${param.default}` : ""}
                              onChange={(e) => {
                                const raw = e.target.value;
                                updateRune(rIdx, (r) => {
                                  if (raw === "") {
                                    delete r.blackboard[param.key];
                                  } else {
                                    const num = Number(raw);
                                    if (!Number.isNaN(num)) r.blackboard[param.key] = num;
                                  }
                                });
                              }}
                              className="w-full px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-100 tabular-nums outline-none focus:border-violet-400"
                            />
                            {param.hint && <div className="text-[10px] text-slate-500">{param.hint}</div>}
                          </div>
                        );
                      }

                      // Default string param
                      return (
                        <div key={param.key} className="space-y-0.5">
                          <div className="flex items-center justify-between gap-1">
                            <label className="text-[11px] text-slate-300">{param.label}</label>
                            <span className="text-[9px] font-mono text-slate-500">{param.key}</span>
                          </div>
                          <input
                            value={val !== undefined ? String(val) : ""}
                            placeholder={param.default !== undefined ? String(param.default) : ""}
                            onChange={(e) =>
                              updateRune(rIdx, (r) => {
                                r.blackboard[param.key] = e.target.value;
                              })
                            }
                            className="w-full px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-100 outline-none focus:border-violet-400"
                          />
                          {param.hint && <div className="text-[10px] text-slate-500">{param.hint}</div>}
                        </div>
                      );
                    })}
                  </div>
                )}

                {/* Fallback Locations Editor if rune is global_forbid_location even before catalog loads */}
                {rune.key === "global_forbid_location" && !hasLocationsParam && (
                  renderLocationsEditor(rIdx, rune, getForbidLocationKey(rune, meta), "禁部署坐标")
                )}

                {/* Quick Profession & Buildable Mask controls */}
                {showQuickMasks && (
                  <div className="pt-1.5 border-t border-[#1f2b3f] space-y-2">
                    {renderProfessionMaskControl(rIdx, sel.professionMask ?? 0)}
                    {renderBuildableMaskControl(rIdx, sel.buildableMask ?? 0)}
                  </div>
                )}

                {/* Expandable Advanced 19-Field Selector & Raw Blackboard */}
                <div className="pt-1 border-t border-[#1f2b3f]">
                  <button
                    type="button"
                    onClick={() => setExpandedAdv((prev) => ({ ...prev, [rIdx]: !prev[rIdx] }))}
                    className="w-full py-1 flex items-center justify-between text-[11px] text-slate-300 hover:text-violet-200 cursor-pointer"
                  >
                    <span className="flex items-center gap-1">
                      {advOpen ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                      <Sliders className="w-3 h-3 text-slate-400" />
                      <span>高级 Selector（19 字段）&amp; 原始 Blackboard</span>
                    </span>
                    <span className="text-[9px] text-slate-500 tabular-nums shrink-0">
                      {selFieldCount}筛/{bbEntries.length}键
                    </span>
                  </button>

                  {advOpen && (
                    <div className="mt-2 space-y-3 pl-1.5 border-l-2 border-[#27364f]">
                      {/* 19-field Selector */}
                      <div className="space-y-2">
                        <div className="text-[10px] font-semibold text-violet-300">
                          Selector 作用目标筛选（全 19 字段）
                        </div>

                        {!showQuickMasks && (
                          <>
                            {renderProfessionMaskControl(rIdx, sel.professionMask ?? 0)}
                            {renderBuildableMaskControl(rIdx, sel.buildableMask ?? 0)}
                          </>
                        )}

                        {/* heightTypeMask */}
                        <div className="space-y-1">
                          <span className="text-[10px] text-slate-400">高度掩码 (heightTypeMask)</span>
                          <div className="grid grid-cols-4 gap-1">
                            {HEIGHT_TYPE_MASK_OPTIONS.map((opt) => {
                              const active = (sel.heightTypeMask ?? 0) === opt.value;
                              return (
                                <button
                                  key={opt.value}
                                  type="button"
                                  onClick={() =>
                                    setSelectorField(
                                      rIdx,
                                      "heightTypeMask",
                                      opt.value === 0 ? undefined : opt.value
                                    )
                                  }
                                  className={`py-0.5 rounded border text-[10px] cursor-pointer ${
                                    active
                                      ? "bg-violet-500/25 border-violet-400/70 text-violet-100"
                                      : "bg-[#0e141f] border-[#223045] text-slate-400 hover:text-slate-200"
                                  }`}
                                >
                                  {opt.label}
                                </button>
                              );
                            })}
                          </div>
                        </div>

                        {/* sideType, playerSideMask, mapLayerMask */}
                        <div className="grid grid-cols-3 gap-1.5">
                          {(
                            [
                              { key: "sideType", label: "阵营 sideType" },
                              { key: "playerSideMask", label: "玩家侧掩码" },
                              { key: "mapLayerMask", label: "地图层掩码" },
                            ] as const
                          ).map((nf) => (
                            <div key={nf.key}>
                              <label className="text-[9px] text-slate-400 block truncate">{nf.label}</label>
                              <input
                                type="number"
                                value={sel[nf.key] ?? ""}
                                placeholder="不限"
                                onChange={(e) => {
                                  const raw = e.target.value;
                                  setSelectorField(
                                    rIdx,
                                    nf.key,
                                    raw === "" ? undefined : Number(raw)
                                  );
                                }}
                                className="w-full mt-0.5 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200 tabular-nums"
                              />
                            </div>
                          ))}
                        </div>

                        {/* enemyLevelTypeFilter */}
                        <div className="space-y-1">
                          <span className="text-[10px] text-slate-400">
                            敌人阶级过滤 (enemyLevelTypeFilter)
                          </span>
                          <div className="grid grid-cols-3 gap-1">
                            {ENEMY_LEVEL_TYPE_OPTIONS.map((opt) => {
                              const list = sel.enemyLevelTypeFilter || [];
                              const checked = list.includes(opt.value);
                              return (
                                <button
                                  key={opt.value}
                                  type="button"
                                  onClick={() => {
                                    const next = checked
                                      ? list.filter((v) => v !== opt.value)
                                      : [...list, opt.value];
                                    setSelectorField(rIdx, "enemyLevelTypeFilter", next);
                                  }}
                                  className={`py-0.5 rounded border text-[10px] cursor-pointer ${
                                    checked
                                      ? "bg-rose-500/25 border-rose-400/70 text-rose-100"
                                      : "bg-[#0e141f] border-[#223045] text-slate-400 hover:text-slate-200"
                                  }`}
                                >
                                  {opt.label}
                                </button>
                              );
                            })}
                          </div>
                        </div>

                        {/* Entity ID pickers */}
                        <div className="space-y-1">
                          <label className="text-[10px] text-slate-400">指定干员 (charIdFilter)</label>
                          <EntityIdPicker
                            values={sel.charIdFilter || []}
                            options={operatorOptions}
                            placeholder="搜索添加干员…"
                            onChange={(next) => setSelectorField(rIdx, "charIdFilter", next)}
                          />
                        </div>
                        <div className="space-y-1">
                          <label className="text-[10px] text-slate-400">排除干员 (charIdExcludeFilter)</label>
                          <EntityIdPicker
                            values={sel.charIdExcludeFilter || []}
                            options={operatorOptions}
                            placeholder="搜索排除干员…"
                            onChange={(next) => setSelectorField(rIdx, "charIdExcludeFilter", next)}
                          />
                        </div>
                        <div className="space-y-1">
                          <label className="text-[10px] text-slate-400">指定敌人 (enemyIdFilter)</label>
                          <EntityIdPicker
                            values={sel.enemyIdFilter || []}
                            options={enemyOptions}
                            placeholder="搜索添加敌人…"
                            onChange={(next) => setSelectorField(rIdx, "enemyIdFilter", next)}
                          />
                        </div>
                        <div className="space-y-1">
                          <label className="text-[10px] text-slate-400">排除敌人 (enemyIdExcludeFilter)</label>
                          <EntityIdPicker
                            values={sel.enemyIdExcludeFilter || []}
                            options={enemyOptions}
                            placeholder="搜索排除敌人…"
                            onChange={(next) => setSelectorField(rIdx, "enemyIdExcludeFilter", next)}
                          />
                        </div>
                        <div className="space-y-1">
                          <label className="text-[10px] text-slate-400">地块类型过滤 (tileKeyFilter)</label>
                          <EntityIdPicker
                            values={sel.tileKeyFilter || []}
                            options={tileOptions}
                            placeholder="搜索添加地块 key…"
                            onChange={(next) => setSelectorField(rIdx, "tileKeyFilter", next)}
                          />
                        </div>

                        {/* Remaining 7 string-array selector filters */}
                        {STRING_ARRAY_SELECTOR_FIELDS.map((sf) => (
                          <div key={sf.key} className="space-y-0.5">
                            <label className="text-[10px] text-slate-400">
                              {sf.label} ({sf.key})
                            </label>
                            <StringListInput
                              values={(sel[sf.key] as string[] | undefined) || []}
                              placeholder={sf.placeholder}
                              onChange={(next) =>
                                setSelectorField(rIdx, sf.key, next as RuneSelectorSpec[typeof sf.key])
                              }
                            />
                          </div>
                        ))}
                      </div>

                      {/* Raw Blackboard Editor */}
                      <div className="space-y-1.5 pt-2 border-t border-[#1f2b3f]">
                        <div className="text-[10px] font-semibold text-amber-300">
                          原始 Blackboard 参数
                        </div>
                        {bbEntries.length === 0 ? (
                          <div className="text-[10px] text-slate-500">暂无黑板参数</div>
                        ) : (
                          <div className="space-y-1">
                            {bbEntries.map(([k, v]) => {
                              const isNum = typeof v === "number";
                              return (
                                <div key={k} className="flex items-center gap-1">
                                  <span
                                    title={k}
                                    className="w-20 shrink-0 font-mono text-[10px] text-slate-300 truncate"
                                  >
                                    {k}
                                  </span>
                                  <button
                                    type="button"
                                    title="切换数值/文本类型"
                                    onClick={() =>
                                      updateRune(rIdx, (r) => {
                                        if (isNum) {
                                          r.blackboard[k] = String(v);
                                        } else {
                                          const n = Number(v);
                                          r.blackboard[k] = Number.isNaN(n) ? 0 : n;
                                        }
                                      })
                                    }
                                    className="px-1 py-0.5 rounded bg-[#182233] border border-[#27364f] text-[9px] text-slate-400 hover:text-slate-200 shrink-0 cursor-pointer"
                                  >
                                    {isNum ? "数" : "文"}
                                  </button>
                                  <input
                                    type={isNum ? "number" : "text"}
                                    step="any"
                                    value={String(v)}
                                    onChange={(e) => {
                                      const raw = e.target.value;
                                      updateRune(rIdx, (r) => {
                                        if (isNum) {
                                          const n = Number(raw);
                                          r.blackboard[k] = Number.isNaN(n) ? 0 : n;
                                        } else {
                                          r.blackboard[k] = raw;
                                        }
                                      });
                                    }}
                                    className="flex-1 min-w-0 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-100 font-mono"
                                  />
                                  <button
                                    type="button"
                                    onClick={() =>
                                      updateRune(rIdx, (r) => {
                                        delete r.blackboard[k];
                                      })
                                    }
                                    className="p-0.5 text-slate-500 hover:text-rose-400 cursor-pointer shrink-0"
                                  >
                                    <X className="w-3 h-3" />
                                  </button>
                                </div>
                              );
                            })}
                          </div>
                        )}

                        {/* Add Raw Blackboard Entry */}
                        <div className="flex items-center gap-1 pt-1">
                          <input
                            value={newBbKeys[rIdx] || ""}
                            onChange={(e) => setNewBbKeys((p) => ({ ...p, [rIdx]: e.target.value }))}
                            placeholder="键名"
                            className="w-20 shrink-0 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[10px] font-mono text-slate-200"
                          />
                          <select
                            value={newBbTypes[rIdx] || "number"}
                            onChange={(e) =>
                              setNewBbTypes((p) => ({
                                ...p,
                                [rIdx]: e.target.value as "number" | "string",
                              }))
                            }
                            className="px-1 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[10px] text-slate-300 shrink-0"
                          >
                            <option value="number">数</option>
                            <option value="string">文</option>
                          </select>
                          <input
                            value={newBbVals[rIdx] || ""}
                            onChange={(e) => setNewBbVals((p) => ({ ...p, [rIdx]: e.target.value }))}
                            placeholder="值"
                            className="flex-1 min-w-0 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[10px] font-mono text-slate-200"
                          />
                          <button
                            type="button"
                            onClick={() => {
                              const k = (newBbKeys[rIdx] || "").trim();
                              if (!k) return;
                              const t = newBbTypes[rIdx] || "number";
                              const rawVal = newBbVals[rIdx] || "";
                              const parsed: number | string =
                                t === "number" ? (Number.isNaN(Number(rawVal)) ? 0 : Number(rawVal)) : rawVal;
                              updateRune(rIdx, (r) => {
                                r.blackboard[k] = parsed;
                              });
                              setNewBbKeys((p) => ({ ...p, [rIdx]: "" }));
                              setNewBbVals((p) => ({ ...p, [rIdx]: "" }));
                            }}
                            className="px-1.5 py-0.5 rounded bg-amber-600/80 hover:bg-amber-500 text-white text-[10px] shrink-0 cursor-pointer"
                          >
                            +
                          </button>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
