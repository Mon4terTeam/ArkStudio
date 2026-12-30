import "@fontsource/barlow-semi-condensed/400.css";
import "@fontsource/barlow-semi-condensed/500.css";
import "@fontsource/barlow-semi-condensed/600.css";
import { useEffect, useRef } from "react";
import { useCatalogStore } from "../../store/catalogStore";
import { useProjectStore } from "../../store/projectStore";
import { useSessionStore } from "../../store/sessionStore";
import { useWorkspaceStore } from "../../store/workspaceStore";
import { BoardView } from "./BoardView";
import { ContractBoard, RiskBar } from "./ContractBoard";
import { Dialogs } from "./Dialogs";
import { Inspector } from "./Inspector";
import { Library, TOOLS, ToolRail } from "./Library";
import { Timeline } from "./Timeline";
import { LAYERS, TopBar } from "./TopBar";
import { carryIcon } from "./carry";
import { picksCells } from "./model";
import "./styles.css";
import { finishRoute, redo, removeSelected, save, select, setLayer, setTool, startDraw, togglePlay, undo, useStore } from "./store";

function useShortcuts() {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const state = useStore.getState();
      if (useWorkspaceStore.getState().modal) return;
      const target = event.target as HTMLElement;
      const typing = target.matches("input:not([type=checkbox]):not([type=range]), select, textarea");
      const key = event.key.toLowerCase();
      if (event.metaKey || event.ctrlKey) {
        if (key === "s") void save();
        else if (key === "o") useStore.setState({ dialog: "open" });
        else if (key === "z" && !typing) (event.shiftKey ? redo : undo)();
        else if (key === "y" && !typing) redo();
        else return;
        event.preventDefault();
        return;
      }
      if (typing || state.dialog || state.pending || event.altKey) return;
      const layer = LAYERS[Number(key) - 1];
      const tool = TOOLS[state.layer].find((item) => item.key.toLowerCase() === key);
      if (layer) setLayer(layer.id);
      else if (tool) tool.id === "route" ? startDraw(state.picking ?? (state.selection?.kind === "action" ? state.selection.ref : null)) : setTool(tool.id);
      else if (key === "t") useStore.setState({ attributes: !state.attributes });
      else if (key === "0") useStore.setState({ fitTick: state.fitTick + 1 });
      else if (key === "?") useStore.setState({ dialog: "keys" });
      else if (key === "enter" && state.tool === "route") finishRoute();
      else if (key === "backspace" && state.tool === "route") useStore.setState({ draft: state.draft?.slice(0, -1) ?? null });
      else if (key === "delete" || key === "backspace") removeSelected();
      else if (key === "escape") {
        if (state.picking) useStore.setState({ picking: null });
        else if (state.tool === "route") useStore.setState({ tool: "select", draft: null, bind: null });
        else if (!picksCells(state.tool)) setTool("select");
        else if (state.stop !== null) useStore.setState({ stop: null });
        else select(null);
      } else if (key === " " && !event.repeat && state.layer !== "affix" && !target.matches("button, [type=checkbox]")) togglePlay();
      else return;
      event.preventDefault();
    };
    const onLeave = (event: BeforeUnloadEvent) => {
      if (useStore.getState().dirty) event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("beforeunload", onLeave);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("beforeunload", onLeave);
    };
  }, []);
}

function Empty() {
  const error = useCatalogStore((state) => state.catalogError);
  return (
    <div className="blank">
      <h1>地图没有载入</h1>
      <p>{error ?? "没有连上编辑器服务，确认它还在运行后重试。"}</p>
      <button type="button" className="btn primary" onClick={() => void useSessionStore.getState().bootstrap()}>重新载入</button>
    </div>
  );
}

/** 拖动分割线调整地图和合约板各占多少。 */
function Splitter() {
  const share = useStore((state) => state.boardShare);
  const bar = useRef<HTMLDivElement>(null);
  const set = (value: number) => useStore.setState({ boardShare: Math.min(0.85, Math.max(0.2, value)) });
  return (
    <div
      ref={bar} className="splitter" role="separator" tabIndex={0} aria-orientation="horizontal" aria-label="调整地图和合约板的高度" aria-valuenow={Math.round(share * 100)} title="上下拖动，调整地图和合约板的高度"
      onPointerDown={(event) => event.currentTarget.setPointerCapture(event.pointerId)}
      onPointerMove={(event) => {
        if (!(event.buttons & 1)) return;
        const stage = bar.current!.previousElementSibling!.getBoundingClientRect();
        const board = bar.current!.nextElementSibling!.getBoundingClientRect();
        set((event.clientY - stage.top) / (board.bottom - stage.top));
      }}
      onKeyDown={(event) => {
        if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
        event.preventDefault();
        set(share + (event.key === "ArrowUp" ? -0.05 : 0.05));
      }}
    />
  );
}

function Workspace() {
  const carry = useStore((state) => state.carry);
  const mapName = useStore((state) => state.project.name);
  const contracts = useStore((state) => state.layer === "affix");
  const share = useStore((state) => state.boardShare);
  useShortcuts();
  return (
    <div className="app">
      <TopBar />
      <div className="workspace">
        <ToolRail />
        <Library />
        <div className="center" data-contracts={contracts || undefined} style={{ "--map": `${share}fr`, "--board": `${1 - share}fr` } as React.CSSProperties}>
          <BoardView />
          {contracts && <Splitter />}
          {contracts && <ContractBoard key={mapName} />}
          {contracts ? <RiskBar /> : <Timeline />}
        </div>
        <Inspector />
      </div>
      <Dialogs />
      {carry && <img className="carry" src={carryIcon() ?? undefined} alt="" style={{ left: carry.x, top: carry.y }} />}
    </div>
  );
}

export default function TacticalSkin() {
  const dark = useStore((state) => state.dark);
  const ready = useStore((state) => Boolean(state.project));
  const loaded = useProjectStore((state) => Boolean(state.project));
  const toast = useSessionStore((state) => state.toast);
  return (
    <div className="tac" data-theme={dark ? "dark" : "light"}>
      {ready && loaded ? <Workspace /> : <Empty />}
      <div className="toast" role="status" data-show={Boolean(toast) || undefined} data-tone={toast?.tone}>{toast?.text}</div>
    </div>
  );
}
