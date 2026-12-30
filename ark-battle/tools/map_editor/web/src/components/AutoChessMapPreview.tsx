import React, { useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Grid3X3, Map as MapIcon } from "lucide-react";
import type { AutoChessStageItem } from "../api/client";

const MAP_IMG_BASE = `${import.meta.env.BASE_URL}autochess-maps/`;

interface AutoChessMapPreviewProps {
  stages: AutoChessStageItem[];
  stageId: string;
  onSelectStage?: (stageId: string) => void;
  readOnly?: boolean;
}

export const AutoChessMapPreview: React.FC<AutoChessMapPreviewProps> = ({
  stages,
  stageId,
  onSelectStage,
  readOnly = false,
}) => {
  const [showGallery, setShowGallery] = useState(false);
  const [failedImages, setFailedImages] = useState<Record<string, boolean>>({});

  const markImageFailed = (id: string) => {
    setFailedImages((prev) => (prev[id] ? prev : { ...prev, [id]: true }));
  };

  const currentIdx = useMemo(
    () => Math.max(0, stages.findIndex((s) => s.stage_id === stageId)),
    [stages, stageId]
  );
  const currentStage = stages[currentIdx];

  if (!currentStage) return null;

  const preview = currentStage.preview;
  const imgUrl = `${MAP_IMG_BASE}${currentStage.stage_id}.webp`;

  const stepStage = (delta: number) => {
    if (readOnly || !onSelectStage || stages.length === 0) return;
    const next = (currentIdx + delta + stages.length) % stages.length;
    onSelectStage(stages[next].stage_id);
  };

  return (
    <div className="p-3 rounded-lg bg-[#0c111c] border border-[#223047] space-y-2.5">
      {/* Header */}
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 min-w-0">
          <MapIcon className="w-3.5 h-3.5 text-sky-400 shrink-0" />
          <span className="text-xs font-medium text-slate-100 truncate">
            {currentStage.name}
          </span>
        </div>

        {!readOnly && onSelectStage && (
          <div className="flex items-center gap-1 shrink-0">
            <button
              type="button"
              title="上一张地图"
              onClick={() => stepStage(-1)}
              className="h-6 w-6 rounded bg-[#141d2e] hover:bg-[#1e2c44] border border-[#263650] text-slate-300 flex items-center justify-center cursor-pointer"
            >
              <ChevronLeft className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              title="下一张地图"
              onClick={() => stepStage(1)}
              className="h-6 w-6 rounded bg-[#141d2e] hover:bg-[#1e2c44] border border-[#263650] text-slate-300 flex items-center justify-center cursor-pointer"
            >
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setShowGallery((v) => !v)}
              className={`h-6 px-2 rounded border text-[11px] flex items-center gap-1 cursor-pointer transition-colors ${
                showGallery
                  ? "bg-sky-500/20 border-sky-400/60 text-sky-200"
                  : "bg-[#141d2e] hover:bg-[#1e2c44] border-[#263650] text-slate-300"
              }`}
            >
              <Grid3X3 className="w-3 h-3" />
              <span>{showGallery ? "收起总览" : `全部 ${stages.length} 张`}</span>
            </button>
          </div>
        )}
      </div>

      {/* Static Official 3D Map Preview */}
      <div className="relative rounded-md overflow-hidden border border-[#24344d] bg-[#080c14] aspect-[4/3]">
        {failedImages[currentStage.stage_id] ? (
          <div className="w-full h-full flex flex-col items-center justify-center gap-1.5 bg-[#0a101b] text-slate-500">
            <MapIcon className="w-7 h-7 text-slate-600" />
            <span className="text-[11px]">暂无地图预览</span>
          </div>
        ) : (
          <img
            src={imgUrl}
            alt={currentStage.name}
            onError={() => markImageFailed(currentStage.stage_id)}
            className="w-full h-full object-cover object-center"
          />
        )}
        {preview?.feature_tags && preview.feature_tags.length > 0 && (
          <div className="absolute bottom-1.5 left-1.5 right-1.5 flex flex-wrap items-center gap-1 pointer-events-none">
            {preview.feature_tags.map((tag) => (
              <span
                key={tag}
                className="px-1.5 py-0.5 rounded bg-slate-950/80 backdrop-blur-sm border border-sky-400/35 text-[10px] text-sky-100 shadow"
              >
                {tag}
              </span>
            ))}
          </div>
        )}
      </div>

      {/* All-10 Static Visual Picker Gallery */}
      {!readOnly && onSelectStage && showGallery && (
        <div className="pt-2 border-t border-[#1e2b40] grid grid-cols-2 gap-2 max-h-80 overflow-y-auto pr-0.5">
          {stages.map((st) => {
            const active = st.stage_id === stageId;
            return (
              <button
                key={st.stage_id}
                type="button"
                onClick={() => {
                  onSelectStage(st.stage_id);
                  setShowGallery(false);
                }}
                className={`text-left rounded-lg border overflow-hidden transition-colors cursor-pointer ${
                  active
                    ? "bg-sky-500/15 border-sky-400/80 ring-1 ring-sky-400/40"
                    : "bg-[#0a0f18] border-[#1f2c40] hover:border-[#3a547d]"
                }`}
              >
                <div className="aspect-[4/3] bg-[#080c14] overflow-hidden">
                  {failedImages[st.stage_id] ? (
                    <div className="w-full h-full flex flex-col items-center justify-center gap-1 bg-[#0a101b] text-slate-600">
                      <MapIcon className="w-5 h-5" />
                      <span className="text-[10px]">暂无预览</span>
                    </div>
                  ) : (
                    <img
                      src={`${MAP_IMG_BASE}${st.stage_id}.webp`}
                      alt={st.name}
                      loading="lazy"
                      onError={() => markImageFailed(st.stage_id)}
                      className="w-full h-full object-cover object-center"
                    />
                  )}
                </div>
                <div className="px-2 py-1.5 space-y-0.5">
                  <div className="flex items-center justify-between gap-1 text-[11px]">
                    <span className={`font-medium truncate ${active ? "text-sky-200" : "text-slate-200"}`}>
                      {st.name}
                    </span>
                  </div>
                  {st.preview?.feature_summary && (
                    <div className="text-[10px] text-slate-400 truncate">{st.preview.feature_summary}</div>
                  )}
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
};
