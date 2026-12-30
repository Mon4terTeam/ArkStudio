import { useRef, type PointerEvent } from "react";
import { enemyOf, sameRef, type ActionRef } from "./model";
import { planOf, spansOf } from "./sim";
import { addAction, moveAction, useStore } from "./store";

export interface Drop {
  g: number;
  f: number;
  time?: number;
  at?: number;
}

export function rhythmTime(track: HTMLElement, clientX: number): number {
  const { project, scope } = useStore.getState();
  const { total } = planOf(project, scope);
  const label = Number(track.dataset.label);
  const box = track.getBoundingClientRect();
  return Math.min(total, Math.max(0, ((clientX - box.left - label) / Math.max(1, box.width - label - 16)) * total));
}

export function dropAt(x: number, y: number): Drop | null {
  const target = document.elementFromPoint(x, y);
  const fragment = target?.closest<HTMLElement>("[data-frag]");
  if (fragment) {
    const [g, f] = fragment.dataset.frag!.split(".").map(Number);
    const cards = [...fragment.querySelectorAll<HTMLElement>("[data-act]")];
    const below = cards.findIndex((card) => { const box = card.getBoundingClientRect(); return y < box.top + box.height / 2; });
    return { g, f, at: below < 0 ? cards.length : below };
  }
  const track = target?.closest<HTMLElement>("[data-label]");
  if (!track) return null;
  const { project, scope } = useStore.getState();
  const time = Math.round(rhythmTime(track, x) * 2) / 2;
  const span = spansOf(project, scope).filter((item) => item.start <= time).at(-1) ?? spansOf(project, scope)[0];
  return span ? { g: span.g, f: span.f, time } : null;
}

type Payload = { kind: "enemy"; id: string } | { kind: "action"; ref: ActionRef };

/** 用指针事件统一处理“从图鉴拖敌人”和“在片段之间拖动作”。 */
export function useCarry(payload: Payload, onClick: () => void) {
  const press = useRef<{ x: number; y: number; moved: boolean } | null>(null);
  const finish = (event: PointerEvent) => {
    const { carry, project, scope } = useStore.getState();
    useStore.setState({ carry: null });
    if (!carry || event.type !== "pointerup") return;
    const drop = dropAt(event.clientX, event.clientY);
    if (!drop) return;
    if (carry.kind === "action") moveAction(carry.ref, drop.g, drop.f, drop.at);
    else {
      const start = spansOf(project, scope).find((span) => span.g === drop.g && span.f === drop.f)?.start ?? 0;
      addAction(scope, drop.g, drop.f, 0, carry.id, drop.time === undefined ? 0 : Math.max(0, drop.time - start), drop.at);
    }
  };
  return {
    onPointerDown: (event: PointerEvent) => {
      if (event.button !== 0) return;
      event.currentTarget.setPointerCapture(event.pointerId);
      press.current = { x: event.clientX, y: event.clientY, moved: false };
    },
    onPointerMove: (event: PointerEvent) => {
      const held = press.current;
      if (event.buttons !== 1 || !held) return;
      if (!held.moved && Math.hypot(event.clientX - held.x, event.clientY - held.y) < 6) return;
      held.moved = true;
      useStore.setState({ carry: { ...payload, x: event.clientX, y: event.clientY } });
    },
    onPointerUp: finish,
    onPointerCancel: finish,
    onClick: () => {
      if (!press.current?.moved) onClick();
      press.current = null;
    },
  };
}

export const carryIcon = () => {
  const { carry, project, scope } = useStore.getState();
  if (!carry) return null;
  const key = carry.kind === "enemy" ? carry.id : planOf(project, scope).bars.find((bar) => sameRef(bar.ref, carry.ref))?.action.key;
  return enemyOf(key ?? "")?.icon ?? null;
};
