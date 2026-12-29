#!/usr/bin/env python3
"""Standardized 4-Panel Multi-Biome Verification Pipeline for Arknights Custom Maps.

For every configured showcase stage, runs:
  0. Auto-detected offline `import_vanilla_scene(scene_ab, out_dir)` (theme_dirs=None!)
  1. `<tag>_1_vanilla.png` : Official vanilla baseline (captured BEFORE custom_map_rebuild)
  2. `<tag>_2_repro.png`   : Pure-C++20 1:1 reproduction via unified Asset Palette + cell_overrides
  3. `<tag>_3_brushed.png` : Live cell-brushing / terrain edit on the exact same map_config.json
  4. `<tag>_4_drag.png`    : Native MeshTileGraphic deployment drag highlight verification

Outputs `gallery_manifest.json` into the preview directory for the searchable 4-panel gallery.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import copy
import json
import queue
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "ark-battle/src"))
sys.path.insert(0, str(REPO_ROOT / "ark-battle/tools"))

from arkbattle import BattleSession  # noqa: E402
from arkbattle.session import stop_warm_players  # noqa: E402
from theme_adapters.base import DEFAULT_AB_ROOT  # noqa: E402
from theme_adapters.native_scene_loader import prepare_native_historical_scene  # noqa: E402
from theme_adapters.scene_importer import import_vanilla_scene  # noqa: E402

OUT_DIR = (REPO_ROOT / "ark-battle/exports/video_preview/custom_map_preview").resolve()
PACKS_ROOT = (REPO_ROOT / "ark-battle/state/scene_packs").resolve()
HIST_AB_ROOT = (REPO_ROOT / "ark-battle/state/historical_ab").resolve()
ZERO_SHELL_SCENE = "empty_scene"

OPS = [
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 2},
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
]

SHOWCASE_STAGES: list[dict[str, Any]] = [
    {
        "batch": 1,
        "tag": "ga2",
        "code": "GA-2",
        "name": "拉特兰 · 吾导先路",
        "stage_id": "act16side_02",
        "theme_label": "map_latelan",
        "scene_rel": "scenes/activities/act16side/level_act16side_02/level_act16side_02.ab",
        "tags": ["建筑群", "透明玻璃", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 14 块 3D 雕刻大理石高台原生绿光",
        "brush_desc": "中心 6 格大理石路面刷为透明拉特兰玻璃桥，透出下方教堂深渊",
    },
    {
        "batch": 1,
        "tag": "dh1",
        "code": "DH-1",
        "name": "多索雷斯 · 假日海滩",
        "stage_id": "act12side_01",
        "theme_label": "map_doss_shore",
        "scene_rel": "scenes/activities/act12side/level_act12side_01/level_act12side_01.ab",
        "tags": ["水体/折射", "建筑群"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 27 格沙滩与蓝钢栈道精准绿光（礁石/木箱/红护栏不亮）",
        "brush_desc": "左下 6 格砂岩路面刷为度假区 3D 木栈道，底部木桩无缝衔接",
    },
    {
        "batch": 1,
        "tag": "as4",
        "code": "AS-4",
        "name": "萨尔贡 · 太阳甩在身后",
        "stage_id": "act35side_04",
        "theme_label": "map_sargon",
        "scene_rel": "scenes/activities/act35side/level_act35side_04/level_act35side_04.ab",
        "tags": ["水体/折射", "双材质植被", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 5 块 3D 萨尔贡莲花浮雕高台精准绿光",
        "brush_desc": "中路 6 格砂岩砖刷为抬升 3D 莲花浮雕高台方阵",
    },
    {
        "batch": 1,
        "tag": "hs8",
        "code": "HS-8",
        "name": "炎国稻田 · 怀黍离",
        "stage_id": "act31side_08",
        "theme_label": "map_cropland",
        "scene_rel": "scenes/activities/act31side/level_act31side_08/level_act31side_08.ab",
        "tags": ["水体/折射", "污染/灯光", "双材质植被"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 全部白色水泥高台精准绿光，右上天师桩零遮挡",
        "brush_desc": "中央稻田水面 6 格刷为抬升 3D 白色水泥高台石桥",
    },
    {
        "batch": 1,
        "tag": "fc1",
        "code": "FC-1",
        "name": "维多利亚 · 芦苇沼泽",
        "stage_id": "act22side_01",
        "theme_label": "map_reedfield",
        "scene_rel": "scenes/activities/act22side/level_act22side_01/level_act22side_01.ab",
        "tags": ["风动植被", "水体/折射", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 凯尔特雕花高台与高台芦苇格精准绿光",
        "brush_desc": "沼泽泥地 5 格刷为抬升 3D 凯尔特雕花石高台",
    },
    {
        "batch": 1,
        "tag": "bi1",
        "code": "BI-1",
        "name": "谢拉格 · 风雪过境",
        "stage_id": "act14side_01",
        "theme_label": "map_kjerag",
        "scene_rel": "scenes/activities/act14side/level_act14side_01/level_act14side_01.ab",
        "tags": ["冰雪", "透明玻璃", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 积雪路面与冰湖格原生部署绿光",
        "brush_desc": "中路 6 格积雪路面刷为谢拉格半透明冰湖砖",
    },
    {
        "batch": 1,
        "tag": "zt1",
        "code": "ZT-1",
        "name": "莱塔尼亚 · 崔林特尔梅之金",
        "stage_id": "act29side_01",
        "theme_label": "map_ltny2",
        "scene_rel": "scenes/activities/act29side/level_act29side_01/level_act29side_01.ab",
        "tags": ["建筑群", "光照", "双材质植被"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 全部蓝金浮雕高台精准绿光",
        "brush_desc": "中路 6 格石砖路面刷为蓝金浮雕高台砖",
    },
    {
        "batch": 1,
        "tag": "nl1",
        "code": "NL-1",
        "name": "卡西米尔 · 长夜临光",
        "stage_id": "act13side_01",
        "theme_label": "map_kxml2",
        "scene_rel": "scenes/activities/act13side/level_act13side_01/level_act13side_01.ab",
        "tags": ["夜战/灯光", "建筑群"],
        "drag_op": "myrtle",
        "drag_desc": "近战拖卡 · 严格遵守夜战视野约束，精准点亮信标旁已照亮格",
        "brush_desc": "中路 6 格暗色路面刷为抬升 3D 霓虹边缘混凝土高台块",
    },
    # ------------------------------------------------------------------
    # Batch 2: 8 Rich Mid/Late-Stage Biomes (Auto-selected beyond XX-1)
    # ------------------------------------------------------------------
    {
        "batch": 2,
        "tag": "cw8",
        "code": "CW-8",
        "name": "哥伦比亚 · 孤星实验室",
        "stage_id": "act25side_08",
        "theme_label": "map_lab",
        "scene_rel": "scenes/activities/act25side/level_act25side_08/level_act25side_08.ab",
        "tags": ["建筑群", "光照", "透明玻璃"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 莱茵实验舱可部署地面精准绿光（重力装置/高台不亮）",
        "brush_desc": "中路实验舱地面刷为抬升 3D 实验室高台模块",
    },
    {
        "batch": 2,
        "tag": "is8",
        "code": "IS-8",
        "name": "叙拉古 · 雨夜街头",
        "stage_id": "act21side_08",
        "theme_label": "map_syacuse",
        "scene_rel": "scenes/activities/act21side/level_act21side_08/level_act21side_08.ab",
        "tags": ["夜战/灯光", "水体/折射", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 叙拉古雨夜雕花石高台精准绿光（实时雨滴与喷泉保留）",
        "brush_desc": "中路雨夜石板路刷为抬升 3D 叙拉古浮雕石高台方阵",
    },
    {
        "batch": 2,
        "tag": "iw5",
        "code": "IW-5",
        "name": "炎国尚蜀 · 水墨山城",
        "stage_id": "act15side_05",
        "theme_label": "map_shangshumountain",
        "scene_rel": "scenes/activities/act15side/level_act15side_05/level_act15side_05.ab",
        "tags": ["水体/折射", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 尚蜀山城木石亭台高台精准绿光",
        "brush_desc": "中路青石台阶刷为抬升 3D 尚蜀高台石砖",
    },
    {
        "batch": 2,
        "tag": "wb8",
        "code": "WB-8",
        "name": "炎国玉门 · 旷古边关",
        "stage_id": "act23side_08",
        "theme_label": "map_yumen",
        "scene_rel": "scenes/activities/act23side/level_act23side_08/level_act23side_08.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 玉门青石城墙高台精准绿光（无 Shadowmask 斑块）",
        "brush_desc": "中路黄沙大道刷为抬升 3D 玉门青石城墙块",
    },
    {
        "batch": 2,
        "tag": "sl6",
        "code": "SL-6",
        "name": "汐斯塔 · 火山旅梦温泉",
        "stage_id": "act27side_06",
        "theme_label": "map_pool",
        "scene_rel": "scenes/activities/act27side/level_act27side_06/level_act27side_06.ab",
        "tags": ["水体/折射", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 温泉度假区高台精准绿光（原生双层 StylizedWater 泳池与蒸汽保留）",
        "brush_desc": "中路度假区路面刷为抬升 3D 彩绘高台块",
    },
    {
        "batch": 2,
        "tag": "bp7",
        "code": "BP-7",
        "name": "阿戈尔 · 深海之城",
        "stage_id": "act34side_07",
        "theme_label": "map_ageaegir",
        "scene_rel": "scenes/activities/act34side/level_act34side_07/level_act34side_07.ab",
        "tags": ["水体/折射", "光照", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 阿戈尔深海科技高台精准绿光",
        "brush_desc": "中路海底走廊刷为抬升 3D 阿戈尔雕花高台块",
    },
    {
        "batch": 2,
        "tag": "he8",
        "code": "HE-8",
        "name": "拉特兰 · 空想花庭修道院",
        "stage_id": "act26side_08",
        "theme_label": "map_church",
        "scene_rel": "scenes/activities/act26side/level_act26side_08/level_act26side_08.ab",
        "tags": ["建筑群", "光照", "双材质植被"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 哥特修道院木石高台精准绿光（跳过非部署区与雕像）",
        "brush_desc": "中路修道院大厅石砖刷为抬升 3D 哥特石高台方阵",
    },
    {
        "batch": 2,
        "tag": "bb8",
        "code": "BB-8",
        "name": "卡兹戴尔 · 巴别塔废墟",
        "stage_id": "act33side_08",
        "theme_label": "map_kzde",
        "scene_rel": "scenes/activities/act33side/level_act33side_08/level_act33side_08.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 卡兹戴尔工业混凝土路面精准绿光（底部橙红自发光保留）",
        "brush_desc": "中路废墟水泥路刷为抬升 3D 蓝钢工业高台",
    },
    # ------------------------------------------------------------------
    # Batch 3: 8 Rich Mid/Late-Stage Biomes (Auto-selected beyond XX-1)
    # ------------------------------------------------------------------
    {
        "batch": 3,
        "tag": "sn6",
        "code": "SN-6",
        "name": "伊比利亚 · 愚人号黄金战舰",
        "stage_id": "act17side_06",
        "theme_label": "map_goldboat",
        "scene_rel": "scenes/activities/act17side/level_act17side_06/level_act17side_06.ab",
        "tags": ["建筑群", "光照", "水体/折射"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 黄金战舰雕花甲板高台精准绿光（无额外补光过曝）",
        "brush_desc": "中路船舱暗金甲板刷为抬升 3D 黄金船体高台",
    },
    {
        "batch": 3,
        "tag": "ic6",
        "code": "IC-6",
        "name": "杜林 · 理想城水乐园",
        "stage_id": "act20side_06",
        "theme_label": "map_lakegarden",
        "scene_rel": "scenes/activities/act20side/level_act20side_06/level_act20side_06.ab",
        "tags": ["水体/折射", "建筑群", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 理想城莲池步廊地面精准绿光（StylizedWater 与琥珀晶石保留）",
        "brush_desc": "中路水乐园步道刷为抬升 3D 杜林彩绘高台",
    },
    {
        "batch": 3,
        "tag": "cv7",
        "code": "CV-7",
        "name": "黑钢 · 白热拓荒镇",
        "stage_id": "act28side_07",
        "theme_label": "map_blacksteel",
        "scene_rel": "scenes/activities/act28side/level_act28side_07/level_act28side_07.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 14 块黑钢工业高台精准绿光（油罐/护栏/排气扇零误亮）",
        "brush_desc": "中路钢板路面刷为抬升 3D 黑钢工业高台块",
    },
    {
        "batch": 3,
        "tag": "le7",
        "code": "LE-7",
        "name": "莱塔尼亚 · 升华之夜",
        "stage_id": "act18side_07",
        "theme_label": "map_musicstreet",
        "scene_rel": "scenes/activities/act18side/level_act18side_07/level_act18side_07.ab",
        "tags": ["夜战/灯光", "水体/折射", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 6 块莱塔尼亚雕花石高台精准绿光（GPU Lightmap 槽清刷无斑块）",
        "brush_desc": "中路石板广场刷为抬升 3D 莱塔尼亚雕花高台",
    },
    {
        "batch": 3,
        "tag": "bb10",
        "code": "BB-10",
        "name": "巴别塔终章 · 特蕾西娅圣殿",
        "stage_id": "act33side_10",
        "theme_label": "map_theresa",
        "scene_rel": "scenes/activities/act33side/level_act33side_10/level_act33side_10.ab",
        "tags": ["建筑群", "光照", "透明玻璃"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 巴别塔洁白殿堂地面精准绿光（58 块控制台青光自发光保留）",
        "brush_desc": "中路圣殿地砖刷为抬升 3D 白色殿堂高台",
    },
    {
        "batch": 3,
        "tag": "pv7",
        "code": "PV-7",
        "name": "叙拉古新篇 · 地铁站厅",
        "stage_id": "act38side_07",
        "theme_label": "map_syracuse_metro",
        "scene_rel": "scenes/activities/act38side/level_act38side_07/level_act38side_07.ab",
        "tags": ["夜战/灯光", "建筑群", "透明玻璃"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 叙拉古傍晚站台高台精准绿光（暖金路灯色温补偿）",
        "brush_desc": "中路站厅大理石地面刷为抬升 3D 站台石高台",
    },
    {
        "batch": 3,
        "tag": "go8",
        "code": "GO-8",
        "name": "维多利亚 · 圣殿王庭",
        "stage_id": "act37side_08",
        "theme_label": "map_holykinghall",
        "scene_rel": "scenes/activities/act37side/level_act37side_08/level_act37side_08.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 圣殿王庭宏伟石砖地面精准绿光（StandardDirectional 单主光平衡）",
        "brush_desc": "中路大殿石路面刷为抬升 3D 圣殿雕花高台",
    },
    {
        "batch": 3,
        "tag": "rs8",
        "code": "RS-8",
        "name": "谢拉格 · 银心湖雪村",
        "stage_id": "act30side_08",
        "theme_label": "map_snowvillage",
        "scene_rel": "scenes/activities/act30side/level_act30side_08/level_act30side_08.ab",
        "tags": ["冰雪", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 13 块银心湖雪村钢木高台精准绿光（雪地积雪淡出层与湖冰保留）",
        "brush_desc": "中路积雪村道刷为抬升 3D 雪村石台",
    },
    # ------------------------------------------------------------------
    # Batch 4: 8 Rich Tier B/C Special-Mechanics Biomes
    # ------------------------------------------------------------------
    {
        "batch": 4,
        "tag": "or9",
        "code": "OR-9",
        "name": "炎国庭院 · 长寿面",
        "stage_id": "act40side_09",
        "theme_label": "map_courtyard",
        "scene_rel": "scenes/activities/act40side/level_act40side_09/level_act40side_09.ab",
        "tags": ["夜战/灯光", "水体/折射", "风动植被", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 15 块庭院青石高台精准绿光（ReflectHighlightWater 水池与 7 丛风动草保留）",
        "brush_desc": "中路庭院石板路刷为抬升 3D 庭院雕花高台",
    },
    {
        "batch": 4,
        "tag": "ep6",
        "code": "EP-6",
        "name": "流沙船坞 · 若退路在燃烧",
        "stage_id": "act39side_06",
        "theme_label": "map_hamada",
        "scene_rel": "scenes/activities/act39side/level_act39side_06/level_act39side_06.ab",
        "tags": ["流沙/特效", "建筑群", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 左右甲板可部署地面精准绿光（原生 StandardFlowSand 流动沙海完整保留）",
        "brush_desc": "左右甲板木板路刷为抬升 3D 沙船高台木箱",
    },
    {
        "batch": 4,
        "tag": "os10",
        "code": "OS-10",
        "name": "谢拉格圣山 · 耶拉冈德在上",
        "stage_id": "act46side_10",
        "theme_label": "map_kjerag2",
        "scene_rel": "scenes/activities/act46side/level_act46side_10/level_act46side_10.ab",
        "tags": ["冰雪", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 谢拉格雪山石阶高台精准绿光（原生 StylizedIce 冰龙雕像与晶柱保留）",
        "brush_desc": "中路雪地石板刷为抬升 3D 谢拉格雕花冰纹高台",
    },
    {
        "batch": 4,
        "tag": "ds8",
        "code": "DS-8",
        "name": "梦境街区 · 奇妙夜",
        "stage_id": "act56side_08",
        "theme_label": "map_morpheus",
        "scene_rel": "scenes/activities/act56side/level_act56side_08/level_act56side_08.ab",
        "tags": ["夜战/灯光", "风动植被", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 奇妙夜梦境高台精准绿光（Camera.preDepth 兼容补齐 + ShellGrass 保留）",
        "brush_desc": "中路梦境石板路刷为抬升 3D 奇妙夜雕花高台",
    },
    {
        "batch": 4,
        "tag": "ea8",
        "code": "EA-8",
        "name": "萨尔贡遗迹 · 夜尽之时",
        "stage_id": "act41side_08",
        "theme_label": "map_relicsettlement",
        "scene_rel": "scenes/activities/act41side/level_act41side_08/level_act41side_08.ab",
        "tags": ["风动植被", "建筑群", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 19 格遗迹石砖路面精准绿光（50 处风动野花植被与光柱保留）",
        "brush_desc": "中路遗迹石砖路刷为抬升 3D 蝴蝶浮雕石高台",
    },
    {
        "batch": 4,
        "tag": "wr10",
        "code": "WR-10",
        "name": "炎国水墨 · 夕（画中人）",
        "stage_id": "act16d5_10",
        "theme_label": "map_year",
        "scene_rel": "scenes/activities/act16d5/level_act16d5_10/level_act16d5_10.ab",
        "tags": ["水墨/Toon", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 13 座水墨石台高台精准绿光（StandardToon 参数继承 + 青墨水面还原）",
        "brush_desc": "中路宣纸庭院石板刷为抬升 3D 水墨雕栏石台",
    },
    {
        "batch": 4,
        "tag": "wd7",
        "code": "WD-7",
        "name": "萨尔贡古城 · 家园",
        "stage_id": "act18d0_07",
        "theme_label": "map_desert_city",
        "scene_rel": "scenes/activities/act18d0/level_act18d0_07/level_act18d0_07.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 16 块沙漠古城木顶高台精准绿光（日间无误发光 + 峡谷沙底保留）",
        "brush_desc": "中路古城石砖路刷为抬升 3D 沙漠木顶高台块",
    },
    {
        "batch": 4,
        "tag": "wd8",
        "code": "WD-8",
        "name": "切尔诺伯格 · 大雪将至",
        "stage_id": "act18d0_08",
        "theme_label": "map_chernobog_ice",
        "scene_rel": "scenes/activities/act18d0/level_act18d0_08/level_act18d0_08.ab",
        "tags": ["冰雪", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 18 块雪域废墟高台精准绿光（冷蓝雪色修正，零 Shadowmask 斑块）",
        "brush_desc": "中路雪域石板路刷为抬升 3D 切尔诺伯格高台砖",
    },
    # ------------------------------------------------------------------
    # Batch 5: 8 Rich Mid/Late Main & Activity Biomes
    # ------------------------------------------------------------------
    {
        "batch": 5,
        "tag": "r8_10",
        "code": "R8-10",
        "name": "乌萨斯冰原 · 沉默的屠夫",
        "stage_id": "main_08-11",
        "theme_label": "map_icewild",
        "scene_rel": "scenes/obt/main/level_main_08-11/level_main_08-11.ab",
        "tags": ["冰雪", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 6 块乌萨斯冰原积雪高台精准绿光（外围冰地平面与哑光雪质感保留）",
        "brush_desc": "中路冰原雪道刷为抬升 3D 积雪岩台高台块",
    },
    {
        "batch": 5,
        "tag": "m14_12",
        "code": "14-14",
        "name": "伦蒂尼姆飞艇 · 高空拒阻行动",
        "stage_id": "main_14-12",
        "theme_label": "map_airship",
        "scene_rel": "scenes/obt/main/level_main_14-12/level_main_14-12.ab",
        "tags": ["建筑群", "光照", "特效"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 飞空艇钢制高台精准绿光（46 格非部署边沿灰盒消除，血雾与涡轮保留）",
        "brush_desc": "中路飞艇甲板刷为抬升 3D 装甲高台块",
    },
    {
        "batch": 5,
        "tag": "of7",
        "code": "OF-7",
        "name": "汐斯塔海滩 · 一锤定音",
        "stage_id": "a003_07",
        "theme_label": "map_seashore",
        "scene_rel": "scenes/activities/act3d0/level_act3d0_07/level_act3d0_07.ab",
        "tags": ["水体/折射", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 8 块海滨石台精准绿光（原生动态滚动碧蓝海面与浪花完整保留）",
        "brush_desc": "中路海滨石砖刷为抬升 3D 礁石高台块",
    },
    {
        "batch": 5,
        "tag": "m13_08",
        "code": "13-10",
        "name": "伦蒂尼姆血殿 · 幻境迁流",
        "stage_id": "main_13-08",
        "theme_label": "map_spine",
        "scene_rel": "scenes/obt/main/level_main_13-08/level_main_13-08.ab",
        "tags": ["建筑群", "光照", "夜战/灯光"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 9 块骸骨金属高台精准绿光（冷蓝环境光与自发光纹路保留）",
        "brush_desc": "中路血殿石板刷为抬升 3D 骸骨高台块",
    },
    {
        "batch": 5,
        "tag": "m10_09",
        "code": "10-10",
        "name": "伦蒂尼姆城墙 · 旧日之影",
        "stage_id": "main_10-09",
        "theme_label": "map_vta",
        "scene_rel": "scenes/obt/main/level_main_10-09/level_main_10-09.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 8 块维多利亚金属高台与舱盖格精准绿光",
        "brush_desc": "中路金属甲板刷为抬升 3D 维多利亚工业高台块",
    },
    {
        "batch": 5,
        "tag": "mt9",
        "code": "MT-9",
        "name": "拉特兰圣堂 · 解经",
        "stage_id": "act42side_09",
        "theme_label": "map_babyroom",
        "scene_rel": "scenes/activities/act42side/level_act42side_09/level_act42side_09.ab",
        "tags": ["建筑群", "光照", "特效"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 10 格拉特兰梦境圣堂地面精准绿光（强暖阳限幅中和防泛黄）",
        "brush_desc": "中路圣堂地面刷为抬升 3D 浮雕高台方块",
    },
    {
        "batch": 5,
        "tag": "sv9",
        "code": "SV-9",
        "name": "伊比利亚海窟 · 笃信者",
        "stage_id": "act18d3_09",
        "theme_label": "map_caven",
        "scene_rel": "scenes/activities/act18d3/level_act18d3_09/level_act18d3_09.ab",
        "tags": ["水体/折射", "夜战/灯光", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 9 块盐风洞窟石台高台精准绿光（无水格场景保留原生 Boss 坑水池）",
        "brush_desc": "中路洞窟石面刷为抬升 3D 洞窟石柱高台块",
    },
    {
        "batch": 5,
        "tag": "m14_08",
        "code": "14-9",
        "name": "伦蒂尼姆焦土 · 应对饱和打击",
        "stage_id": "main_14-08",
        "theme_label": "map_battleground",
        "scene_rel": "scenes/obt/main/level_main_14-08/level_main_14-08.ab",
        "tags": ["建筑群", "光照", "夜战/灯光"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 伦蒂尼姆焦土战场钢板高台精准绿光",
        "brush_desc": "中路焦土路面刷为抬升 3D 钢板高台掩体",
    },
    # ------------------------------------------------------------------
    # Batch 6: 8 Rich Mid/Late Main & Activity Biomes
    # ------------------------------------------------------------------
    {
        "batch": 6,
        "tag": "at7",
        "code": "AT-7",
        "name": "东国夜市 · 冷月",
        "stage_id": "act44side_07",
        "theme_label": "map_daodunjue",
        "scene_rel": "scenes/activities/act44side/level_act44side_07/level_act44side_07.ab",
        "tags": ["夜战/灯光", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 10 块道敦觉夜市高台精准绿光（48 盏霓虹路灯补偿 + 招牌自发光保留）",
        "brush_desc": "中路夜市石板路刷为抬升 3D 霓虹边缘高台",
    },
    {
        "batch": 6,
        "tag": "dv8",
        "code": "DV-8",
        "name": "莱茵工厂 · 连接内心",
        "stage_id": "act19side_08",
        "theme_label": "map_fatory",
        "scene_rel": "scenes/activities/act19side/level_act19side_08/level_act19side_08.ab",
        "tags": ["建筑群", "透明玻璃", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 11 块 3D 钢结构工厂高台精准绿光（玻璃隔板与管道零误亮）",
        "brush_desc": "中路铁格地面刷为抬升 3D 工厂高台平台",
    },
    {
        "batch": 6,
        "tag": "ad6",
        "code": "AD-6",
        "name": "电影片场 · 倒带独白",
        "stage_id": "act43side_06",
        "theme_label": "map_film",
        "scene_rel": "scenes/activities/act43side/level_act43side_06/level_act43side_06.ab",
        "tags": ["建筑群", "光照", "夜战/灯光"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 17 块电影片场高台原生绿光（9 束摄影灯光雾完整保留）",
        "brush_desc": "中路片场石砖刷为抬升 3D 墨绿镶边摄影棚高台块",
    },
    {
        "batch": 6,
        "tag": "m11_11",
        "code": "11-13",
        "name": "维多利亚墓园 · 无法停止",
        "stage_id": "main_11-11",
        "theme_label": "map_grave",
        "scene_rel": "scenes/obt/main/level_main_11-11/level_main_11-11.ab",
        "tags": ["水体/折射", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 10 块金边裂纹大理石高台精准绿光（两侧青绿水面与光雾保留）",
        "brush_desc": "中路墓园青石砖刷为抬升 3D 金边裂纹高台",
    },
    {
        "batch": 6,
        "tag": "m09_08",
        "code": "9-10",
        "name": "维多利亚雨夜 · 雷声轰鸣",
        "stage_id": "main_09-08",
        "theme_label": "map_hillock",
        "scene_rel": "scenes/obt/main/level_main_09-08/level_main_09-08.ab",
        "tags": ["夜战/灯光", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 11 块雨夜湿滑石质高台精准翠绿高亮（街灯与源石晶簇自发光保留）",
        "brush_desc": "中路平坦石砖刷为抬升 3D 雨夜石质高台方阵",
    },
    {
        "batch": 6,
        "tag": "ri9",
        "code": "RI-9",
        "name": "萨尔贡密林 · 走出密林",
        "stage_id": "act12d0_09",
        "theme_label": "map_jungle",
        "scene_rel": "scenes/activities/act12d0/level_act12d0_09/level_act12d0_09.ab",
        "tags": ["水体/折射", "双材质植被", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 17 格丛林草地与砂岩部署格精准绿光（树桩/石块/右侧禁区零误亮，双瀑布保留）",
        "brush_desc": "中路草地刷为抬升 3D 裂纹砂岩高台方阵",
    },
    {
        "batch": 6,
        "tag": "m11_08",
        "code": "11-9",
        "name": "伦蒂尼姆街头 · 以命换命",
        "stage_id": "main_11-08",
        "theme_label": "map_ldnmstreet",
        "scene_rel": "scenes/obt/main/level_main_11-08/level_main_11-08.ab",
        "tags": ["建筑群", "光照", "双材质植被"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 11 块伦蒂尼姆雕花高台原生绿光（正面菱纹浮雕防 Z-fighting）",
        "brush_desc": "中路石板路面刷为抬升 3D 伦蒂尼姆铆钉高台方块",
    },
    {
        "batch": 6,
        "tag": "go7",
        "code": "GO-7",
        "name": "伦蒂尼姆黄昏 · 锈王冠",
        "stage_id": "act37side_07",
        "theme_label": "map_ldnmstreetdusk",
        "scene_rel": "scenes/activities/act37side/level_act37side_07/level_act37side_07.ab",
        "tags": ["建筑群", "光照", "双材质植被"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 10 块黄昏雕花高台原生绿光（巨型底板 Z-offset 消除斜切裁边）",
        "brush_desc": "右路石板路刷为抬升 3D 黄昏铆钉高台方块",
    },
    # ------------------------------------------------------------------
    # Batch 7: 7 Rich Mid/Late Main & Activity Biomes
    # ------------------------------------------------------------------
    {
        "batch": 7,
        "tag": "cb10",
        "code": "CB-10",
        "name": "龙门近郊 · 1:11A.M.",
        "stage_id": "act5d0_10",
        "theme_label": "map_lm_center",
        "scene_rel": "scenes/activities/act5d0/level_act5d0_10/level_act5d0_10.ab",
        "tags": ["夜战/灯光", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 12 块龙门高架屋顶高台精准绿光（Standard 镜面限幅 + 光雾零重复叠加）",
        "brush_desc": "中路柏油路面刷为抬升 3D 龙门建筑高台块",
    },
    {
        "batch": 7,
        "tag": "mb8",
        "code": "MB-8",
        "name": "曼斯菲尔德监狱 · 激战之末",
        "stage_id": "act15d0_08",
        "theme_label": "map_prison",
        "scene_rel": "scenes/activities/act15d0/level_act15d0_08/level_act15d0_08.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 20 块监狱水泥观察台精准绿光（MAE 9.12 近像素级复刻）",
        "brush_desc": "中路监狱水泥地刷为抬升 3D 曼斯菲尔德水泥高台块",
    },
    {
        "batch": 7,
        "tag": "m17_17",
        "code": "17-18",
        "name": "协议网络 · 灵魂悄然",
        "stage_id": "main_17-17",
        "theme_label": "map_protocolnetwork",
        "scene_rel": "scenes/obt/main/level_main_17-17/level_main_17-17.ab",
        "tags": ["建筑群", "光照", "夜战/灯光"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 13 块协议网络 3D 高台精准绿光（30 盏顶光区域灯照度补偿 + 透明光环保留）",
        "brush_desc": "中路金属网格地板刷为抬升 3D 协议网络高台模块",
    },
    {
        "batch": 7,
        "tag": "m07_08",
        "code": "7-10",
        "name": "切尔诺伯格核心 · 暗淡者之火",
        "stage_id": "main_07-08",
        "theme_label": "map_qcity_core",
        "scene_rel": "scenes/obt/main/level_main_07-08/level_main_07-08.ab",
        "tags": ["建筑群", "光照", "夜战/灯光"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 9 块核心城高台精准绿光（高密度自发光采样还原地面裂纹橙光）",
        "brush_desc": "中路石板地面刷为抬升 3D 核心城厚重高台块",
    },
    {
        "batch": 7,
        "tag": "m17_05",
        "code": "17-6",
        "name": "维多利亚卫星站 · 风波暗涌",
        "stage_id": "main_17-05",
        "theme_label": "map_satellite",
        "scene_rel": "scenes/obt/main/level_main_17-05/level_main_17-05.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 14 块金属卫星站高台精准绿光（原生 StandardRealtimeShadow 完整保留）",
        "brush_desc": "中路卫星站地板刷为抬升 3D 科技高台模块",
    },
    {
        "batch": 7,
        "tag": "m15_15",
        "code": "15-17",
        "name": "洁白密室 · “她”",
        "stage_id": "main_15-15",
        "theme_label": "map_secretroom",
        "scene_rel": "scenes/obt/main/level_main_15-15/level_main_15-15.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 20 格洁白密室全部署格精准绿光（顶棚区域灯照度自动补偿）",
        "brush_desc": "中路纯白地板刷为抬升 3D 洁白密室高台模块",
    },
    {
        "batch": 7,
        "tag": "at8",
        "code": "AT-8",
        "name": "东国昭和街 · 逝川",
        "stage_id": "act44side_08",
        "theme_label": "map_showa",
        "scene_rel": "scenes/activities/act44side/level_act44side_08/level_act44side_08.ab",
        "tags": ["夜战/灯光", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 14 块东国昭和街木石高台精准绿光（52 盏暖橙灯笼氛围还原）",
        "brush_desc": "中路石板街刷为抬升 3D 东国木石高台块",
    },
    # ------------------------------------------------------------------
    # Batch 8: 8 Rich Mid/Late Main & Activity Biomes
    # ------------------------------------------------------------------
    {
        "batch": 8,
        "tag": "tl8",
        "code": "TL-8",
        "name": "冻原战壕 · 潮湿的火焰",
        "stage_id": "act55side_08",
        "theme_label": "map_tundra",
        "scene_rel": "scenes/activities/act55side/level_act55side_08/level_act55side_08.ab",
        "tags": ["冰雪", "光照", "双材质植被"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 冻原战壕高台与木板陷阱下格精准绿光（切孔植被零黑框）",
        "brush_desc": "中路冻原积雪路面刷为抬升 3D 冻原高台岩壁块",
    },
    {
        "batch": 8,
        "tag": "m16_11",
        "code": "16-12",
        "name": "乌萨斯矿井 · 深埋地底",
        "stage_id": "main_16-11",
        "theme_label": "map_ursusmine",
        "scene_rel": "scenes/obt/main/level_main_16-11/level_main_16-11.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 乌萨斯矿井钢构高台精准绿光（完整工业桁架与管道还原）",
        "brush_desc": "中路矿井钢板地面刷为抬升 3D 矿井工业模块高台",
    },
    {
        "batch": 8,
        "tag": "m12_09",
        "code": "12-10",
        "name": "伦蒂尼姆战区 · 广播热线正繁忙",
        "stage_id": "main_12-09",
        "theme_label": "map_warzone",
        "scene_rel": "scenes/obt/main/level_main_12-09/level_main_12-09.ab",
        "tags": ["建筑群", "光照", "透明玻璃"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 7 块战区雕花混凝土高台精准绿光（燃烧轮胎/补给箱/凹坑零误亮）",
        "brush_desc": "中路水泥路面刷为抬升 3D 战区雕花高台块",
    },
    {
        "batch": 8,
        "tag": "dm8",
        "code": "DM-8",
        "name": "卡兹戴尔荒野 · 离散",
        "stage_id": "act9d0_08",
        "theme_label": "map_wild",
        "scene_rel": "scenes/activities/act9d0/level_act9d0_08/level_act9d0_08.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 8 块荒野岩石高台精准绿光（沙尘风口半透明气流保留）",
        "brush_desc": "中路黄沙路面刷为抬升 3D 荒野岩石高台块",
    },
    {
        "batch": 8,
        "tag": "bp6",
        "code": "BP-6",
        "name": "阿戈尔海巢 · 阿戈尔失格",
        "stage_id": "act34side_06",
        "theme_label": "map_seanest",
        "scene_rel": "scenes/activities/act34side/level_act34side_06/level_act34side_06.ab",
        "tags": ["水体/折射", "光照", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 8 块深海骨质高台精准绿光（StylizedWaterDepth 气泡与水下深度列表重绑）",
        "brush_desc": "中路深海石板刷为抬升 3D 阿戈尔浮雕高台块",
    },
    {
        "batch": 8,
        "tag": "tl9",
        "code": "TL-9",
        "name": "花园广场 · 自由的黄昏",
        "stage_id": "act55side_09",
        "theme_label": "map_gardenplaza",
        "scene_rel": "scenes/activities/act55side/level_act55side_09/level_act55side_09.ab",
        "tags": ["夜战/灯光", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 26 格木栅战壕与花园高台精准绿光（蓝调暮色氛围校正，保留 16 处战壕机制）",
        "brush_desc": "中路石板广场刷为抬升 3D 花园雕花高台块",
    },
    {
        "batch": 8,
        "tag": "m06_09",
        "code": "6-10",
        "name": "龙门冰街 · 解开铃铛",
        "stage_id": "main_06-09",
        "theme_label": "map_lungmen_ice",
        "scene_rel": "scenes/obt/main/level_main_06-09/level_main_06-09.ab",
        "tags": ["冰雪", "透明玻璃", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 顶部冰裂高台阵地精准原生绿光（冰霜叠加层与积雪保留）",
        "brush_desc": "中路冰面街道刷为抬升 3D 龙门冻土裂纹高台块",
    },
    {
        "batch": 8,
        "tag": "iw4",
        "code": "IW-4",
        "name": "尚蜀古城 · 秉烛",
        "stage_id": "act15side_04",
        "theme_label": "map_shangshu",
        "scene_rel": "scenes/activities/act15side/level_act15side_04/level_act15side_04.ab",
        "tags": ["水体/折射", "建筑群", "夜战/灯光"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 8 块庭院雕花石台精准绿光（暖灯黄昏校色 + 原生 StandardWater 荷花池保留）",
        "brush_desc": "庭院中央石板路刷为抬升 3D 尚蜀金边高台石墩",
    },
    # ------------------------------------------------------------------
    # Batch 9: 8 Rich Mid/Late Main & Activity Biomes
    # ------------------------------------------------------------------
    {
        "batch": 9,
        "tag": "mt10",
        "code": "MT-10",
        "name": "拉特兰梦境 · 降生",
        "stage_id": "act42side_10",
        "theme_label": "map_unrealshapes",
        "scene_rel": "scenes/activities/act42side/level_act42side_10/level_act42side_10.ab",
        "tags": ["水体/折射", "建筑群", "光照", "特效"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 12 块悬浮大理石高台精准绿光（原生 StandardDirectionalDissolve 溶解 + UnlitFlow 流云保留）",
        "brush_desc": "中路浮空大理石路面刷为抬升 3D 拉特兰雕花高台",
    },
    {
        "batch": 9,
        "tag": "jt8_3",
        "code": "JT8-3",
        "name": "切尔诺伯格舰桥 · 昂首，足践烈焰",
        "stage_id": "main_08-17",
        "theme_label": "map_bridge",
        "scene_rel": "scenes/obt/main/level_main_08-17/level_main_08-17.ab",
        "tags": ["建筑群", "光照", "夜战/灯光"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 10 块高台桥墩精准绿光（保留火焰格栅、塔露拉与重工管线）",
        "brush_desc": "中路核心区桥梁地面刷为抬升 3D 钢构高台块",
    },
    {
        "batch": 9,
        "tag": "m15_09",
        "code": "15-10",
        "name": "隔离走廊 · 隔离净空",
        "stage_id": "main_15-09",
        "theme_label": "map_corridor",
        "scene_rel": "scenes/obt/main/level_main_15-09/level_main_15-09.ab",
        "tags": ["建筑群", "光照", "夜战/灯光"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 银灰工业高台精准绿光（黄色 X 格栅与阻挡箱零误亮）",
        "brush_desc": "中路金属廊道刷为抬升 3D 隔离走廊高台块",
    },
    {
        "batch": 9,
        "tag": "mn8",
        "code": "MN-8",
        "name": "卡西米尔大骑士领 · 商业联合",
        "stage_id": "act13d5_08",
        "theme_label": "map_kxmr",
        "scene_rel": "scenes/activities/act13d5/level_act13d5_08/level_act13d5_08.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 环形竞技场外围高台精准绿光（暖阳黄昏保留，四角擂台柱与 6 处井口零误亮）",
        "brush_desc": "中央竞技场石板地面刷为抬升 3D 卡西米尔擂台高台块",
    },
    {
        "batch": 9,
        "tag": "sn5",
        "code": "SN-5",
        "name": "格兰法洛灯塔 · 灯塔控制室",
        "stage_id": "act17side_05",
        "theme_label": "map_lhouse",
        "scene_rel": "scenes/activities/act17side/level_act17side_05/level_act17side_05.ab",
        "tags": ["水体/折射", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 13 块灯塔高台石砖精准绿光（StylizedWater 海面与暖阳高光保留）",
        "brush_desc": "中路破损石板路刷为抬升 3D 灯塔六边形雕花高台",
    },
    {
        "batch": 9,
        "tag": "m17_09",
        "code": "17-10",
        "name": "维多利亚反应堆 · 爱的尺度",
        "stage_id": "main_17-09",
        "theme_label": "map_reactor",
        "scene_rel": "scenes/obt/main/level_main_17-09/level_main_17-09.ab",
        "tags": ["夜战/灯光", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 12 块反应堆高台精准绿光（全部 47 格地面/高台笔刷完整识别，青光光束保留）",
        "brush_desc": "中路金属走道刷为抬升 3D 反应堆高台模块",
    },
    {
        "batch": 9,
        "tag": "of8",
        "code": "OF-8",
        "name": "汐斯塔火山 · 汐斯塔狂想曲",
        "stage_id": "a003_08",
        "theme_label": "map_volcano",
        "scene_rel": "scenes/activities/act3d0/level_act3d0_08/level_act3d0_08.ab",
        "tags": ["夜战/灯光", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 火山玄武岩高台原生绿光（MAE 8.87，保留熔岩裂纹自发光与 45 组烟尘粒子）",
        "brush_desc": "中路玄武岩路面刷为抬升 3D 火山高台石块",
    },
    {
        "batch": 9,
        "tag": "h14_4",
        "code": "H14-4",
        "name": "源石内部 · 灯塔行动-4",
        "stage_id": "hard_14-04",
        "theme_label": "map_insideoriginium",
        "scene_rel": "scenes/obt/hard/level_hard_14-04/level_hard_14-04.ab",
        "tags": ["透明玻璃", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 源石晶体浮空高台原生绿光（全透明网格地板与金色源石触手结构还原）",
        "brush_desc": "中路透明网格地板刷为抬升 3D 源石结晶浮空高台",
    },
    # ------------------------------------------------------------------
    # Batch 10: 8 Rich Verified Playable Biomes (Main / EX / Campaign / SSS)
    # ------------------------------------------------------------------
    {
        "batch": 10,
        "tag": "pm6",
        "code": "PM-6",
        "name": "幽暗晶洞 · 硬壳游行",
        "stage_id": "act1museum_m2_03",
        "theme_label": "map_cave",
        "scene_rel": "scenes/activities/act1museum/level_act1museum_m2_03/level_act1museum_m2_03.ab",
        "tags": ["夜战/灯光", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 幽暗晶洞 6 块雕刻石高台原生绿光（ShadowMask 暗窟曝光校准，钩爪与熔岩格零误亮）",
        "brush_desc": "中路石板路面刷为抬升 3D 洞穴岩石高台方块",
    },
    {
        "batch": 10,
        "tag": "cb_ex8",
        "code": "CB-EX8",
        "name": "切尔诺伯格废墟 · 日常",
        "stage_id": "act5d0_ex08",
        "theme_label": "map_chernobog_a",
        "scene_rel": "scenes/activities/act5d0/level_act5d0_ex08/level_act5d0_ex08.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 切尔诺伯格全部 13 块金属高台精准绿光（修复 _data.buildableType 识别全部非 playground 砖）",
        "brush_desc": "中路工业钢板地面刷为抬升 3D 切尔诺伯格高台模块",
    },
    {
        "batch": 10,
        "tag": "m01_12",
        "code": "1-12",
        "name": "切尔诺伯格灾区 · 代价",
        "stage_id": "main_01-12",
        "theme_label": "map_chernobog_b",
        "scene_rel": "scenes/obt/main/level_main_01-12/level_main_01-12.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 11 块裂纹混凝土高台精准绿光（解除 PBR Standard 强阳限幅，恢复金色阳光与熔岩裂纹）",
        "brush_desc": "中路破碎路面刷为抬升 3D 切尔诺伯格高台石块",
    },
    {
        "batch": 10,
        "tag": "m02_03",
        "code": "2-3",
        "name": "龙门市区 · 无罪推定",
        "stage_id": "main_02-03",
        "theme_label": "map_lungmen",
        "scene_rel": "scenes/obt/main/level_main_02-03/level_main_02-03.ab",
        "tags": ["夜战/灯光", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 9 块龙门高台精准绿光（附带 6 个障碍箱装置，保留动态雾气与警戒线街景）",
        "brush_desc": "中路龙门工业路面刷为抬升 3D 警戒混凝土高台",
    },
    {
        "batch": 10,
        "tag": "tw_ex8",
        "code": "TW-EX-8",
        "name": "莱塔尼亚夜城 · 守望远方",
        "stage_id": "act11d0_ex08",
        "theme_label": "map_mgcity",
        "scene_rel": "scenes/activities/act11d0/level_act11d0_ex08/level_act11d0_ex08.ab",
        "tags": ["夜战/灯光", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 10 块冬灵夜城高台精准绿光（留声机/火炮/木箱零误亮）",
        "brush_desc": "中路石板街面刷为抬升 3D 莱塔尼亚高台石块",
    },
    {
        "batch": 10,
        "tag": "camp_r_34",
        "code": "灰石剧场",
        "name": "米诺斯花园 · 灰石剧场",
        "stage_id": "camp_r_34",
        "theme_label": "map_minosgarden",
        "scene_rel": "scenes/obt/campaign/level_camp_r_34/level_camp_r_34.ab",
        "tags": ["水体/折射", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 米诺斯花园石台高台精准绿光（原生 StylizedWater + TropicalWater 双水体与深度列表重绑）",
        "brush_desc": "中央米诺斯大理石广场刷为抬升 3D 庭院石高台",
    },
    {
        "batch": 10,
        "tag": "lt6",
        "code": "LT-6",
        "name": "保全博物馆 · 特别顾客",
        "stage_id": "lt_19_06",
        "theme_label": "map_museum",
        "scene_rel": "scenes/obt/legion/lt19/level_lt19_06/level_lt19_06.ab",
        "tags": ["建筑群", "透明玻璃", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 博物馆全部 18 块高台精准绿光（中庭区域光自动补偿，透明展柜与 SSS 传送带保留）",
        "brush_desc": "中路展厅地砖刷为抬升 3D 博物馆金属展台高台",
    },
    {
        "batch": 10,
        "tag": "m02_06",
        "code": "2-6",
        "name": "龙门天台 · 握紧扶手",
        "stage_id": "main_02-06",
        "theme_label": "map_roof",
        "scene_rel": "scenes/obt/main/level_main_02-06/level_main_02-06.ab",
        "tags": ["建筑群", "夜战/灯光", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 10 块天台高台精准绿光（空调外机、脚手架与底部琥珀灯带保留）",
        "brush_desc": "中路天台钢板路刷为抬升 3D 天台琥珀灯带高台",
    },
    # ------------------------------------------------------------------
    # Batch 11: Salviento + First 6 Integrated Strategies (IS2 / IS3 / IS4) Biomes!
    # ------------------------------------------------------------------
    {
        "batch": 11,
        "tag": "sv_ex4",
        "code": "SV-EX-4",
        "name": "盐风城 · 崩溃边缘",
        "stage_id": "act18d3_ex04",
        "theme_label": "map_salviento",
        "scene_rel": "scenes/activities/act18d3/level_act18d3_ex04/level_act18d3_ex04.ab",
        "tags": ["水体/折射", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 盐风城全部 3D 雕花高台精准绿光（原生水体深度列表自动重绑，净化装置零误亮）",
        "brush_desc": "中路盐风城石板路刷为抬升 3D 海港高台方阵",
    },
    {
        "batch": 11,
        "tag": "ro1_b8",
        "code": "IS2-B8",
        "name": "傀影肉鸽 · 猩红剧场大厅",
        "stage_id": "obt/roguelike/ro1/level_rogue1_b-8",
        "theme_label": "map_rlhall",
        "scene_rel": "scenes/obt/roguelike/ro1/level_rogue1_b-8/level_rogue1_b-8.ab",
        "tags": ["夜战/灯光", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 14 块剧场十字雕花高台精准绿光（MAE 14.11，石柱与祭台零误亮）",
        "brush_desc": "中路剧场大厅石砖刷为抬升 3D 雕花十字高台方块",
    },
    {
        "batch": 11,
        "tag": "ro1_1_5",
        "code": "IS2-1-5",
        "name": "傀影肉鸽 · 古堡花园",
        "stage_id": "obt/roguelike/ro1/level_rogue1_1-5",
        "theme_label": "map_rlgarden",
        "scene_rel": "scenes/obt/roguelike/ro1/level_rogue1_1-5/level_rogue1_1-5.ab",
        "tags": ["双材质植被", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 6 块古堡花园雕花石高台精准绿光（亮图烘焙天光恢复，火盆/宝箱/藤蔓零误亮）",
        "brush_desc": "中路花园裂纹石板刷为抬升 3D 古堡雕花高台",
    },
    {
        "batch": 11,
        "tag": "ro1_ev5",
        "code": "IS2-EV5",
        "name": "傀影肉鸽 · 古堡墓园",
        "stage_id": "obt/roguelike/ro1/level_rogue1_ev-5",
        "theme_label": "map_rlcemetery",
        "scene_rel": "scenes/obt/roguelike/ro1/level_rogue1_ev-5/level_rogue1_ev-5.ab",
        "tags": ["夜战/灯光", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 哥特雕花墓园高台精准绿光（MAE 12.83，跨包裂纹贴花回退修复 + 烛火粒子保留）",
        "brush_desc": "中路墓园石板路刷为抬升 3D 哥特雕花高台砖",
    },
    {
        "batch": 11,
        "tag": "ro2_b7",
        "code": "IS3-B7",
        "name": "水月肉鸽 · 深海生态泉源",
        "stage_id": "obt/roguelike/ro2/level_rogue2_b-7",
        "theme_label": "map_deepsea",
        "scene_rel": "scenes/obt/roguelike/ro2/level_rogue2_b-7/level_rogue2_b-7.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 17 块深海礁岩高台精准绿光（MAE 13.82，传送门/坑洞/Boss 与珊瑚零误亮）",
        "brush_desc": "中央深海石板路刷为抬升 3D 礁岩高台块",
    },
    {
        "batch": 11,
        "tag": "ro3_2_3",
        "code": "IS4-2-3",
        "name": "萨米肉鸽 · 萨米黑林",
        "stage_id": "obt/roguelike/ro3/level_rogue3_2-3",
        "theme_label": "map_blackforest",
        "scene_rel": "scenes/obt/roguelike/ro3/level_rogue3_2-3/level_rogue3_2-3.ab",
        "tags": ["双材质植被", "光照", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 全部 7 块 3D 倒木高台精准绿光（修复残留 _WaveScale 恢复全部 32 丛尖草）",
        "brush_desc": "中路黑林石板路刷为抬升 3D 倒木高台",
    },
    {
        "batch": 11,
        "tag": "ro3_4_7",
        "code": "IS4-4-7",
        "name": "萨米肉鸽 · 萨米冰原禁区",
        "stage_id": "obt/roguelike/ro3/level_rogue3_4-7",
        "theme_label": "map_icewild2",
        "scene_rel": "scenes/obt/roguelike/ro3/level_rogue3_4-7/level_rogue3_4-7.ab",
        "tags": ["冰雪", "光照", "建筑群"],
        "drag_op": "myrtle",
        "drag_desc": "近战拖卡 · 冰原全部可部署地面与低台草丛精准绿光（MAE 12.69，高台/禁部署格零误亮）",
        "brush_desc": "中路冰原石板路刷为抬升 3D 冰原高台方块",
    },
    # ------------------------------------------------------------------
    # Batch 12: 8 Rich IS4 / IS5 Kazdel / IS6 Sui Integrated Strategies Biomes!
    # ------------------------------------------------------------------
    {
        "batch": 12,
        "tag": "ro3_b4b",
        "code": "IS4-B4",
        "name": "萨米肉鸽 · 萨米冰园尽头",
        "stage_id": "obt/roguelike/ro3/level_rogue3_b-4-b",
        "theme_label": "map_rsicegarden",
        "scene_rel": "scenes/obt/roguelike/ro3/level_rogue3_b-4-b/level_rogue3_b-4-b.ab",
        "tags": ["冰雪", "透明玻璃", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 19 块冰园高台精准绿光（修正强阳区 atmo_rs 消除雪面过曝）",
        "brush_desc": "中路冰层地面刷为抬升 3D 萨米冰园雕花高台",
    },
    {
        "batch": 12,
        "tag": "ro4_t1",
        "code": "IS5-T1",
        "name": "萨卡兹肉鸽 · 魂灵熔炉",
        "stage_id": "obt/roguelike/ro4/level_rogue4_t-1",
        "theme_label": "map_smelter",
        "scene_rel": "scenes/obt/roguelike/ro4/level_rogue4_t-1/level_rogue4_t-1.ab",
        "tags": ["建筑群", "光照", "夜战/灯光"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 8 格熔炉钢制高台精准绿光（10.6 万顶点工业齿轮与深坑还原）",
        "brush_desc": "中路水泥路面刷为抬升 3D 熔炉钢制高台模块",
    },
    {
        "batch": 12,
        "tag": "ro4_b3c",
        "code": "IS5-B3",
        "name": "萨卡兹肉鸽 · 往昔卡兹戴尔",
        "stage_id": "obt/roguelike/ro4/level_rogue4_b-3-c",
        "theme_label": "map_kzde_past",
        "scene_rel": "scenes/obt/roguelike/ro4/level_rogue4_b-3-c/level_rogue4_b-3-c.ab",
        "tags": ["建筑群", "光照", "夜战/灯光"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 8 块往昔卡兹戴尔尖刺高台精准绿光（修正装饰底座抢占高台槽位）",
        "brush_desc": "中路石板路面刷为抬升 3D 卡兹戴尔雕花高台砖",
    },
    {
        "batch": 12,
        "tag": "ro4_b4b",
        "code": "IS5-B4",
        "name": "萨卡兹肉鸽 · 抽象卡兹戴尔",
        "stage_id": "obt/roguelike/ro4/level_rogue4_b-4-b",
        "theme_label": "map_kzde_abst",
        "scene_rel": "scenes/obt/roguelike/ro4/level_rogue4_b-4-b/level_rogue4_b-4-b.ab",
        "tags": ["建筑群", "光照", "夜战/灯光"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 9 块抽象卡兹戴尔金属高台精准绿光（修正装饰底座抢占高台槽位）",
        "brush_desc": "中路抽象石砖路面刷为抬升 3D 金属高台方阵",
    },
    {
        "batch": 12,
        "tag": "ro4_b6",
        "code": "IS5-B6",
        "name": "萨卡兹肉鸽 · 圣城卡兹戴尔",
        "stage_id": "obt/roguelike/ro4/level_rogue4_b-6",
        "theme_label": "map_katzdaleholy",
        "scene_rel": "scenes/obt/roguelike/ro4/level_rogue4_b-6/level_rogue4_b-6.ab",
        "tags": ["建筑群", "光照", "双材质植被"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 22 块圣城大理石高台精准绿光（StandardDirectional 切孔变体修复恢复金叶树冠）",
        "brush_desc": "中路圣城石板路刷为抬升 3D 蓝金棱边大理石高台",
    },
    {
        "batch": 12,
        "tag": "ro4_b8",
        "code": "IS5-B8",
        "name": "萨卡兹肉鸽 · 死魂卡兹戴尔",
        "stage_id": "obt/roguelike/ro4/level_rogue4_b-8",
        "theme_label": "map_kzde_death",
        "scene_rel": "scenes/obt/roguelike/ro4/level_rogue4_b-8/level_rogue4_b-8.ab",
        "tags": ["水体/折射", "建筑群", "双材质植被"],
        "drag_op": "myrtle",
        "drag_desc": "近战拖卡 · 36×9 超大死魂祭坛地面精准绿光（4 MiB TCP 上限解锁 + 原生幽魂水体与蓝花切孔还原）",
        "brush_desc": "中央死魂石板大道刷为抬升 3D 紫银棱边高台砖",
    },
    {
        "batch": 12,
        "tag": "ro4_b7",
        "code": "IS5-B7",
        "name": "萨卡兹肉鸽 · 授法遗迹神殿",
        "stage_id": "obt/roguelike/ro4/level_rogue4_b-7",
        "theme_label": "map_temple",
        "scene_rel": "scenes/obt/roguelike/ro4/level_rogue4_b-7/level_rogue4_b-7.ab",
        "tags": ["水体/折射", "建筑群", "双材质植被"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 24 处遗迹神殿高台原生绿光（StandardRealtimeShadow 切孔保留，荷叶/树冠零黑框）",
        "brush_desc": "中路神殿石砖刷为抬升 3D 遗迹雕花高台砖",
    },
    {
        "batch": 12,
        "tag": "ro5_2_2",
        "code": "IS6-2-2",
        "name": "岁界肉鸽 · 岁界旧殿",
        "stage_id": "obt/roguelike/ro5/level_rogue5_2-2",
        "theme_label": "map_templerevition",
        "scene_rel": "scenes/obt/roguelike/ro5/level_rogue5_2-2/level_rogue5_2-2.ab",
        "tags": ["水体/折射", "建筑群", "双材质植被"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 28 处岁界旧殿高台精准绿光（荷叶、垂枝与红枫树冠切孔完整还原）",
        "brush_desc": "中路庭院石板刷为抬升 3D 岁界雕花高台块",
    },
    # ------------------------------------------------------------------
    # Batch 13: 8 Rich IS6 Sui / IS7 Integrated Strategies Biomes!
    # ------------------------------------------------------------------
    {
        "batch": 13,
        "tag": "ro5_b10",
        "code": "IS6-B10",
        "name": "岁界肉鸽 · 天庭遗墟",
        "stage_id": "obt/roguelike/ro5/level_rogue5_b-10",
        "theme_label": "map_heaven",
        "scene_rel": "scenes/obt/roguelike/ro5/level_rogue5_b-10/level_rogue5_b-10.ab",
        "tags": ["建筑群", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 33 格天庭青玉地面精准绿光（14 万顶点雕花高台与云端背景还原）",
        "brush_desc": "中路青玉地砖刷为抬升 3D 鎏金雕纹高台块",
    },
    {
        "batch": 13,
        "tag": "ro5_4_3",
        "code": "IS6-4-3",
        "name": "岁界肉鸽 · 赤镜水榭",
        "stage_id": "obt/roguelike/ro5/level_rogue5_4-3",
        "theme_label": "map_rlmirrorlake",
        "scene_rel": "scenes/obt/roguelike/ro5/level_rogue5_4-3/level_rogue5_4-3.ab",
        "tags": ["水体/折射", "建筑群", "双材质植被"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 18 格镜湖水榭通路精准绿光（修复残留 _FlowSpeed 恢复全部 133 处楼阁桥栏与反射水面）",
        "brush_desc": "镜湖通路石板刷为抬升 3D 镜湖石雕高台块",
    },
    {
        "batch": 13,
        "tag": "ro5_t4",
        "code": "IS6-T4",
        "name": "岁界肉鸽 · 岁金墨韵阁楼",
        "stage_id": "obt/roguelike/ro5/level_rogue5_t-4",
        "theme_label": "map_suijin",
        "scene_rel": "scenes/obt/roguelike/ro5/level_rogue5_t-4/level_rogue5_t-4.ab",
        "tags": ["建筑群", "双材质植被", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 10 块多层岁金阁楼高台精准绿光（StandardDirectionalDissolve 切孔兼容修复消除全部 65 处山水白框）",
        "brush_desc": "中路青灰庭院石板刷为抬升 3D 岁金雕花高台块",
    },
    {
        "batch": 13,
        "tag": "ro6_b5b",
        "code": "IS7-B5B",
        "name": "界园肉鸽 · 花海幽境",
        "stage_id": "obt/roguelike/ro6/level_rogue6_b-5-b",
        "theme_label": "map_flowersea",
        "scene_rel": "scenes/obt/roguelike/ro6/level_rogue6_b-5-b/level_rogue6_b-5-b.ab",
        "tags": ["双材质植被", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 10 块花海浮雕石高台精准绿光（65 处花草根须零白边切孔 + 冷蓝天空光相对色度校准）",
        "brush_desc": "中路青苔石板刷为抬升 3D 花海波纹石高台块",
    },
    {
        "batch": 13,
        "tag": "ro6_3_6",
        "code": "IS7-3-6",
        "name": "界园肉鸽 · 金林秘境",
        "stage_id": "obt/roguelike/ro6/level_rogue6_3-6",
        "theme_label": "map_goldnforest",
        "scene_rel": "scenes/obt/roguelike/ro6/level_rogue6_3-6/level_rogue6_3-6.ab",
        "tags": ["双材质植被", "水体/折射", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 金林苔石地面精准绿光（114 处金林蕨叶切孔与原生 UnlitFlow 金河瀑布完整保留）",
        "brush_desc": "中路金林苔石路刷为抬升 3D 灰岩高台块",
    },
    {
        "batch": 13,
        "tag": "ro6_4_5",
        "code": "IS7-4-5",
        "name": "界园肉鸽 · 幽林诡境",
        "stage_id": "obt/roguelike/ro6/level_rogue6_4-5",
        "theme_label": "map_gostforest",
        "scene_rel": "scenes/obt/roguelike/ro6/level_rogue6_4-5/level_rogue6_4-5.ab",
        "tags": ["双材质植被", "夜战/灯光", "水体/折射"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 中路红岩走廊精准绿光（幽林荧光植被、蓝瀑与冷暮阴影曝光衰减校准）",
        "brush_desc": "中路幽林红岩路刷为抬升 3D 幽林石高台块",
    },
    {
        "batch": 13,
        "tag": "ro6_b7",
        "code": "IS7-B7",
        "name": "界园肉鸽 · 山巅遗迹",
        "stage_id": "obt/roguelike/ro6/level_rogue6_b-7",
        "theme_label": "map_mountaintop",
        "scene_rel": "scenes/obt/roguelike/ro6/level_rogue6_b-7/level_rogue6_b-7.ab",
        "tags": ["建筑群", "冰雪", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 40 格山巅砂岩与围栏道路精准绿光（MapSubGraphicHolder 补齐全部 51 块隐藏地块 + 冰边与 StandardRockMix 还原）",
        "brush_desc": "中路砂岩路面刷为抬升 3D 冰边山巅高台块",
    },
    {
        "batch": 13,
        "tag": "ro6_c2",
        "code": "IS7-C2",
        "name": "界园肉鸽 · 林海木栈",
        "stage_id": "obt/roguelike/ro6/level_rogue6_c-2",
        "theme_label": "map_treesea",
        "scene_rel": "scenes/obt/roguelike/ro6/level_rogue6_c-2/level_rogue6_c-2.ab",
        "tags": ["建筑群", "双材质植被", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 12 块树海树皮高台精准绿光（10.3 万顶点木栈道、林海瀑布与风动植被还原）",
        "brush_desc": "中路木栈道刷为抬升 3D 树皮高台方块",
    },
    # ------------------------------------------------------------------
    # Batch 14 (Final 5 Standalone-Bootable Themes -> 107/107 = 100% Coverage!):
    # IS7 Universe Sea + Crisis V2 Sky Mirror + Paradox Simulations + Reclamation Algorithm!
    # ------------------------------------------------------------------
    {
        "batch": 14,
        "tag": "ro6_b6",
        "code": "IS7-B6",
        "name": "界园肉鸽 · 寰宇之海",
        "stage_id": "obt/roguelike/ro6/level_rogue6_b-6",
        "theme_label": "map_universesea",
        "scene_rel": "scenes/obt/roguelike/ro6/level_rogue6_b-6/level_rogue6_b-6.ab",
        "tags": ["水体/折射", "双材质植被", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 18 块寰宇石雕高台精准绿光（MAE 14.03，保留 61 处原生星海波面与 10 道光束）",
        "brush_desc": "中路透明藤蔓晶格路面刷为抬升 3D 寰宇浮雕石高台",
    },
    {
        "batch": 14,
        "tag": "cc_v2_05",
        "code": "CC-V2-05",
        "name": "危机合约V2 · 镜中天穹",
        "stage_id": "obt/crisis/v2/level_crisis_v2_05-01",
        "theme_label": "map_skymirror",
        "scene_rel": "scenes/obt/crisis/v2/level_crisis_v2_05-01/level_crisis_v2_05-01.ab",
        "tags": ["建筑群", "夜战/灯光", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 31 格金属镜像地面精准绿光（MAE 12.01，7.4 万顶点星空镜城与浮空立方还原）",
        "brush_desc": "中路暗钢地面刷为抬升 3D 红铜金属高台方块",
    },
    {
        "batch": 14,
        "tag": "mem_mh",
        "code": "MEM-CHIMES",
        "name": "悖论模拟 · 铎铃秋林石径",
        "stage_id": "obt/memory/level_memory_chimes_1",
        "theme_label": "map_mh",
        "scene_rel": "scenes/obt/memory/level_memory_chimes_1/level_memory_chimes_1.ab",
        "tags": ["双材质植被", "建筑群", "光照"],
        "drag_op": "chimes",
        "drag_desc": "近战拖卡 · 铎铃预设卡组点亮 22 格秋林石径精准绿光（完整保留 60 丛原生风动秋草）",
        "brush_desc": "中路石径刷为抬升 3D 岩阶高台方块",
    },
    {
        "batch": 14,
        "tag": "mem_nasiti",
        "code": "MEM-JCINTA",
        "name": "悖论模拟 · 嘉辛塔机械庭院",
        "stage_id": "obt/memory/level_memory_jcinta_1",
        "theme_label": "map_nasiti",
        "scene_rel": "scenes/obt/memory/level_memory_jcinta_1/level_memory_jcinta_1.ab",
        "tags": ["建筑群", "光照", "透明玻璃"],
        "drag_op": "jcinta",
        "drag_desc": "近战拖卡 · 嘉辛塔预设卡组精准绿光（保留 HG_LIGHTMAP 恢复松树切孔与原生移动黑曜石高台）",
        "brush_desc": "中路金属通道刷为抬升 3D 机械庭院高台方块",
    },
    {
        "batch": 14,
        "tag": "ra1_105",
        "code": "RA1-105",
        "name": "生息演算 · 绿洲浅滩",
        "stage_id": "obt/sandbox/sandbox_1/level_sandbox1_105",
        "theme_label": "map_survivaloasis_city",
        "scene_rel": "scenes/obt/sandbox/sandbox_1/level_sandbox1_105/level_sandbox1_105.ab",
        "tags": ["水体/折射", "建筑群", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 绿洲浅滩与沙漠菱形石路精准绿光（消除 7 处深海灰块，保留原生碧蓝礁湖与沙雾喷口）",
        "brush_desc": "中路绿洲石板路刷为抬升 3D 沙岩木箱高台",
    },
    # ------------------------------------------------------------------
    # Batch 15 (Historical CDN Recovery Part 1: 7 Native-Booted Themes!)
    # ------------------------------------------------------------------
    {
        "batch": 15,
        "native_hist": True,
        "tag": "ur8",
        "code": "UR-8",
        "name": "现实之上六百米 · 机械空中城",
        "stage_id": "act47side_08",
        "theme_label": "map_nasiti",
        "hist_rel": "Windows/scenes/activities/act47side/level_act47side_08/level_act47side_08.ab",
        "tags": ["历史热更原生", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 19 块空中城黑曜石移动高台精准绿光（零寄主原生加载 Windows 26-12-23 官方场景）",
        "brush_desc": "中路空中走廊刷为抬升 3D 黑曜石移动高台方块",
    },
    {
        "batch": 15,
        "standalone": True,
        "tag": "hist_mazerelic",
        "code": "ACT36-8",
        "name": "泰拉饭 · 迷宫遗迹",
        "stage_id": "act36side_08",
        "theme_label": "map_mazerelic",
        "hist_rel": "Android/scenes/activities/act36side/level_act36side_08/level_act36side_08.ab",
        "hist_theme_rels": ["Android/arts/maps/map_mazerelic"],
        "tags": ["历史热更直载", "建筑群", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 13 块地下城遗迹石高台精准绿光（2024 历史热更 ASTC 贴图跨端解码直载）",
        "brush_desc": "中路迷宫石板刷为抬升 3D 遗迹石柱高台",
    },
    {
        "batch": 15,
        "native_hist": True,
        "tag": "hist_mujika",
        "code": "ACT45-8",
        "name": "无忧梦呓 · 暗夜歌剧院",
        "stage_id": "act45side_08",
        "theme_label": "map_mujika",
        "hist_rel": "Android/scenes/activities/act45side/level_act45side_08/level_act45side_08.ab",
        "tags": ["历史热更原生", "夜战/灯光", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 14 块梦呓舞台高台精准绿光（零寄主原生加载，保留夜战 HighlightCamera 舞台暗幕）",
        "brush_desc": "中路剧场地板刷为抬升 3D 梦呓舞台高台",
    },
    {
        "batch": 15,
        "native_hist": True,
        "tag": "hist_suiling",
        "code": "ACT49-5",
        "name": "辞岁行 · 岁陵晶洞",
        "stage_id": "act49side_05",
        "theme_label": "map_suilingcave",
        "hist_rel": "Android/scenes/activities/act49side/level_act49side_05/level_act49side_05.ab",
        "tags": ["历史热更原生", "建筑群", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 27 格岁陵洞窟石道精准绿光（零寄主原生加载，完整保留 13 处 StylizedIce 玉晶岩壁）",
        "brush_desc": "中路晶洞石道刷为抬升 3D 岁陵高台石台",
    },
    {
        "batch": 15,
        "native_hist": True,
        "tag": "hist_bamboo",
        "code": "ACT50-5",
        "name": "泡影苍霆 · 翠竹林溪",
        "stage_id": "act50side_05",
        "theme_label": "map_bambooforest",
        "hist_rel": "Android/scenes/activities/act50side/level_act50side_05/level_act50side_05.ab",
        "tags": ["历史热更原生", "水体/折射", "双材质植被"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 10 块竹林石阶高台精准绿光（零寄主原生加载，保留 ReflectHighlightWater 与萤火粒子）",
        "brush_desc": "中路溪畔石路刷为抬升 3D 竹林石阶高台",
    },
    {
        "batch": 15,
        "native_hist": True,
        "tag": "hist_caveruins",
        "code": "ACT50-8",
        "name": "泡影苍霆 · 幽穴古迹",
        "stage_id": "act50side_08",
        "theme_label": "map_caveruins",
        "hist_rel": "Android/scenes/activities/act50side/level_act50side_08/level_act50side_08.ab",
        "tags": ["历史热更原生", "建筑群", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 35 格幽穴古迹地面精准绿光（零寄主原生加载，56/56 可玩格与冷青溶洞光照还原）",
        "brush_desc": "中路古迹路面刷为抬升 3D 幽穴岩台",
    },
    {
        "batch": 15,
        "native_hist": True,
        "tag": "hist_construct",
        "code": "ACT51-8",
        "name": "人们我们 · 工业建设区",
        "stage_id": "act51side_08",
        "theme_label": "map_constructionarea",
        "hist_rel": "Android/scenes/activities/act51side/level_act51side_08/level_act51side_08.ab",
        "tags": ["历史热更原生", "建筑群", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 43 格工地钢板地面精准绿光（零寄主原生加载，70/70 可玩格与 234 件工地设施还原）",
        "brush_desc": "中路施工地面刷为抬升 3D 钢架高台方块",
    },
    # ------------------------------------------------------------------
    # Batch 16 (Historical CDN Recovery Part 2: 7 Native-Booted Themes -> 121 Total!)
    # ------------------------------------------------------------------
    {
        "batch": 16,
        "native_hist": True,
        "tag": "hist_klms",
        "code": "ACT52-8",
        "name": "昨日海 · 科尔马斯海港",
        "stage_id": "act52side_08",
        "theme_label": "map_klms",
        "hist_rel": "Android/scenes/activities/act52side/level_act52side_08/level_act52side_08.ab",
        "tags": ["历史热更原生", "水体/折射", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 16 块海港高台精准绿光（零寄主原生加载，保留 TropicalWater/RealisticWater 港湾海面）",
        "brush_desc": "中路码头石砖刷为抬升 3D 海港高台方块",
    },
    {
        "batch": 16,
        "native_hist": True,
        "tag": "hist_rabbit",
        "code": "ACT53-8",
        "name": "酸橙 · 兔子洞工坊",
        "stage_id": "act53side_08",
        "theme_label": "map_rabbithole",
        "hist_rel": "Android/scenes/activities/act53side/level_act53side_08/level_act53side_08.ab",
        "tags": ["历史热更原生", "水体/折射", "双材质植被"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 23 块工坊高台精准绿光（零寄主原生加载，保留 46 丛风动植被与原生水车池塘）",
        "brush_desc": "中路工坊石路刷为抬升 3D 兔子洞高台",
    },
    {
        "batch": 16,
        "native_hist": True,
        "tag": "hist_mirrorsky",
        "code": "ACT53-EX8",
        "name": "酸橙 EX · 镜穹晶域",
        "stage_id": "act53side_ex08",
        "theme_label": "map_mirrorsky",
        "hist_rel": "Android/scenes/activities/act53side/level_act53side_ex08/level_act53side_ex08.ab",
        "tags": ["历史热更原生", "水体/折射", "光照"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 45 格全部署镜穹晶台精准绿光（零寄主原生加载，保留原生 MirrorWater 实时倒影与 21 处冰晶）",
        "brush_desc": "中路镜面通道刷为抬升 3D 晶域高台方块",
    },
    {
        "batch": 16,
        "native_hist": True,
        "tag": "hist_latstreet",
        "code": "ACT54-3",
        "name": "月行水上 · 拉特兰水街",
        "stage_id": "act54side_03",
        "theme_label": "map_latelanstreet",
        "hist_rel": "Android/scenes/activities/act54side/level_act54side_03/level_act54side_03.ab",
        "tags": ["历史热更原生", "水体/折射", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 11 块拉特兰水街高台精准绿光（零寄主原生加载，保留原生运河 StandardWater 与圣城街景）",
        "brush_desc": "中路石板运河路刷为抬升 3D 拉特兰雕花高台",
    },
    {
        "batch": 16,
        "native_hist": True,
        "tag": "hist_latfuneral",
        "code": "ACT54-8",
        "name": "月行水上 · 肃穆礼堂",
        "stage_id": "act54side_08",
        "theme_label": "map_latelanfuneral",
        "hist_rel": "Android/scenes/activities/act54side/level_act54side_08/level_act54side_08.ab",
        "tags": ["历史热更原生", "建筑群", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 24 格礼堂大厅地面精准绿光（零寄主原生加载，56/56 可玩格与冷绿肃穆光影还原）",
        "brush_desc": "中路礼堂地砖刷为抬升 3D 礼堂石高台",
    },
    {
        "batch": 16,
        "native_hist": True,
        "tag": "hist_autochess",
        "code": "VB3-8",
        "name": "矢量突破 #3 · 棋盘竞技场",
        "stage_id": "act3break_08",
        "theme_label": "map_autochess",
        "hist_rel": "Android/scenes/activities/act3break/level_act3break_08/level_act3break_08.ab",
        "tags": ["历史热更原生", "建筑群", "光照"],
        "drag_op": "hsguma",
        "drag_desc": "近战拖卡 · 31 格矢量棋盘地面精准绿光（零寄主原生加载，51/51 可玩格与科技竞技场还原）",
        "brush_desc": "中路竞技场格刷为抬升 3D 矢量高台模块",
    },
    {
        "batch": 16,
        "native_hist": True,
        "tag": "hist_chesssand",
        "code": "AC1-M6",
        "name": "卫戍协议 · 沙海大棋盘",
        "stage_id": "act1autochess_m06",
        "theme_label": "map_autochesssand",
        "hist_rel": "Android/scenes/activities/act1autochess/level_act1autochess_m06/level_act1autochess_m06.ab",
        "tags": ["历史热更原生", "水体/折射", "建筑群"],
        "drag_op": "amgoat",
        "drag_desc": "远程拖卡 · 162 格超大沙盘全部署格精准绿光（零寄主原生加载，保留原生 StylizedWater 与 21×19 沙海地图）",
        "brush_desc": "中路沙海棋盘刷为抬升 3D 卫戍沙岩高台",
    },
]


def _align_standalone_scene(session: BattleSession, pal: dict[str, Any]) -> str:
    """Re-center Map._anchorTransform & every Tile(r,c) to exact authored historical (wx, wy, wz),
    and frame Camera.main cleanly to the map's true WxH dimensions (up to 21x19!)."""
    cell_z = pal.get("cell_z") or []
    z_lua = "{" + ",".join(f"{float(z):.4f}" for z in cell_z) + "}"
    return session.lua_eval(f"""
xlua.private_accessible(CS.Torappu.Battle.Map)
local m = CS.Torappu.Battle.Map.instance
local w, h = m.width, m.height
local zs = {z_lua}
if m._anchorTransform ~= nil then
    m._anchorTransform.position = CS.UnityEngine.Vector3(-(w - 1) * 0.5, -(h - 1) * 0.5, 0)
end
for r = 0, h - 1 do
    for c = 0, w - 1 do
        local tile = m:GetTile(r, c)
        if tile ~= nil then
            local p = tile.transform.position
            local tz = zs[r * w + c + 1]
            if tz == nil then tz = p.z end
            tile.transform.position = CS.UnityEngine.Vector3(c - (w - 1) * 0.5, r - (h - 1) * 0.5, tz)
        end
    end
end
local cc = CS.Torappu.Battle.CameraController.instance
local cam = CS.UnityEngine.Camera.main
local scale = math.max(w / 11.2, h / 7.2, 1.0)
local z = -10.63 * scale
local y = -6.60 * scale + 0.35
if cc ~= nil then cc.enabled = false end
cam.transform.position = CS.UnityEngine.Vector3(0, y, z)
cam.transform.eulerAngles = CS.UnityEngine.Vector3(330, 0, 0)
cam.fieldOfView = 40.0
if cam.farClipPlane < 180.0 then cam.farClipPlane = 180.0 end
return string.format("ALIGNED %dx%d cam=(0,%.2f,%.2f)", w, h, y, z)
""")


