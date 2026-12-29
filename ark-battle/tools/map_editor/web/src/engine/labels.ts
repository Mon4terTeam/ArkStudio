import type {
  CameraModeType,
  CameraViewMode,
  DirectorAction,
  DirectorCondition,
  DirectorTrigger,
  EnemyApplyWay,
  EnemyImmunityKey,
  SurfaceSlotKey,
  VisionModeType,
} from "../types/project";
import { CHECKPOINT_TYPE, WAVE_ACTION_TYPE } from "../types/project";

export const SURFACE_SLOTS: { key: SurfaceSlotKey; label: string; desc: string }[] = [
  { key: "lowland_road", label: "可通行地面", desc: "普通近战部署与行进通道底纹" },
  { key: "lowland_floor", label: "不可部署地面", desc: "仅可通行不可部署地面底纹" },
  { key: "highland_top", label: "高台顶面", desc: "可部署远程干员高台顶面花纹" },
  { key: "highland_forbidden", label: "不可部署高台", desc: "禁部署高台与城墙顶面花纹" },
  { key: "highland_cliff", label: "高台立面", desc: "高台侧面与崖壁立面材质" },
  { key: "outer_skirt", label: "外围边缘", desc: "地图外框与过渡斜坡材质" },
  { key: "pit", label: "地穴井壁", desc: "凹陷地穴与深坑内部井壁" },
];

export const SURFACE_SLOT_LABEL: Record<SurfaceSlotKey, string> = {
  lowland_road: "可通行地面",
  lowland_floor: "不可部署地面",
  highland_top: "高台顶面",
  highland_forbidden: "不可部署高台",
  highland_cliff: "高台立面",
  outer_skirt: "外围边缘",
  pit: "地穴井壁",
};

export interface BaseTerrainPreset {
  tile_key: string;
  label: string;
  shortLabel: string;
  color: string;
  borderColor: string;
  height_type: number;
  buildable_type: number;
  passable_mask: number;
}

export const BASE_TERRAINS: BaseTerrainPreset[] = [
  {
    tile_key: "tile_road",
    label: "近战地面",
    shortLabel: "地面",
    color: "#6b7688",
    borderColor: "#8b98ad",
    height_type: 0,
    buildable_type: 1,
    passable_mask: 3,
  },
  {
    tile_key: "tile_floor",
    label: "禁部署地面",
    shortLabel: "通路",
    color: "#4a5363",
    borderColor: "#636f85",
    height_type: 0,
    buildable_type: 0,
    passable_mask: 3,
  },
  {
    tile_key: "tile_wall",
    label: "远程高台",
    shortLabel: "高台",
    color: "#8c96a8",
    borderColor: "#b8c4d9",
    height_type: 1,
    buildable_type: 2,
    passable_mask: 2,
  },
  {
    tile_key: "tile_forbidden",
    label: "禁部署高台",
    shortLabel: "墙体",
    color: "#394150",
    borderColor: "#505c70",
    height_type: 1,
    buildable_type: 0,
    passable_mask: 2,
  },
  {
    tile_key: "tile_start",
    label: "侵入点（红门）",
    shortLabel: "红门",
    color: "#b83232",
    borderColor: "#f87171",
    height_type: 0,
    buildable_type: 0,
    passable_mask: 3,
  },
  {
    tile_key: "tile_end",
    label: "保护目标（蓝门）",
    shortLabel: "蓝门",
    color: "#2563eb",
    borderColor: "#60a5fa",
    height_type: 0,
    buildable_type: 0,
    passable_mask: 3,
  },
  {
    tile_key: "tile_flystart",
    label: "空中侵入点",
    shortLabel: "空门",
    color: "#9d174d",
    borderColor: "#f472b6",
    height_type: 1,
    buildable_type: 0,
    passable_mask: 2,
  },
  {
    tile_key: "tile_hole",
    label: "地穴深坑",
    shortLabel: "地穴",
    color: "#151a24",
    borderColor: "#475569",
    height_type: 0,
    buildable_type: 0,
    passable_mask: 3,
  },
  {
    tile_key: "tile_empty",
    label: "虚空区域",
    shortLabel: "虚空",
    color: "#090c12",
    borderColor: "#1f2937",
    height_type: 0,
    buildable_type: 0,
    passable_mask: 2,
  },
];

