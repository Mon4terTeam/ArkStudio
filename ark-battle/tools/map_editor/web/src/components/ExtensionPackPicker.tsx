import React, { useMemo } from "react";
import { AlertCircle, AlertTriangle, Package, RefreshCw } from "lucide-react";
import type { MountPlanResponse, PackSummaryItem } from "../api/client";

export type ConcurrentEpScope = "enemies" | "all" | "allies" | "none";

export interface ExtensionPackPickerProps {
  title?: string;
  packs: PackSummaryItem[];
  selectedPackIds: string[];
  onTogglePack: (packId: string) => void;
  mountPlan?: MountPlanResponse | null;
  /** Optional explicit unit/map labels for dependency tooltips */
  disabled?: boolean;
  readOnly?: boolean;
  loading?: boolean;
  onRefresh?: () => void;
  /** Optional concurrent EP scope config for `mech.concurrent_ep` */
  epScope?: ConcurrentEpScope;
  onEpScopeChange?: (scope: ConcurrentEpScope) => void;
  epScopeOptions?: { value: ConcurrentEpScope; label: string }[];
  /** Hide `kind === "unit"` packs (defaults to true!) */
  hideUnitPacks?: boolean;
  /** Compact grid columns */
  columns?: 1 | 2;
  emptyText?: string;
  className?: string;
  /** Optional extra badges or footer content */
  headerExtra?: React.ReactNode;
  footerExtra?: React.ReactNode;
}

const DEFAULT_EP_SCOPE_OPTIONS: { value: ConcurrentEpScope; label: string }[] = [
  { value: "enemies", label: "仅敌方" },
  { value: "all", label: "敌我双方" },
  { value: "allies", label: "仅我方" },
  { value: "none", label: "关闭" },
];

function formatPackKindLabel(kind?: string): string {
  switch (kind) {
    case "mechanic":
      return "共享机制";
    case "mode_mod":
      return "规则模组";
    case "unit":
      return "自定义单位";
    case "map":
      return "自定义地图";
    default:
      return kind || "规则模组";
  }
}

function getEpScopeActiveClass(value: ConcurrentEpScope): string {
  switch (value) {
    case "enemies":
      return "bg-sky-500/25 border border-sky-400/60 text-sky-100 font-medium";
    case "all":
      return "bg-amber-500/25 border border-amber-400/60 text-amber-100 font-medium";
    case "allies":
      return "bg-emerald-500/25 border border-emerald-400/60 text-emerald-100 font-medium";
    case "none":
      return "bg-slate-600/35 border border-slate-400/50 text-slate-200 font-medium";
  }
}