def _drag_card(session: BattleSession, needle: str) -> str:
    return session.lua_eval(f"""
local uic = CS.Torappu.Battle.UI.UIController.instance
xlua.private_accessible(CS.Torappu.Battle.UI.UIController)
xlua.private_accessible(CS.Torappu.Battle.UI.UIDragAndPutDownState)
xlua.private_accessible(CS.Torappu.Battle.UI.UICard)
local drag = uic.gameObject:GetComponentInChildren(typeof(CS.Torappu.Battle.UI.UIDragAndPutDownState), true)
if drag ~= nil then
    pcall(function() drag:_OnEndDrag(nil) end)
    pcall(function() drag:OnExit(0) end)
end
local cards = uic.gameObject:GetComponentsInChildren(typeof(CS.Torappu.Battle.UI.UICard), true)
local target = nil
for i = 0, cards.Length - 1 do
    local uc = cards[i]
    if uc.card ~= nil and uc.card.data ~= nil then
        local cid = ""
        for _, fn in ipairs({{
            function() return uc.card.data.characterKey end,
            function() return uc.card.data.charId end,
            function() return uc.card.data.id end,
        }}) do
            local ok, v = pcall(fn)
            if ok and v ~= nil and tostring(v) ~= "" then cid = tostring(v); break end
        end
        if cid:find("{needle}") then target = uc; break end
    end
end
if drag == nil or target == nil then return "MISSING:" .. "{needle}" end
drag:_OnBeginDrag(target)
return "DRAG_OK"
""")


