import React, { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Camera,
  ChevronDown,
  ChevronRight,
  Compass,
  Eye,
  EyeOff,
  Film,
  MapPin,
  Plus,
  RotateCcw,
  Search,
  Sparkles,
  Trash2,
} from "lucide-react";
import { tileThumbUrl } from "../api/client";
import { computeLocalComponentHints } from "../engine/hints";
import {
  CAMERA_FOV_MAX,
  CAMERA_FOV_MIN,
  CAMERA_MODE_OPTIONS,
  CAMERA_VIEW_LEVELS,
  CAMERA_VIEW_MODE_OPTIONS,
  DEFAULT_CAMERA_FOV,
  DEFAULT_CUSTOM_CAMERA_VIEW_POS,
  DIRECTION_LABELS,
  DIRECTOR_ACTION_LABELS,
  DIRECTOR_OP_LABELS,
  DIRECTOR_TRIGGER_LABELS,
  REGION_PALETTE,
  VISION_MODE_OPTIONS,
  formatBuildableLabel,
  formatHeightLabel,
  formatThemeDisplayName,
} from "../engine/labels";
import { useCatalogStore } from "../store/catalogStore";
import { useProjectStore } from "../store/projectStore";
import { useSessionStore } from "../store/sessionStore";
import { useWorkspaceStore } from "../store/workspaceStore";
import type {
  CameraComponentSpec,
  CameraViewMode,
  DirectorAction,
  DirectorCondition,
  DirectorRule,
  DirectorTrigger,
  EnemyLevelType,
} from "../types/project";

const CameraFramingControls: React.FC<{
  cam: CameraComponentSpec;
  onChange: (next: CameraComponentSpec) => void;
}> = ({ cam, onChange }) => {
  const rawMode = String(cam.view_mode || "auto").trim().toLowerCase();
  const currentOpt =
    CAMERA_VIEW_MODE_OPTIONS.find((o) => o.value === rawMode) || CAMERA_VIEW_MODE_OPTIONS[0];
  const viewMode: CameraViewMode = currentOpt.value;
  const isCustom = viewMode === "custom";
  const isOverridden =
    viewMode !== "auto" || cam.view_pos !== undefined || cam.fov !== undefined;

  const effPos: [number, number, number] =
    Array.isArray(cam.view_pos) && cam.view_pos.length === 3
      ? [
          Number.isFinite(cam.view_pos[0]) ? cam.view_pos[0] : DEFAULT_CUSTOM_CAMERA_VIEW_POS[0],
          Number.isFinite(cam.view_pos[1]) ? cam.view_pos[1] : DEFAULT_CUSTOM_CAMERA_VIEW_POS[1],
          Number.isFinite(cam.view_pos[2]) ? cam.view_pos[2] : DEFAULT_CUSTOM_CAMERA_VIEW_POS[2],
        ]
      : [...DEFAULT_CUSTOM_CAMERA_VIEW_POS];
  const effFov =
    typeof cam.fov === "number" && Number.isFinite(cam.fov) ? cam.fov : DEFAULT_CAMERA_FOV;

  const [posDraft, setPosDraft] = useState<[string, string, string]>([
    String(effPos[0]),
    String(effPos[1]),
    String(effPos[2]),
  ]);
  const [fovDraft, setFovDraft] = useState<string>(String(effFov));

  useEffect(() => {
    setPosDraft([String(effPos[0]), String(effPos[1]), String(effPos[2])]);
  }, [effPos[0], effPos[1], effPos[2]]);

  useEffect(() => {
    setFovDraft(String(effFov));
  }, [effFov]);

  const handleModeChange = (nextMode: CameraViewMode) => {
    const next: CameraComponentSpec = { ...cam, view_mode: nextMode };
    if (nextMode === "custom") {
      const seedPos =
        Array.isArray(cam.view_pos) && cam.view_pos.length === 3
          ? ([...cam.view_pos] as [number, number, number])
          : currentOpt.pos
          ? ([...currentOpt.pos] as [number, number, number])
          : ([...DEFAULT_CUSTOM_CAMERA_VIEW_POS] as [number, number, number]);
      next.view_pos = seedPos;
    } else {
      delete next.view_pos;
      delete next.fov;
    }
    onChange(next);
  };

  const handleResetAuto = () => {
    const next: CameraComponentSpec = { ...cam, view_mode: "auto" };
    delete next.view_pos;
    delete next.fov;
    onChange(next);
  };

  const commitPosAxis = (axis: 0 | 1 | 2, raw: string, resetOnInvalid: boolean) => {
    const num = Number(raw);
    if (raw.trim() !== "" && Number.isFinite(num)) {
      const nextPos: [number, number, number] = [effPos[0], effPos[1], effPos[2]];
      nextPos[axis] = Math.round(num * 100) / 100;
      onChange({ ...cam, view_mode: "custom", view_pos: nextPos });
    } else if (resetOnInvalid) {
      setPosDraft([String(effPos[0]), String(effPos[1]), String(effPos[2])]);
    }
  };

  const commitFov = (raw: string, clampNow: boolean) => {
    const trimmed = raw.trim();
    if (trimmed === "") {
      if (clampNow) {
        const next: CameraComponentSpec = { ...cam, view_mode: "custom" };
        delete next.fov;
        onChange(next);
        setFovDraft(String(DEFAULT_CAMERA_FOV));
      }
      return;
    }
    const num = Number(trimmed);
    if (!Number.isFinite(num)) {
      if (clampNow) setFovDraft(String(effFov));
      return;
    }
    if (!clampNow && (num < CAMERA_FOV_MIN || num > CAMERA_FOV_MAX)) {
      return;
    }
    const clamped = Math.max(CAMERA_FOV_MIN, Math.min(CAMERA_FOV_MAX, Math.round(num * 10) / 10));
    const next: CameraComponentSpec = { ...cam, view_mode: "custom" };
    if (Math.abs(clamped - DEFAULT_CAMERA_FOV) < 1e-4) {
      delete next.fov;
    } else {
      next.fov = clamped;
    }
    onChange(next);
    if (clampNow) setFovDraft(String(clamped));
  };

  return (
    <div className="p-2.5 rounded-lg bg-[#141c2a] border border-[#243044] space-y-2">
      <div className="flex items-center justify-between gap-2">
        <label className="text-[11px] font-medium text-slate-300">镜头视角（构图档位）</label>
        {isOverridden && (
          <button
            type="button"
            onClick={handleResetAuto}
            title="重置回自动适配 (Auto)"
            className="px-1.5 py-0.5 rounded bg-[#1b273b] hover:bg-[#243550] border border-[#2e4263] text-[10px] text-sky-300 inline-flex items-center gap-1 cursor-pointer"
          >
            <RotateCcw className="w-2.5 h-2.5" />
            <span>重置 Auto</span>
          </button>
        )}
      </div>

      <select
        value={viewMode}
        onChange={(e) => handleModeChange(e.target.value as CameraViewMode)}
        aria-label="镜头视角档位"
        className="w-full px-2 py-1 text-xs rounded bg-[#0e141f] border border-[#243044] text-slate-200 outline-none focus:border-sky-400"
      >
        {CAMERA_VIEW_MODE_OPTIONS.map((opt) => (
          <option key={opt.value} value={opt.value}>
            {opt.label}
          </option>
        ))}
      </select>

      {!isCustom && (
        <div className="text-[10px] text-slate-400 leading-relaxed flex items-center justify-between gap-2">
          <span>
            {cam.type === "scripted_move" && viewMode === "auto"
              ? "Auto 保持推镜默认基准；选定档位或自定义可覆盖初始视角"
              : currentOpt.desc}
          </span>
          {currentOpt.pos && (
            <span className="font-mono text-[10px] text-slate-300 shrink-0 tabular-nums">
              ({currentOpt.pos[0]}, {currentOpt.pos[1]}, {currentOpt.pos[2]})
            </span>
          )}
        </div>
      )}

      {isCustom && (
        <div className="space-y-2 pt-1 border-t border-[#1f2b3f]">
          <div className="space-y-1">
            <div className="flex items-center justify-between text-[10px] text-slate-400">
              <span>局部坐标（X / Y / Z）</span>
              <span className="font-mono text-slate-500">默认 (0, -5.6, -8.92)</span>
            </div>
            <div className="grid grid-cols-3 gap-1.5">
              {(["X", "Y", "Z"] as const).map((axisLabel, idx) => {
                const axis = idx as 0 | 1 | 2;
                return (
                  <label key={axisLabel} className="space-y-0.5">
                    <span className="text-[10px] font-mono text-slate-400">{axisLabel}</span>
                    <input
                      type="number"
                      step={0.1}
                      value={posDraft[axis]}
                      onChange={(e) => {
                        const raw = e.target.value;
                        setPosDraft((prev) => {
                          const next: [string, string, string] = [prev[0], prev[1], prev[2]];
                          next[axis] = raw;
                          return next;
                        });
                        commitPosAxis(axis, raw, false);
                      }}
                      onBlur={(e) => commitPosAxis(axis, e.target.value, true)}
                      aria-label={`镜头 ${axisLabel} 坐标`}
                      className="w-full px-2 py-1 text-xs font-mono rounded bg-[#0e141f] border border-[#243044] focus:border-sky-400 text-slate-200 tabular-nums outline-none"
                    />
                  </label>
                );
              })}
            </div>
          </div>

          <div className="flex items-center justify-between gap-2">
            <label className="text-[11px] text-slate-400 shrink-0" htmlFor="camera-fov-input">
              视场角 FOV（{CAMERA_FOV_MIN}–{CAMERA_FOV_MAX}°）
            </label>
            <input
              id="camera-fov-input"
              type="number"
              min={CAMERA_FOV_MIN}
              max={CAMERA_FOV_MAX}
              step={1}
              value={fovDraft}
              onChange={(e) => {
                const raw = e.target.value;
                setFovDraft(raw);
                commitFov(raw, false);
              }}
              onBlur={(e) => commitFov(e.target.value, true)}
              className="w-20 px-2 py-1 text-xs font-mono text-right rounded bg-[#0e141f] border border-[#243044] focus:border-sky-400 text-slate-200 tabular-nums outline-none"
            />
          </div>
        </div>
      )}
    </div>
  );
};