export const CAMERA_MODE_OPTIONS: { value: CameraModeType; label: string; desc: string }[] = [
  { value: "none", label: "固定视角", desc: "标准关卡居中视野，适合常规尺寸地图" },
  { value: "draggable", label: "自由拖拽视角", desc: "支持鼠标自由拖动与缩放浏览，适合超大地图" },
  { value: "scripted_move", label: "剧本推镜转场", desc: "配合阶段规则平滑推镜切换多战场区域" },
];

export const CAMERA_VIEW_LEVELS: { value: number; label: string }[] = [
  { value: 0, label: "标准距离" },
  { value: 1, label: "广角远景" },
  { value: 2, label: "中景视野（推荐）" },
  { value: 3, label: "近景特写" },
  { value: 4, label: "高空俯视" },
];

export const DEFAULT_CUSTOM_CAMERA_VIEW_POS: [number, number, number] = [0, -5.6, -8.92];
export const DEFAULT_CAMERA_FOV = 40;
export const CAMERA_FOV_MIN = 20;
export const CAMERA_FOV_MAX = 65;

export const CAMERA_VIEW_MODE_OPTIONS: {
  value: CameraViewMode;
  label: string;
  desc: string;
  pos?: [number, number, number];
}[] = [
  {
    value: "auto",
    label: "自动适配 (Auto)",
    desc: "按地图尺寸自动匹配官方镜头档位（原关保留自带视角）",
  },
  {
    value: "default",
    label: "DEFAULT · 标准 (11×7)",
    desc: "官方常规档位",
    pos: [0, -4.81, -7.76],
  },
  {
    value: "medium",
    label: "MEDIUM · 中景 (10×7)",
    desc: "官方中景档位",
    pos: [0, -5.08, -8.04],
  },
  {
    value: "max",
    label: "MAX · 宽景 (12×8)",
    desc: "官方宽景档位",
    pos: [0, -5.6, -8.92],
  },
  {
    value: "ultimate",
    label: "ULTIMATE · 现代 (13×9)",
    desc: "官方现代宽景档位",
    pos: [0, -6.1, -9.78],
  },
  {
    value: "up",
    label: "UP · 高空 (15×11)",
    desc: "官方高空大视野档位",
    pos: [0, -7.96, -12.58],
  },
  {
    value: "custom",
    label: "自定义 (Custom)",
    desc: "手动设置镜头局部坐标 X / Y / Z 与 FOV",
  },
];

export const VISION_MODE_OPTIONS: { value: VisionModeType; label: string; desc: string }[] = [
  { value: "none", label: "关闭", desc: "全图常亮，不叠加特殊视野遮罩" },
  { value: "night", label: "夜战视野", desc: "暗夜光照范围与干员点亮遮罩" },
  { value: "pollute", label: "污染遮罩", desc: "农田病害与区域污染状态染色" },
  { value: "fog", label: "战争迷雾", desc: "未知区域迷雾覆盖与哨站开图" },
  { value: "sight", label: "视野监测", desc: "特殊敌方警戒与侦察视野范围" },
  { value: "night+pollute", label: "夜战与污染", desc: "同时启用夜战视野与污染遮罩" },
];

export const MOOD_LABELS: Record<string, string> = {
  clear_day: "晴朗白昼",
  golden_hour: "金色黄昏",
  overcast: "阴云微雨",
  moonlit_night: "清冷月夜",
  crimson_dusk: "赤红暮色",
  abyssal_blue: "深海幽蓝",
  volcanic_glow: "熔岩烈焰",
  lantern_festival: "灯火夜宴",
};

export const SHADOW_PROFILE_LABELS: Record<string, string> = {
  soft: "柔和阴影",
  balanced: "均衡阴影",
  crisp: "锐利阴影",
  dramatic: "戏剧强阴影",
};

export const PROFESSION_LABELS: Record<string, string> = {
  CASTER: "术师",
  TANK: "重装",
  PIONEER: "先锋",
  SNIPER: "狙击",
  WARRIOR: "近卫",
  MEDIC: "医疗",
  SUPPORT: "辅助",
  SPECIAL: "特种",
};

