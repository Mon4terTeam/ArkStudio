import { create } from "zustand";

export type PlatformSection = "home" | "map" | "modes" | "roster" | "wiki" | "setup";
export type ModeSubPage = "autochess" | "cooperate" | "roguelike";

export interface RouteTarget {
  section: PlatformSection;
  sub?: string;
}

function parseHashRoute(hash: string): RouteTarget {
  const clean = (hash || "").replace(/^#\/?/, "").trim();
  if (!clean) return { section: "home" };
  const [rawHead, ...rest] = clean.split("/");
  const head = rawHead.toLowerCase();
  const tail = rest.length > 0 ? decodeURIComponent(rest.join("/")) : undefined;

  if (head === "map" || head === "editor") return { section: "map", sub: tail };
  if (head === "modes" || head === "mode") {
    const sub = tail?.toLowerCase();
    if (sub === "cooperate" || sub === "coop") return { section: "modes", sub: "cooperate" };
    if (sub === "roguelike" || sub === "rogue") return { section: "modes", sub: "roguelike" };
    return { section: "modes", sub: "autochess" };
  }
  if (head === "autochess") return { section: "modes", sub: "autochess" };
  if (head === "cooperate" || head === "coop") return { section: "modes", sub: "cooperate" };
  if (head === "roguelike" || head === "rogue") return { section: "modes", sub: "roguelike" };
  if (head === "roster" || head === "units") return { section: "roster", sub: tail };
  if (head === "wiki" || head === "docs") return { section: "wiki", sub: tail };
  if (head === "setup") return { section: "setup" };
  return { section: "home" };
}

function formatHashRoute(section: PlatformSection, sub?: string): string {
  if (section === "home") return "#/";
  if (!sub) return `#/${section}`;
  const encodedSub = sub
    .split("/")
    .map((seg) => encodeURIComponent(seg))
    .join("/");
  return `#/${section}/${encodedSub}`;
}

function stripSetupQueryParam(targetHash?: string): void {
  const url = new URL(window.location.href);
  if (!url.searchParams.has("setup")) return;
  url.searchParams.delete("setup");
  if (targetHash !== undefined) {
    url.hash = targetHash;
  }
  window.history.replaceState(null, "", url.pathname + url.search + url.hash);
}

function resolveInitialRoute(): RouteTarget {
  const params = new URLSearchParams(window.location.search);
  const hasHash = Boolean(
    window.location.hash && window.location.hash !== "#" && window.location.hash !== "#/"
  );
  const hadSetup = params.get("setup") === "1";
  if (hasHash) {
    if (hadSetup) stripSetupQueryParam();
    return parseHashRoute(window.location.hash);
  }
  if (hadSetup) {
    stripSetupQueryParam("#/setup");
    return { section: "setup" };
  }
  // Preserve direct ?skin=tactical / ?skin=classic entry into the Map Editor
  if (params.has("skin")) {
    return { section: "map" };
  }
  return { section: "home" };
}

interface PlatformRouterState {
  section: PlatformSection;
  sub: string | undefined;
  pendingProjectName: string | null;
  pendingImportStageId: string | null;
  navigate: (section: PlatformSection, sub?: string) => void;
  openMapProject: (projectName: string) => void;
  importOfficialStageInMap: (stageId: string) => void;
  clearPendingProject: () => void;
  clearPendingImportStage: () => void;
  syncFromHash: () => void;
}

const initial = resolveInitialRoute();

export const usePlatformRouter = create<PlatformRouterState>((set) => ({
  section: initial.section,
  sub: initial.sub,
  pendingProjectName: null,
  pendingImportStageId: null,
  navigate: (section, sub) => {
    const nextHash = formatHashRoute(section, sub);
    stripSetupQueryParam(nextHash);
    if (window.location.hash !== nextHash) {
      window.location.hash = nextHash;
    }
    set({ section, sub });
  },
  openMapProject: (projectName) => {
    const nextHash = formatHashRoute("map");
    stripSetupQueryParam(nextHash);
    if (window.location.hash !== nextHash) {
      window.location.hash = nextHash;
    }
    set({ section: "map", sub: undefined, pendingProjectName: projectName, pendingImportStageId: null });
  },
  importOfficialStageInMap: (stageId) => {
    const nextHash = formatHashRoute("map");
    stripSetupQueryParam(nextHash);
    if (window.location.hash !== nextHash) {
      window.location.hash = nextHash;
    }
    set({ section: "map", sub: undefined, pendingImportStageId: stageId, pendingProjectName: null });
  },
  clearPendingProject: () => set({ pendingProjectName: null }),
  clearPendingImportStage: () => set({ pendingImportStageId: null }),
  syncFromHash: () => {
    const parsed = parseHashRoute(window.location.hash);
    set({ section: parsed.section, sub: parsed.sub });
  },
}));
