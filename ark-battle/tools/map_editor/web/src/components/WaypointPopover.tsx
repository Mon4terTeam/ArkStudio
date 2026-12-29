import React from "react";
import { Trash2, X } from "lucide-react";
import { gridToCanvasCenter, type ViewportTransform } from "../engine/coords";
import {
  buildVisualStops,
  deleteVisualStopInPlace,
  setVisualStopTypeInPlace,
  setVisualStopWaitInPlace,
} from "../engine/routeStops";
import { useProjectStore } from "../store/projectStore";
import { useWorkspaceStore } from "../store/workspaceStore";
import { CHECKPOINT_TYPE } from "../types/project";

interface WaypointPopoverProps {
  vp: ViewportTransform;
  canvasWidth: number;
  canvasHeight: number;
}

const WAIT_PRESETS = [3, 5, 10, 20];

export const WaypointPopover: React.FC<WaypointPopoverProps> = ({ vp, canvasWidth, canvasHeight }) => {
  const project = useProjectStore((s) => s.project);
  const mutateProject = useProjectStore((s) => s.mutateProject);
  const activeLayer = useWorkspaceStore((s) => s.activeLayer);
  const routeDrawing = useWorkspaceStore((s) => s.routeDrawing);
  const popoverStop = useWorkspaceStore((s) => s.popoverStop);
  const setPopoverStop = useWorkspaceStore((s) => s.setPopoverStop);

  if (!project || activeLayer !== 3 || routeDrawing || !popoverStop) return null;
  const { isExtra, index, stopIdx } = popoverStop;
  const list = isExtra ? project.extra_routes : project.routes;
  const rt = list?.[index];
  if (!rt) return null;

  const { stops } = buildVisualStops(rt);
  const st = stops[stopIdx];
  if (!st) return null;

  const center = gridToCanvasCenter(st.position.row, st.position.col, project.height, vp);
  const left = Math.max(12, Math.min(canvasWidth - 268, center.x + 18));
  const top = Math.max(56, Math.min(canvasHeight - 246, center.y - 34));

  const mutateRt = (fn: (route: NonNullable<typeof rt>) => void) => {
    mutateProject((draft) => {
      const arr = isExtra ? draft.extra_routes : draft.routes;
      const cur = arr?.[index];
      if (cur) fn(cur);
    });
  };

  return (
    <div
      style={{ left, top }}
      onMouseDown={(e) => e.stopPropagation()}
      className="absolute z-30 w-[256px] rounded-xl bg-[#0f1624]/97 backdrop-blur-md border border-sky-400/55 shadow-2xl p-2.5 space-y-2.5 text-xs"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="font-semibold text-sky-200 truncate">
          路点 #{stopIdx + 1}（{isExtra ? `支#${index + 1}` : `主#${index + 1}`}）
        </span>
        <button
          type="button"
          onClick={() => setPopoverStop(null)}
          className="text-slate-400 hover:text-slate-100 cursor-pointer"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      </div>

      {/* Arrival Mode */}
      <div className="grid grid-cols-3 gap-1">
        {(
          [
            { value: CHECKPOINT_TYPE.MOVE, label: "移动" },
            { value: CHECKPOINT_TYPE.PATROL_MOVE, label: "巡逻" },
            { value: CHECKPOINT_TYPE.APPEAR_AT_POS, label: "现身" },
          ] as const
        ).map((opt) => (
          <button
            key={opt.value}
            type="button"
            onClick={() => mutateRt((r) => setVisualStopTypeInPlace(r, stopIdx, opt.value))}
            className={`py-1 rounded border text-[11px] font-medium cursor-pointer transition-colors ${
              st.type === opt.value
                ? "border-sky-400 bg-sky-500/20 text-sky-100"
                : "border-[#233047] bg-[#151e2e] text-slate-400 hover:text-slate-200"
            }`}
          >
            {opt.label}
          </button>
        ))}
      </div>

      {/* Wait Settings */}
      <div className="p-2 rounded-lg bg-[#11192a] border border-[#223047] space-y-2">
        <div className="flex items-center justify-between">
          <span className={`text-[11px] font-medium ${st.waitTime > 0 ? "text-amber-300" : "text-slate-400"}`}>
            在此等待
          </span>
          <label className="flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={st.waitTime > 0}
              onChange={(e) =>
                mutateRt((r) =>
                  setVisualStopWaitInPlace(r, stopIdx, st.waitType || CHECKPOINT_TYPE.WAIT_FOR_SECONDS, e.target.checked ? 3 : 0)
                )
              }
              className="accent-amber-400"
            />
            <span>启用</span>
          </label>
        </div>

        {st.waitTime > 0 && (
          <>
            <select
              value={st.waitType}
              onChange={(e) =>
                mutateRt((r) => setVisualStopWaitInPlace(r, stopIdx, Number(e.target.value), st.waitTime || 3))
              }
              className="w-full px-1.5 py-1 rounded bg-[#0a0f18] border border-[#26354d] text-[11px] text-slate-200"
            >
              <option value={CHECKPOINT_TYPE.WAIT_FOR_SECONDS}>停留固定秒数</option>
              <option value={CHECKPOINT_TYPE.WAIT_CURRENT_FRAGMENT_TIME}>等到本片段第 N 秒</option>
              <option value={CHECKPOINT_TYPE.WAIT_CURRENT_WAVE_TIME}>等到本波次第 N 秒</option>
              <option value={CHECKPOINT_TYPE.WAIT_FOR_PLAY_TIME}>等到全局第 N 秒</option>
            </select>

            <div className="flex items-center gap-1">
              {WAIT_PRESETS.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => mutateRt((r) => setVisualStopWaitInPlace(r, stopIdx, st.waitType, s))}
                  className={`px-1.5 py-0.5 rounded text-[10.5px] cursor-pointer ${
                    st.waitTime === s
                      ? "bg-amber-500/25 text-amber-200 border border-amber-400/50"
                      : "bg-[#162032] text-slate-400 hover:text-slate-200 border border-transparent"
                  }`}
                >
                  {s}s
                </button>
              ))}
              <input
                type="number"
                min={0.5}
                step={0.5}
                value={st.waitTime}
                onChange={(e) =>
                  mutateRt((r) =>
                    setVisualStopWaitInPlace(r, stopIdx, st.waitType, Math.max(0.5, Number(e.target.value) || 0.5))
                  )
                }
                className="w-14 ml-auto px-1.5 py-0.5 rounded bg-[#0a0f18] border border-[#26354d] text-[11px] text-right text-slate-100 tabular-nums"
              />
            </div>
          </>
        )}
      </div>

      {/* Footer */}
      <div className="flex items-center justify-between pt-1 border-t border-[#1f2c42] text-[10.5px]">
        <span className="text-slate-500 tabular-nums">
          ({st.position.row}, {st.position.col})
        </span>
        <button
          type="button"
          onClick={() => {
            mutateRt((r) => deleteVisualStopInPlace(r, stopIdx));
            setPopoverStop(null);
          }}
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-[#182234] hover:bg-rose-500/20 text-rose-300 cursor-pointer"
        >
          <Trash2 className="w-3 h-3" />
          删除
        </button>
      </div>
    </div>
  );
};
