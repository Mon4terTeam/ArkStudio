import React, { useEffect } from "react";
import { AlertTriangle, FolderOpen, Loader2, ShieldAlert } from "lucide-react";
import type { PackTrustChallenge, RemotePackSummary } from "../api/client";

export interface PackTrustModalProps {
  challenge: PackTrustChallenge | null;
  busy?: boolean;
  modeLabel?: string; // e.g. "卫戍协议" or "双人协作"
  onCancel: () => void;
  onConfirm: () => void;
}

interface PackBadge {
  label: string;
  className: string;
}

function getPackBadges(pk: RemotePackSummary): PackBadge[] {
  if (pk.id === "__raw_lua__") {
    return [
      {
        label: "原始 Lua 脚本",
        className: "bg-rose-500/20 border border-rose-500/45 text-rose-200 font-medium",
      },
    ];
  }
  if (pk.id === "__custom_map__") {
    return [
      {
        label: "自定义地图",
        className: "bg-sky-500/20 border border-sky-500/40 text-sky-200",
      },
    ];
  }

  const badges: PackBadge[] = [];

  if (pk.origin === "implicit_unit") {
    badges.push({
      label: "自选单位自动挂载",
      className: "bg-cyan-500/15 border border-cyan-500/35 text-cyan-200",
    });
  } else if (pk.origin === "dependency") {
    badges.push({
      label: pk.kind === "unit" ? "地图 / 依赖单位" : "自动依赖",
      className: "bg-emerald-500/15 border border-emerald-500/35 text-emerald-200",
    });
  } else if (pk.kind === "unit") {
    badges.push({
      label: "自定义单位",
      className: "bg-cyan-500/15 border border-cyan-500/35 text-cyan-200",
    });
  }

  if (pk.kind === "mechanic") {
    badges.push({
      label: "共享机制",
      className: "bg-slate-800 border border-[#223047] text-slate-300",
    });
  } else if (pk.kind === "mode_mod") {
    badges.push({
      label: "规则模组",
      className: "bg-slate-800 border border-[#223047] text-slate-300",
    });
  } else if (pk.kind === "map") {
    badges.push({
      label: "自定义地图",
      className: "bg-sky-500/20 border border-sky-500/40 text-sky-200",
    });
  }

  return badges;
}

