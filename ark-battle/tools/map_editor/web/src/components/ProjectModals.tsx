import { useEffect, useMemo, useState } from "react";
import { AlertCircle, Check, ChevronDown, Loader2, Search, X } from "lucide-react";
import { surfaceThumbUrl } from "../api/client";
import {
  CAMERA_MODE_OPTIONS,
  CAMERA_VIEW_LEVELS,
  SURFACE_SLOTS,
  SURFACE_SLOT_LABEL,
  VISION_MODE_OPTIONS,
  formatThemeDisplayName,
} from "../engine/labels";
import { useCatalogStore } from "../store/catalogStore";
import { useProjectStore } from "../store/projectStore";
import { useSessionStore } from "../store/sessionStore";
import { useWorkspaceStore } from "../store/workspaceStore";
import type { CameraModeType, SurfaceSlotKey, VisionModeType } from "../types/project";

export function ProjectModals() {
  const modal = useWorkspaceStore((s) => s.modal);
  const setModal = useWorkspaceStore((s) => s.setModal);
  const themes = useCatalogStore((s) => s.themes);
  const surfaces = useCatalogStore((s) => s.surfaces);
  const savedProjects = useCatalogStore((s) => s.savedProjects);
  const templates = useCatalogStore((s) => s.templates);
  const stagesCatalog = useCatalogStore((s) => s.stagesCatalog);
  const stagesLoading = useCatalogStore((s) => s.stagesLoading);
  const importLoading = useSessionStore((s) => s.importLoading);
  const ensureStagesCatalog = useCatalogStore((s) => s.ensureStagesCatalog);
  const surfacePickerTarget = useWorkspaceStore((s) => s.surfacePickerTarget);

  const createNewProject = useSessionStore((s) => s.createNewProject);
  const loadProjectByName = useSessionStore((s) => s.loadProjectByName);
  const importOfficialStage = useSessionStore((s) => s.importOfficialStage);
  const showToast = useSessionStore((s) => s.showToast);
  const setGlobalSurfaceOverride = useProjectStore((s) => s.setGlobalSurfaceOverride);
  const setSelectedSurfacePattern = useWorkspaceStore((s) => s.setSelectedSurfacePattern);
  const paintCellSurface = useProjectStore((s) => s.paintCellSurface);

  // New project form
  const [newName, setNewName] = useState("新自定义关卡");
  const [newWidth, setNewWidth] = useState(12);
  const [newHeight, setNewHeight] = useState(8);
  const [newTheme, setNewTheme] = useState("");
  const [newIncludeMech, setNewIncludeMech] = useState(false);
  const [newCamType, setNewCamType] = useState<CameraModeType>("none");
  const [newCamLevel, setNewCamLevel] = useState(2);
  const [newVisMode, setNewVisMode] = useState<VisionModeType>("none");

  // Import stage form (searchable filterable dropdown)
  const [selectedStageId, setSelectedStageId] = useState("");
  const [stageSearch, setStageSearch] = useState("");
  const [stageCat, setStageCat] = useState("全部");
  const [stageDropdownOpen, setStageDropdownOpen] = useState(true);
  const [importTheme, setImportTheme] = useState("");
  const [importName, setImportName] = useState("");

  useEffect(() => {
    if (modal === "import") {
      void ensureStagesCatalog().catch((err: unknown) => {
        showToast(`官方关卡列表加载失败：${err instanceof Error ? err.message : String(err)}`, "err");
      });
    }
  }, [modal, ensureStagesCatalog, showToast]);

  useEffect(() => {
    if (!modal) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !importLoading) {
        setModal(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [modal, importLoading, setModal]);

  const handleImportStage = async (stageId: string) => {
    const cleanId = stageId.trim();
    if (!cleanId || importLoading) return;
    const ok = await importOfficialStage(
      cleanId,
      importTheme || undefined,
      importName || undefined
    );
    if (ok) {
      setImportTheme("");
      setImportName("");
    }
  };

  const selectedStageObj = useMemo(() => {
    if (!selectedStageId) return null;
    return (
      stagesCatalog.find((s) => s.stage_id === selectedStageId || s.code.toLowerCase() === selectedStageId.toLowerCase()) ||
      null
    );
  }, [stagesCatalog, selectedStageId]);

  const filteredStages = useMemo(() => {
    const q = stageSearch.trim().toLowerCase();
    return stagesCatalog.filter((s) => {
      if (stageCat !== "全部" && s.category !== stageCat) return false;
      if (!q) return true;
      const hay = `${s.code} ${s.name} ${s.activity_name} ${s.stage_id} ${s.code}·${s.name}`.toLowerCase();
      return hay.includes(q);
    });
  }, [stagesCatalog, stageSearch, stageCat]);

  // Surface picker filters
  const [surfQuery, setSurfQuery] = useState("");
  const [surfSlotFilter, setSurfSlotFilter] = useState<string>("all");
  const [surfLimit, setSurfLimit] = useState(96);

  const filteredSurfaces = useMemo(() => {
    const q = surfQuery.trim().toLowerCase();
    return surfaces.filter((s) => {
      if (surfSlotFilter !== "all" && s.slot !== surfSlotFilter) return false;
      if (!q) return true;
      const hay = `${s.activity_name || ""} ${s.official_name || ""} ${s.official_code || ""} ${SURFACE_SLOT_LABEL[s.slot] || ""}`.toLowerCase();
      return hay.includes(q);
    });
  }, [surfaces, surfQuery, surfSlotFilter]);

  if (!modal) return null;

  return (
    <div
      className="fixed inset-0 bg-black/70 backdrop-blur-[2px] flex items-center justify-center z-50 p-4"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) setModal(null);
      }}
    >
      {/* NEW PROJECT MODAL */}
      {modal === "new" && (
        <div className="w-full max-w-lg bg-[#121926] border border-[#2a3952] rounded-xl shadow-2xl overflow-hidden">
          <div className="px-4 py-3 border-b border-[#233044] flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">新建自定义地图</h2>
            <button onClick={() => setModal(null)} className="text-slate-400 hover:text-white cursor-pointer">
              <X className="w-4 h-4" />
            </button>
          </div>
          <div className="p-4 space-y-3.5 text-xs">
            <div>
              <label className="block text-slate-400 mb-1">项目名称</label>
              <input
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                className="w-full bg-[#0b0f17] border border-[#2a3952] rounded-md px-2.5 py-1.5 text-slate-100 outline-none focus:border-sky-500"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-slate-400 mb-1">地图宽度（6 – 64 格）</label>
                <input
                  type="number"
                  min={6}
                  max={64}
                  value={newWidth}
                  onChange={(e) => setNewWidth(Math.max(6, Math.min(64, Number(e.target.value) || 12)))}
                  className="w-full bg-[#0b0f17] border border-[#2a3952] rounded-md px-2.5 py-1.5 text-slate-100 outline-none focus:border-sky-500"
                />
              </div>
              <div>
                <label className="block text-slate-400 mb-1">地图高度（5 – 48 格）</label>
                <input
                  type="number"
                  min={5}
                  max={48}
                  value={newHeight}
                  onChange={(e) => setNewHeight(Math.max(5, Math.min(48, Number(e.target.value) || 8)))}
                  className="w-full bg-[#0b0f17] border border-[#2a3952] rounded-md px-2.5 py-1.5 text-slate-100 outline-none focus:border-sky-500"
                />
              </div>
            </div>

            {(newWidth > 16 || newHeight > 12) && newCamType === "none" && (
              <div className="rounded-lg bg-amber-500/10 border border-amber-500/35 px-3 py-2 flex items-center justify-between gap-2 text-amber-200">
                <div className="flex items-center gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0 text-amber-400" />
                  <span>当前地图尺寸较大，如需拖动浏览视角，可手动启用「自由拖拽视角」。</span>
                </div>
                <button
                  onClick={() => setNewCamType("draggable")}
                  className="px-2 py-1 rounded bg-amber-500/20 hover:bg-amber-500/35 border border-amber-400/50 text-amber-200 shrink-0 cursor-pointer"
                >
                  手动启用
                </button>
              </div>
            )}

            <div>
              <label className="block text-slate-400 mb-1">初始场景视觉主题</label>
              <select
                value={newTheme || themes[0]?.canonical_id || ""}
                onChange={(e) => setNewTheme(e.target.value)}
                className="w-full bg-[#0b0f17] border border-[#2a3952] rounded-md px-2.5 py-1.5 text-slate-100 outline-none focus:border-sky-500"
              >
                {themes.map((t) => (
                  <option key={t.canonical_id} value={t.canonical_id}>
                    {formatThemeDisplayName(t)}
                  </option>
                ))}
              </select>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-slate-400 mb-1">镜头模式（可选）</label>
                <select
                  value={newCamType}
                  onChange={(e) => setNewCamType(e.target.value as CameraModeType)}
                  className="w-full bg-[#0b0f17] border border-[#2a3952] rounded-md px-2 py-1.5 text-slate-100 outline-none"
                >
                  {CAMERA_MODE_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-slate-400 mb-1">视野遮罩（可选）</label>
                <select
                  value={newVisMode}
                  onChange={(e) => setNewVisMode(e.target.value as VisionModeType)}
                  className="w-full bg-[#0b0f17] border border-[#2a3952] rounded-md px-2 py-1.5 text-slate-100 outline-none"
                >
                  {VISION_MODE_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {newCamType === "draggable" && (
              <div>
                <label className="block text-slate-400 mb-1">初始缩放档位</label>
                <select
                  value={newCamLevel}
                  onChange={(e) => setNewCamLevel(Number(e.target.value))}
                  className="w-full bg-[#0b0f17] border border-[#2a3952] rounded-md px-2 py-1.5 text-slate-100 outline-none"
                >
                  {CAMERA_VIEW_LEVELS.map((l) => (
                    <option key={l.value} value={l.value}>
                      {l.label}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <label className="flex items-center gap-2 text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={newIncludeMech}
                onChange={(e) => setNewIncludeMech(e.target.checked)}
                className="accent-sky-500"
              />
              <span>同时附带该主题对应的默认全局活动机制</span>
            </label>
          </div>
          <div className="px-4 py-3 border-t border-[#233044] flex justify-end gap-2">
            <button
              onClick={() => setModal(null)}
              className="px-3 py-1.5 rounded-md bg-[#182233] hover:bg-[#223048] text-xs text-slate-300 cursor-pointer"
            >
              取消
            </button>
            <button
              onClick={() =>
                void createNewProject({
                  name: newName,
                  width: newWidth,
                  height: newHeight,
                  theme_id: newTheme || themes[0]?.canonical_id || "",
                  include_mechanics: newIncludeMech,
                  camera_type: newCamType,
                  camera_view_level: newCamLevel,
                  vision_mode: newVisMode,
                })
              }
              className="px-4 py-1.5 rounded-md bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white cursor-pointer"
            >
              立即创建
            </button>
          </div>
        </div>
      )}

      {/* OPEN PROJECT / TEMPLATES MODAL */}
      {modal === "open" && (
        <div className="w-full max-w-xl bg-[#121926] border border-[#2a3952] rounded-xl shadow-2xl overflow-hidden">
          <div className="px-4 py-3 border-b border-[#233044] flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">精选开局模板与已保存项目</h2>
            <button onClick={() => setModal(null)} className="text-slate-400 hover:text-white cursor-pointer">
              <X className="w-4 h-4" />
            </button>
          </div>
          <div className="p-4 space-y-4 max-h-[70vh] overflow-y-auto text-xs">
            <div>
              <div className="text-slate-400 font-medium mb-2">精选开局模板</div>
              <div className="grid grid-cols-2 gap-2.5">
                {templates.map((t) => {
                  const th = themes.find((x) => x.canonical_id === t.theme_id);
                  const cleanTitle =
                    t.id === "template:skybridge"
                      ? "拉特兰高架桥 · 经典机制开局"
                      : t.id === "template:waterfront"
                      ? "水岸庭院 · 官方水面示例"
                      : t.id === "template:buoyancy_600m"
                      ? "浮空浮岛 · 跨主题混搭示例"
                      : t.id === "template:cropland_pollute"
                      ? "稻田水岸 · 病害遮罩示例"
                      : t.name;
                  return (
                    <button
                      key={t.id}
                      onClick={() => void loadProjectByName(t.id)}
                      className="p-2.5 rounded-lg bg-[#172030] hover:bg-[#1f2c42] border border-[#26344a] hover:border-sky-500/60 text-left flex items-center gap-2.5 cursor-pointer"
                    >
                      <img
                        src={`/api/thumbs/${encodeURIComponent(t.theme_id)}.png`}
                        alt={cleanTitle}
                        className="w-14 h-10 object-cover rounded border border-[#2a3952] shrink-0 bg-[#0b0f17]"
                      />
                      <div className="min-w-0">
                        <div className="font-semibold text-slate-100 truncate">{cleanTitle}</div>
                        <div className="text-[11px] text-slate-400 truncate mt-0.5">
                          {th ? formatThemeDisplayName(th) : "官方场景"}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>

            <div>
              <div className="text-slate-400 font-medium mb-2">已保存项目（{savedProjects.length}）</div>
              {savedProjects.length === 0 ? (
                <div className="text-slate-500 py-6 text-center bg-[#0d131e] rounded-lg border border-[#1f2b3e]">
                  暂无已保存项目，可在顶部「文件 → 保存当前项目」保存进度
                </div>
              ) : (
                <div className="space-y-1.5">
                  {savedProjects.map((p) => {
                    const th = themes.find((x) => x.canonical_id === p.theme_id);
                    return (
                      <button
                        key={p.name}
                        onClick={() => void loadProjectByName(p.name)}
                        className="w-full px-3 py-2 rounded-lg bg-[#172030] hover:bg-[#1f2c42] border border-[#26344a] flex items-center justify-between cursor-pointer"
                      >
                        <div className="text-left">
                          <div className="font-medium text-slate-100">{p.name}</div>
                          <div className="text-[11px] text-slate-400">
                            {th ? formatThemeDisplayName(th) : "自定义场景"}
                          </div>
                        </div>
                        <span className="px-2 py-0.5 rounded bg-[#0c111b] text-slate-300 tabular-nums">
                          {p.width}×{p.height}
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* IMPORT OFFICIAL STAGE MODAL */}
      {modal === "import" && (
        <div className="w-full max-w-xl bg-[#121926] border border-[#2a3952] rounded-xl shadow-2xl overflow-hidden flex flex-col max-h-[85vh]">
          <div className="px-4 py-3 border-b border-[#233044] flex items-center justify-between shrink-0">
            <div>
              <h2 className="text-sm font-semibold text-white">导入官方关卡</h2>
              <p className="text-[11px] text-slate-400 mt-0.5">
                支持主线、活动、集成战略与危机合约关卡，保留原关场景纹理、3D 装饰与机制
              </p>
            </div>
            <button onClick={() => setModal(null)} className="text-slate-400 hover:text-white cursor-pointer">
              <X className="w-4 h-4" />
            </button>
          </div>

          <div className="p-4 space-y-3 text-xs overflow-y-auto flex-1">
            {/* Searchable Filterable Stage Selector */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <label className="text-slate-300 font-medium">选择官方关卡（关卡编号 · 关卡名）</label>
                <span className="text-[11px] text-slate-500">
                  {stagesLoading ? "正在载入关卡列表…" : `共 ${stagesCatalog.length} 个可玩关卡`}
                </span>
              </div>

              {/* Selected Trigger Button */}
              <button
                type="button"
                onClick={() => setStageDropdownOpen((v) => !v)}
                className="w-full flex items-center justify-between gap-2 bg-[#0b0f17] hover:bg-[#0e1420] border border-[#2a3952] hover:border-sky-500/70 rounded-lg px-3 py-2 text-left cursor-pointer transition-colors"
              >
                <div className="min-w-0 flex items-center gap-2">
                  {selectedStageObj ? (
                    <>
                      <span
                        className={`font-semibold shrink-0 ${
                          selectedStageObj.category === "危机合约" ? "text-amber-300" : "text-sky-300"
                        }`}
                      >
                        {selectedStageObj.code}
                      </span>
                      <span className="text-slate-500">·</span>
                      <span className="text-slate-100 font-medium truncate">{selectedStageObj.name}</span>
                      <span
                        className={`px-1.5 py-0.5 rounded text-[10px] shrink-0 ${
                          selectedStageObj.category === "危机合约"
                            ? "bg-amber-500/20 text-amber-200 border border-amber-400/40"
                            : "bg-[#182336] text-slate-300"
                        }`}
                      >
                        {selectedStageObj.activity_name}
                      </span>
                    </>
                  ) : (
                    <span className="text-slate-300">{selectedStageId || "请选择要导入的官方关卡…"}</span>
                  )}
                </div>
                <ChevronDown
                  className={`w-4 h-4 text-slate-400 shrink-0 transition-transform ${stageDropdownOpen ? "rotate-180" : ""}`}
                />
              </button>

              {/* Filterable Dropdown Panel */}
              {stageDropdownOpen && (
                <div className="rounded-lg border border-[#2a3952] bg-[#0b1019] overflow-hidden">
                  <div className="p-2 border-b border-[#1d283b] space-y-2 bg-[#0e1522]">
                    <div className="relative">
                      <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
                      <input
                        value={stageSearch}
                        onChange={(e) => setStageSearch(e.target.value)}
                        placeholder="输入关卡编号、关卡名或活动名筛选（如 HS-8、荒芜广场、授法、1-7）…"
                        className="w-full bg-[#090d14] border border-[#26354d] rounded-md pl-8 pr-7 py-1.5 text-xs text-slate-100 outline-none focus:border-sky-500"
                        autoFocus
                      />
                      {stageSearch && (
                        <button
                          type="button"
                          onClick={() => setStageSearch("")}
                          className="absolute right-2 top-2 text-slate-500 hover:text-slate-200 cursor-pointer"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-1">
                      {["全部", "主线", "活动", "集成战略", "危机合约", "剿灭", "物资", "保全"].map((cat) => (
                        <button
                          key={cat}
                          type="button"
                          onClick={() => setStageCat(cat)}
                          className={`px-2 py-0.5 rounded text-[11px] cursor-pointer transition-colors ${
                            stageCat === cat
                              ? cat === "危机合约"
                                ? "bg-amber-500/25 text-amber-200 border border-amber-400/50"
                                : "bg-sky-500/25 text-sky-200 border border-sky-500/50"
                              : "bg-[#141d2c] text-slate-400 hover:text-slate-200 border border-transparent"
                          }`}
                        >
                          {cat}
                        </button>
                      ))}
                      <span className="ml-auto text-[10px] text-slate-500 tabular-nums">
                        匹配 {filteredStages.length} 关
                      </span>
                    </div>
                  </div>

                  <div className="max-h-56 overflow-y-auto divide-y divide-[#172030]">
                    {stagesLoading ? (
                      <div className="py-8 flex items-center justify-center gap-2 text-slate-400">
                        <Loader2 className="w-4 h-4 animate-spin text-sky-400" />
                        <span>正在加载官方关卡列表…</span>
                      </div>
                    ) : filteredStages.length === 0 ? (
                      <div className="py-6 text-center text-slate-500">
                        未找到匹配的官方关卡，请尝试更换关键字或分类
                      </div>
                    ) : (
                      <>
                        {filteredStages.slice(0, 120).map((st) => {
                          const isSel = selectedStageObj?.stage_id === st.stage_id || selectedStageId === st.stage_id;
                          const isCrisis = st.category === "危机合约";
                          return (
                            <button
                              key={st.stage_id}
                              type="button"
                              onClick={() => {
                                setSelectedStageId(st.stage_id);
                              }}
                              onDoubleClick={() => {
                                setSelectedStageId(st.stage_id);
                                void handleImportStage(st.stage_id);
                              }}
                              className={`w-full px-3 py-1.5 flex items-center justify-between gap-2 text-left transition-colors cursor-pointer ${
                                isSel
                                  ? "bg-sky-500/20 text-white"
                                  : "hover:bg-[#152033] text-slate-200"
                              }`}
                            >
                              <div className="min-w-0 flex items-center gap-1.5">
                                {isSel ? (
                                  <Check className="w-3.5 h-3.5 text-sky-400 shrink-0" />
                                ) : (
                                  <span className="w-3.5 shrink-0" />
                                )}
                                <span
                                  className={`font-semibold shrink-0 ${
                                    isCrisis ? "text-amber-300" : "text-sky-300"
                                  }`}
                                >
                                  {st.code}
                                </span>
                                <span className="text-slate-500">·</span>
                                <span className="truncate">{st.name}</span>
                              </div>
                              <div className="flex items-center gap-1.5 shrink-0">
                                <span className="text-[10px] text-slate-400 max-w-[130px] truncate">
                                  {st.activity_name}
                                </span>
                                <span
                                  className={`px-1.5 py-0.5 rounded text-[10px] ${
                                    isCrisis
                                      ? "bg-amber-500/20 text-amber-200 border border-amber-400/40"
                                      : "bg-[#162032] text-slate-400"
                                  }`}
                                >
                                  {st.category}
                                </span>
                              </div>
                            </button>
                          );
                        })}
                        {filteredStages.length > 120 && (
                          <div className="px-3 py-2 text-center text-[11px] text-slate-500 bg-[#0d131f]">
                            仅展示前 120 项，请输入更精确的编号、关卡名或活动名继续筛选
                          </div>
                        )}
                      </>
                    )}
                  </div>
                </div>
              )}
            </div>

            <div className="grid grid-cols-2 gap-3 pt-1">
              <div>
                <label className="block text-slate-400 mb-1">替换场景视觉主题（可选）</label>
                <select
                  value={importTheme}
                  onChange={(e) => setImportTheme(e.target.value)}
                  className="w-full bg-[#0b0f17] border border-[#2a3952] rounded-md px-2.5 py-1.5 text-slate-100 outline-none"
                >
                  <option value="">自动匹配原关场景</option>
                  {themes.map((t) => (
                    <option key={t.canonical_id} value={t.canonical_id}>
                      {formatThemeDisplayName(t)}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-slate-400 mb-1">自定义项目名称（可选）</label>
                <input
                  value={importName}
                  onChange={(e) => setImportName(e.target.value)}
                  placeholder="留空自动命名"
                  className="w-full bg-[#0b0f17] border border-[#2a3952] rounded-md px-2.5 py-1.5 text-slate-100 outline-none focus:border-sky-500"
                />
              </div>
            </div>
          </div>

          <div className="px-4 py-3 border-t border-[#233044] flex items-center justify-between gap-2 shrink-0 flex-wrap">
            <div className="text-[11px] text-slate-400 truncate min-w-0 flex-1">
              {selectedStageObj
                ? `已选：${selectedStageObj.code} · ${selectedStageObj.name}（${selectedStageObj.activity_name}）`
                : selectedStageId
                ? `已选：${selectedStageId}`
                : "请先选择关卡"}
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={() => setModal(null)}
                disabled={importLoading}
                className="px-3 py-1.5 rounded-md bg-[#182233] hover:bg-[#223048] disabled:opacity-40 text-xs text-slate-300 cursor-pointer"
              >
                取消
              </button>
              <button
                type="button"
                onClick={() => void handleImportStage(selectedStageObj?.stage_id || selectedStageId)}
                disabled={importLoading || !(selectedStageObj?.stage_id || selectedStageId).trim()}
                className="px-4 py-1.5 rounded-md bg-sky-600 hover:bg-sky-500 disabled:opacity-40 text-xs font-semibold text-white cursor-pointer flex items-center gap-1.5"
              >
                {importLoading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                {importLoading ? "正在导入…" : "导入关卡"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* SURFACE PATTERN PICKER MODAL */}
      {modal === "surface_picker" && surfacePickerTarget && (
        <div className="w-full max-w-4xl bg-[#121926] border border-[#2a3952] rounded-xl shadow-2xl overflow-hidden flex flex-col max-h-[82vh]">
          <div className="px-4 py-3 border-b border-[#233044] flex items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-white">
                {surfacePickerTarget.scope === "global"
                  ? `替换整图「${SURFACE_SLOT_LABEL[surfacePickerTarget.slot]}」地砖花纹`
                  : surfacePickerTarget.scope === "cell"
                  ? `替换第 ${surfacePickerTarget.row} 行第 ${surfacePickerTarget.col} 列单格纹路`
                  : "选择逐格地砖花纹笔刷"}
              </h2>
              <p className="text-[11px] text-slate-400 mt-0.5">
                共 {surfaces.length} 款地表与立面底纹，点击应用
              </p>
            </div>
            <button onClick={() => setModal(null)} className="text-slate-400 hover:text-white cursor-pointer">
              <X className="w-4 h-4" />
            </button>
          </div>

          <div className="px-4 py-2.5 border-b border-[#233044] flex flex-wrap items-center gap-2 text-xs bg-[#0f1522]">
            <div className="relative flex-1 min-w-[200px]">
              <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
              <input
                value={surfQuery}
                onChange={(e) => {
                  setSurfQuery(e.target.value);
                  setSurfLimit(96);
                }}
                placeholder="按活动名称、关卡名筛选花纹…"
                className="w-full bg-[#0b0f17] border border-[#2a3952] rounded-md pl-8 pr-2.5 py-1.5 text-slate-100 outline-none focus:border-sky-500"
              />
            </div>
            <select
              value={surfSlotFilter}
              onChange={(e) => {
                setSurfSlotFilter(e.target.value);
                setSurfLimit(96);
              }}
              className="bg-[#0b0f17] border border-[#2a3952] rounded-md px-2.5 py-1.5 text-slate-200 outline-none"
            >
              <option value="all">全部部位（{surfaces.length}）</option>
              {SURFACE_SLOTS.map((sl) => (
                <option key={sl.key} value={sl.key}>
                  {sl.label}
                </option>
              ))}
            </select>
            {(surfacePickerTarget.scope === "global" || surfacePickerTarget.scope === "cell") && (
              <button
                onClick={() => {
                  if (surfacePickerTarget.scope === "global") {
                    setGlobalSurfaceOverride(surfacePickerTarget.slot, null);
                  } else {
                    paintCellSurface(surfacePickerTarget.row, surfacePickerTarget.col, null);
                  }
                  setModal(null);
                }}
                className="px-2.5 py-1.5 rounded-md bg-[#1b2538] hover:bg-[#26344e] text-slate-300 cursor-pointer"
              >
                恢复默认
              </button>
            )}
          </div>

          <div className="p-4 overflow-y-auto flex-1">
            <div className="grid grid-cols-4 sm:grid-cols-6 md:grid-cols-8 gap-2">
              {filteredSurfaces.slice(0, surfLimit).map((item) => {
                const title = [item.activity_name, item.official_name].filter(Boolean).join(" · ") || "官方花纹";
                return (
                  <button
                    key={`${item.theme_id}_${item.slot}`}
                    onClick={() => {
                      const ref = {
                        theme_id: item.theme_id,
                        slot: item.slot as SurfaceSlotKey,
                        texture_url: item.url || surfaceThumbUrl(item.theme_id, item.slot),
                      };
                      if (surfacePickerTarget.scope === "global") {
                        setGlobalSurfaceOverride(surfacePickerTarget.slot, ref);
                      } else if (surfacePickerTarget.scope === "cell") {
                        paintCellSurface(surfacePickerTarget.row, surfacePickerTarget.col, ref);
                      } else {
                        setSelectedSurfacePattern(ref);
                      }
                      setModal(null);
                    }}
                    className="group rounded-lg bg-[#172030] hover:bg-[#22314a] border border-[#26344a] hover:border-sky-400 p-1.5 text-left transition-colors cursor-pointer"
                    title={`${title} · ${SURFACE_SLOT_LABEL[item.slot]}`}
                  >
                    <img
                      src={item.url || surfaceThumbUrl(item.theme_id, item.slot)}
                      alt={title}
                      loading="lazy"
                      className="w-full aspect-square object-cover rounded bg-[#0b0f17]"
                    />
                    <div className="mt-1 text-[10px] text-slate-200 truncate">{item.activity_name || item.official_name || "场景"}</div>
                    <div className="text-[9px] text-slate-400 truncate">{SURFACE_SLOT_LABEL[item.slot]}</div>
                  </button>
                );
              })}
            </div>
            {filteredSurfaces.length > surfLimit && (
              <div className="mt-4 flex justify-center">
                <button
                  onClick={() => setSurfLimit((n) => n + 96)}
                  className="px-4 py-1.5 rounded-md bg-[#182233] hover:bg-[#24334d] border border-[#2d3e59] text-xs text-sky-300 cursor-pointer"
                >
                  加载更多（剩余 {filteredSurfaces.length - surfLimit} 款）
                </button>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
