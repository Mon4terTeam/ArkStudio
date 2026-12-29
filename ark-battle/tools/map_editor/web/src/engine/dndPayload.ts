import type { ActionSelectionRef } from "../store/workspaceStore";

export type EditorDragPayload =
  | { kind: "enemy"; enemyId: string }
  | { kind: "action"; ref: ActionSelectionRef };

let activeDrag: EditorDragPayload | null = null;

export function setActiveDrag(payload: EditorDragPayload | null): void {
  activeDrag = payload;
}

export function getActiveDrag(): EditorDragPayload | null {
  return activeDrag;
}