export const ExtensionPackPicker: React.FC<ExtensionPackPickerProps> = ({
  title = "共享机制 / 规则模组",
  packs,
  selectedPackIds,
  onTogglePack,
  mountPlan,
  disabled = false,
  readOnly = false,
  loading = false,
  onRefresh,
  epScope = "enemies",
  onEpScopeChange,
  epScopeOptions,
  hideUnitPacks = true,
  columns = 2,
  emptyText = "当前模式未发现可选机制包或规则模组。",
  className,
  headerExtra,
  footerExtra,
}) => {
  const visiblePacks = useMemo(
    () => (hideUnitPacks ? packs.filter((pk) => pk.kind !== "unit") : packs),
    [packs, hideUnitPacks]
  );

  const selectedSet = useMemo(() => new Set(selectedPackIds), [selectedPackIds]);

  // Index both discovered packs and resolved mountPlan packs (includes hidden unit packs like `unit.char_krst`)
  const packById = useMemo(() => {
    const map = new Map<string, PackSummaryItem>();
    for (const pk of packs) {
      map.set(pk.id, pk);
    }
    if (mountPlan?.packs) {
      for (const pk of mountPlan.packs) {
        map.set(pk.id, pk);
      }
    }
    return map;
  }, [packs, mountPlan]);

  // Header summary of auto-mounted non-unit mechanic/rule dependencies
  const autoDepSummaryNames = useMemo(() => {
    if (!mountPlan) return [];
    const implicitUnits = new Set(mountPlan.implicit_unit_pack_ids ?? []);
    const isUnitPack = (id: string): boolean => {
      if (implicitUnits.has(id) || id.startsWith("unit.")) return true;
      return packById.get(id)?.kind === "unit";
    };

    const ids: string[] = [];
    const seen = new Set<string>();
    const addIfNonUnit = (id: string) => {
      if (seen.has(id) || isUnitPack(id)) return;
      seen.add(id);
      ids.push(id);
    };

    for (const id of mountPlan.auto_dependency_ids ?? []) {
      addIfNonUnit(id);
    }
    for (const id of mountPlan.pack_ids ?? []) {
      if (!selectedSet.has(id)) {
        addIfNonUnit(id);
      }
    }
    return ids.map((id) => packById.get(id)?.name || id);
  }, [mountPlan, packById, selectedSet]);

  const resolvedEpScopeOptions =
    epScopeOptions && epScopeOptions.length > 0 ? epScopeOptions : DEFAULT_EP_SCOPE_OPTIONS;
  const interactionLocked = Boolean(disabled || readOnly);
  const gridClass =
    columns === 1 ? "grid grid-cols-1 gap-2" : "grid grid-cols-1 md:grid-cols-2 gap-2 items-start";

  const errors = mountPlan && !mountPlan.ok && mountPlan.errors ? mountPlan.errors : [];
  const warnings = mountPlan?.warnings ?? [];

  return (
    <section
      aria-label={title}
      className={`p-3.5 rounded-xl bg-[#111827] border border-[#223047] space-y-2.5 ${className ?? ""}`.trim()}
    >
      {/* Header */}
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2 flex-wrap text-xs font-semibold text-slate-200">
          <Package className="w-3.5 h-3.5 text-sky-400 shrink-0" />
          <span>{title}</span>
          {selectedPackIds.length > 0 && (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-200 font-mono leading-none">
              已选 {selectedPackIds.length}
            </span>
          )}
          {autoDepSummaryNames.length > 0 && (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/15 border border-emerald-500/35 text-emerald-200 font-normal leading-none">
              自动挂载依赖：{autoDepSummaryNames.join("、")}
            </span>
          )}
          {readOnly && (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 border border-[#223047] text-slate-400 font-normal leading-none">
              只读
            </span>
          )}
          {headerExtra}
        </div>
        {onRefresh && (
          <button
            type="button"
            title="刷新扩展包列表"
            disabled={loading || disabled}
            onClick={onRefresh}
            className="text-[11px] text-slate-400 hover:text-slate-200 disabled:opacity-45 disabled:cursor-not-allowed flex items-center gap-1 cursor-pointer transition-colors"
          >
            <RefreshCw className={`w-3 h-3 ${loading ? "animate-spin" : ""}`} />
            <span>刷新</span>
          </button>
        )}
      </div>

      {/* Pack grid */}
      {visiblePacks.length === 0 ? (
        <div className="text-[11px] text-slate-500 py-1">{emptyText}</div>
      ) : (
        <div className={gridClass}>
          {visiblePacks.map((pk) => {
            const manuallyChecked = selectedSet.has(pk.id);
            const depByNames: string[] = [];
            if (mountPlan?.dependency_edges) {
              const seenNames = new Set<string>();
              for (const [srcId, targets] of Object.entries(mountPlan.dependency_edges)) {
                if (srcId === pk.id || !Array.isArray(targets) || !targets.includes(pk.id)) {
                  continue;
                }
                const resolvedName = packById.get(srcId)?.name || srcId;
                if (!seenNames.has(resolvedName)) {
                  seenNames.add(resolvedName);
                  depByNames.push(resolvedName);
                }
              }
            }

            const isAutoDep =
              depByNames.length > 0 ||
              Boolean(mountPlan?.auto_dependency_ids?.includes(pk.id)) ||
              (Boolean(mountPlan?.pack_ids?.includes(pk.id)) && !manuallyChecked);
            const checked = manuallyChecked || isAutoDep;
            const checkboxDisabled = isAutoDep || interactionLocked;

            const cardClass = isAutoDep
              ? "bg-emerald-950/25 border-emerald-500/45"
              : manuallyChecked
                ? "bg-sky-500/12 border-sky-400/55"
                : checkboxDisabled
                  ? "bg-[#0c111b] border-[#223047]"
                  : "bg-[#0c111b] border-[#223047] hover:border-[#324666]";

            const depChipText =
              depByNames.length > 0
                ? `由 ${depByNames.join("、")} 自动依赖`
                : "自动挂载依赖";

            return (
              <div
                key={pk.id}
                className={`p-2.5 rounded-lg border text-xs transition-colors space-y-2 ${cardClass} ${
                  disabled && !readOnly ? "opacity-75" : ""
                }`}
              >
                <label
                  title={
                    isAutoDep
                      ? "当前编队、地图或扩展包依赖此机制，移除依赖项后自动取消"
                      : undefined
                  }
                  className={`flex items-start gap-2 ${
                    checkboxDisabled ? "cursor-default" : "cursor-pointer"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={checkboxDisabled}
                    onChange={() => {
                      if (!checkboxDisabled) {
                        onTogglePack(pk.id);
                      }
                    }}
                    className={`mt-0.5 shrink-0 ${
                      isAutoDep
                        ? "accent-emerald-500 cursor-not-allowed"
                        : checkboxDisabled
                          ? "accent-sky-500 cursor-default"
                          : "accent-sky-500 cursor-pointer"
                    }`}
                  />
                  <div className="min-w-0 flex-1 space-y-0.5">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="font-medium text-slate-100">{pk.name}</span>
                      <span className="text-[10px] px-1 py-0.5 rounded bg-slate-800 text-slate-400 leading-none">
                        {formatPackKindLabel(pk.kind)}
                      </span>
                      {isAutoDep && (
                        <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 border border-emerald-500/35 text-emerald-200 leading-none">
                          {depChipText}
                        </span>
                      )}
                    </div>
                    {pk.description && (
                      <div className="text-[11px] text-slate-400 leading-snug">
                        {pk.description}
                      </div>
                    )}
                  </div>
                </label>

                {pk.id === "mech.concurrent_ep" && checked && onEpScopeChange && (
                  <div
                    className={`pl-5 pt-1.5 border-t flex items-center justify-between gap-2 flex-wrap ${
                      isAutoDep ? "border-emerald-500/20" : "border-sky-500/20"
                    }`}
                  >
                    <span className="text-[11px] text-slate-300 shrink-0">生效范围</span>
                    <div className="flex items-center flex-wrap bg-[#090d16] border border-[#243249] rounded-md p-0.5 gap-0.5">
                      {resolvedEpScopeOptions.map((opt) => {
                        const active = epScope === opt.value;
                        return (
                          <button
                            key={opt.value}
                            type="button"
                            disabled={interactionLocked}
                            onClick={() => {
                              if (!interactionLocked) {
                                onEpScopeChange(opt.value);
                              }
                            }}
                            className={`px-2 py-0.5 rounded text-[11px] transition-colors ${
                              interactionLocked ? "cursor-default opacity-75" : "cursor-pointer"
                            } ${
                              active
                                ? getEpScopeActiveClass(opt.value)
                                : "text-slate-400 hover:text-slate-200 border border-transparent"
                            }`}
                          >
                            {opt.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Conflict / resolution errors */}
      {errors.length > 0 && (
        <div className="p-2.5 rounded-lg bg-rose-950/40 border border-rose-500/45 text-[11px] text-rose-200 space-y-1">
          {errors.map((err, i) => (
            <div key={`${err.code}-${i}`} className="flex items-start gap-1.5">
              <AlertTriangle className="w-3.5 h-3.5 text-rose-400 shrink-0 mt-0.5" />
              <span>{err.message}</span>
            </div>
          ))}
        </div>
      )}

      {/* Resolution warnings */}
      {warnings.length > 0 && (
        <div className="p-2.5 rounded-lg bg-amber-950/35 border border-amber-500/40 text-[11px] text-amber-200 space-y-1">
          {warnings.map((warn, i) => (
            <div key={`${warn.code}-${i}`} className="flex items-start gap-1.5">
              <AlertCircle className="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
              <span>{warn.message}</span>
            </div>
          ))}
        </div>
      )}

      {footerExtra}
    </section>
  );
};