export const DIRECTOR_TRIGGER_LABELS: Record<DirectorTrigger["event"], string> = {
  battle_start: "战斗开始时",
  time: "到达指定时间",
  periodic: "按固定周期循环",
  wave_start: "某波次开始时",
  wave_clear: "某波次清空时",
  unit_hp_below: "指定单位血量低于阈值",
  unit_phase_change: "指定单位切换阶段",
  unit_dead: "指定单位被击败时",
  var_changed: "阶段变量满足值",
  custom_event: "收到自定义信号",
};

export const DIRECTOR_OP_LABELS: Record<DirectorCondition["op"], string> = {
  eq: "等于",
  ne: "不等于",
  gt: "大于",
  gte: "大于等于",
  lt: "小于",
  lte: "小于等于",
};

export const DIRECTOR_ACTION_LABELS: Record<DirectorAction["action"], string> = {
  "tile.set_state": "区域显隐与通行状态（扩图/坍塌）",
  "tile.set_tile_type": "运行时改变地块类型（地穴/高台/增益）",
  "visual_layer.set_active": "切换装饰视觉图层显隐",
  "camera.move": "镜头平滑推镜移动",
  "camera.shake": "镜头震动特效",
  "units.clear": "强制撤离/清场与缩短再部署",
  "waves.trigger_branch": "触发分支出怪波次",
  "waves.skip_wave": "跳过当前波次",
  "routes.redirect": "动态改变敌人行进路线",
  "predefined.activate": "激活预置装置或单位",
  "predefined.withdraw": "撤除预置装置或单位",
  "audio.play_bgm": "切换背景音乐",
  "audio.play_se": "播放音效信号",
  "lighting.set": "平滑切换光照氛围",
  "var.set": "修改阶段变量",
  "event.emit": "发送自定义信号",
};

export const CHECKPOINT_TYPE_OPTIONS: { value: number; label: string; shortLabel: string; color: string }[] = [
  { value: CHECKPOINT_TYPE.MOVE, label: "移动经过 (MOVE)", shortLabel: "移动经过", color: "#38bdf8" },
  { value: CHECKPOINT_TYPE.WAIT_FOR_SECONDS, label: "原地等待 (WAIT_FOR_SECONDS)", shortLabel: "原地等待", color: "#f59e0b" },
  { value: CHECKPOINT_TYPE.WAIT_FOR_PLAY_TIME, label: "等待全局时间 (WAIT_FOR_PLAY_TIME)", shortLabel: "等待全局", color: "#fb923c" },
  { value: CHECKPOINT_TYPE.WAIT_CURRENT_FRAGMENT_TIME, label: "等待片段时间 (WAIT_CURRENT_FRAGMENT_TIME)", shortLabel: "等待片段", color: "#eab308" },
  { value: CHECKPOINT_TYPE.WAIT_CURRENT_WAVE_TIME, label: "等待波次时间 (WAIT_CURRENT_WAVE_TIME)", shortLabel: "等待波次", color: "#facc15" },
  { value: CHECKPOINT_TYPE.DISAPPEAR, label: "隐身消失 (DISAPPEAR)", shortLabel: "隐身消失", color: "#a855f7" },
  { value: CHECKPOINT_TYPE.APPEAR_AT_POS, label: "传送现身 (APPEAR_AT_POS)", shortLabel: "传送现身", color: "#ec4899" },
  { value: CHECKPOINT_TYPE.ALERT, label: "警戒预警 (ALERT)", shortLabel: "警戒预警", color: "#ef4444" },
  { value: CHECKPOINT_TYPE.PATROL_MOVE, label: "巡逻移动 (PATROL_MOVE)", shortLabel: "巡逻移动", color: "#34d399" },
];

export const PASSTHROUGH_CHECKPOINT_LABELS: Record<number, string> = {
  [CHECKPOINT_TYPE.WAIT_BOSSRUSH_WAVE]: "等待引航波次 (WAIT_BOSSRUSH_WAVE · 透传)",
  [CHECKPOINT_TYPE.MAP_OFFSET_MOVE]: "偏移移动 (MAP_OFFSET_MOVE · 透传)",
  [CHECKPOINT_TYPE.INVALID]: "无效路点 (INVALID · 透传)",
};

