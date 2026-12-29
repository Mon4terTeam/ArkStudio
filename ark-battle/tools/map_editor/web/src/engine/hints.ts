import type { ComponentHint, ThemeSummary } from "../types/catalog";
import type { EditorProject, VisionModeType } from "../types/project";

const VISION_CN: Record<VisionModeType, string> = {
  none: "关闭",
  night: "夜战视野",
  pollute: "污染遮罩",
  fog: "战争迷雾",
  sight: "视野监测",
  "night+pollute": "夜战与污染",
};

const VALID_VISION: ReadonlySet<string> = new Set(["night", "pollute", "fog", "sight", "night+pollute"]);

export function computeLocalComponentHints(project: EditorProject, themes: ThemeSummary[] = []): ComponentHint[] {
  const hints: ComponentHint[] = [];
  const camType = project.components?.camera?.type || "none";
  const visMode = project.components?.vision?.mode || "none";

  if ((project.width > 16 || project.height > 12) && camType === "none") {
    hints.push({
      id: "hint:large_map_camera",
      kind: "camera",
      message: `当前地图尺寸较大（${project.width}×${project.height}），如需自由拖动浏览，可手动启用「自由拖拽视角」`,
      action_label: "手动启用",
      patch: {
        components: {
          camera: { type: "draggable", view_level: 2 },
        },
      },
    });
  }

  if (visMode === "none") {
    const themeVision = new Map<string, VisionModeType>();
    for (const t of themes) {
      const m = (t.highlight_camera_mode || "").toLowerCase();
      if (VALID_VISION.has(m)) themeVision.set(t.canonical_id, m as VisionModeType);
    }

    const needed = new Set<VisionModeType>();
    for (const m of project.stacked_mechanics || []) {
      const sug = themeVision.get(m);
      if (sug) needed.add(sug);
    }
    for (const t of project.tiles || []) {
      if (t.tile_key.startsWith("tile_pollution_")) needed.add("pollute");
    }
    let suggested: VisionModeType | null = null;
    if (needed.has("night") && needed.has("pollute")) suggested = "night+pollute";
    else if (needed.has("fog")) suggested = "fog";
    else if (needed.has("night")) suggested = "night";
    else if (needed.has("pollute")) suggested = "pollute";
    else if (needed.has("sight")) suggested = "sight";

    if (suggested) {
      hints.push({
        id: `hint:vision_${suggested}`,
        kind: "vision",
        message: `当前地图包含对应环境机制，如需展示视野或污染效果，可手动启用「${VISION_CN[suggested]}」`,
        action_label: "手动启用",
        patch: {
          components: {
            vision: { mode: suggested },
          },
        },
      });
    }
  }

  return hints;
}
