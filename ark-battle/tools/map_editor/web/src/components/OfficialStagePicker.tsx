import React, { useEffect, useMemo, useState } from "react";
import { Check, ChevronDown, Loader2, Search, X } from "lucide-react";
import { useCatalogStore } from "../store/catalogStore";
import type { StageCatalogItem } from "../types/catalog";

export const OFFICIAL_STAGE_CATEGORIES = [
  "全部",
  "主线",
  "活动",
  "集成战略",
  "危机合约",
  "剿灭",
  "物资",
  "保全",
] as const;

export interface OfficialStagePickerProps {
  value: string;
  onChange: (stage: StageCatalogItem) => void;
  onDoubleClickStage?: (stage: StageCatalogItem) => void;
  disabled?: boolean;
  defaultOpen?: boolean;
  autoFocusSearch?: boolean;
  placeholder?: string;
  maxListHeightClass?: string;
  onError?: (message: string) => void;
}

export const OfficialStagePicker: React.FC<OfficialStagePickerProps> = ({
  value,
  onChange,
  onDoubleClickStage,
  disabled = false,
  defaultOpen = false,
  autoFocusSearch = false,
  placeholder = "请选择官方关卡…",
  maxListHeightClass = "max-h-56",
  onError,
}) => {
  const stagesCatalog = useCatalogStore((s) => s.stagesCatalog);
  const stagesLoading = useCatalogStore((s) => s.stagesLoading);
  const ensureStagesCatalog = useCatalogStore((s) => s.ensureStagesCatalog);

  const [open, setOpen] = useState<boolean>(defaultOpen);
  const [search, setSearch] = useState<string>("");
  const [category, setCategory] = useState<string>("全部");

  useEffect(() => {
    void ensureStagesCatalog().catch((err: unknown) => {
      onError?.(err instanceof Error ? err.message : String(err));
    });
  }, [ensureStagesCatalog, onError]);

  const selectedStage = useMemo<StageCatalogItem | null>(() => {
    const clean = (value || "").trim();
    if (!clean) return null;
    const lower = clean.toLowerCase();
    return (
      stagesCatalog.find(
        (s) => s.stage_id === clean || s.stage_id.toLowerCase() === lower || s.code.toLowerCase() === lower
      ) || null
    );
  }, [stagesCatalog, value]);

  const filteredStages = useMemo(() => {
    const q = search.trim().toLowerCase();
    return stagesCatalog.filter((s) => {
      if (category !== "全部" && s.category !== category) return false;
      if (!q) return true;
      const hay = `${s.code} ${s.name} ${s.activity_name} ${s.stage_id} ${s.code}·${s.name}`.toLowerCase();
      return hay.includes(q);
    });
  }, [stagesCatalog, search, category]);

  return (
    <div className="space-y-2 text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] text-slate-400">官方关卡（关卡编号 · 关卡名）</span>
        <span className="text-[11px] text-slate-500 tabular-nums">
          {stagesLoading ? "正在载入关卡列表…" : `共 ${stagesCatalog.length} 个可玩关卡`}
        </span>
      </div>

      {/* Selected Trigger */}
      <button
        type="button"
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between gap-2 bg-[#0b0f17] hover:bg-[#0e1420] disabled:opacity-55 border border-[#2a3952] hover:border-sky-500/70 rounded-lg px-3 py-2 text-left cursor-pointer disabled:cursor-not-allowed transition-colors"
      >
        <div className="min-w-0 flex items-center gap-2">
          {selectedStage ? (
            <>
              <span
                className={`font-semibold shrink-0 ${
                  selectedStage.category === "危机合约" ? "text-amber-300" : "text-sky-300"
                }`}
              >
                {selectedStage.code}
              </span>
              <span className="text-slate-500">·</span>
              <span className="text-slate-100 font-medium truncate">{selectedStage.name}</span>
              <span
                className={`px-1.5 py-0.5 rounded text-[10px] shrink-0 ${
                  selectedStage.category === "危机合约"
                    ? "bg-amber-500/20 text-amber-200 border border-amber-400/40"
                    : "bg-[#182336] text-slate-300"
                }`}
              >
                {selectedStage.activity_name}
              </span>
            </>
          ) : (
            <span className="text-slate-400">{value || placeholder}</span>
          )}
        </div>
        <ChevronDown
          className={`w-4 h-4 text-slate-400 shrink-0 transition-transform ${open ? "rotate-180" : ""}`}
        />
      </button>

      {/* Filterable Dropdown Panel */}
      {open && !disabled && (
        <div className="rounded-lg border border-[#2a3952] bg-[#0b1019] overflow-hidden">
          <div className="p-2 border-b border-[#1d283b] space-y-2 bg-[#0e1522]">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="输入关卡编号、关卡名或活动名筛选（如 HS-8、荒芜广场、7-18）…"
                className="w-full bg-[#090d14] border border-[#26354d] rounded-md pl-8 pr-7 py-1.5 text-xs text-slate-100 outline-none focus:border-sky-500"
                autoFocus={autoFocusSearch}
              />
              {search && (
                <button
                  type="button"
                  onClick={() => setSearch("")}
                  className="absolute right-2 top-2 text-slate-500 hover:text-slate-200 cursor-pointer"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-1">
              {OFFICIAL_STAGE_CATEGORIES.map((cat) => (
                <button
                  key={cat}
                  type="button"
                  onClick={() => setCategory(cat)}
                  className={`px-2 py-0.5 rounded text-[11px] cursor-pointer transition-colors ${
                    category === cat
                      ? cat === "危机合约"
                        ? "bg-amber-500/25 text-amber-200 border border-amber-400/50"
                        : "bg-sky-500/25 text-sky-200 border border-sky-500/50"
                      : "bg-[#141d2c] text-slate-400 hover:text-slate-200 border border-transparent"
                  }`}
                >
                  {cat}
                </button>
              ))}
              <span className="ml-auto text-[10px] text-slate-500 tabular-nums">
                匹配 {filteredStages.length} 关
              </span>
            </div>
          </div>

          <div className={`${maxListHeightClass} overflow-y-auto divide-y divide-[#172030]`}>
            {stagesLoading ? (
              <div className="py-8 flex items-center justify-center gap-2 text-slate-400">
                <Loader2 className="w-4 h-4 animate-spin text-sky-400" />
                <span>正在加载官方关卡列表…</span>
              </div>
            ) : filteredStages.length === 0 ? (
              <div className="py-6 text-center text-slate-500">
                未找到匹配的官方关卡，请尝试更换关键字或分类
              </div>
            ) : (
              <>
                {filteredStages.slice(0, 120).map((st) => {
                  const isSel = selectedStage?.stage_id === st.stage_id || value === st.stage_id;
                  const isCrisis = st.category === "危机合约";
                  return (
                    <button
                      key={st.stage_id}
                      type="button"
                      onClick={() => onChange(st)}
                      onDoubleClick={() => {
                        onChange(st);
                        onDoubleClickStage?.(st);
                      }}
                      className={`w-full px-3 py-1.5 flex items-center justify-between gap-2 text-left transition-colors cursor-pointer ${
                        isSel
                          ? "bg-sky-500/20 text-white"
                          : "hover:bg-[#152033] text-slate-200"
                      }`}
                    >
                      <div className="min-w-0 flex items-center gap-1.5">
                        {isSel ? (
                          <Check className="w-3.5 h-3.5 text-sky-400 shrink-0" />
                        ) : (
                          <span className="w-3.5 shrink-0" />
                        )}
                        <span
                          className={`font-semibold shrink-0 ${
                            isCrisis ? "text-amber-300" : "text-sky-300"
                          }`}
                        >
                          {st.code}
                        </span>
                        <span className="text-slate-500">·</span>
                        <span className="truncate">{st.name}</span>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <span className="text-[10px] text-slate-400 max-w-[130px] truncate">
                          {st.activity_name}
                        </span>
                        <span
                          className={`px-1.5 py-0.5 rounded text-[10px] ${
                            isCrisis
                              ? "bg-amber-500/20 text-amber-200 border border-amber-400/40"
                              : "bg-[#162032] text-slate-400"
                          }`}
                        >
                          {st.category}
                        </span>
                      </div>
                    </button>
                  );
                })}
                {filteredStages.length > 120 && (
                  <div className="px-3 py-2 text-center text-[11px] text-slate-500 bg-[#0d131f]">
                    仅展示前 120 项，请输入更精确的编号、关卡名或活动名继续筛选
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