export function getCheckpointTypeLabel(type: number): string {
  const hit = CHECKPOINT_TYPE_OPTIONS.find((o) => o.value === type);
  if (hit) return hit.label;
  return PASSTHROUGH_CHECKPOINT_LABELS[type] ?? `未知路点 (${type} · 透传)`;
}

export function isPositionalCheckpoint(type: number): boolean {
  return (
    type === CHECKPOINT_TYPE.MOVE ||
    type === CHECKPOINT_TYPE.APPEAR_AT_POS ||
    type === CHECKPOINT_TYPE.PATROL_MOVE ||
    type === CHECKPOINT_TYPE.MAP_OFFSET_MOVE
  );
}

export function isWaitCheckpoint(type: number): boolean {
  return (
    type === CHECKPOINT_TYPE.WAIT_FOR_SECONDS ||
    type === CHECKPOINT_TYPE.WAIT_FOR_PLAY_TIME ||
    type === CHECKPOINT_TYPE.WAIT_CURRENT_FRAGMENT_TIME ||
    type === CHECKPOINT_TYPE.WAIT_CURRENT_WAVE_TIME
  );
}

export function getWaitCheckpointTimeLabel(type: number): string {
  if (type === CHECKPOINT_TYPE.WAIT_FOR_PLAY_TIME) return "全局 >= (s)";
  if (type === CHECKPOINT_TYPE.WAIT_CURRENT_FRAGMENT_TIME) return "片段 >= (s)";
  if (type === CHECKPOINT_TYPE.WAIT_CURRENT_WAVE_TIME) return "波次 >= (s)";
  return "等待 (s)";
}

export interface WaveActionTypeMeta {
  value: number;
  code: string;
  label: string;
  shortLabel: string;
}

export const WAVE_ACTION_FIRST_CLASS_OPTIONS: WaveActionTypeMeta[] = [
  { value: WAVE_ACTION_TYPE.SPAWN, code: "SPAWN", label: "刷怪 (SPAWN)", shortLabel: "刷怪" },
  { value: WAVE_ACTION_TYPE.PREVIEW_CURSOR, code: "PREVIEW_CURSOR", label: "红线预览 (PREVIEW_CURSOR)", shortLabel: "红线预览" },
  { value: WAVE_ACTION_TYPE.ACTIVATE_PREDEFINED, code: "ACTIVATE_PREDEFINED", label: "激活装置 (ACTIVATE_PREDEFINED)", shortLabel: "激活装置" },
  { value: WAVE_ACTION_TYPE.TRIGGER_PREDEFINED, code: "TRIGGER_PREDEFINED", label: "触发装置技能 (TRIGGER_PREDEFINED)", shortLabel: "触发技能" },
  { value: WAVE_ACTION_TYPE.WITHDRAW_PREDEFINED, code: "WITHDRAW_PREDEFINED", label: "撤除装置 (WITHDRAW_PREDEFINED)", shortLabel: "撤除装置" },
  { value: WAVE_ACTION_TYPE.PLAY_BGM, code: "PLAY_BGM", label: "切换BGM (PLAY_BGM)", shortLabel: "切换BGM" },
];

export const WAVE_ACTION_ADVANCED_OPTIONS: WaveActionTypeMeta[] = [
  { value: WAVE_ACTION_TYPE.DISPLAY_ENEMY_INFO, code: "DISPLAY_ENEMY_INFO", label: "敌人弹窗 (DISPLAY_ENEMY_INFO)", shortLabel: "敌人弹窗" },
  { value: WAVE_ACTION_TYPE.BATTLE_EVENTS, code: "BATTLE_EVENTS", label: "关卡事件 (BATTLE_EVENTS)", shortLabel: "关卡事件" },
];

