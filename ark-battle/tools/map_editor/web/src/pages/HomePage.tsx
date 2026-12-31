import React, { useEffect, useState } from "react";
import {
  ArrowRight,
  BookOpen,
  Crown,
  FolderOpen,
  Map as MapIcon,
  Sparkles,
  Users,
  Wrench,
} from "lucide-react";

const ICON_URL = `${import.meta.env.BASE_URL}arkstudio-icon.png`;
import { editorApi } from "../api/client";
import { useSkinStore } from "../skins/skin";
import { usePlatformRouter } from "../shell/router";
import type { SavedProjectSummary } from "../types/catalog";

interface HomePageProps {
  setupReady: boolean;
}

interface HomeStats {
  projects: SavedProjectSummary[];
  projectTotal: number;
  wikiCount: number | null;
  opTotal: number | null;
  opCustom: number | null;
  enemyTotal: number | null;
  enemyCustom: number | null;
  autochessPhase: "idle" | "lobby" | "remote_lobby" | "running";
  cooperatePhase: "idle" | "lobby" | "remote_lobby" | "running";
}

export const HomePage: React.FC<HomePageProps> = ({ setupReady }) => {
  const navigate = usePlatformRouter((s) => s.navigate);
  const openMapProject = usePlatformRouter((s) => s.openMapProject);
  const skin = useSkinStore((s) => s.skin);
  const setSkin = useSkinStore((s) => s.setSkin);

  const [stats, setStats] = useState<HomeStats>({
    projects: [],
    projectTotal: 0,
    wikiCount: null,
    opTotal: null,
    opCustom: null,
    enemyTotal: null,
    enemyCustom: null,
    autochessPhase: "idle",
    cooperatePhase: "idle",
  });

  useEffect(() => {
    let cancelled = false;
    void Promise.allSettled([
      editorApi.listProjects(),
      editorApi.fetchWikiTree(),
      editorApi.fetchOperators({ limit: 1 }),
      editorApi.fetchEnemies(),
      editorApi.fetchAutoChessStatus(),
      editorApi.fetchCooperateStatus(),
    ]).then(([projRes, wikiRes, opRes, enRes, acRes, coopRes]) => {
      if (cancelled) return;
      const allProjects =
        projRes.status === "fulfilled" ? [...(projRes.value.projects || [])] : [];
      const projects = [...allProjects]
        .sort((a, b) => (b.mtime || 0) - (a.mtime || 0))
        .slice(0, 6);
      const wikiCount = wikiRes.status === "fulfilled" ? wikiRes.value.total : null;
      const opTotal = opRes.status === "fulfilled" ? opRes.value.total : null;
      const opCustom = opRes.status === "fulfilled" ? (opRes.value.custom?.length ?? 0) : null;
      const enemyTotal = enRes.status === "fulfilled" ? enRes.value.length : null;
      const enemyCustom =
        enRes.status === "fulfilled" ? enRes.value.filter((e) => e.is_custom).length : null;
      let autochessPhase: HomeStats["autochessPhase"] = "idle";
      if (acRes.status === "fulfilled") {
        if (acRes.value.running) autochessPhase = "running";
        else if (acRes.value.phase === "lobby") autochessPhase = "lobby";
        else if (acRes.value.phase === "remote_lobby") autochessPhase = "remote_lobby";
      }
      let cooperatePhase: HomeStats["cooperatePhase"] = "idle";
      if (coopRes.status === "fulfilled") {
        if (coopRes.value.running) cooperatePhase = "running";
        else if (coopRes.value.phase === "lobby") cooperatePhase = "lobby";
        else if (coopRes.value.phase === "remote_lobby") cooperatePhase = "remote_lobby";
      }

      setStats({
        projects,
        projectTotal: allProjects.length,
        wikiCount,
        opTotal,
        opCustom,
        enemyTotal,
        enemyCustom,
        autochessPhase,
        cooperatePhase,
      });
    });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="flex-1 overflow-y-auto bg-[#0b0f18] text-slate-200 px-6 py-8 select-text">
      <div className="max-w-5xl mx-auto space-y-7">
        {/* Compact Header */}
        <div className="flex flex-wrap items-end justify-between gap-4 pb-5 border-b border-[#1d283b]">
          <div className="space-y-1.5">
            <div className="flex items-center gap-3">
              <img
                src={ICON_URL}
                alt="ArkStudio"
                className="w-10 h-10 rounded-lg shadow-md shrink-0"
              />
              <div className="space-y-0.5">
                <h1 className="text-xl font-semibold tracking-tight text-slate-100">ArkStudio</h1>
                <p className="text-xs text-slate-400">
                  地图编辑、特殊玩法、干员蓝图与机制资料。
                </p>
              </div>
            </div>
          </div>

          {!setupReady && (
            <button
              type="button"
              onClick={() => navigate("setup")}
              className="h-9 px-3.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
            >
              <Wrench className="w-3.5 h-3.5" />
              <span>先完成客户端与运行环境配置</span>
            </button>
          )}
        </div>

        {/* 4 Core Module Cards */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {/* 1. Map Workshop */}
          <div className="group rounded-xl bg-[#111826] border border-[#223149] hover:border-sky-500/50 p-5 flex flex-col justify-between gap-4 transition-colors">
            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <div className="w-9 h-9 rounded-lg bg-sky-500/15 border border-sky-500/30 flex items-center justify-center text-sky-400">
                    <MapIcon className="w-4.5 h-4.5" />
                  </div>
                  <div>
                    <h2 className="text-sm font-semibold text-slate-100">地图工坊</h2>
                    <div className="text-[11px] text-slate-400">
                      {stats.projectTotal > 0 ? `${stats.projectTotal} 个本地项目` : "自定义关卡编辑器"}
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-1 bg-[#0b101a] border border-[#23324b] rounded-md p-0.5 text-[11px]">
                  <button
                    type="button"
                    onClick={() => setSkin("classic")}
                    className={`px-2 py-0.5 rounded cursor-pointer ${
                      skin === "classic" ? "bg-sky-600 text-white" : "text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    经典版
                  </button>
                  <button
                    type="button"
                    onClick={() => setSkin("tactical")}
                    className={`px-2 py-0.5 rounded cursor-pointer ${
                      skin === "tactical" ? "bg-sky-600 text-white" : "text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    新版界面
                  </button>
                </div>
              </div>
              <p className="text-xs text-slate-400 leading-relaxed">
                编辑关卡地形、装置、波次与词条，支持导入官方关卡、3D 预览与试玩。
              </p>
            </div>
            <div className="flex items-center justify-between pt-2 border-t border-[#1c283d]">
              <span className="text-[11px] text-slate-500">
                界面：{skin === "tactical" ? "新版" : "经典"}
              </span>
              <button
                type="button"
                onClick={() => navigate("map")}
                className="h-8 px-3.5 rounded-md bg-sky-600 hover:bg-sky-500 text-white text-xs font-medium flex items-center gap-1.5 cursor-pointer"
              >
                <span>进入地图工坊</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          {/* 2. Special Game Modes */}
          <div className="group rounded-xl bg-[#111826] border border-[#223149] hover:border-amber-500/50 p-5 flex flex-col justify-between gap-4 transition-colors">
            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <div className="w-9 h-9 rounded-lg bg-amber-500/15 border border-amber-500/30 flex items-center justify-center text-amber-400">
                    <Crown className="w-4.5 h-4.5" />
                  </div>
                  <div>
                    <h2 className="text-sm font-semibold text-slate-100">特殊玩法</h2>
                    <div className="text-[11px] text-slate-400">卫戍协议 · 双人协作 · 集成战略</div>
                  </div>
                </div>
                <div className="flex flex-wrap items-center justify-end gap-1.5">
                  {stats.autochessPhase === "running" && (
                    <span className="px-2 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-500/40 text-emerald-300 text-[11px] flex items-center gap-1">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                      卫戍运行中
                    </span>
                  )}
                  {stats.autochessPhase === "lobby" && (
                    <span className="px-2 py-0.5 rounded-full bg-sky-500/15 border border-sky-500/40 text-sky-300 text-[11px] flex items-center gap-1">
                      <span className="w-1.5 h-1.5 rounded-full bg-sky-400 animate-pulse" />
                      卫戍房间等待中
                    </span>
                  )}
                  {stats.autochessPhase === "remote_lobby" && (
                    <span className="px-2 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-500/40 text-emerald-300 text-[11px] flex items-center gap-1">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                      卫戍等待开局
                    </span>
                  )}
                  {stats.cooperatePhase === "running" && (
                    <span className="px-2 py-0.5 rounded-full bg-cyan-500/15 border border-cyan-500/40 text-cyan-200 text-[11px] flex items-center gap-1">
                      <span className="w-1.5 h-1.5 rounded-full bg-cyan-400 animate-pulse" />
                      协作运行中
                    </span>
                  )}
                  {stats.cooperatePhase === "lobby" && (
                    <span className="px-2 py-0.5 rounded-full bg-cyan-500/15 border border-cyan-500/40 text-cyan-200 text-[11px] flex items-center gap-1">
                      <span className="w-1.5 h-1.5 rounded-full bg-cyan-400 animate-pulse" />
                      协作房间等待中
                    </span>
                  )}
                  {stats.cooperatePhase === "remote_lobby" && (
                    <span className="px-2 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-500/40 text-emerald-300 text-[11px] flex items-center gap-1">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                      协作等待开局
                    </span>
                  )}
                </div>
              </div>
              <p className="text-xs text-slate-400 leading-relaxed">
                游玩《卫戍协议·规程》与双人协作联机对局，支持官方/自定义地图、扩展包与自定义规则。
              </p>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[#1c283d]">
              <button
                type="button"
                onClick={() => navigate("modes", "roguelike")}
                className="text-[11px] text-slate-400 hover:text-slate-200 flex items-center gap-1 cursor-pointer"
              >
                <Sparkles className="w-3 h-3 text-purple-400" />
                <span>集成战略（规划中）</span>
              </button>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => navigate("modes", "cooperate")}
                  className="h-8 px-3 rounded-md bg-cyan-500/20 hover:bg-cyan-500/30 border border-cyan-400/50 text-cyan-200 text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                >
                  <Users className="w-3.5 h-3.5" />
                  <span>双人协作</span>
                </button>
                <button
                  type="button"
                  onClick={() => navigate("modes", "autochess")}
                  className="h-8 px-3.5 rounded-md bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                >
                  <span>卫戍协议</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          </div>

          {/* 3. Operators & Enemies */}
          <div className="group rounded-xl bg-[#111826] border border-[#223149] hover:border-emerald-500/50 p-5 flex flex-col justify-between gap-4 transition-colors">
            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <div className="w-9 h-9 rounded-lg bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
                    <Users className="w-4.5 h-4.5" />
                  </div>
                  <div>
                    <h2 className="text-sm font-semibold text-slate-100">干员与敌人</h2>
                    <div className="text-[11px] text-slate-400">
                      {stats.opTotal !== null && stats.enemyTotal !== null
                        ? `单位节点蓝图 · ${stats.opTotal} 干员${
                            stats.opCustom && stats.opCustom > 0 ? `（+${stats.opCustom}自定义）` : ""
                          } · ${stats.enemyTotal} 敌人${
                            stats.enemyCustom && stats.enemyCustom > 0 ? `（+${stats.enemyCustom}自定义）` : ""
                          }`
                        : "单位蓝图查看器与本地图鉴"}
                    </div>
                  </div>
                </div>
              </div>
              <p className="text-xs text-slate-400 leading-relaxed">
                查看干员与领袖的技能、天赋、模组与 Buff 节点蓝图，以及本地干员与敌人图鉴。
              </p>
            </div>
            <div className="flex items-center justify-between pt-2 border-t border-[#1c283d]">
              <button
                type="button"
                onClick={() => navigate("roster", "catalog")}
                className="text-[11px] text-slate-400 hover:text-slate-200 cursor-pointer"
              >
                本地图鉴与自定义清单
              </button>
              <button
                type="button"
                onClick={() => navigate("roster", "blueprint")}
                className="h-8 px-3.5 rounded-md bg-[#192539] hover:bg-[#22334d] border border-[#2c4060] text-slate-100 text-xs font-medium flex items-center gap-1.5 cursor-pointer"
              >
                <span>打开单位蓝图</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          {/* 4. Mechanics Wiki */}
          <div className="group rounded-xl bg-[#111826] border border-[#223149] hover:border-purple-500/50 p-5 flex flex-col justify-between gap-4 transition-colors">
            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <div className="w-9 h-9 rounded-lg bg-purple-500/15 border border-purple-500/30 flex items-center justify-center text-purple-400">
                    <BookOpen className="w-4.5 h-4.5" />
                  </div>
                  <div>
                    <h2 className="text-sm font-semibold text-slate-100">机制 Wiki</h2>
                    <div className="text-[11px] text-slate-400">
                      {stats.wikiCount !== null ? `已收录 ${stats.wikiCount} 篇机制文档` : "战斗引擎与机制文档库"}
                    </div>
                  </div>
                </div>
              </div>
              <p className="text-xs text-slate-400 leading-relaxed">
                浏览和搜索战斗机制文档：伤害结算、索敌、阻挡、Buff 与特殊玩法规则。
              </p>
            </div>
            <div className="flex items-center justify-end pt-2 border-t border-[#1c283d]">
              <button
                type="button"
                onClick={() => navigate("wiki")}
                className="h-8 px-3.5 rounded-md bg-[#192539] hover:bg-[#22334d] border border-[#2c4060] text-slate-100 text-xs font-medium flex items-center gap-1.5 cursor-pointer"
              >
                <span>查阅机制文档</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </div>

        {/* Recent Map Projects */}
        {stats.projects.length > 0 && (
          <section className="space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-300">
                <FolderOpen className="w-3.5 h-3.5 text-sky-400" />
                <span>最近地图项目</span>
              </div>
              <button
                type="button"
                onClick={() => navigate("map")}
                className="text-[11px] text-sky-400 hover:underline cursor-pointer"
              >
                进入工坊查看全部
              </button>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
              {stats.projects.map((p) => (
                <button
                  key={p.name}
                  type="button"
                  onClick={() => openMapProject(p.name)}
                  className="text-left p-3 rounded-lg bg-[#101724] hover:bg-[#162033] border border-[#202d43] hover:border-sky-500/45 transition-colors cursor-pointer space-y-1"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-slate-100 truncate">{p.name}</span>
                    <span className="text-[10px] font-mono text-slate-400 shrink-0">
                      {p.width}×{p.height}
                    </span>
                  </div>
                  {(p.theme_name || p.mtime) && (
                    <div className="text-[11px] text-slate-500 flex items-center justify-between gap-2">
                      <span className="truncate">{p.theme_name || ""}</span>
                      {p.mtime ? (
                        <span className="shrink-0">{new Date(p.mtime * 1000).toLocaleDateString()}</span>
                      ) : null}
                    </div>
                  )}
                </button>
              ))}
            </div>
          </section>
        )}
      </div>
    </div>
  );
};
