import React from "react";
import { useWorkspaceStore } from "../store/workspaceStore";
import { Layer1Panel } from "./Layer1Panel";
import { Layer2Panel } from "./Layer2Panel";
import { Layer3Panel } from "./Layer3Panel";
import { Layer4Panel } from "./Layer4Panel";

export const LeftSidebar: React.FC = () => {
  const activeLayer = useWorkspaceStore((s) => s.activeLayer);
  const leftCollapsed = useWorkspaceStore((s) => s.leftCollapsed);

  if (leftCollapsed) return null;

  return (
    <aside className="w-[296px] shrink-0 bg-[#111722] border-r border-[#243044] flex flex-col h-full overflow-hidden">
      {activeLayer === 1 && <Layer1Panel />}
      {activeLayer === 2 && <Layer2Panel />}
      {activeLayer === 3 && <Layer3Panel />}
      {activeLayer === 4 && <Layer4Panel />}
    </aside>
  );
};