export const WAVE_ACTION_PASSTHROUGH_LABELS: Record<number, { code: string; label: string }> = {
  [WAVE_ACTION_TYPE.STORY]: { code: "STORY", label: "剧情 (STORY)" },
  [WAVE_ACTION_TYPE.TUTORIAL]: { code: "TUTORIAL", label: "教学 (TUTORIAL)" },
  [WAVE_ACTION_TYPE.PLAY_OPERA]: { code: "PLAY_OPERA", label: "演出 (PLAY_OPERA)" },
  [WAVE_ACTION_TYPE.DIALOG]: { code: "DIALOG", label: "对话 (DIALOG)" },
  [WAVE_ACTION_TYPE.SHOW_ALL_HIDDEN_CARDS]: { code: "SHOW_ALL_HIDDEN_CARDS", label: "显示隐藏卡牌 (SHOW_ALL_HIDDEN_CARDS)" },
  [WAVE_ACTION_TYPE.EMPTY]: { code: "EMPTY", label: "空动作 (EMPTY)" },
};

export function isPassthroughActionType(actionType: number): boolean {
  return actionType in WAVE_ACTION_PASSTHROUGH_LABELS;
}

export function getWaveActionTypeLabel(actionType: number): string {
  const first = WAVE_ACTION_FIRST_CLASS_OPTIONS.find((o) => o.value === actionType);
  if (first) return first.shortLabel;
  const adv = WAVE_ACTION_ADVANCED_OPTIONS.find((o) => o.value === actionType);
  if (adv) return adv.shortLabel;
  const pt = WAVE_ACTION_PASSTHROUGH_LABELS[actionType];
  if (pt) return pt.label;
  return `动作(${actionType})`;
}

export const ENEMY_IMMUNITY_OPTIONS: Array<{ key: EnemyImmunityKey; label: string }> = [
  { key: "stunImmune", label: "晕眩" },
  { key: "silenceImmune", label: "沉默" },
  { key: "sleepImmune", label: "沉睡" },
  { key: "frozenImmune", label: "冻结" },
  { key: "levitateImmune", label: "浮空" },
  { key: "disarmedCombatImmune", label: "战栗" },
  { key: "fearedImmune", label: "恐惧" },
  { key: "palsyImmune", label: "麻痹" },
  { key: "attractImmune", label: "诱导" },
  { key: "teleportImmune", label: "传送" },
  { key: "groundBoundImmune", label: "束缚" },
  { key: "isolateImmune", label: "孤立" },
];

export const ENEMY_APPLY_WAY_LABELS: Record<EnemyApplyWay, string> = {
  NONE: "无攻击",
  MELEE: "近战",
  RANGED: "远程",
  ALL: "近战与远程",
};

export const DIRECTION_LABELS: Record<string, string> = {
  UP: "向上",
  RIGHT: "向右",
  DOWN: "向下",
  LEFT: "向左",
};

export const REGION_PALETTE = [
  "#f97316", // vivid orange
  "#ec4899", // rose magenta
  "#eab308", // golden yellow
  "#84cc16", // lime green
  "#ef4444", // coral red
  "#c084fc", // bright violet
  "#f59e0b", // warm amber
  "#10b981", // emerald
];

export const ROUTE_PALETTE = [
  "#f97316",
  "#38bdf8",
  "#a855f7",
  "#22c55e",
  "#ec4899",
  "#eab308",
  "#14b8a6",
  "#ef4444",
];

export function formatThemeDisplayName(t: {
  activity_name?: string;
  official_name?: string;
  official_code?: string;
}): string {
  const parts: string[] = [];
  if (t.activity_name) parts.push(t.activity_name);
  if (t.official_name && t.official_name !== t.activity_name) parts.push(t.official_name);
  if (parts.length === 0 && t.official_code) parts.push(t.official_code);
  return parts.join(" · ") || "官方场景主题";
}

export function formatBuildableLabel(v: number): string {
  if (v === 1) return "近战";
  if (v === 2) return "远程";
  if (v === 3) return "近战/远程";
  return "不可部署";
}

export function formatHeightLabel(v: number): string {
  return v === 1 ? "高台" : "低地";
}

export function formatPassableLabel(v: number): string {
  if (v === 3) return "地面与飞行";
  if (v === 2) return "仅飞行";
  if (v === 1) return "仅地面";
  return "禁止通行";
}
