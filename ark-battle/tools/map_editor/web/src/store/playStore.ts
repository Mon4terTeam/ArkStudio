import { create } from "zustand";
import type { OperatorCatalogEntry, SquadSlot } from "../types/squad";

export const MAX_SQUAD_SLOTS = 12;

export function eliteCapsForOperator(entry: {
  rarity: number;
  max_evolve?: number;
  max_level?: number;
  elite_caps?: number[];
}): number[] {
  if (Array.isArray(entry.elite_caps) && entry.elite_caps.length > 0) {
    return entry.elite_caps;
  }
  const rarity = Math.max(1, Math.min(6, Number(entry.rarity) || 6));
  let base: number[];
  if (rarity >= 6) base = [50, 80, 90];
  else if (rarity === 5) base = [50, 70, 80];
  else if (rarity === 4) base = [45, 60, 70];
  else if (rarity === 3) base = [40, 55];
  else base = [30];

  const maxEv =
    entry.max_evolve != null ? Math.max(0, Math.min(2, entry.max_evolve)) : base.length - 1;
  const trimmed = base.slice(0, maxEv + 1);
  while (trimmed.length <= maxEv) {
    trimmed.push(trimmed[trimmed.length - 1] ?? 50);
  }
  if (entry.max_level != null && entry.max_level > 0) {
    trimmed[trimmed.length - 1] = entry.max_level;
  }
  return trimmed;
}

export function maxLevelForSlot(slot: SquadSlot, evolve: number): number {
  const caps = eliteCapsForOperator(slot);
  const clampedEv = Math.max(0, Math.min(caps.length - 1, evolve));
  return caps[clampedEv] ?? slot.max_level ?? 90;
}

export function defaultSkillSlotForEntry(entry: OperatorCatalogEntry): number {
  if (entry.is_custom && entry.default_skill_slot) {
    return Math.max(1, Math.min(3, entry.default_skill_slot));
  }
  if (entry.skills.length > 0) {
    return entry.skills[entry.skills.length - 1].slot;
  }
  return 1;
}

export function entryToSquadSlot(entry: OperatorCatalogEntry): SquadSlot {
  const caps = eliteCapsForOperator(entry);
  const maxEvolve = caps.length - 1;
  const maxLevel = caps[maxEvolve] ?? entry.max_level ?? 90;
  const maxPotential = Math.max(1, Math.min(6, Number(entry.max_potential ?? 6)));
  return {
    id: entry.id,
    name: entry.name,
    profession: entry.profession,
    profession_cn: entry.profession_cn,
    rarity: entry.rarity,
    max_evolve: maxEvolve,
    max_level: maxLevel,
    max_potential: maxPotential,
    elite_caps: caps,
    evolve: maxEvolve,
    level: maxLevel,
    potential: 1,
    favor_percent: 100,
    skill_slot: defaultSkillSlotForEntry(entry),
    skill_level: maxEvolve >= 2 ? 10 : 7,
    skills: entry.skills || [],
    module_id: null,
    module_level: 3,
    modules: entry.modules || [],
    battle_masters: {},
    available_battle_masters: entry.battle_masters || [],
    sp_target_id: entry.sp_target_id ?? null,
    icon_url: entry.icon_url ?? null,
    is_custom: entry.is_custom,
    manifest_path: entry.manifest_path,
    source_manifest_name: entry.source_manifest_name,
  };
}

export interface PlayPrepState {
  difficulty: "NORMAL" | "FOUR_STAR";
  squadSlots: (SquadSlot | null)[];
  selectedSlotIndex: number | null;
  selectedPackIds: string[];
  concurrentEpScope: "enemies" | "all";

  setDifficulty: (diff: "NORMAL" | "FOUR_STAR") => void;
  setSelectedSlotIndex: (idx: number | null) => void;
  togglePackId: (packId: string) => void;
  setConcurrentEpScope: (scope: "enemies" | "all") => void;

  assignOperatorToSlot: (
    entry: OperatorCatalogEntry,
    preferredSlotIndex: number | null
  ) => { status: "added" | "replaced" | "swapped" | "removed" | "full"; slotIndex: number | null };
  removeSlotAt: (index: number) => void;
  clearSquad: () => void;
  updateSlotAt: (index: number, patch: Partial<SquadSlot>) => void;
}

function emptySlots(): (SquadSlot | null)[] {
  return Array.from({ length: MAX_SQUAD_SLOTS }, () => null);
}

