import { create } from "zustand";
import type { CooperateSquadEntry } from "../api/client";

export interface CooperateEditorHandoff {
  stageSource: "editor";
  projectName: string;
  challenge: boolean;
  squad: CooperateSquadEntry[];
  packIds: string[];
  epRules?: Record<string, unknown> | null;
  createdAt: number;
}

interface CooperateHandoffState {
  pending: CooperateEditorHandoff | null;
  setHandoff: (handoff: Omit<CooperateEditorHandoff, "createdAt">) => void;
  consumeHandoff: () => CooperateEditorHandoff | null;
  clearHandoff: () => void;
}

export const useCooperateHandoffStore = create<CooperateHandoffState>((set, get) => ({
  pending: null,
  setHandoff: (handoff) =>
    set({
      pending: {
        ...handoff,
        createdAt: Date.now(),
      },
    }),
  consumeHandoff: () => {
    const cur = get().pending;
    if (cur) set({ pending: null });
    return cur;
  },
  clearHandoff: () => set({ pending: null }),
}));