export const PackTrustModal: React.FC<PackTrustModalProps> = ({
  challenge,
  busy = false,
  modeLabel,
  onCancel,
  onConfirm,
}) => {
  useEffect(() => {
    if (!challenge) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) {
        event.preventDefault();
        onCancel();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [challenge, busy, onCancel]);

  if (!challenge) {
    return null;
  }

  const summaries = challenge.packSummaries ?? [];
  const hasExplicitCustomMapSummary = summaries.some((pk) => pk.id === "__custom_map__");
  const showStandaloneCustomMapNotice = Boolean(challenge.hasCustomMap) && !hasExplicitCustomMapSummary;

  const title = challenge.isMidLobbyChange
    ? "房间待同步的扩展内容已变动，请重新确认"
    : "安全警告：即将同步远程扩展内容";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="pack-trust-modal-title"
    >
      <div className="w-full max-w-lg rounded-xl bg-[#111827] border border-rose-500/55 shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="px-5 py-3.5 bg-rose-950/60 border-b border-rose-500/40 flex items-start gap-2.5">
          <ShieldAlert className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex items-center gap-2 flex-wrap">
              <h2
                id="pack-trust-modal-title"
                className="text-sm font-bold text-rose-100 leading-snug"
              >
                {title}
              </h2>
              {modeLabel && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-rose-500/20 border border-rose-400/35 text-rose-100 font-medium shrink-0">
                  {modeLabel}
                </span>
              )}
            </div>
            <div className="text-[11px] text-rose-200/80 font-mono truncate">
              {challenge.roomAddress || "-"}
            </div>
          </div>
        </div>

        {/* Body */}
        <div className="p-5 space-y-4 text-xs text-slate-200">
          {/* Risk disclaimer */}
          <div className="p-3 rounded-lg bg-amber-950/40 border border-amber-500/45 text-amber-100 space-y-1.5 leading-relaxed">
            {challenge.isMidLobbyChange && (
              <div className="font-semibold text-amber-200">
                房间待同步内容已变更，加载已暂停并等待重新确认。
              </div>
            )}
            <p className="text-[11px] text-amber-100/90">
              ArkStudio 扩展包、自定义清单与脚本未做安全沙箱隔离，同步后将在本机直接加载运行。请仅在信任该房主或服务器的前提下继续。
            </p>
          </div>

          {/* Room address & SHA-256 fingerprint */}
          <div className="px-3 py-2.5 rounded-lg bg-[#0c111b] border border-[#223047] space-y-2">
            <div className="flex items-center justify-between gap-3">
              <span className="text-[11px] text-slate-400 shrink-0">房间地址</span>
              <span className="font-mono text-[11px] text-slate-200 truncate select-all">
                {challenge.roomAddress || "-"}
              </span>
            </div>
            <div className="flex items-start justify-between gap-3 pt-1.5 border-t border-[#1c283d]">
              <span className="text-[11px] text-slate-400 shrink-0 pt-0.5">内容指纹</span>
              <span className="px-2 py-0.5 rounded bg-[#111827] border border-amber-500/35 font-mono text-[11px] font-medium text-amber-200 select-all break-all text-right">
                {challenge.packFingerprint || "-"}
              </span>
            </div>
          </div>

          {/* Standalone custom map indicator when not represented in packSummaries */}
          {showStandaloneCustomMapNotice && (
            <div className="p-2.5 rounded-lg bg-sky-950/30 border border-sky-500/40 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <FolderOpen className="w-4 h-4 text-sky-400 shrink-0" />
                <span className="font-medium text-sky-100 truncate">房主自定义地图资源</span>
              </div>
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-sky-500/20 border border-sky-500/40 text-sky-200 shrink-0">
                自定义地图
              </span>
            </div>
          )}

          {/* Pack summaries list */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[11px] text-slate-400 font-medium">
              <span>待同步扩展内容</span>
              <span className="font-mono text-slate-500">{summaries.length} 项</span>
            </div>
            <div className="max-h-52 overflow-y-auto space-y-1.5 pr-1">
              {summaries.length === 0 ? (
                <div className="p-2.5 rounded-lg bg-[#0c111b] border border-[#223047] text-[11px] text-slate-300">
                  远程自定义清单或规则覆盖
                </div>
              ) : (
                summaries.map((pk, idx) => {
                  const badges = getPackBadges(pk);
                  const isRawLua = pk.id === "__raw_lua__";
                  const isCustomMap = pk.id === "__custom_map__";
                  const cardTone = isRawLua
                    ? "bg-rose-950/25 border-rose-500/50"
                    : isCustomMap
                      ? "bg-sky-950/20 border-sky-500/40"
                      : "bg-[#0c111b] border-[#223047]";
                  return (
                    <div
                      key={`${pk.id}-${idx}`}
                      className={`p-2.5 rounded-lg border space-y-1 ${cardTone}`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-1.5 flex-wrap min-w-0">
                          <span className="font-semibold text-slate-100">
                            {pk.name || pk.id}
                          </span>
                          {badges.map((b) => (
                            <span
                              key={b.label}
                              className={`text-[10px] px-1.5 py-0.5 rounded leading-none ${b.className}`}
                            >
                              {b.label}
                            </span>
                          ))}
                        </div>
                        <span className="text-[10px] font-mono text-slate-400 shrink-0">
                          {pk.id}
                          {pk.version ? ` v${pk.version}` : ""}
                        </span>
                      </div>
                      {pk.description && (
                        <div className="text-[11px] text-slate-400 leading-snug">
                          {pk.description}
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="px-5 py-3 bg-[#0c111b] border-t border-[#223047] flex items-center justify-end gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={onCancel}
            className="h-8 px-3.5 rounded-md bg-slate-800 hover:bg-slate-700 disabled:opacity-45 disabled:cursor-not-allowed text-slate-200 text-xs font-medium cursor-pointer transition-colors"
          >
            取消
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onConfirm}
            className="h-8 px-4 rounded-md bg-rose-600 hover:bg-rose-500 disabled:opacity-45 disabled:cursor-not-allowed text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer transition-colors"
          >
            {busy ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <AlertTriangle className="w-3.5 h-3.5" />
            )}
            <span>确认风险并继续</span>
          </button>
        </div>
      </div>
    </div>
  );
};