def _settle_and_snap(
    session: BattleSession,
    out_path: Path,
    frames: int = 10,
    diff_against: Path | None = None,
    min_diff_mae: float = 1.8,
) -> None:
    session.step(frames=frames, mode="realtime")
    time.sleep(0.32)
    session.screenshot(out_path)
    if diff_against is not None and diff_against.exists():
        for _ in range(4):
            if _image_metrics(diff_against, out_path)["mae"] >= min_diff_mae:
                break
            session.step(frames=4, mode="realtime")
            time.sleep(0.40)
            session.screenshot(out_path)


def _apply_brush_demo(tag: str, base_cfg: dict[str, Any], palette: dict[str, Any]) -> tuple[dict[str, Any], int, str]:
    """Produces a clean, unmistakably visible live cell-brushing edit on the exact same map_config.json."""
    cfg = copy.deepcopy(base_cfg)
    brushes = palette.get("tile_brushes") or []
    if not brushes:
        return cfg, 0, "none"

    def find_brush(predicate) -> dict[str, Any] | None:
        for b in brushes:
            if predicate(b):
                return b
        return None

    changed = 0
    picked_id = ""
    if tag == "ga2":
        b = find_brush(lambda x: "lowglass" in x["brush_id"])
        if b:
            picked_id = b["brush_id"]
            for ov in cfg["cell_overrides"]:
                if "mesh" not in ov: continue
                if 2 <= ov["row"] <= 4 and 3 <= ov["col"] <= 6 and "lowg" in ov["mesh"]["mesh_path"]:
                    ov["mesh"]["mesh_path"] = b["mesh_path"]
                    ov["mesh"]["material"] = copy.deepcopy(b["material"])
                    ov["mesh"]["z_offset"] = b["typical_z_offset"]
                    ov["mesh"]["cast_shadows"] = False
                    changed += 1
                    if changed >= 6: break
    elif tag == "dh1":
        b = find_brush(lambda x: "wood_ground" in x["brush_id"])
        if b:
            picked_id = b["brush_id"]
            for ov in cfg["cell_overrides"]:
                if "mesh" not in ov: continue
                if 1 <= ov["row"] <= 5 and 1 <= ov["col"] <= 4 and "playground_gird" in ov["mesh"]["mesh_path"]:
                    if abs(ov["mesh"].get("z_offset", 0.0) - 0.02) < 0.05:
                        ov["mesh"]["mesh_path"] = b["mesh_path"]
                        ov["mesh"]["material"] = copy.deepcopy(b["material"])
                        ov["mesh"]["z_offset"] = b["typical_z_offset"]
                        changed += 1
                        if changed >= 6: break
    elif tag == "as4":
        b = find_brush(lambda x: "high" in x["brush_id"] or x["size"][2] > 0.25)
        if b:
            picked_id = b["brush_id"]
            for ov in cfg["cell_overrides"]:
                if "mesh" not in ov: continue
                if 1 <= ov["row"] <= 4 and 2 <= ov["col"] <= 6 and "low" in ov["mesh"]["mesh_path"]:
                    ov["mesh"]["mesh_path"] = b["mesh_path"]
                    ov["mesh"]["material"] = copy.deepcopy(b["material"])
                    ov["mesh"]["z_offset"] = -0.38
                    ov["mesh"]["cast_shadows"] = True
                    changed += 1
                    if changed >= 6: break
    elif tag == "hs8":
        b = find_brush(lambda x: "high" in x["brush_id"] or x["size"][2] > 0.30)
        if b:
            picked_id = b["brush_id"]
            for ov in cfg["cell_overrides"]:
                if "mesh" not in ov: continue
                if 2 <= ov["row"] <= 5 and 3 <= ov["col"] <= 6 and "low" in ov["mesh"]["mesh_path"]:
                    ov["mesh"]["mesh_path"] = b["mesh_path"]
                    ov["mesh"]["material"] = copy.deepcopy(b["material"])
                    ov["mesh"]["z_offset"] = -0.52
                    ov["mesh"]["cast_shadows"] = True
                    changed += 1
                    if changed >= 6: break
    elif tag == "fc1":
        b = find_brush(lambda x: "high" in x["brush_id"] or x["size"][2] > 0.22)
        if b:
            picked_id = b["brush_id"]
            for ov in cfg["cell_overrides"]:
                if "mesh" not in ov: continue
                if 1 <= ov["row"] <= 4 and 2 <= ov["col"] <= 7 and "high" not in ov["mesh"]["mesh_path"]:
                    ov["mesh"]["mesh_path"] = b["mesh_path"]
                    ov["mesh"]["material"] = copy.deepcopy(b["material"])
                    ov["mesh"]["z_offset"] = -0.30
                    ov["mesh"]["cast_shadows"] = True
                    changed += 1
                    if changed >= 5: break
    elif tag == "bi1":
        b = find_brush(lambda x: "ice" in x["brush_id"])
        if b:
            picked_id = b["brush_id"]
            for ov in cfg["cell_overrides"]:
                if "mesh" not in ov: continue
                if 1 <= ov["row"] <= 5 and 3 <= ov["col"] <= 7 and "ice" not in ov["mesh"]["mesh_path"] and ov["mesh"].get("z_offset", 0.0) > -0.1:
                    ov["mesh"]["mesh_path"] = b["mesh_path"]
                    ov["mesh"]["material"] = copy.deepcopy(b["material"])
                    ov["mesh"]["z_offset"] = b["typical_z_offset"]
                    ov["mesh"]["cast_shadows"] = False
                    changed += 1
                    if changed >= 6: break
    elif tag == "zt1":
        b = find_brush(lambda x: "high" in x["brush_id"] or x["size"][2] > 0.25)
        if b:
            picked_id = b["brush_id"]
            for ov in cfg["cell_overrides"]:
                if "mesh" not in ov: continue
                if 2 <= ov["row"] <= 4 and 2 <= ov["col"] <= 6 and "high" not in ov["mesh"]["mesh_path"]:
                    ov["mesh"]["mesh_path"] = b["mesh_path"]
                    ov["mesh"]["material"] = copy.deepcopy(b["material"])
                    ov["mesh"]["z_offset"] = -0.38
                    ov["mesh"]["cast_shadows"] = True
                    changed += 1
                    if changed >= 6: break
    elif tag == "nl1":
        # Pick the tallest highland block brush in NL-1 palette and brush 5 central road tiles into elevated blocks!
        b = max(brushes, key=lambda x: x["size"][2])
        picked_id = b["brush_id"]
        for ov in cfg["cell_overrides"]:
            if "mesh" not in ov: continue
            if 1 <= ov["row"] <= 4 and 2 <= ov["col"] <= 6 and ov["mesh"].get("mesh_path") != b["mesh_path"]:
                if abs(ov["mesh"].get("z_offset", 0.0) - 0.02) < 0.08:
                    ov["mesh"]["mesh_path"] = b["mesh_path"]
                    ov["mesh"]["material"] = copy.deepcopy(b["material"])
                    ov["mesh"]["z_offset"] = -0.36
                    ov["mesh"]["cast_shadows"] = True
                    changed += 1
                    if changed >= 5: break
    else:
        # Generic elevated contrasting tile brush selector for all newly adapted themes!
        hi_cands = [
            x for x in brushes
            if ("high" in x["brush_id"] or x["size"][2] >= 0.24)
            and x["material"].get("blend_mode") != "transparent"
        ]
        b = max(hi_cands, key=lambda x: (x["size"][2], x["uses"])) if hi_cands else max(brushes, key=lambda x: x["size"][2])
        picked_id = b["brush_id"]
        elev_z = -round(min(0.44, max(0.28, b["size"][2] * 0.78)), 3)
        gw = int((palette.get("grid") or {}).get("width", 10))
        gh = int((palette.get("grid") or {}).get("height", 7))
        r0, r1 = max(1, gh // 2 - 2), min(gh - 2, gh // 2 + 1)
        c0, c1 = max(1, gw // 2 - 2), min(gw - 2, gw // 2 + 2)
        for ov in cfg["cell_overrides"]:
            if "mesh" not in ov: continue
            if r0 <= ov["row"] <= r1 and c0 <= ov["col"] <= c1:
                if ov["mesh"].get("mesh_path") != b["mesh_path"] and "high" not in ov["mesh"]["mesh_path"]:
                    ov["mesh"]["mesh_path"] = b["mesh_path"]
                    ov["mesh"]["material"] = copy.deepcopy(b["material"])
                    ov["mesh"]["z_offset"] = elev_z
                    ov["mesh"]["cast_shadows"] = True
                    changed += 1
                    if changed >= 6: break
        # Fallback if central zone was all highground: brush any non-matching cells
        if changed < 3:
            for ov in cfg["cell_overrides"]:
                if "mesh" not in ov: continue
                if ov["mesh"].get("mesh_path") != b["mesh_path"]:
                    ov["mesh"]["mesh_path"] = b["mesh_path"]
                    ov["mesh"]["material"] = copy.deepcopy(b["material"])
                    ov["mesh"]["z_offset"] = elev_z
                    ov["mesh"]["cast_shadows"] = True
                    changed += 1
                    if changed >= 5: break
        # Uniform-tile map fallback (e.g. 15-17 with only 1 unique floor brush): elevate 5 central tiles!
        if changed == 0:
            for ov in cfg["cell_overrides"]:
                if "mesh" not in ov: continue
                if r0 <= ov["row"] <= r1 and c0 <= ov["col"] <= c1:
                    ov["mesh"]["z_offset"] = elev_z
                    ov["mesh"]["z_scale"] = 2.6
                    ov["mesh"]["cast_shadows"] = True
                    changed += 1
                    if changed >= 5: break

    return cfg, changed, picked_id


def _image_metrics(path_a: Path, path_b: Path) -> dict[str, Any]:
    ia = np.asarray(Image.open(path_a).convert("RGB"), dtype=np.float32)
    ib = np.asarray(Image.open(path_b).convert("RGB"), dtype=np.float32)
    mae = float(np.abs(ia - ib).mean())
    ma = [round(float(x), 1) for x in ia.mean(axis=(0, 1))]
    mb = [round(float(x), 1) for x in ib.mean(axis=(0, 1))]
    return {"mae": round(mae, 2), "vanilla_rgb": ma, "repro_rgb": mb}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="*", default=None, help="Run only selected stage tags (e.g. fc1 bi1)")
    parser.add_argument("--workers", type=int, default=4, help="Parallel persistent warm Unity workers (default: 4)")
    parser.add_argument("--stop-warm", action="store_true", help="Stop warm Unity workers after finishing")
    args = parser.parse_args()

    t0 = time.monotonic()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    selected = [s for s in SHOWCASE_STAGES if (not args.only or s["tag"] in args.only)]

    # Step 1: Parallel offline SceneImporter (CPU-bound AB extraction, ~3-5s for 8 stages!)
    packs_meta: dict[str, tuple[dict[str, Any], dict[str, Any], tuple[Path, list[Path]] | None]] = {}
    def _import_one(st: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any], tuple[Path, list[Path]] | None]:
        tag = st["tag"]
        out_dir = PACKS_ROOT / tag
        if out_dir.exists():
            shutil.rmtree(out_dir)
        is_standalone = bool(st.get("standalone", False))
        is_native_hist = bool(st.get("native_hist", False))
        scene_ab = (HIST_AB_ROOT / st["hist_rel"]) if (is_standalone or is_native_hist) else (DEFAULT_AB_ROOT / st["scene_rel"])
        tdirs = [HIST_AB_ROOT / r for r in st["hist_theme_rels"]] if st.get("hist_theme_rels") else None
        pal = import_vanilla_scene(
            scene_ab=scene_ab,
            out_dir=out_dir,
            theme_dirs=tdirs,
            standalone=is_standalone,
            emit_custom_level=is_native_hist,
        )
        cfg = json.loads((out_dir / "map_config.json").read_text(encoding="utf-8"))
        nat_bundle = prepare_native_historical_scene(scene_ab) if is_native_hist else None
        return tag, cfg, pal, nat_bundle

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, max(1, len(selected)))) as ex:
        for tag, cfg, pal, nat_bundle in ex.map(_import_one, selected):
            packs_meta[tag] = (cfg, pal, nat_bundle)
            st_code = next(s["code"] for s in selected if s["tag"] == tag)
            nat_s = f" native_deps={len(nat_bundle[1])}" if nat_bundle else ""
            print(
                f"[IMPORT] {st_code:5s} ({tag}): themes={[Path(p).name for p in pal['theme_dirs']]} "
                f"grid={pal['grid']} tiles={pal['stats']['placed_tiles']} props={pal['stats']['placed_props']} "
                f"skip={pal['stats']['skipped']} albedo={cfg['albedo_gain']} atmo={cfg['atmosphere']}{nat_s}",
                flush=True,
            )

    # Load existing manifest if running --only subset
    manifest_path = OUT_DIR / "gallery_manifest.json"
    existing_by_tag: dict[str, dict[str, Any]] = {}
    if manifest_path.exists():
        try:
            for item in json.loads(manifest_path.read_text(encoding="utf-8")).get("stages", []):
                existing_by_tag[item["tag"]] = item
        except Exception:
            pass

    # Step 2: Parallel 30Hz standardized 4-panel captures across persistent warm worker slots!
    n_workers = max(1, min(args.workers, len(selected)))
    slot_pool: queue.Queue[str] = queue.Queue()
    for wi in range(n_workers):
        slot_pool.put(f"gallery_w{wi}")
    print_lock = threading.Lock()

    def _capture_one(st: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        slot = slot_pool.get()
        try:
            tag = st["tag"]
            cfg, pal, nat_bundle = packs_meta[tag]
            p_van = OUT_DIR / f"{tag}_1_vanilla.png"
            p_rep = OUT_DIR / f"{tag}_2_repro.png"
            p_brs = OUT_DIR / f"{tag}_3_brushed.png"
            p_drg = OUT_DIR / f"{tag}_4_drag.png"

            is_standalone = bool(st.get("standalone", False))
            is_native_hist = bool(st.get("native_hist", False)) and (nat_bundle is not None)
            lvl_doc = (
                json.loads((PACKS_ROOT / tag / "custom_level.json").read_text(encoding="utf-8"))
                if (is_standalone or is_native_hist)
                else None
            )
            last_exc: Exception | None = None
            for attempt in range(2):
                try:
                    start_kwargs: dict[str, Any] = {
                        "operators": OPS,
                        "headless": False,
                        "warm": (attempt == 0),
                        "worker_slot": slot,
                        "display": "auto",
                        "trace": False,
                    }
                    if is_native_hist and nat_bundle is not None:
                        start_kwargs["stage"] = f"native_{tag}"
                        start_kwargs["custom_level"] = lvl_doc
                        start_kwargs["external_scene_bundle"] = nat_bundle[0]
                        start_kwargs["external_dep_bundles"] = nat_bundle[1]
                    elif is_standalone:
                        start_kwargs["stage"] = f"standalone_{tag}"
                        start_kwargs["custom_level"] = lvl_doc
                        start_kwargs["scene_name"] = st.get("scene_name", ZERO_SHELL_SCENE)
                    else:
                        start_kwargs["stage"] = st["stage_id"]

                    with BattleSession.start(**start_kwargs) as s:
                        if is_standalone:
                            _align_standalone_scene(s, pal)
                        # 1. Pure Vanilla (or Zero-Shell empty_scene for 2024 legacy standalone) Baseline
                        s.step(frames=8, mode="realtime")
                        time.sleep(0.28)
                        s.screenshot(p_van)

                        # 2. Pure-C++20 1:1 Reproduction
                        res = s.client.request({"cmd": "custom_map_rebuild", "config": cfg})
                        cm = res.get("custom_map", {})
                        _settle_and_snap(s, p_rep, frames=10, diff_against=p_van, min_diff_mae=2.0)

                        # 3. Live Manual Cell Brushing / Terrain Edit
                        cfg_b, brushed_cnt, brushed_id = _apply_brush_demo(tag, cfg, pal)
                        s.client.request({"cmd": "custom_map_rebuild", "config": cfg_b})
                        _settle_and_snap(s, p_brs, frames=10, diff_against=p_rep, min_diff_mae=1.5)

                        # 4. Restore & Native Drag Highlight Verification (LAST so zero PAUSE leak!)
                        s.client.request({"cmd": "custom_map_rebuild", "config": cfg})
                        s.step(frames=6, mode="realtime")
                        time.sleep(0.20)
                        drag_res = _drag_card(s, st["drag_op"])
                        # Wait deterministically until Xvfb presents the PAUSE + operator card + green tiles!
                        for _ in range(8):
                            time.sleep(0.35)
                            s.screenshot(p_drg)
                            if _image_metrics(p_rep, p_drg)["mae"] >= 12.0:
                                # Extra beat for DOTween green highlight emission to finish fading in
                                time.sleep(0.30)
                                s.screenshot(p_drg)
                                break
                    last_exc = None
                    break
                except Exception as exc:
                    last_exc = exc
                    with print_lock:
                        print(f"  [{slot}] {st['code']:5s} RETRY ({attempt+1}/2) after {type(exc).__name__}: {exc}", flush=True)
                    time.sleep(1.5)
            if last_exc is not None:
                raise last_exc

            metrics = _image_metrics(p_van, p_rep)
            rec = {
                **st,
                "images": {
                    "vanilla": p_van.name,
                    "repro": p_rep.name,
                    "brushed": p_brs.name,
                    "drag": p_drg.name,
                },
                "grid": pal["grid"],
                "stats": pal["stats"],
                "runtime": {
                    "build_ms": round(float(cm.get("build_ms") or 0.0), 1),
                    "primary_shader": cm.get("primary_shader", ""),
                    "total_vertices": cm.get("total_vertices", 0),
                    "tile_pads_spawned": (cm.get("assets") or {}).get("tile_pads_spawned", 0),
                    "props_spawned": (cm.get("assets") or {}).get("props_spawned", 0),
                    "native_highlights_attached": cm.get("native_highlights_attached", 0),
                    "water_effect_rebound": (cm.get("special_surfaces") or {}).get("water_effect_rebound", False),
                    "water_cells": (cm.get("special_surfaces") or {}).get("water_cells", 0),
                    "env_mode": (cm.get("env_lighting") or {}).get("mode", ""),
                    "errors": cm.get("errors", []),
                    "warnings": (cm.get("assets") or {}).get("warnings", []),
                },
                "brush_demo": {"count": brushed_cnt, "brush_id": brushed_id},
                "drag_result": drag_res,
                "metrics": metrics,
            }
            with print_lock:
                print(
                    f"  [{slot}] {st['code']:5s} DONE: build={rec['runtime']['build_ms']}ms shader={rec['runtime']['primary_shader']} "
                    f"verts={rec['runtime']['total_vertices']} pads={rec['runtime']['tile_pads_spawned']} "
                    f"props={rec['runtime']['props_spawned']} hl={rec['runtime']['native_highlights_attached']} "
                    f"brush={brushed_cnt}x({brushed_id}) drag={drag_res} MAE={metrics['mae']} "
                    f"RGB={metrics['vanilla_rgb']}->{metrics['repro_rgb']} errs={rec['runtime']['errors']}",
                    flush=True,
                )
            return tag, rec
        finally:
            slot_pool.put(slot)

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as ex:
            for tag, rec in ex.map(_capture_one, selected):
                existing_by_tag[tag] = rec
    finally:
        if args.stop_warm:
            stop_warm_players()

    ordered = [existing_by_tag[s["tag"]] for s in SHOWCASE_STAGES if s["tag"] in existing_by_tag]
    manifest = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "stages": ordered}
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nALL {len(selected)} STAGES FINISHED in {time.monotonic() - t0:.1f}s (workers={n_workers}, keep_warm={not args.stop_warm}) -> {manifest_path}", flush=True)


if __name__ == "__main__":
    main()
