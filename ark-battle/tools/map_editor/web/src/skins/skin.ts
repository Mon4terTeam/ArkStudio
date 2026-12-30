import { create } from "zustand";
import { useWorkspaceStore } from "../store/workspaceStore";

export type SkinId = "classic" | "tactical";

const STORAGE_KEY = "ark-map-editor-skin";
const isSkin = (value: string | null): value is SkinId => value === "classic" || value === "tactical";

function remember(skin: SkinId): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, skin);
  } catch {
    return;
  }
}

function initialSkin(): SkinId {
  const requested = new URLSearchParams(window.location.search).get("skin");
  if (isSkin(requested)) {
    remember(requested);
    return requested;
  }
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    return isSkin(stored) ? stored : "classic";
  } catch {
    return "classic";
  }
}

interface SkinState {
  skin: SkinId;
  setSkin: (skin: SkinId) => void;
}

export const useSkinStore = create<SkinState>((set) => ({
  skin: initialSkin(),
  setSkin: (skin) => {
    remember(skin);
    const url = new URL(window.location.href);
    if (url.searchParams.has("skin")) {
      url.searchParams.set("skin", skin);
      window.history.replaceState(null, "", url);
    }
    useWorkspaceStore.setState({
      activeTool: "select",
      selection: null,
      routeDrawing: null,
      pickingRouteFor: null,
      popoverStop: null,
      hoveredRoute: null,
      simPlaying: false,
    });
    set({ skin });
  },
}));