export const usePlayStore = create<PlayPrepState>((set, get) => ({
  difficulty: "NORMAL",
  squadSlots: emptySlots(),
  selectedSlotIndex: null,
  selectedPackIds: [],
  concurrentEpScope: "enemies",

  setDifficulty: (difficulty) => set({ difficulty }),
  setSelectedSlotIndex: (idx) => set({ selectedSlotIndex: idx }),
  togglePackId: (packId) =>
    set((state) => ({
      selectedPackIds: state.selectedPackIds.includes(packId)
        ? state.selectedPackIds.filter((id) => id !== packId)
        : [...state.selectedPackIds, packId],
    })),
  setConcurrentEpScope: (concurrentEpScope) => set({ concurrentEpScope }),

  assignOperatorToSlot: (entry, preferredSlotIndex) => {
    const slots = [...get().squadSlots];
    const existingIdx = slots.findIndex((s) => s !== null && s.id === entry.id);

    // Clicking an operator already in squad:
    if (existingIdx >= 0) {
      const existing = slots[existingIdx]!;
      // If clicking a different manifest variant of the same custom operator ID, swap in-place
      if (entry.is_custom && existing.manifest_path !== entry.manifest_path) {
        slots[existingIdx] = entryToSquadSlot(entry);
        set({ squadSlots: slots, selectedSlotIndex: existingIdx });
        return { status: "replaced", slotIndex: existingIdx };
      }
      // If replacing a different slot, swap their positions cleanly
      if (
        preferredSlotIndex !== null &&
        preferredSlotIndex >= 0 &&
        preferredSlotIndex < MAX_SQUAD_SLOTS &&
        preferredSlotIndex !== existingIdx
      ) {
        const other = slots[preferredSlotIndex];
        slots[preferredSlotIndex] = existing;
        slots[existingIdx] = other;
        set({ squadSlots: slots, selectedSlotIndex: preferredSlotIndex });
        return { status: "swapped", slotIndex: preferredSlotIndex };
      }
      // Otherwise toggle off (remove)
      slots[existingIdx] = null;
      const nextSel =
        get().selectedSlotIndex === existingIdx
          ? slots.findIndex((s) => s !== null)
          : get().selectedSlotIndex;
      set({
        squadSlots: slots,
        selectedSlotIndex: nextSel !== null && nextSel >= 0 ? nextSel : null,
      });
      return { status: "removed", slotIndex: existingIdx };
    }

    let targetIdx =
      preferredSlotIndex !== null &&
      preferredSlotIndex >= 0 &&
      preferredSlotIndex < MAX_SQUAD_SLOTS
        ? preferredSlotIndex
        : slots.findIndex((s) => s === null);

    if (targetIdx < 0) {
      return { status: "full", slotIndex: null };
    }

    const wasFilled = slots[targetIdx] !== null;
    slots[targetIdx] = entryToSquadSlot(entry);
    set({ squadSlots: slots, selectedSlotIndex: targetIdx });
    return { status: wasFilled ? "replaced" : "added", slotIndex: targetIdx };
  },

  removeSlotAt: (index) => {
    if (index < 0 || index >= MAX_SQUAD_SLOTS) return;
    const slots = [...get().squadSlots];
    if (!slots[index]) return;
    slots[index] = null;
    const curSel = get().selectedSlotIndex;
    let nextSel = curSel;
    if (curSel === index) {
      const firstFilled = slots.findIndex((s) => s !== null);
      nextSel = firstFilled >= 0 ? firstFilled : null;
    }
    set({ squadSlots: slots, selectedSlotIndex: nextSel });
  },

  clearSquad: () => set({ squadSlots: emptySlots(), selectedSlotIndex: null }),

  updateSlotAt: (index, patch) => {
    const slots = [...get().squadSlots];
    const cur = slots[index];
    if (!cur) return;
    const next: SquadSlot = { ...cur, ...patch };
    const caps = eliteCapsForOperator(next);
    next.evolve = Math.max(0, Math.min(caps.length - 1, next.evolve));
    const cap = caps[next.evolve] ?? next.max_level;
    next.level = Math.max(1, Math.min(cap, Math.round(next.level || 1)));
    const maxSkillLv = next.evolve >= 2 || next.is_custom ? 10 : 7;
    next.skill_level = Math.max(1, Math.min(maxSkillLv, Math.round(next.skill_level || 7)));
    const maxPot = Math.max(1, Math.min(6, next.max_potential || 6));
    next.potential = Math.max(1, Math.min(maxPot, Math.round(next.potential || 1)));
    next.favor_percent = Math.max(0, Math.min(200, Math.round(next.favor_percent ?? 100)));
    const modObj = next.module_id
      ? (next.modules || []).find((m) => m.id === next.module_id) || null
      : null;
    const maxModLv = Math.max(1, Math.min(3, modObj?.max_level ?? 3));
    next.module_level = Math.max(1, Math.min(maxModLv, Math.round(next.module_level || 3)));
    slots[index] = next;
    set({ squadSlots: slots });
  },
}));