export const Layer2Panel: React.FC = () => {
  const project = useProjectStore((s) => s.project);
  const themes = useCatalogStore((s) => s.themes);
  const tilesCatalog = useCatalogStore((s) => s.tilesCatalog);
  const trapsCatalog = useCatalogStore((s) => s.trapsCatalog);

  const activeTool = useWorkspaceStore((s) => s.activeTool);
  const setActiveLayer = useWorkspaceStore((s) => s.setActiveLayer);
  const setActiveTool = useWorkspaceStore((s) => s.setActiveTool);
  const selectedFuncTileKey = useWorkspaceStore((s) => s.selectedFuncTileKey);
  const setSelectedFuncTileKey = useWorkspaceStore((s) => s.setSelectedFuncTileKey);
  const selectedTrapId = useWorkspaceStore((s) => s.selectedTrapId);
  const setSelectedTrapId = useWorkspaceStore((s) => s.setSelectedTrapId);
  const selectedTrapDir = useWorkspaceStore((s) => s.selectedTrapDir);
  const setSelectedTrapDir = useWorkspaceStore((s) => s.setSelectedTrapDir);
  const selectedRegionName = useWorkspaceStore((s) => s.selectedRegionName);
  const setSelectedRegionName = useWorkspaceStore((s) => s.setSelectedRegionName);
  const setSelection = useWorkspaceStore((s) => s.setSelection);
  const dismissedHintIds = useWorkspaceStore((s) => s.dismissedHintIds);
  const dismissHint = useWorkspaceStore((s) => s.dismissHint);
  const applyHintPatch = useProjectStore((s) => s.applyHintPatch);
  const showToast = useSessionStore((s) => s.showToast);
  const setCameraComponent = useProjectStore((s) => s.setCameraComponent);
  const setVisionComponent = useProjectStore((s) => s.setVisionComponent);
  const showRegions2D = useWorkspaceStore((s) => s.showRegions2D);
  const hiddenRegions2D = useWorkspaceStore((s) => s.hiddenRegions2D);
  const toggleShowRegions2D = useWorkspaceStore((s) => s.toggleShowRegions2D);
  const toggleRegionHidden2D = useWorkspaceStore((s) => s.toggleRegionHidden2D);
  const showAllRegions2D = useWorkspaceStore((s) => s.showAllRegions2D);
  const mutateProject = useProjectStore((s) => s.mutateProject);

  const [mechQuery, setMechQuery] = useState("");
  const [tileQuery, setTileQuery] = useState("");
  const [tileCat, setTileCat] = useState<string>("全部");
  const [trapQuery, setTrapQuery] = useState("");
  const [onlyHiddenTraps, setOnlyHiddenTraps] = useState(false);
  const [newRegionName, setNewRegionName] = useState("");
  const [newVarKey, setNewVarKey] = useState("");
  const [newVarVal, setNewVarVal] = useState("0");
  const [expandedRuleId, setExpandedRuleId] = useState<string | null>(null);

  const hints = useMemo(() => {
    if (!project) return [];
    return computeLocalComponentHints(project, themes).filter((h) => !dismissedHintIds.includes(h.id));
  }, [project, themes, dismissedHintIds]);

  const themeMap = useMemo(() => {
    const m = new Map<string, (typeof themes)[number]>();
    for (const t of themes) m.set(t.canonical_id, t);
    return m;
  }, [themes]);

  const filteredMechThemes = useMemo(() => {
    const q = mechQuery.trim().toLowerCase();
    return themes
      .filter((t) => {
        if (!q) return true;
        return (
          (t.activity_name || "").toLowerCase().includes(q) ||
          (t.official_name || "").toLowerCase().includes(q) ||
          (t.official_code || "").toLowerCase().includes(q)
        );
      })
      .slice(0, 40);
  }, [themes, mechQuery]);

  const functionalTiles = useMemo(
    () => tilesCatalog.filter((t) => t.is_functional !== false && t.category !== "基础地形"),
    [tilesCatalog]
  );

  const filteredTiles = useMemo(() => {
    const q = tileQuery.trim().toLowerCase();
    return functionalTiles.filter((t) => {
      if (tileCat !== "全部" && t.category !== tileCat) return false;
      if (!q) return true;
      return (
        (t.name || "").toLowerCase().includes(q) ||
        (t.description || "").toLowerCase().includes(q) ||
        t.tile_key.toLowerCase().includes(q)
      );
    });
  }, [functionalTiles, tileQuery, tileCat]);

  const filteredTraps = useMemo(() => {
    const q = trapQuery.trim().toLowerCase();
    return trapsCatalog.filter((t) => {
      if (onlyHiddenTraps && !t.hidden_controller) return false;
      if (!q) return true;
      return (
        (t.name || "").toLowerCase().includes(q) ||
        (t.description || "").toLowerCase().includes(q) ||
        (t.summary || "").toLowerCase().includes(q)
      );
    });
  }, [trapsCatalog, trapQuery, onlyHiddenTraps]);

  if (!project) return null;

  const cam = project.components.camera;
  const vis = project.components.vision;
  const regionNames = Object.keys(project.regions);
  const extras = (project.imported_level_extras || {}) as Record<string, unknown>;
  const importedRunes = Array.isArray(extras.runes) ? (extras.runes as Record<string, unknown>[]) : [];
  const importedBuffs = Array.isArray(extras.global_buffs) ? (extras.global_buffs as Record<string, unknown>[]) : [];
  const importedCamPlugin = typeof extras.camera_plugin === "string" ? extras.camera_plugin.trim() : "";
  const importedOpera = typeof extras.opera_config === "string" ? extras.opera_config.trim() : "";
  const hasImportedScripts =
    importedRunes.length > 0 || importedBuffs.length > 0 || Boolean(importedCamPlugin) || Boolean(importedOpera);

  const addDirectorRule = () => {
    const id = `阶段规则_${project.director.length + 1}`;
    const newRule: DirectorRule = {
      id,
      once: true,
      on: { event: "time", at: 15 },
      if: [],
      do: [
        {
          action: "tile.set_state",
          region: regionNames[0] || "",
          visible: true,
          buildable: "MELEE",
          passable: true,
          transition: { type: "dissolve", duration: 1.0 },
        },
      ],
    };
    mutateProject((draft) => {
      draft.director.push(newRule);
    });
    setExpandedRuleId(id);
  };

  const updateRule = (idx: number, updater: (r: DirectorRule) => void) => {
    mutateProject((draft) => {
      if (draft.director[idx]) updater(draft.director[idx]);
    });
  };

  const toolTitleMap: Record<string, string> = {
    select: "全局镜头、视野与活动机制",
    env_config: "全局镜头、视野与活动机制",
    paint_func_tile: "功能地块库",
    place_trap: "战场装置库",
    paint_region: "命名区域与阶段规则",
    erase_region: "擦除区域与阶段规则",
  };
  const activeToolTitle = toolTitleMap[activeTool] || "控制层配置";

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Focused Tool Header */}
      <div className="px-3 py-2 border-b border-[#243044] bg-[#0e141f] flex items-center justify-between shrink-0">
        <span className="text-xs font-semibold text-amber-300">{activeToolTitle}</span>
      </div>

      {/* Non-binding Chinese Component Hint Banner */}
      {hints.length > 0 && (
        <div className="p-2 border-b border-amber-500/30 bg-amber-500/10 space-y-1.5 shrink-0">
          {hints.map((h) => (
            <div key={h.id} className="text-[11px] text-amber-100 space-y-1.5">
              <div className="flex items-start gap-1.5">
                <AlertTriangle className="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
                <span className="leading-relaxed">{h.message}</span>
              </div>
              <div className="flex items-center justify-end gap-2">
                <button
                  onClick={() => dismissHint(h.id)}
                  className="px-2 py-0.5 rounded text-slate-300 hover:text-white hover:bg-white/10"
                >
                  忽略
                </button>
                <button
                  onClick={() => {
                    if (applyHintPatch(h)) showToast("已按建议手动启用对应组件", "ok");
                  }}
                  className="px-2.5 py-0.5 rounded bg-amber-500 hover:bg-amber-400 text-slate-950 font-medium"
                >
                  {h.action_label}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="flex-1 overflow-y-auto p-3 space-y-4">
        {(activeTool === "env_config" || activeTool === "select") && (
          <>
            {/* Explicit Camera Component */}
            <section className="space-y-2">
              <h3 className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                <Camera className="w-3.5 h-3.5 text-sky-400" />
                地图镜头模式
              </h3>
              <div className="space-y-1.5">
                {CAMERA_MODE_OPTIONS.map((opt) => {
                  const active = cam.type === opt.value;
                  return (
                    <button
                      key={opt.value}
                      onClick={() =>
                        setCameraComponent({
                          ...cam,
                          type: opt.value,
                          view_level: opt.value === "draggable" ? cam.view_level ?? 2 : cam.view_level,
                          move_time: opt.value === "scripted_move" ? cam.move_time ?? 1.2 : cam.move_time,
                        })
                      }
                      className={`w-full text-left p-2 rounded-lg border transition-all ${
                        active
                          ? "border-sky-400 bg-sky-500/15"
                          : "border-[#232f42] bg-[#151d2b] hover:border-slate-500"
                      }`}
                    >
                      <div className="text-xs font-medium text-slate-100">{opt.label}</div>
                      <div className="text-[11px] text-slate-400 mt-0.5">{opt.desc}</div>
                    </button>
                  );
                })}
              </div>

              {cam.type === "draggable" && (
                <div className="p-2.5 rounded-lg bg-[#141c2a] border border-[#243044] space-y-2">
                  <div className="space-y-1">
                    <label className="text-[11px] text-slate-400">初始镜头高度档位</label>
                    <select
                      value={cam.view_level ?? 2}
                      onChange={(e) => setCameraComponent({ ...cam, view_level: Number(e.target.value) })}
                      className="w-full px-2 py-1 text-xs rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                    >
                      {CAMERA_VIEW_LEVELS.map((lv) => (
                        <option key={lv.value} value={lv.value}>
                          {lv.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="text-[11px] text-slate-400">开局聚焦行</label>
                      <input
                        type="number"
                        value={cam.start_grid?.[0] ?? Math.floor(project.height / 2)}
                        onChange={(e) =>
                          setCameraComponent({
                            ...cam,
                            start_grid: [Number(e.target.value), cam.start_grid?.[1] ?? Math.floor(project.width / 2)],
                          })
                        }
                        className="w-full mt-0.5 px-2 py-1 text-xs rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-slate-400">开局聚焦列</label>
                      <input
                        type="number"
                        value={cam.start_grid?.[1] ?? Math.floor(project.width / 2)}
                        onChange={(e) =>
                          setCameraComponent({
                            ...cam,
                            start_grid: [cam.start_grid?.[0] ?? Math.floor(project.height / 2), Number(e.target.value)],
                          })
                        }
                        className="w-full mt-0.5 px-2 py-1 text-xs rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                      />
                    </div>
                  </div>
                </div>
              )}

              {cam.type === "scripted_move" && (
                <div className="p-2.5 rounded-lg bg-[#141c2a] border border-[#243044] space-y-2">
                  <div>
                    <label className="text-[11px] text-slate-400">默认平滑推镜耗时（秒）</label>
                    <input
                      type="number"
                      step={0.1}
                      min={0}
                      value={cam.move_time ?? 1.2}
                      onChange={(e) => setCameraComponent({ ...cam, move_time: Number(e.target.value) })}
                      className="w-full mt-0.5 px-2 py-1 text-xs rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                    />
                  </div>
                  <div className="space-y-1">
                    <label className="text-[11px] text-slate-400">开局镜头焦点偏移（X / Y / Z）</label>
                    <div className="grid grid-cols-3 gap-1.5">
                      {[0, 1, 2].map((axis) => {
                        const off = cam.origin_offset || [0, 0, 0];
                        return (
                          <input
                            key={axis}
                            type="number"
                            step={0.5}
                            value={off[axis] ?? 0}
                            onChange={(e) => {
                              const next: [number, number, number] = [off[0] ?? 0, off[1] ?? 0, off[2] ?? 0];
                              next[axis] = Number(e.target.value);
                              setCameraComponent({ ...cam, origin_offset: next });
                            }}
                            className="px-2 py-1 text-xs rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                          />
                        );
                      })}
                    </div>
                  </div>
                  <div className="text-[11px] text-slate-400">
                    可设 X 偏移聚焦初始区域，再配合阶段规则中的「镜头平滑推镜移动」转场。
                  </div>
                </div>
              )}

              {cam.type !== "draggable" && (
                <CameraFramingControls cam={cam} onChange={setCameraComponent} />
              )}
            </section>

            {/* Inherited Official Stage Scripts Summary (when remixing an official stage) */}
            {hasImportedScripts && (
              <section className="p-2.5 rounded-lg bg-[#141c2a] border border-amber-500/35 space-y-2">
                <div className="text-xs font-semibold text-amber-200 flex items-center gap-1.5">
                  <Film className="w-3.5 h-3.5 text-amber-400" />
                  原关内置脚本
                </div>
                <div className="text-[11px] text-slate-400 leading-relaxed space-y-1">
                  {(importedRunes.length > 0 || importedBuffs.length > 0) && (
                    <div>
                      • 环境脚本：{importedRunes.length} 条环境规则
                      {importedBuffs.length > 0 ? `、${importedBuffs.length} 条全局效果` : ""}
                    </div>
                  )}
                  {(importedCamPlugin || importedOpera) && (
                    <div>• 镜头演出：已保留原关内置转场镜头脚本</div>
                  )}
                </div>
                <div className="space-y-1 pt-1 border-t border-[#223047]">
                  {(importedRunes.length > 0 || importedBuffs.length > 0) && (
                    <label className="flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={Boolean(project.options?.disable_imported_runes)}
                        onChange={(e) =>
                          mutateProject((draft) => {
                            draft.options.disable_imported_runes = e.target.checked;
                          })
                        }
                        className="accent-amber-400"
                      />
                      <span>停用原关环境脚本</span>
                    </label>
                  )}
                  {(importedCamPlugin || importedOpera) && (
                    <label className="flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={Boolean(project.options?.disable_imported_camera_plugin)}
                        onChange={(e) =>
                          mutateProject((draft) => {
                            draft.options.disable_imported_camera_plugin = e.target.checked;
                          })
                        }
                        className="accent-amber-400"
                      />
                      <span>停用原关镜头演出</span>
                    </label>
                  )}
                  <button
                    type="button"
                    onClick={() => setActiveLayer(4)}
                    className="w-full mt-1.5 px-2.5 py-1.5 rounded-md bg-violet-600/25 hover:bg-violet-600/40 border border-violet-500/45 text-[11px] font-medium text-violet-200 flex items-center justify-center gap-1.5 cursor-pointer"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    <span>前往 ④ 词条层编辑</span>
                  </button>
                </div>
              </section>
            )}

            {/* Explicit Vision Component */}
            <section className="space-y-2">
              <h3 className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                <Eye className="w-3.5 h-3.5 text-purple-400" />
                视野与环境遮罩
              </h3>
              <div className="space-y-1.5">
                {VISION_MODE_OPTIONS.map((opt) => {
                  const active = vis.mode === opt.value;
                  return (
                    <button
                      key={opt.value}
                      onClick={() => setVisionComponent({ mode: opt.value })}
                      className={`w-full text-left p-2 rounded-lg border transition-all ${
                        active
                          ? "border-purple-400 bg-purple-500/15"
                          : "border-[#232f42] bg-[#151d2b] hover:border-slate-500"
                      }`}
                    >
                      <div className="text-xs font-medium text-slate-100">{opt.label}</div>
                      <div className="text-[11px] text-slate-400 mt-0.5">{opt.desc}</div>
                    </button>
                  );
                })}
              </div>
            </section>

            {/* Global Activity Mechanics Stacking */}
            <section className="space-y-2">
              <h3 className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                <Sparkles className="w-3.5 h-3.5 text-amber-400" />
                全局活动机制叠加（已选 {project.stacked_mechanics.length}）
              </h3>
              {project.stacked_mechanics.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {project.stacked_mechanics.map((mid) => {
                    const t = themeMap.get(mid);
                    return (
                      <span
                        key={mid}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] bg-amber-500/20 text-amber-200 border border-amber-500/40"
                      >
                        {t ? t.activity_name || t.official_name : "活动机制"}
                        <button
                          onClick={() =>
                            mutateProject((draft) => {
                              draft.stacked_mechanics = draft.stacked_mechanics.filter((x) => x !== mid);
                            })
                          }
                          className="hover:text-white"
                        >
                          ×
                        </button>
                      </span>
                    );
                  })}
                </div>
              )}
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
                <input
                  value={mechQuery}
                  onChange={(e) => setMechQuery(e.target.value)}
                  placeholder="搜索并叠加官方活动全局机制…"
                  className="w-full pl-8 pr-2 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200 focus:outline-none focus:border-sky-500"
                />
              </div>
              <div className="max-h-32 overflow-y-auto space-y-1 pr-0.5">
                {filteredMechThemes.map((t) => {
                  const checked = project.stacked_mechanics.includes(t.canonical_id);
                  return (
                    <label
                      key={t.canonical_id}
                      className={`flex items-center gap-2 px-2 py-1 rounded border text-xs cursor-pointer ${
                        checked
                          ? "border-amber-500/50 bg-amber-500/10 text-amber-200"
                          : "border-[#1f2a3c] bg-[#141c29] text-slate-300 hover:border-slate-500"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          mutateProject((draft) => {
                            if (checked) {
                              draft.stacked_mechanics = draft.stacked_mechanics.filter((x) => x !== t.canonical_id);
                            } else {
                              draft.stacked_mechanics.push(t.canonical_id);
                            }
                          })
                        }
                        className="accent-amber-400"
                      />
                      <span className="truncate flex-1">{formatThemeDisplayName(t)}</span>
                    </label>
                  );
                })}
              </div>
            </section>
          </>
        )}

        {activeTool === "paint_func_tile" && (
          <>
            {/* Functional Tiles */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-300">功能地块（{functionalTiles.length}）</h3>
              </div>
              <div className="flex flex-wrap gap-1">
                {["全部", "增益与环境", "位移与机关", "水体与流沙", "生态与特殊", "活动机制"].map((c) => (
                  <button
                    key={c}
                    onClick={() => setTileCat(c)}
                    className={`px-1.5 py-0.5 rounded text-[10px] ${
                      tileCat === c ? "bg-sky-500/25 text-sky-300 border border-sky-500/40" : "bg-[#151d2b] text-slate-400 hover:text-slate-200 border border-transparent"
                    }`}
                  >
                    {c}
                  </button>
                ))}
              </div>
              <input
                value={tileQuery}
                onChange={(e) => setTileQuery(e.target.value)}
                placeholder="搜索功能地块名称或效果…"
                className="w-full px-2.5 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200 focus:outline-none focus:border-sky-500"
              />
              <div className="grid grid-cols-3 gap-1.5 pr-0.5">
                {filteredTiles.map((t) => {
                  const isSel = activeTool === "paint_func_tile" && selectedFuncTileKey === t.tile_key;
                  return (
                    <button
                      key={t.tile_key}
                      onClick={() => setSelectedFuncTileKey(t.tile_key)}
                      title={`${t.name}${t.description ? `\n${t.description}` : ""}`}
                      className={`rounded-lg border p-1 flex flex-col items-center gap-1 transition-all ${
                        isSel
                          ? "border-sky-400 bg-sky-500/20"
                          : "border-[#232f42] bg-[#151d2c] hover:border-slate-500"
                      }`}
                    >
                      <div className="w-full aspect-square rounded bg-[#0c111a] overflow-hidden flex items-center justify-center">
                        <img
                          src={t.thumb_url || tileThumbUrl(t.tile_key)}
                          alt=""
                          loading="lazy"
                          className="w-full h-full object-contain"
                        />
                      </div>
                      <span className="text-[10px] text-slate-200 truncate w-full text-center">{t.name}</span>
                      <span className="text-[9px] text-slate-500 truncate w-full text-center">
                        {formatHeightLabel(t.height_type)}·{formatBuildableLabel(t.buildable_type)}
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          </>
        )}

        {activeTool === "place_trap" && (
          <>
            {/* 173 Official Traps */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-300">战场装置（{trapsCatalog.length}）</h3>
                <label className="flex items-center gap-1 text-[11px] text-slate-400 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={onlyHiddenTraps}
                    onChange={(e) => setOnlyHiddenTraps(e.target.checked)}
                    className="accent-amber-400"
                  />
                  仅隐形控制器
                </label>
              </div>
              <div className="flex items-center gap-1.5">
                <input
                  value={trapQuery}
                  onChange={(e) => setTrapQuery(e.target.value)}
                  placeholder="搜索装置名称…"
                  className="flex-1 min-w-0 px-2.5 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200 focus:outline-none focus:border-sky-500"
                />
                <div className="flex items-center gap-0.5 bg-[#141c2a] border border-[#243044] rounded p-0.5">
                  <Compass className="w-3 h-3 text-slate-500 mx-0.5" />
                  {(["UP", "RIGHT", "DOWN", "LEFT"] as const).map((d) => (
                    <button
                      key={d}
                      onClick={() => setSelectedTrapDir(d)}
                      title={`朝向：${DIRECTION_LABELS[d]}`}
                      className={`px-1 py-0.5 text-[10px] rounded ${
                        selectedTrapDir === d ? "bg-amber-500 text-slate-950 font-semibold" : "text-slate-400 hover:text-white"
                      }`}
                    >
                      {d === "UP" ? "↑" : d === "RIGHT" ? "→" : d === "DOWN" ? "↓" : "←"}
                    </button>
                  ))}
                </div>
              </div>
              <div className="grid grid-cols-3 gap-1.5 pr-0.5">
                {filteredTraps.slice(0, 120).map((tr) => {
                  const isSel = activeTool === "place_trap" && selectedTrapId === tr.trap_id;
                  return (
                    <button
                      key={tr.trap_id}
                      onClick={() => setSelectedTrapId(tr.trap_id)}
                      title={`${tr.name}${tr.description ? `\n${tr.description}` : ""}`}
                      className={`rounded-lg border p-1 flex flex-col items-center gap-1 transition-all ${
                        isSel
                          ? "border-amber-400 bg-amber-500/20"
                          : "border-[#232f42] bg-[#151d2c] hover:border-slate-500"
                      }`}
                    >
                      <div className="w-12 h-12 rounded bg-[#0c111a] overflow-hidden flex items-center justify-center">
                        {tr.icon_url ? (
                          <img
                            src={tr.icon_url}
                            alt=""
                            loading="lazy"
                            className="w-full h-full object-cover"
                          />
                        ) : (
                          <span className="text-xs font-semibold text-amber-300/80">
                            {(tr.name || "装").slice(0, 2)}
                          </span>
                        )}
                      </div>
                      <span className="text-[10px] text-slate-200 truncate w-full text-center">{tr.name}</span>
                    </button>
                  );
                })}
              </div>
            </section>
          </>
        )}

        {(activeTool === "paint_region" || activeTool === "erase_region") && (
          <>
            {/* Named Regions */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                  <MapPin className="w-3.5 h-3.5 text-sky-400" />
                  命名区域（{regionNames.length}）
                </h3>
                <span className="text-[11px] text-slate-500">供规则精准控制</span>
              </div>
              {regionNames.length > 0 && (
                <div className="flex items-center justify-between gap-2 px-2.5 py-2 rounded-lg bg-[#141d2c] border border-[#23324a]">
                  <div className="min-w-0">
                    <div className="text-xs font-medium text-slate-200">画布选区显示</div>
                    <div className="text-[10px] text-slate-500">
                      {showRegions2D
                        ? `已显示 ${regionNames.filter((rn) => !hiddenRegions2D[rn]).length}/${regionNames.length}（不影响规则生效）`
                        : "已隐藏全部选区（不影响规则生效）"}
                    </div>
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    {showRegions2D && regionNames.some((rn) => hiddenRegions2D[rn]) && (
                      <button
                        type="button"
                        onClick={showAllRegions2D}
                        className="px-2 py-1 rounded-md border border-[#2a3850] bg-[#101724] hover:border-amber-400/50 text-[10px] text-amber-200 cursor-pointer"
                      >
                        全部显示
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={toggleShowRegions2D}
                      className={`px-2 py-1 rounded-md border text-[11px] flex items-center gap-1 shrink-0 cursor-pointer transition-colors ${
                        showRegions2D
                          ? "border-amber-400/60 bg-amber-500/20 text-amber-200"
                          : "border-[#2a3850] bg-[#101724] text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      {showRegions2D ? <Eye className="w-3.5 h-3.5" /> : <EyeOff className="w-3.5 h-3.5" />}
                      <span>{showRegions2D ? "隐藏选区" : "显示选区"}</span>
                    </button>
                  </div>
                </div>
              )}
              <div className="flex gap-1.5">
                <input
                  value={newRegionName}
                  onChange={(e) => setNewRegionName(e.target.value)}
                  placeholder="新建区域名（如：外环扩图区）"
                  className="flex-1 px-2 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200 focus:outline-none focus:border-sky-500"
                />
                <button
                  onClick={() => {
                    const nm = newRegionName.trim() || `区域_${regionNames.length + 1}`;
                    mutateProject((draft) => {
                      if (!draft.regions[nm]) draft.regions[nm] = { rects: [], tiles: [] };
                    });
                    setSelectedRegionName(nm);
                    setActiveTool("paint_region");
                    setNewRegionName("");
                  }}
                  className="px-2 py-1 rounded bg-sky-600 hover:bg-sky-500 text-white text-xs flex items-center gap-1"
                >
                  <Plus className="w-3.5 h-3.5" />
                  新建
                </button>
              </div>
              <div className="space-y-1">
                {regionNames.map((rn, idx) => {
                  const reg = project.regions[rn];
                  const count = (reg.tiles?.length || 0) + (reg.rects?.length || 0);
                  const col = REGION_PALETTE[idx % REGION_PALETTE.length];
                  const active = selectedRegionName === rn && activeTool === "paint_region";
                  const isHidden = !showRegions2D || Boolean(hiddenRegions2D[rn]);
                  return (
                    <div
                      key={rn}
                      className={`flex items-center justify-between gap-1 px-2 py-1.5 rounded border text-xs ${
                        active
                          ? "border-sky-400 bg-sky-500/15"
                          : "border-[#232f42] bg-[#151d2b] hover:border-slate-500"
                      } ${isHidden ? "opacity-55" : ""}`}
                    >
                      <button
                        onClick={() => {
                          setSelectedRegionName(rn);
                          setActiveTool("paint_region");
                          setSelection({ kind: "region", name: rn });
                        }}
                        className="flex items-center gap-2 min-w-0 flex-1 text-left"
                      >
                        <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: col }} />
                        <span className="truncate text-slate-100">{rn}</span>
                        <span className="text-[10px] text-slate-500 shrink-0">{count} 处</span>
                      </button>
                      <div className="flex items-center gap-0.5 shrink-0">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            if (!showRegions2D) {
                              toggleShowRegions2D();
                              if (hiddenRegions2D[rn]) toggleRegionHidden2D(rn);
                            } else {
                              toggleRegionHidden2D(rn);
                            }
                          }}
                          title={isHidden ? `在画布中显示选区「${rn}」` : `在画布中隐藏选区「${rn}」`}
                          className="p-0.5 text-slate-400 hover:text-amber-300 cursor-pointer"
                        >
                          {isHidden ? (
                            <EyeOff className="w-3.5 h-3.5 text-slate-500" />
                          ) : (
                            <Eye className="w-3.5 h-3.5 text-amber-400" />
                          )}
                        </button>
                        <button
                          onClick={() =>
                            mutateProject((draft) => {
                              delete draft.regions[rn];
                            })
                          }
                          title={`删除选区「${rn}」`}
                          className="p-0.5 text-slate-500 hover:text-rose-400 cursor-pointer"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>

            {/* Stage Variables */}
            <section className="space-y-2">
              <h3 className="text-xs font-semibold text-slate-300">阶段变量（{Object.keys(project.vars).length}）</h3>
              <div className="flex gap-1">
                <input
                  value={newVarKey}
                  onChange={(e) => setNewVarKey(e.target.value)}
                  placeholder="变量名"
                  className="flex-1 min-w-0 px-2 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200"
                />
                <input
                  value={newVarVal}
                  onChange={(e) => setNewVarVal(e.target.value)}
                  placeholder="初值"
                  className="w-16 px-2 py-1 text-xs rounded bg-[#151d2b] border border-[#243044] text-slate-200"
                />
                <button
                  onClick={() => {
                    const k = newVarKey.trim();
                    if (!k) return;
                    const parsed =
                      newVarVal === "true" ? true : newVarVal === "false" ? false : Number.isNaN(Number(newVarVal)) ? newVarVal : Number(newVarVal);
                    mutateProject((draft) => {
                      draft.vars[k] = parsed;
                    });
                    setNewVarKey("");
                  }}
                  className="px-2 py-1 rounded bg-[#1d283b] hover:bg-[#27354f] text-slate-200 text-xs"
                >
                  添加
                </button>
              </div>
              {Object.entries(project.vars).length > 0 && (
                <div className="space-y-1">
                  {Object.entries(project.vars).map(([k, v]) => (
                    <div
                      key={k}
                      className="flex items-center justify-between px-2 py-1 rounded bg-[#151d2b] border border-[#232f42] text-xs"
                    >
                      <span className="text-slate-200 truncate">
                        {k} = <span className="text-sky-300">{String(v)}</span>
                      </span>
                      <button
                        onClick={() =>
                          mutateProject((draft) => {
                            delete draft.vars[k];
                          })
                        }
                        className="text-slate-500 hover:text-rose-400"
                      >
                        <Trash2 className="w-3 h-3" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </section>

            {/* Card-based Director Rule Editor */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                  <Film className="w-3.5 h-3.5 text-amber-400" />
                  阶段规则编排（{project.director.length}）
                </h3>
                <button
                  onClick={addDirectorRule}
                  className="px-2 py-0.5 rounded bg-amber-500 hover:bg-amber-400 text-slate-950 font-medium text-[11px] flex items-center gap-1"
                >
                  <Plus className="w-3 h-3" />
                  新增规则
                </button>
              </div>

              {project.director.length === 0 ? (
                <div className="p-3 rounded-lg border border-dashed border-[#2a3850] text-center text-xs text-slate-400 space-y-1">
                  <div>暂无自定义阶段规则</div>
                  <div className="text-[11px] text-slate-500">
                    {hasImportedScripts
                      ? "已保留原关脚本，可继续添加规则"
                      : "支持按时间/波次/血量触发扩图、坍塌、改地形、推镜与分支刷怪"}
                  </div>
                </div>
              ) : (
                <div className="space-y-2">
                  {project.director.map((rule, rIdx) => {
                    const isOpen = expandedRuleId === rule.id;
                    return (
                      <div key={`${rule.id}_${rIdx}`} className="rounded-lg border border-[#26354d] bg-[#141c2a] overflow-hidden">
                        {/* Card header */}
                        <div
                          onClick={() => setExpandedRuleId(isOpen ? null : rule.id)}
                          className="flex items-center gap-1.5 px-2.5 py-2 bg-[#182233] cursor-pointer hover:bg-[#1e2a3f]"
                        >
                          {isOpen ? <ChevronDown className="w-3.5 h-3.5 text-slate-400" /> : <ChevronRight className="w-3.5 h-3.5 text-slate-400" />}
                          <span className="text-xs font-medium text-slate-100 truncate flex-1">{rule.id}</span>
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-300 shrink-0">
                            {DIRECTOR_TRIGGER_LABELS[rule.on.event] || rule.on.event}
                          </span>
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              mutateProject((draft) => {
                                draft.director.splice(rIdx, 1);
                              });
                            }}
                            className="p-0.5 text-slate-500 hover:text-rose-400"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>

                        {isOpen && (
                          <div className="p-2.5 space-y-3 text-xs border-t border-[#233046]">
                            {/* Rule metadata */}
                            <div className="flex items-center gap-2">
                              <input
                                value={rule.id}
                                onChange={(e) =>
                                  updateRule(rIdx, (r) => {
                                    r.id = e.target.value;
                                  })
                                }
                                className="flex-1 px-2 py-1 rounded bg-[#0e141f] border border-[#243044] text-slate-200 text-xs"
                              />
                              <label className="flex items-center gap-1 text-[11px] text-slate-300 shrink-0">
                                <input
                                  type="checkbox"
                                  checked={rule.once}
                                  onChange={(e) =>
                                    updateRule(rIdx, (r) => {
                                      r.once = e.target.checked;
                                    })
                                  }
                                  className="accent-sky-400"
                                />
                                仅一次
                              </label>
                            </div>

                            {/* WHEN trigger */}
                            <div className="p-2 rounded bg-[#0f1623] border border-[#212d42] space-y-1.5">
                              <div className="text-[11px] font-semibold text-sky-300">当（触发时机）</div>
                              <select
                                value={rule.on.event}
                                onChange={(e) => {
                                  const ev = e.target.value as DirectorTrigger["event"];
                                  updateRule(rIdx, (r) => {
                                    r.on = { event: ev };
                                    if (ev === "time") r.on.at = 15;
                                    if (ev === "periodic") {
                                      r.on.interval = 10;
                                      r.on.start_delay = 5;
                                    }
                                    if (ev === "wave_start" || ev === "wave_clear") r.on.wave = 1;
                                    if (ev === "unit_hp_below") {
                                      r.on.unit = "";
                                      r.on.ratio = 0.5;
                                    }
                                    if (ev === "unit_phase_change") {
                                      r.on.unit = "";
                                      r.on.phase = 1;
                                    }
                                    if (ev === "unit_dead") {
                                      r.on.unit = "";
                                      r.on.count = 1;
                                    }
                                    if (ev === "var_changed") {
                                      r.on.key = Object.keys(project.vars)[0] || "阶段";
                                      r.on.equals = 1;
                                    }
                                    if (ev === "custom_event") r.on.name = "阶段切换";
                                  });
                                }}
                                className="w-full px-2 py-1 rounded bg-[#151e2e] border border-[#26344c] text-slate-200 text-xs"
                              >
                                {Object.entries(DIRECTOR_TRIGGER_LABELS).map(([k, lbl]) => (
                                  <option key={k} value={k}>
                                    {lbl}
                                  </option>
                                ))}
                              </select>

                              {rule.on.event === "time" && (
                                <div className="flex items-center gap-2">
                                  <span className="text-[11px] text-slate-400">战斗第</span>
                                  <input
                                    type="number"
                                    step={0.5}
                                    value={rule.on.at ?? 0}
                                    onChange={(e) => updateRule(rIdx, (r) => (r.on.at = Number(e.target.value)))}
                                    className="w-20 px-2 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-slate-200"
                                  />
                                  <span className="text-[11px] text-slate-400">秒</span>
                                </div>
                              )}
                              {rule.on.event === "periodic" && (
                                <div className="grid grid-cols-2 gap-1.5">
                                  <input
                                    type="number"
                                    placeholder="间隔秒"
                                    value={rule.on.interval ?? 10}
                                    onChange={(e) => updateRule(rIdx, (r) => (r.on.interval = Number(e.target.value)))}
                                    className="px-2 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-slate-200"
                                  />
                                  <input
                                    type="number"
                                    placeholder="首次延迟"
                                    value={rule.on.start_delay ?? 0}
                                    onChange={(e) => updateRule(rIdx, (r) => (r.on.start_delay = Number(e.target.value)))}
                                    className="px-2 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-slate-200"
                                  />
                                </div>
                              )}
                              {(rule.on.event === "wave_start" || rule.on.event === "wave_clear") && (
                                <div className="flex items-center gap-2">
                                  <span className="text-[11px] text-slate-400">波次序号</span>
                                  <input
                                    type="number"
                                    min={1}
                                    value={rule.on.wave ?? 1}
                                    onChange={(e) => updateRule(rIdx, (r) => (r.on.wave = Number(e.target.value)))}
                                    className="w-20 px-2 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-slate-200"
                                  />
                                </div>
                              )}
                              {(rule.on.event === "unit_hp_below" ||
                                rule.on.event === "unit_phase_change" ||
                                rule.on.event === "unit_dead") && (
                                <div className="grid grid-cols-2 gap-1.5">
                                  <input
                                    value={rule.on.unit || ""}
                                    onChange={(e) => updateRule(rIdx, (r) => (r.on.unit = e.target.value))}
                                    placeholder="目标单位代号"
                                    className="px-2 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-slate-200"
                                  />
                                  {rule.on.event === "unit_hp_below" && (
                                    <input
                                      type="number"
                                      step={0.05}
                                      min={0}
                                      max={1}
                                      value={rule.on.ratio ?? 0.5}
                                      onChange={(e) => updateRule(rIdx, (r) => (r.on.ratio = Number(e.target.value)))}
                                      placeholder="血量比例"
                                      className="px-2 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-slate-200"
                                    />
                                  )}
                                  {rule.on.event === "unit_phase_change" && (
                                    <input
                                      type="number"
                                      min={1}
                                      value={rule.on.phase ?? 1}
                                      onChange={(e) => updateRule(rIdx, (r) => (r.on.phase = Number(e.target.value)))}
                                      placeholder="阶段序号"
                                      className="px-2 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-slate-200"
                                    />
                                  )}
                                  {rule.on.event === "unit_dead" && (
                                    <input
                                      type="number"
                                      min={1}
                                      value={rule.on.count ?? 1}
                                      onChange={(e) => updateRule(rIdx, (r) => (r.on.count = Number(e.target.value)))}
                                      placeholder="击败数量"
                                      className="px-2 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-slate-200"
                                    />
                                  )}
                                </div>
                              )}
                              {rule.on.event === "var_changed" && (
                                <div className="grid grid-cols-2 gap-1.5">
                                  <input
                                    value={rule.on.key || ""}
                                    onChange={(e) => updateRule(rIdx, (r) => (r.on.key = e.target.value))}
                                    placeholder="变量名"
                                    className="px-2 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-slate-200"
                                  />
                                  <input
                                    value={String(rule.on.equals ?? "")}
                                    onChange={(e) => updateRule(rIdx, (r) => (r.on.equals = e.target.value))}
                                    placeholder="目标值"
                                    className="px-2 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-slate-200"
                                  />
                                </div>
                              )}
                              {rule.on.event === "custom_event" && (
                                <input
                                  value={rule.on.name || ""}
                                  onChange={(e) => updateRule(rIdx, (r) => (r.on.name = e.target.value))}
                                  placeholder="自定义信号名称"
                                  className="w-full px-2 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-slate-200"
                                />
                              )}
                            </div>

                            {/* IF Conditions */}
                            <div className="p-2 rounded bg-[#0f1623] border border-[#212d42] space-y-1.5">
                              <div className="flex items-center justify-between">
                                <span className="text-[11px] font-semibold text-purple-300">若（附加条件）</span>
                                <button
                                  onClick={() =>
                                    updateRule(rIdx, (r) => {
                                      if (!r.if) r.if = [];
                                      r.if.push({ var: Object.keys(project.vars)[0] || "阶段", op: "eq", value: 1 });
                                    })
                                  }
                                  className="text-[10px] text-purple-300 hover:text-purple-200"
                                >
                                  + 添加条件
                                </button>
                              </div>
                              {(rule.if || []).map((cond, cIdx) => (
                                <div key={cIdx} className="flex items-center gap-1">
                                  <input
                                    value={cond.var}
                                    onChange={(e) =>
                                      updateRule(rIdx, (r) => {
                                        if (r.if) r.if[cIdx].var = e.target.value;
                                      })
                                    }
                                    className="flex-1 min-w-0 px-1.5 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-[11px]"
                                  />
                                  <select
                                    value={cond.op}
                                    onChange={(e) =>
                                      updateRule(rIdx, (r) => {
                                        if (r.if) r.if[cIdx].op = e.target.value as DirectorCondition["op"];
                                      })
                                    }
                                    className="px-1 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-[11px]"
                                  >
                                    {Object.entries(DIRECTOR_OP_LABELS).map(([k, lbl]) => (
                                      <option key={k} value={k}>
                                        {lbl}
                                      </option>
                                    ))}
                                  </select>
                                  <input
                                    value={String(cond.value)}
                                    onChange={(e) =>
                                      updateRule(rIdx, (r) => {
                                        if (!r.if) return;
                                        const raw = e.target.value;
                                        r.if[cIdx].value = Number.isNaN(Number(raw)) ? raw : Number(raw);
                                      })
                                    }
                                    className="w-12 px-1.5 py-0.5 rounded bg-[#151e2e] border border-[#26344c] text-[11px]"
                                  />
                                  <button
                                    onClick={() =>
                                      updateRule(rIdx, (r) => {
                                        r.if?.splice(cIdx, 1);
                                      })
                                    }
                                    className="text-slate-500 hover:text-rose-400"
                                  >
                                    ×
                                  </button>
                                </div>
                              ))}
                            </div>

                            {/* DO Actions */}
                            <div className="p-2 rounded bg-[#0f1623] border border-[#212d42] space-y-2">
                              <div className="flex items-center justify-between">
                                <span className="text-[11px] font-semibold text-amber-300">执行（动作序列）</span>
                                <button
                                  onClick={() =>
                                    updateRule(rIdx, (r) => {
                                      r.do.push({
                                        action: "tile.set_tile_type",
                                        region: regionNames[0] || "",
                                        tile_key: "tile_hole",
                                        height_type: "LOWLAND",
                                        buildable: "NONE",
                                        passable: true,
                                      });
                                    })
                                  }
                                  className="text-[10px] text-amber-300 hover:text-amber-200"
                                >
                                  + 添加动作
                                </button>
                              </div>

                              {rule.do.map((act, aIdx) => (
                                <div key={aIdx} className="p-2 rounded bg-[#151e2e] border border-[#26344c] space-y-1.5">
                                  <div className="flex items-center gap-1">
                                    <select
                                      value={act.action}
                                      onChange={(e) => {
                                        const nextType = e.target.value as DirectorAction["action"];
                                        updateRule(rIdx, (r) => {
                                          r.do[aIdx] = { action: nextType, delay: r.do[aIdx].delay || 0 };
                                        });
                                      }}
                                      className="flex-1 min-w-0 px-1.5 py-1 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-100"
                                    >
                                      {Object.entries(DIRECTOR_ACTION_LABELS).map(([k, lbl]) => (
                                        <option key={k} value={k}>
                                          {lbl}
                                        </option>
                                      ))}
                                    </select>
                                    <button
                                      onClick={() =>
                                        updateRule(rIdx, (r) => {
                                          r.do.splice(aIdx, 1);
                                        })
                                      }
                                      className="p-0.5 text-slate-500 hover:text-rose-400"
                                    >
                                      <Trash2 className="w-3 h-3" />
                                    </button>
                                  </div>

                                  <div className="flex items-center gap-2 text-[11px] text-slate-400">
                                    <span>延迟</span>
                                    <input
                                      type="number"
                                      step={0.1}
                                      min={0}
                                      value={act.delay ?? 0}
                                      onChange={(e) =>
                                        updateRule(rIdx, (r) => {
                                          r.do[aIdx].delay = Number(e.target.value);
                                        })
                                      }
                                      className="w-16 px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-slate-200"
                                    />
                                    <span>秒</span>
                                  </div>

                                  {/* Action-specific parameters */}
                                  {(act.action === "tile.set_state" || act.action === "tile.set_tile_type") && (
                                    <div className="space-y-1.5">
                                      <select
                                        value={typeof act.region === "string" ? act.region : ""}
                                        onChange={(e) =>
                                          updateRule(rIdx, (r) => {
                                            r.do[aIdx].region = e.target.value;
                                          })
                                        }
                                        className="w-full px-1.5 py-1 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200"
                                      >
                                        <option value="">选择目标命名区域…</option>
                                        {regionNames.map((rn) => (
                                          <option key={rn} value={rn}>
                                            区域：{rn}
                                          </option>
                                        ))}
                                      </select>

                                      {act.action === "tile.set_tile_type" && (
                                        <div className="grid grid-cols-2 gap-1.5">
                                          <select
                                            value={act.tile_key || "tile_hole"}
                                            onChange={(e) =>
                                              updateRule(rIdx, (r) => {
                                                r.do[aIdx].tile_key = e.target.value;
                                              })
                                            }
                                            className="px-1.5 py-1 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200"
                                          >
                                            <option value="tile_hole">地穴深坑</option>
                                            <option value="tile_wall">远程高台</option>
                                            <option value="tile_road">近战地面</option>
                                            <option value="tile_forbidden">不可部署高台</option>
                                            <option value="tile_healing">医疗符文</option>
                                            <option value="tile_infection">活性源石</option>
                                            <option value="tile_defup">特种战术点</option>
                                            {tilesCatalog
                                              .filter(
                                                (t) =>
                                                  ![
                                                    "tile_hole",
                                                    "tile_wall",
                                                    "tile_road",
                                                    "tile_forbidden",
                                                    "tile_healing",
                                                    "tile_infection",
                                                    "tile_defup",
                                                  ].includes(t.tile_key)
                                              )
                                              .map((t) => (
                                                <option key={t.tile_key} value={t.tile_key}>
                                                  {t.name}
                                                </option>
                                              ))}
                                          </select>
                                          <select
                                            value={act.height_type || "LOWLAND"}
                                            onChange={(e) =>
                                              updateRule(rIdx, (r) => {
                                                r.do[aIdx].height_type = e.target.value as "LOWLAND" | "HIGHLAND";
                                              })
                                            }
                                            className="px-1.5 py-1 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200"
                                          >
                                            <option value="LOWLAND">低地高度</option>
                                            <option value="HIGHLAND">高台高度</option>
                                          </select>
                                        </div>
                                      )}

                                      <div className="grid grid-cols-2 gap-1.5">
                                        <select
                                          value={act.buildable || "MELEE"}
                                          onChange={(e) =>
                                            updateRule(rIdx, (r) => {
                                              r.do[aIdx].buildable = e.target.value as DirectorAction["buildable"];
                                            })
                                          }
                                          className="px-1.5 py-1 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200"
                                        >
                                          <option value="NONE">不可部署</option>
                                          <option value="MELEE">近战位</option>
                                          <option value="RANGED">远程位</option>
                                          <option value="ALL">近战与远程</option>
                                        </select>
                                        <label className="flex items-center gap-1.5 px-1.5 text-[11px] text-slate-300">
                                          <input
                                            type="checkbox"
                                            checked={act.passable ?? true}
                                            onChange={(e) =>
                                              updateRule(rIdx, (r) => {
                                                r.do[aIdx].passable = e.target.checked;
                                              })
                                            }
                                            className="accent-sky-400"
                                          />
                                          允许通行
                                        </label>
                                      </div>

                                      {act.action === "tile.set_state" && (
                                        <div className="grid grid-cols-2 gap-1.5">
                                          <label className="flex items-center gap-1.5 px-1.5 text-[11px] text-slate-300">
                                            <input
                                              type="checkbox"
                                              checked={act.visible ?? true}
                                              onChange={(e) =>
                                                updateRule(rIdx, (r) => {
                                                  r.do[aIdx].visible = e.target.checked;
                                                })
                                              }
                                              className="accent-sky-400"
                                            />
                                            区域可见（取消为坍塌）
                                          </label>
                                          <select
                                            value={act.transition?.type || "dissolve"}
                                            onChange={(e) =>
                                              updateRule(rIdx, (r) => {
                                                r.do[aIdx].transition = {
                                                  type: e.target.value as "instant" | "dissolve",
                                                  duration: r.do[aIdx].transition?.duration ?? 1.0,
                                                };
                                              })
                                            }
                                            className="px-1.5 py-1 rounded bg-[#0e141f] border border-[#243044] text-[11px] text-slate-200"
                                          >
                                            <option value="dissolve">溶解渐变</option>
                                            <option value="instant">瞬时切换</option>
                                          </select>
                                        </div>
                                      )}
                                    </div>
                                  )}

                                  {act.action === "visual_layer.set_active" && (
                                    <div className="grid grid-cols-2 gap-1.5">
                                      <select
                                        value={act.layer || ""}
                                        onChange={(e) =>
                                          updateRule(rIdx, (r) => {
                                            r.do[aIdx].layer = e.target.value;
                                          })
                                        }
                                        className="px-1.5 py-1 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                      >
                                        <option value="">选择装饰图层…</option>
                                        {project.visual_layers.map((vl) => (
                                          <option key={vl.name} value={vl.name}>
                                            {vl.name}
                                          </option>
                                        ))}
                                      </select>
                                      <label className="flex items-center gap-1.5 text-[11px] text-slate-300">
                                        <input
                                          type="checkbox"
                                          checked={act.visible ?? true}
                                          onChange={(e) =>
                                            updateRule(rIdx, (r) => {
                                              r.do[aIdx].visible = e.target.checked;
                                            })
                                          }
                                          className="accent-sky-400"
                                        />
                                        显示该图层
                                      </label>
                                    </div>
                                  )}

                                  {act.action === "camera.move" && (
                                    <div className="grid grid-cols-3 gap-1.5">
                                      <input
                                        type="number"
                                        placeholder="目标行"
                                        value={act.target_grid?.[0] ?? Math.floor(project.height / 2)}
                                        onChange={(e) =>
                                          updateRule(rIdx, (r) => {
                                            r.do[aIdx].target_grid = [
                                              Number(e.target.value),
                                              r.do[aIdx].target_grid?.[1] ?? Math.floor(project.width / 2),
                                            ];
                                          })
                                        }
                                        className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                      />
                                      <input
                                        type="number"
                                        placeholder="目标列"
                                        value={act.target_grid?.[1] ?? Math.floor(project.width / 2)}
                                        onChange={(e) =>
                                          updateRule(rIdx, (r) => {
                                            r.do[aIdx].target_grid = [
                                              r.do[aIdx].target_grid?.[0] ?? Math.floor(project.height / 2),
                                              Number(e.target.value),
                                            ];
                                          })
                                        }
                                        className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                      />
                                      <input
                                        type="number"
                                        step={0.1}
                                        placeholder="时长秒"
                                        value={act.duration ?? 1.2}
                                        onChange={(e) =>
                                          updateRule(rIdx, (r) => {
                                            r.do[aIdx].duration = Number(e.target.value);
                                          })
                                        }
                                        className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                      />
                                    </div>
                                  )}

                                  {act.action === "units.clear" && (
                                    <div className="space-y-1.5">
                                      <div className="grid grid-cols-2 gap-1.5">
                                        <select
                                          value={act.characters?.mode || "force_withdraw"}
                                          onChange={(e) =>
                                            updateRule(rIdx, (r) => {
                                              r.do[aIdx].characters = {
                                                mode: e.target.value as "none" | "force_withdraw" | "kill",
                                                respawn_ratio: r.do[aIdx].characters?.respawn_ratio ?? 0.5,
                                              };
                                            })
                                          }
                                          className="px-1.5 py-1 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                        >
                                          <option value="none">干员不处理</option>
                                          <option value="force_withdraw">干员强制撤离</option>
                                          <option value="kill">干员直接退场</option>
                                        </select>
                                        <input
                                          type="number"
                                          step={0.1}
                                          min={0}
                                          max={1}
                                          placeholder="再部署倍率"
                                          value={act.characters?.respawn_ratio ?? 0.5}
                                          onChange={(e) =>
                                            updateRule(rIdx, (r) => {
                                              r.do[aIdx].characters = {
                                                mode: r.do[aIdx].characters?.mode || "force_withdraw",
                                                respawn_ratio: Number(e.target.value),
                                              };
                                            })
                                          }
                                          className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                        />
                                      </div>

                                      <div className="space-y-1 pt-1 border-t border-[#1e2a3f]">
                                        <select
                                          value={act.enemies?.mode || "none"}
                                          onChange={(e) => {
                                            const mode = e.target.value as "none" | "kill";
                                            updateRule(rIdx, (r) => {
                                              if (mode === "none") {
                                                r.do[aIdx].enemies = { mode: "none" };
                                              } else {
                                                r.do[aIdx].enemies = {
                                                  ...(r.do[aIdx].enemies || {}),
                                                  mode: "kill",
                                                };
                                              }
                                            });
                                          }}
                                          className="w-full px-1.5 py-1 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                        >
                                          <option value="none">敌人不处理</option>
                                          <option value="kill">清除场上敌人 (kill)</option>
                                        </select>

                                        {act.enemies?.mode === "kill" && (
                                          <div className="flex items-center justify-between gap-1.5 flex-wrap">
                                            <span className="text-[10px] text-slate-400">
                                              敌人层级（留空=全部）
                                            </span>
                                            <div className="flex items-center gap-1">
                                              {(
                                                [
                                                  { v: "NORMAL", label: "普通" },
                                                  { v: "ELITE", label: "精英" },
                                                  { v: "BOSS", label: "领袖" },
                                                ] as const
                                              ).map((lv) => {
                                                const mask = act.enemies?.enemy_level_mask || [];
                                                const active = mask.includes(lv.v);
                                                return (
                                                  <button
                                                    key={lv.v}
                                                    type="button"
                                                    onClick={() =>
                                                      updateRule(rIdx, (r) => {
                                                        const cur = r.do[aIdx].enemies?.enemy_level_mask || [];
                                                        const next: EnemyLevelType[] = active
                                                          ? cur.filter((x) => x !== lv.v)
                                                          : [...cur, lv.v];
                                                        if (!r.do[aIdx].enemies) {
                                                          r.do[aIdx].enemies = { mode: "kill" };
                                                        }
                                                        if (next.length === 0) {
                                                          delete r.do[aIdx].enemies!.enemy_level_mask;
                                                        } else {
                                                          r.do[aIdx].enemies!.enemy_level_mask = next;
                                                        }
                                                      })
                                                    }
                                                    className={`px-1.5 py-0.5 rounded border text-[10px] cursor-pointer transition-colors ${
                                                      active
                                                        ? "bg-rose-500/25 border-rose-400/70 text-rose-100 font-medium"
                                                        : "bg-[#0e141f] border-[#243044] text-slate-400 hover:text-slate-200"
                                                    }`}
                                                  >
                                                    {lv.label}
                                                  </button>
                                                );
                                              })}
                                            </div>
                                          </div>
                                        )}
                                      </div>
                                    </div>
                                  )}

                                  {act.action === "waves.trigger_branch" && (
                                    <>
                                      <input
                                        list="editor-branch-names-list"
                                        value={act.branch || ""}
                                        onChange={(e) =>
                                          updateRule(rIdx, (r) => {
                                            r.do[aIdx].branch = e.target.value;
                                          })
                                        }
                                        placeholder="分支波次名称"
                                        className="w-full px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                      />
                                      <datalist id="editor-branch-names-list">
                                        {Object.keys(project.branches || {}).map((bn) => (
                                          <option key={bn} value={bn} />
                                        ))}
                                      </datalist>
                                    </>
                                  )}

                                  {act.action === "routes.redirect" && (
                                    <div className="grid grid-cols-2 gap-1.5">
                                      <input
                                        value={act.enemy || ""}
                                        onChange={(e) =>
                                          updateRule(rIdx, (r) => {
                                            r.do[aIdx].enemy = e.target.value;
                                          })
                                        }
                                        placeholder="指定敌人代号（可空）"
                                        className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                      />
                                      <input
                                        type="number"
                                        min={0}
                                        value={act.route_index ?? 0}
                                        onChange={(e) =>
                                          updateRule(rIdx, (r) => {
                                            r.do[aIdx].route_index = Number(e.target.value);
                                          })
                                        }
                                        placeholder="改道路线序号"
                                        className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                      />
                                    </div>
                                  )}

                                  {(act.action === "predefined.activate" || act.action === "predefined.withdraw") && (
                                    <input
                                      value={act.alias || ""}
                                      onChange={(e) =>
                                        updateRule(rIdx, (r) => {
                                          r.do[aIdx].alias = e.target.value;
                                        })
                                      }
                                      placeholder="装置别名"
                                      className="w-full px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                    />
                                  )}

                                  {act.action === "audio.play_bgm" && (
                                    <input
                                      value={act.bgm || ""}
                                      onChange={(e) =>
                                        updateRule(rIdx, (r) => {
                                          r.do[aIdx].bgm = e.target.value;
                                        })
                                      }
                                      placeholder="背景音乐名称"
                                      className="w-full px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                    />
                                  )}

                                  {act.action === "lighting.set" && (
                                    <div className="grid grid-cols-2 gap-1.5">
                                      <input
                                        type="number"
                                        step={0.05}
                                        placeholder="曝光度"
                                        value={act.exposure ?? 0.85}
                                        onChange={(e) =>
                                          updateRule(rIdx, (r) => {
                                            r.do[aIdx].exposure = Number(e.target.value);
                                          })
                                        }
                                        className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                      />
                                      <input
                                        type="number"
                                        step={0.1}
                                        placeholder="过渡秒"
                                        value={act.duration ?? 1.5}
                                        onChange={(e) =>
                                          updateRule(rIdx, (r) => {
                                            r.do[aIdx].duration = Number(e.target.value);
                                          })
                                        }
                                        className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                      />
                                    </div>
                                  )}

                                  {act.action === "var.set" && (
                                    <div className="grid grid-cols-2 gap-1.5">
                                      <input
                                        value={act.key || ""}
                                        onChange={(e) =>
                                          updateRule(rIdx, (r) => {
                                            r.do[aIdx].key = e.target.value;
                                          })
                                        }
                                        placeholder="变量名"
                                        className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                      />
                                      <input
                                        value={String(act.value ?? "")}
                                        onChange={(e) =>
                                          updateRule(rIdx, (r) => {
                                            const raw = e.target.value;
                                            r.do[aIdx].value = Number.isNaN(Number(raw)) ? raw : Number(raw);
                                          })
                                        }
                                        placeholder="新值"
                                        className="px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                      />
                                    </div>
                                  )}

                                  {act.action === "event.emit" && (
                                    <input
                                      value={act.name || ""}
                                      onChange={(e) =>
                                        updateRule(rIdx, (r) => {
                                          r.do[aIdx].name = e.target.value;
                                        })
                                      }
                                      placeholder="自定义信号名"
                                      className="w-full px-1.5 py-0.5 rounded bg-[#0e141f] border border-[#243044] text-[11px]"
                                    />
                                  )}
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          </>
        )}
      </div>
    </div>
  );
};
