import React from "react";
import { Compass, Crown, Sparkles } from "lucide-react";
import { AutoChessView } from "../components/AutoChessView";
import { usePlatformRouter } from "../shell/router";

export const ModesPage: React.FC = () => {
  const sub = usePlatformRouter((s) => s.sub);
  const navigate = usePlatformRouter((s) => s.navigate);
  const activeMode = sub === "roguelike" ? "roguelike" : "autochess";

  return (
    <div className="flex-1 flex flex-col min-h-0 overflow-hidden bg-[#0c1018]">
      {/* Mode selector strip */}
      <div className="h-10 shrink-0 bg-[#0d121d] border-b border-[#1d283b] px-5 flex items-center justify-between gap-4">
        <div className="flex items-center gap-1.5 text-xs">
          <button
            type="button"
            onClick={() => navigate("modes", "autochess")}
            className={`h-7 px-3 rounded-md font-medium flex items-center gap-1.5 cursor-pointer transition-colors ${
              activeMode === "autochess"
                ? "bg-amber-500/20 border border-amber-500/45 text-amber-200"
                : "text-slate-400 hover:text-slate-200 hover:bg-[#151e2f]"
            }`}
          >
            <Crown className="w-3.5 h-3.5 text-amber-400" />
            <span>卫戍协议 · 规程</span>
          </button>

          <button
            type="button"
            onClick={() => navigate("modes", "roguelike")}
            className={`h-7 px-3 rounded-md font-medium flex items-center gap-1.5 cursor-pointer transition-colors ${
              activeMode === "roguelike"
                ? "bg-purple-500/20 border border-purple-500/45 text-purple-200"
                : "text-slate-400 hover:text-slate-200 hover:bg-[#151e2f]"
            }`}
          >
            <Sparkles className="w-3.5 h-3.5 text-purple-400" />
            <span>集成战略 · 黑流树海</span>
            <span className="text-[10px] px-1.5 rounded bg-slate-800 text-slate-400">未开放</span>
          </button>
        </div>
      </div>

      {activeMode === "autochess" ? (
        <AutoChessView />
      ) : (
        <div className="flex-1 overflow-y-auto p-8 text-slate-200 select-text">
          <div className="max-w-2xl mx-auto rounded-xl bg-[#111826] border border-[#233149] p-6 space-y-4">
            <div className="flex items-center gap-2.5">
              <div className="w-9 h-9 rounded-lg bg-purple-500/15 border border-purple-500/35 flex items-center justify-center text-purple-300">
                <Compass className="w-5 h-5" />
              </div>
              <div>
                <h2 className="text-base font-semibold text-slate-100">集成战略 · 沉沦者的黑流树海</h2>
                <div className="text-xs text-slate-400">暂未开放</div>
              </div>
            </div>
            <p className="text-xs text-slate-300 leading-relaxed">
              计划支持自选关卡、难度、藏品与特殊效果，以及干员模组和集成战略精通配置。
            </p>
            <div className="pt-1">
              <button
                type="button"
                onClick={() => navigate("modes", "autochess")}
                className="h-8 px-3.5 rounded-md bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-semibold cursor-pointer"
              >
                前往卫戍协议 · 规程
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
