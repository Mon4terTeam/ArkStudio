import React from "react";
import {
  BookOpen,
  Crown,
  Home,
  Map as MapIcon,
  Users,
  Wrench,
} from "lucide-react";
import { usePlatformRouter, type PlatformSection } from "./router";

const ICON_URL = `${import.meta.env.BASE_URL}arkstudio-icon.png`;

interface PlatformHeaderProps {
  setupReady: boolean;
}

const NAV_ITEMS: { id: PlatformSection; sub?: string; label: string; icon: React.ReactNode }[] = [
  { id: "home", label: "主页", icon: <Home className="w-3.5 h-3.5" /> },
  { id: "map", label: "地图工坊", icon: <MapIcon className="w-3.5 h-3.5" /> },
  { id: "modes", sub: "autochess", label: "特殊玩法", icon: <Crown className="w-3.5 h-3.5" /> },
  { id: "roster", label: "干员与敌人", icon: <Users className="w-3.5 h-3.5" /> },
  { id: "wiki", label: "机制 Wiki", icon: <BookOpen className="w-3.5 h-3.5" /> },
];

export const PlatformHeader: React.FC<PlatformHeaderProps> = ({ setupReady }) => {
  const section = usePlatformRouter((s) => s.section);
  const navigate = usePlatformRouter((s) => s.navigate);

  return (
    <header className="h-12 shrink-0 bg-[#0e1420] border-b border-[#1f2c40] px-4 flex items-center justify-between gap-4 z-30">
      {/* Brand */}
      <button
        type="button"
        onClick={() => navigate("home")}
        className="flex items-center gap-2 text-slate-100 hover:text-white cursor-pointer shrink-0"
      >
        <img
          src={ICON_URL}
          alt="ArkStudio"
          className="w-7 h-7 rounded-md shadow-sm shrink-0"
        />
        <span className="font-semibold text-sm tracking-tight">ArkStudio</span>
      </button>

      {/* Primary navigation */}
      <nav className="flex items-center gap-1 bg-[#090d16] border border-[#1d283b] rounded-lg p-0.5 overflow-x-auto">
        {NAV_ITEMS.map((item) => {
          const active = section === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => navigate(item.id, item.sub)}
              className={`h-8 px-3 rounded-md text-xs font-medium flex items-center gap-1.5 whitespace-nowrap transition-colors cursor-pointer ${
                active
                  ? "bg-[#1c293f] text-slate-100 border border-sky-500/35 shadow-sm"
                  : "text-slate-400 hover:text-slate-200 hover:bg-[#131b2b]"
              }`}
            >
              <span className={active ? "text-sky-400" : "text-slate-500"}>{item.icon}</span>
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>

      {/* Setup / Environment status */}
      <button
        type="button"
        onClick={() => navigate("setup")}
        className={`h-8 px-2.5 rounded-md border text-xs font-medium flex items-center gap-1.5 shrink-0 cursor-pointer transition-colors ${
          section === "setup"
            ? "bg-sky-600 border-sky-500 text-white"
            : setupReady
              ? "bg-[#131c2c] hover:bg-[#1b273c] border-[#26354d] text-slate-300"
              : "bg-amber-500/15 hover:bg-amber-500/25 border-amber-500/45 text-amber-200"
        }`}
      >
        <span
          className={`w-1.5 h-1.5 rounded-full ${
            setupReady ? "bg-emerald-400" : "bg-amber-400 animate-pulse"
          }`}
        />
        <Wrench className="w-3.5 h-3.5" />
        <span className="hidden md:inline">{setupReady ? "环境配置" : "待配置环境"}</span>
      </button>
    </header>
  );
};
