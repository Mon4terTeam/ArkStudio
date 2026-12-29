import React, { useEffect } from "react";
import { AlertTriangle, CheckCircle2, Settings2, ShieldCheck, X } from "lucide-react";
import { useProjectStore } from "../store/projectStore";
import { useSessionStore } from "../store/sessionStore";
import { useWorkspaceStore } from "../store/workspaceStore";

export const LevelSettingsDrawer: React.FC = () => {
  const open = useWorkspaceStore((s) => s.settingsDrawerOpen);
  const setOpen = useWorkspaceStore((s) => s.setSettingsDrawerOpen);
  const project = useProjectStore((s) => s.project);
  const mutateProject = useProjectStore((s) => s.mutateProject);
  const warnings = useSessionStore((s) => s.warnings);
  const validationErrors = useSessionStore((s) => s.validationErrors);
  const compileCurrentProject = useSessionStore((s) => s.compileCurrentProject);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, setOpen]);

  if (!open || !project) return null;

  const opts = project.level_options || {
    initialCost: 10,
    maxCost: 99,
    maxLifePoint: 3,
    characterLimit: 8,
    moveMultiplier: 0.5,
    bgmEvent: "",
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-black/55 backdrop-blur-[1px] flex justify-end"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) setOpen(false);
      }}
    >
      <div className="w-[420px] max-w-[92vw] h-full bg-[#111722] border-l border-[#243044] shadow-2xl flex flex-col overflow-hidden">
        <div className="px-4 py-3 border-b border-[#243044] bg-[#0e141f] flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Settings2 className="w-4 h-4 text-sky-400" />
            <span>关卡设置与配置校验</span>
          </div>
          <button
            type="button"
            onClick={() => setOpen(false)}
            className="p-1 rounded text-slate-400 hover:text-white hover:bg-[#1a2436] cursor-pointer"
            title="关闭 (Esc)"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-5 text-xs">
          {/* Gameplay Parameters */}
          <section className="space-y-2.5">
            <h3 className="text-xs font-semibold text-slate-300">关卡基础数值</h3>
            <div className="grid grid-cols-2 gap-2.5">
              {(
                [
                  { k: "initialCost", label: "初始费用", val: opts.initialCost, step: 1 },
                  { k: "maxCost", label: "费用上限", val: opts.maxCost, step: 1 },
                  { k: "maxLifePoint", label: "目标生命", val: opts.maxLifePoint, step: 1 },
                  { k: "characterLimit", label: "部署上限", val: opts.characterLimit, step: 1 },
                  { k: "moveMultiplier", label: "移速倍率", val: opts.moveMultiplier, step: 0.05 },
                ] as const
              ).map((it) => (
                <div key={it.k}>
                  <label className="text-[11px] text-slate-400 block">{it.label}</label>
                  <input
                    type="number"
                    step={it.step}
                    value={it.val}
                    onChange={(e) =>
                      mutateProject((draft) => {
                        if (!draft.level_options) draft.level_options = { ...opts };
                        draft.level_options[it.k] = Number(e.target.value);
                      })
                    }
                    className="w-full mt-1 px-2.5 py-1.5 rounded bg-[#0c111b] border border-[#243044] text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                  />
                </div>
              ))}
              <div>
                <label className="text-[11px] text-slate-400 block">背景音乐 (bgmEvent)</label>
                <input
                  value={opts.bgmEvent || ""}
                  onChange={(e) =>
                    mutateProject((draft) => {
                      if (!draft.level_options) draft.level_options = { ...opts };
                      draft.level_options.bgmEvent = e.target.value;
                    })
                  }
                  placeholder="留空跟随主题"
                  className="w-full mt-1 px-2.5 py-1.5 rounded bg-[#0c111b] border border-[#243044] text-slate-200 focus:outline-none focus:border-sky-500"
                />
              </div>
            </div>
          </section>

          {/* Diagnostics */}
          <section className="space-y-2.5 pt-3 border-t border-[#1f2a3e]">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
                配置校验诊断
              </h3>
              <button
                type="button"
                onClick={() => void compileCurrentProject()}
                className="px-2.5 py-1 rounded bg-sky-600 hover:bg-sky-500 text-white text-[11px] font-medium cursor-pointer"
              >
                重新校验
              </button>
            </div>

            {validationErrors.length === 0 && warnings.length === 0 ? (
              <div className="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 flex items-center gap-2 text-xs">
                <CheckCircle2 className="w-4 h-4 shrink-0" />
                <span>当前关卡配置无异常</span>
              </div>
            ) : (
              <div className="space-y-1.5">
                {validationErrors.map((err, i) => (
                  <div
                    key={`err_${i}`}
                    className="p-2.5 rounded-lg bg-rose-500/15 border border-rose-500/40 text-rose-200 flex items-start gap-2 text-[11px] leading-relaxed"
                  >
                    <AlertTriangle className="w-3.5 h-3.5 text-rose-400 shrink-0 mt-0.5" />
                    <span className="break-words">{err}</span>
                  </div>
                ))}
                {warnings.map((w, i) => (
                  <div
                    key={`warn_${i}`}
                    className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-200 flex items-start gap-2 text-[11px] leading-relaxed"
                  >
                    <AlertTriangle className="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
                    <span className="break-words">{w}</span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
};
