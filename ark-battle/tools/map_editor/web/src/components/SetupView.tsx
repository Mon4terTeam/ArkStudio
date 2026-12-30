import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  CheckCircle2,
  CircleAlert,
  FolderOpen,
  Loader2,
  Play,
  RefreshCw,
  Terminal,
  Wrench,
} from "lucide-react";
import { editorApi, type SetupStatusResponse } from "../api/client";
import { usePlatformRouter } from "../shell/router";

const SETUP_ACTION_LABELS: Record<string, string> = {
  run_all: "一键配置",
  extract_data: "提取游戏数据表",
  fetch_unity: "下载 Unity 运行时",
  setup_sandbox: "初始化战斗环境",
  build_themes: "生成地图主题与皮肤素材",
  build_lz4ak: "构建资源解码器",
  build_player: "编译战斗程序",
  save_client: "保存客户端目录",
};

const CLIENT_DEPENDENT_ACTIONS = new Set(["setup_sandbox", "extract_data", "build_themes"]);

interface SetupViewProps {
  onReadyChange?: (ready: boolean) => void;
}

export const SetupView: React.FC<SetupViewProps> = ({ onReadyChange }) => {
  const navigate = usePlatformRouter((s) => s.navigate);
  const [status, setStatus] = useState<SetupStatusResponse | null>(null);
  const [clientInput, setClientInput] = useState("");
  const [loading, setLoading] = useState(true);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [browsing, setBrowsing] = useState(false);
  const logEndRef = useRef<HTMLDivElement>(null);
  const initializedInputRef = useRef(false);

  const refresh = useCallback(async () => {
    try {
      const res = await editorApi.getSetupStatus();
      setStatus(res);
      if (!initializedInputRef.current && res.client_dir) {
        setClientInput(res.client_dir);
        initializedInputRef.current = true;
      }
      setErrMsg(null);
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (status && onReadyChange) {
      onReadyChange(Boolean(status.ready));
    }
  }, [status, onReadyChange]);

  const isRunning = status?.job.state === "running";

  useEffect(() => {
    if (!isRunning) return;
    const timer = window.setInterval(() => {
      void refresh();
    }, 1000);
    return () => window.clearInterval(timer);
  }, [isRunning, refresh]);

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [status?.job.logs.length]);

  const triggerAction = async (action: string) => {
    setBusyAction(action);
    setErrMsg(null);
    try {
      const res = await editorApi.runSetupAction(action, clientInput.trim());
      if (res.status) setStatus(res.status);
      else await refresh();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyAction(null);
    }
  };

  const handleBrowse = async () => {
    setBrowsing(true);
    setErrMsg(null);
    try {
      const res = await editorApi.browseClientDir(clientInput.trim());
      if (res.cancelled) return;
      if (res.path) {
        setClientInput(res.path);
        initializedInputRef.current = true;
      }
      if (res.status) setStatus(res.status);
      if (res.error) setErrMsg(res.error);
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBrowsing(false);
    }
  };

  const enterHome = () => {
    navigate("home");
  };

  if (loading && !status) {
    return (
      <div className="flex-1 flex items-center justify-center bg-[#0b0f18] text-slate-300 gap-2 text-sm">
        <Loader2 className="w-5 h-5 animate-spin text-sky-400" />
        <span>正在检测环境…</span>
      </div>
    );
  }

  const requiredChecks = (status?.checks ?? []).filter((c) => c.required);
  const doneReqCount = requiredChecks.filter((c) => c.ok).length;

  return (
    <div className="flex-1 overflow-y-auto bg-[#0b0f18] text-slate-200 px-6 py-6 select-text">
      <div className="max-w-3xl mx-auto space-y-5">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#223047] pb-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2.5">
              <Wrench className="w-5 h-5 text-sky-400" />
              <h1 className="text-lg font-semibold text-slate-100">ArkStudio 初始化</h1>
              <span
                className={`px-2 py-0.5 rounded-full text-[11px] font-medium border inline-flex items-center gap-1 ${
                  isRunning
                    ? "bg-sky-500/15 border-sky-500/40 text-sky-300"
                    : status?.job.state === "error"
                    ? "bg-rose-500/15 border-rose-500/40 text-rose-300"
                    : status?.ready
                    ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-300"
                    : "bg-amber-500/15 border-amber-500/40 text-amber-200"
                }`}
              >
                {isRunning && <Loader2 className="w-3 h-3 animate-spin" />}
                {isRunning
                  ? "配置中…"
                  : status?.job.state === "error"
                  ? "配置失败"
                  : status?.ready
                  ? "已就绪"
                  : `${doneReqCount} / ${requiredChecks.length}`}
              </span>
            </div>
            <p className="text-xs text-slate-400">
              选择本机《明日方舟》PC 客户端目录，然后点击一键配置。
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void refresh()}
              className="h-8 px-3 rounded-md bg-[#162032] hover:bg-[#1e2c44] border border-[#2a3952] text-xs text-slate-200 flex items-center gap-1.5 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isRunning ? "animate-spin" : ""}`} />
              <span>刷新</span>
            </button>
            <button
              type="button"
              onClick={enterHome}
              className="h-8 px-3 rounded-md bg-sky-600 hover:bg-sky-500 text-xs font-medium text-white flex items-center gap-1.5 cursor-pointer"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>返回主页</span>
            </button>
          </div>
        </div>

        {errMsg && (
          <div className="p-3 rounded-lg bg-rose-950/70 border border-rose-500/40 text-rose-200 text-xs flex items-center gap-2">
            <CircleAlert className="w-4 h-4 shrink-0 text-rose-400" />
            <span>{errMsg}</span>
          </div>
        )}

        {/* Client Directory Card */}
        <section className="rounded-xl bg-[#101725] border border-[#24344d] p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-medium text-slate-100">
              <FolderOpen className="w-4 h-4 text-sky-400" />
              <span>《明日方舟》客户端目录</span>
            </div>
            <span className="text-[11px] text-slate-400">仅只读，不改动原游戏文件</span>
          </div>
          <div className="flex flex-col sm:flex-row gap-2">
            <input
              type="text"
              value={clientInput}
              onChange={(e) => setClientInput(e.target.value)}
              placeholder={
                status?.platform === "windows"
                  ? "例如：E:\\Games\\Arknights"
                  : "例如：/path/to/Arknights"
              }
              className="flex-1 h-9 px-3 rounded-md bg-[#0a0f18] border border-[#2a3b55] focus:border-sky-500 outline-none text-xs text-slate-100 font-mono"
            />
            {status?.platform !== "linux" && (
              <button
                type="button"
                disabled={isRunning || busyAction !== null || browsing}
                onClick={() => void handleBrowse()}
                className="h-9 px-3.5 rounded-md bg-[#1a273d] hover:bg-[#233450] disabled:opacity-45 border border-[#304564] text-xs font-medium text-slate-100 flex items-center justify-center gap-1.5 cursor-pointer shrink-0"
              >
                {browsing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FolderOpen className="w-3.5 h-3.5" />}
                <span>选择文件夹…</span>
              </button>
            )}
            <button
              type="button"
              disabled={isRunning || busyAction !== null || !clientInput.trim()}
              onClick={() => void triggerAction("save_client")}
              className="h-9 px-3 rounded-md bg-[#162032] hover:bg-[#1e2c44] disabled:opacity-45 border border-[#2a3952] text-xs text-slate-200 cursor-pointer shrink-0"
            >
              保存
            </button>
            <button
              type="button"
              disabled={isRunning || busyAction !== null || !clientInput.trim()}
              onClick={() => void triggerAction("run_all")}
              className="h-9 px-4 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-45 text-xs font-semibold text-white flex items-center justify-center gap-1.5 cursor-pointer shrink-0"
            >
              {isRunning ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
              <span>一键配置</span>
            </button>
          </div>
        </section>

        {/* Checklist Cards */}
        <section className="space-y-2.5">
          {(status?.checks ?? []).map((item) => (
            <div
              key={item.id}
              className={`rounded-lg border p-3.5 flex flex-wrap items-center justify-between gap-3 ${
                item.running
                  ? "bg-[#0f1a2b] border-sky-500/45"
                  : item.failed
                  ? "bg-[#1c1018] border-rose-500/45"
                  : item.ok
                  ? "bg-[#0e1722] border-emerald-500/25"
                  : item.required
                  ? "bg-[#141724] border-amber-500/35"
                  : "bg-[#101624] border-[#24324a]"
              }`}
            >
              <div className="flex items-start gap-2.5 min-w-0 flex-1">
                {item.running ? (
                  <Loader2 className="w-4 h-4 text-sky-400 animate-spin mt-0.5 shrink-0" />
                ) : item.failed ? (
                  <CircleAlert className="w-4 h-4 text-rose-400 mt-0.5 shrink-0" />
                ) : item.ok ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 mt-0.5 shrink-0" />
                ) : (
                  <CircleAlert
                    className={`w-4 h-4 mt-0.5 shrink-0 ${
                      item.required ? "text-amber-400" : "text-slate-500"
                    }`}
                  />
                )}
                <div className="min-w-0 space-y-0.5">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-semibold text-slate-100">{item.title}</span>
                    <span
                      className={`px-1.5 py-0.2 rounded text-[10px] ${
                        item.running
                          ? "bg-sky-500/15 text-sky-300"
                          : item.failed
                          ? "bg-rose-500/15 text-rose-300"
                          : item.ok
                          ? "bg-emerald-500/15 text-emerald-300"
                          : item.required
                          ? "bg-amber-500/15 text-amber-300"
                          : "bg-slate-700/60 text-slate-300"
                      }`}
                    >
                      {item.running
                        ? "执行中…"
                        : item.failed
                        ? "失败"
                        : item.ok
                        ? "已就绪"
                        : item.required
                        ? "必需"
                        : "可选"}
                    </span>
                  </div>
                  <div className="text-[11px] text-slate-400 break-all">{item.detail}</div>
                </div>
              </div>

              {item.action !== "save_client" && (() => {
                const needsValidClient =
                  CLIENT_DEPENDENT_ACTIONS.has(item.action) && !status?.client_valid;
                return (
                  <button
                    type="button"
                    disabled={isRunning || busyAction !== null || needsValidClient}
                    title={needsValidClient ? "请先保存有效的客户端目录" : undefined}
                    onClick={() => void triggerAction(item.action)}
                    className="h-7 px-3 rounded bg-[#1a263a] hover:bg-[#243450] disabled:opacity-40 disabled:cursor-not-allowed border border-[#2f4260] text-[11px] text-slate-200 cursor-pointer shrink-0"
                  >
                    {item.ok ? "重新执行" : "执行此步"}
                  </button>
                );
              })()}
            </div>
          ))}
        </section>

        {/* Live Output Log */}
        {(status?.job.logs.length || isRunning || status?.job.error) ? (
          <section className="rounded-xl bg-[#080c14] border border-[#223047] overflow-hidden">
            <div className="px-3.5 py-2 bg-[#101725] border-b border-[#223047] flex items-center justify-between text-xs">
              <div className="flex items-center gap-2 text-slate-200 font-medium">
                <Terminal className="w-3.5 h-3.5 text-sky-400" />
                <span>
                  执行日志：
                  {(() => {
                    const raw = status?.job.step || status?.job.action || "";
                    return SETUP_ACTION_LABELS[raw] || raw;
                  })()}
                </span>
              </div>
              <span
                className={`text-[11px] ${
                  status?.job.state === "running"
                    ? "text-sky-300"
                    : status?.job.state === "done"
                    ? "text-emerald-300"
                    : status?.job.state === "error"
                    ? "text-rose-300"
                    : "text-slate-400"
                }`}
              >
                {status?.job.state === "running"
                  ? "运行中…"
                  : status?.job.state === "done"
                  ? "已完成"
                  : status?.job.state === "error"
                  ? "失败"
                  : ""}
              </span>
            </div>
            <pre className="p-3.5 text-[11px] leading-relaxed font-mono text-slate-300 max-h-72 overflow-y-auto whitespace-pre-wrap break-all">
              {(status?.job.logs ?? []).join("\n") || "等待输出…"}
              <div ref={logEndRef} />
            </pre>
          </section>
        ) : null}
      </div>
    </div>
  );
};
