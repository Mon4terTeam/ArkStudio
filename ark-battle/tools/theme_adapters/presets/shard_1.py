"""Shard 1 Declarative Theme Lighting Adapters (35 Arknights Themes).

Biomes covered:
  - Standard Daylight & Water/Coastal (13): dh1, as4, hs8, fc1, iw5, of7, ri9,
    camp_r_34, sv_ex4, sn5, bp6, m11_11, ra1_105
  - Desert/Sand, Golden Daylight & Ink-Wash (10): zt1, wb8, sn6, cv7, bb10, go8,
    ep6, ea8, wr10, wd7
  - Industrial, Urban & Ruins (12): m14_12, m10_09, mt9, m11_08, go7, mb8,
    m17_05, m16_11, m12_09, dm8, mn8, h14_4

Auto-loaded by ``theme_adapters.presets.discover_preset_adapters()`` into
``theme_adapters.theme_lighting_presets.THEME_LIGHTING_ADAPTERS``.
"""
from __future__ import annotations

from typing import Any

from . import default_shadows, zero_fill_light

ADAPTERS: dict[str, dict[str, Any]] = {
    # -----------------------------------------------------------------------
    # Water / Coastal / Wetland / Bright Daylight (13)
    # -----------------------------------------------------------------------
    "dh1": {
        "theme_key": "dh1",
        "stage_id": "act12side_01",
        "stage_code": "DH-1",
        "title": "多索雷斯 · 假日海滩 (Dossoles Sunlit Holiday Beach)",
        "mood": "daylight_crisp",
        "rationale": (
            "Restores Dossoles bright sunlit shoreline & turquoise resort deck "
            "(vanilla RGB [141.2,146.6,141.6] vs dark/warm legacy [126.3,126.1,120.5], "
            "MAE 28.44). Keeps DH-1's real sun angle with crisp warm-white daylight "
            "([1.0,0.97,0.92], int=1.25, shadow_strength=0.64), cool sky-teal Trilight "
            "ambient ([0.76,0.88,0.96]), and high tonemap_knee=1.45 so sunlit white sand "
            "and water reflections stay luminous without clipping."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.05,
        "ambient": {
            "sky": [0.76, 0.93, 1.24],
            "equator": [0.63, 0.77, 1.03],
            "ground": [0.44, 0.54, 0.72],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [20.53, -33.79, 50.91],
            "color": [0.91, 0.97, 1.00],
            "intensity": 1.35,
            "cast_shadows": True,
            "shadow_strength": 0.60,
        },
        "shadows": default_shadows(
            shadow_ambient=0.54,
            shadow_tint=[0.72, 0.84, 0.98],
            contact_ao=0.34,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 0.80,
        "dir_scale": 1.00,
        "spec_scale": 0.32,
        "tonemap_knee": 1.45,
        "max_local_lights": 127,
    },
    "as4": {
        "theme_key": "as4",
        "stage_id": "act35side_04",
        "stage_code": "AS-4",
        "title": "萨尔贡 · 太阳甩在身后 (Sargon Oasis Water Resort)",
        "mood": "daylight_crisp",
        "rationale": (
            "Lifts dim flat legacy output (vanilla RGB [130.2,121.3,109.1] vs legacy "
            "[119.9,110.4,101.6], MAE 32.31) on this 31-water-cell Sargon plaza. Keeps "
            "the real sun direction with warm desert-oasis daylight ([1.0,0.94,0.86], "
            "int=1.25, shadow_strength=0.58), balanced sunlit sandstone Trilight ambient "
            "([0.80,0.80,0.82]), and controlled terracotta Area fills (area_scale=0.35)."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.72,
        "ambient": {
            "sky": [0.74, 0.70, 0.70],
            "equator": [0.61, 0.58, 0.58],
            "ground": [0.43, 0.41, 0.41],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [29.96, 56.26, -148.42],
            "color": [1.00, 0.94, 0.86],
            "intensity": 1.05,
            "cast_shadows": True,
            "shadow_strength": 0.58,
        },
        "shadows": default_shadows(
            shadow_ambient=0.48,
            shadow_tint=[0.74, 0.80, 0.92],
            contact_ao=0.34,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.28,
        "point_scale": 0.85,
        "dir_scale": 1.00,
        "spec_scale": 0.30,
        "tonemap_knee": 1.25,
        "max_local_lights": 127,
    },
    "hs8": {
        "theme_key": "hs8",
        "stage_id": "act31side_08",
        "stage_code": "HS-8",
        "title": "炎国稻田 · 怀黍离 (Yan Flooded Rice Paddies)",
        "mood": "daylight_crisp",
        "rationale": (
            "Eliminates legacy warm-yellow shift over flooded paddies (vanilla RGB "
            "[116.0,116.9,118.6] vs legacy [119.0,116.3,111.9], MAE 27.15). Keeps HS-8's "
            "grazing daylight angle with clean neutral sun ([0.99,0.98,0.95], int=1.30, "
            "shadow_strength=0.64), crisp sky-blue Trilight ([0.74,0.80,0.90]), and "
            "restrained area_scale=0.25 to prevent the 104-range sky Area panel from "
            "washing out ridge shadows."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.06,
        "ambient": {
            "sky": [0.74, 0.80, 0.90],
            "equator": [0.61, 0.66, 0.75],
            "ground": [0.43, 0.46, 0.52],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [3.63, 46.64, -148.36],
            "color": [0.99, 0.98, 0.95],
            "intensity": 1.30,
            "cast_shadows": True,
            "shadow_strength": 0.64,
        },
        "shadows": default_shadows(
            shadow_ambient=0.48,
            shadow_tint=[0.72, 0.80, 0.95],
            contact_ao=0.36,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.25,
        "point_scale": 0.85,
        "dir_scale": 1.00,
        "spec_scale": 0.30,
        "tonemap_knee": 1.35,
        "max_local_lights": 127,
    },
    "fc1": {
        "theme_key": "fc1",
        "stage_id": "act22side_01",
        "stage_code": "FC-1",
        "title": "维多利亚 · 芦苇沼泽 (Victorian Reed Marsh Wetland)",
        "mood": "daylight_crisp",
        "rationale": (
            "Lifts murky legacy marsh brightness (vanilla RGB [98.9,91.1,85.2] vs legacy "
            "[88.1,81.2,75.7], MAE 16.33) while preserving all 27 wetland water cells and "
            "wind-blown reeds. Rebalances raw amber sun ([0.90,0.75,0.57]) into soft "
            "late-afternoon wetland light ([1.0,0.92,0.80], int=1.05, shadow_strength=0.52) "
            "over mist-grey Trilight ambient ([0.66,0.67,0.72])."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.98,
        "ambient": {
            "sky": [0.70, 0.74, 0.86],
            "equator": [0.58, 0.61, 0.71],
            "ground": [0.41, 0.43, 0.50],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [8.40, 45.13, 32.29],
            "color": [0.98, 0.95, 0.90],
            "intensity": 1.18,
            "cast_shadows": True,
            "shadow_strength": 0.52,
        },
        "shadows": default_shadows(
            shadow_ambient=0.50,
            shadow_tint=[0.72, 0.78, 0.88],
            contact_ao=0.36,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.50,
        "point_scale": 0.85,
        "dir_scale": 0.95,
        "spec_scale": 0.28,
        "tonemap_knee": 1.28,
        "max_local_lights": 127,
    },
    "iw5": {
        "theme_key": "iw5",
        "stage_id": "act15side_05",
        "stage_code": "IW-5",
        "title": "炎国尚蜀 · 水墨山城 (Shangshu Misty Ink-Wash Mountain Town)",
        "mood": "daylight_crisp",
        "rationale": (
            "Corrects +12 RGB over-bright washout in legacy (vanilla RGB "
            "[113.7,116.2,124.0] vs legacy [126.9,128.1,134.0], MAE 20.56). Raw scene uses "
            "diffuse misty sky ambient ([0.87,0.90,0.94]) with minimal sun (int=0.1). "
            "Explicit exposure=0.72, cool porcelain-mist Trilight ([0.84,0.89,0.98]), and "
            "soft overcast key sun (int=0.50, shadow_strength=0.42, shadow_ambient=0.56) "
            "preserve the serene Shangshu mountain ink atmosphere with subtle relief."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.14,
        "ambient": {
            "sky": [0.98, 1.02, 1.10],
            "equator": [0.81, 0.85, 0.91],
            "ground": [0.57, 0.59, 0.64],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [-12.45, -3.14, 91.85],
            "color": [0.95, 0.97, 1.00],
            "intensity": 0.82,
            "cast_shadows": True,
            "shadow_strength": 0.42,
        },
        "shadows": default_shadows(
            shadow_ambient=0.62,
            shadow_tint=[0.76, 0.82, 0.94],
            contact_ao=0.28,
            macro_ao=0.18,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.50,
        "point_scale": 0.90,
        "dir_scale": 0.85,
        "spec_scale": 0.24,
        "tonemap_knee": 1.38,
        "max_local_lights": 127,
    },
    "of7": {
        "theme_key": "of7",
        "stage_id": "a003_07",
        "stage_code": "OF-7",
        "title": "汐斯塔海滩 · 一锤定音 (Siesta Sunlit Beach Boardwalk)",
        "mood": "daylight_crisp",
        "rationale": (
            "Fixes yellow/tan color drift in legacy (vanilla RGB [130.9,130.6,131.3] vs "
            "legacy [126.3,122.0,117.4], MAE 19.74) caused by raw amber sun "
            "([1.0,0.85,0.73]) under Gamma pow(2.2). Rebalances sun to crisp beach "
            "daylight ([1.0,0.97,0.94], int=1.28, shadow_strength=0.64) paired with cool "
            "ocean-sky Trilight ([0.76,0.82,0.94]) at exposure=0.86 (0 local lights)."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.86,
        "ambient": {
            "sky": [0.76, 0.82, 0.94],
            "equator": [0.63, 0.68, 0.78],
            "ground": [0.44, 0.48, 0.55],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [20.53, -33.79, 50.91],
            "color": [1.00, 0.97, 0.94],
            "intensity": 1.28,
            "cast_shadows": True,
            "shadow_strength": 0.64,
        },
        "shadows": default_shadows(
            shadow_ambient=0.48,
            shadow_tint=[0.72, 0.82, 0.98],
            contact_ao=0.34,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 0.90,
        "dir_scale": 1.00,
        "spec_scale": 0.30,
        "tonemap_knee": 1.40,
        "max_local_lights": 127,
    },
    "ri9": {
        "theme_key": "ri9",
        "stage_id": "act12d0_09",
        "stage_code": "RI-9",
        "title": "萨尔贡密林 · 走出密林 (Sargon Sunlit Rainforest Canopy)",
        "mood": "daylight_crisp",
        "rationale": (
            "Restores vibrant tropical emerald canopy & river brightness lost in legacy "
            "(vanilla RGB [118.7,126.1,100.3] vs dull legacy [112.4,111.4,87.4], MAE "
            "18.10). Pairs crisp dappled jungle sun ([1.0,0.98,0.88], int=1.18, "
            "shadow_strength=0.62) with verdant sky-foliage Trilight ([0.66,0.82,0.78]) "
            "and boosted point_scale=1.15 for the 3 emerald river-glow Point lights."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.98,
        "ambient": {
            "sky": [0.66, 0.88, 0.96],
            "equator": [0.55, 0.73, 0.80],
            "ground": [0.38, 0.51, 0.56],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [9.50, -23.69, 102.52],
            "color": [0.96, 1.00, 0.96],
            "intensity": 1.28,
            "cast_shadows": True,
            "shadow_strength": 0.62,
        },
        "shadows": default_shadows(
            shadow_ambient=0.50,
            shadow_tint=[0.70, 0.84, 0.86],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 1.15,
        "dir_scale": 1.00,
        "spec_scale": 0.28,
        "tonemap_knee": 1.35,
        "max_local_lights": 127,
    },
    "camp_r_34": {
        "theme_key": "camp_r_34",
        "stage_id": "camp_r_34",
        "stage_code": "灰石剧场",
        "title": "米诺斯花园 · 灰石剧场 (Minos Sunlit Limestone Amphitheater)",
        "mood": "daylight_crisp",
        "rationale": (
            "Fixes severe dark/flat legacy regression (vanilla RGB [126.2,123.3,105.6] "
            "vs dark legacy [115.0,108.7,96.0], MAE 31.02) on low-albedo_gain=1.03 "
            "limestone. Explicit exposure=1.28, warm Mediterranean sunlight "
            "([1.0,0.96,0.86], int=1.42, shadow_strength=0.62), and airy sky Trilight "
            "([0.72,0.78,0.84]) restore sculpted amphitheater steps and bright water."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.02,
        "ambient": {
            "sky": [0.66, 0.72, 0.78],
            "equator": [0.55, 0.60, 0.65],
            "ground": [0.38, 0.42, 0.45],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [21.81, 37.72, 64.34],
            "color": [1.00, 0.96, 0.86],
            "intensity": 1.15,
            "cast_shadows": True,
            "shadow_strength": 0.62,
        },
        "shadows": default_shadows(
            shadow_ambient=0.46,
            shadow_tint=[0.74, 0.80, 0.92],
            contact_ao=0.36,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 1.00,
        "dir_scale": 1.05,
        "spec_scale": 0.28,
        "tonemap_knee": 1.28,
        "max_local_lights": 127,
    },
    "sv_ex4": {
        "theme_key": "sv_ex4",
        "stage_id": "act18d3_ex04",
        "stage_code": "SV-EX-4",
        "title": "盐风城 · 崩溃边缘 (Sal Viento Coastal Town)",
        "mood": "daylight_crisp",
        "rationale": (
            "Restores cool sea-breeze stone tone lost in warm legacy output (vanilla RGB "
            "[119.5,122.4,123.6] vs warm legacy [121.4,120.5,117.4], MAE 23.79). Keeps "
            "SV-EX-4's real coastal sun direction with clean neutral sun ([0.98,0.98,0.98], "
            "int=1.35, shadow_strength=0.64), crisp sea-sky Trilight ([0.74,0.80,0.92]), "
            "and controlled point_scale=0.75 across the 11 warm streetlamp Points."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.58,
        "ambient": {
            "sky": [0.90, 0.96, 1.08],
            "equator": [0.75, 0.80, 0.90],
            "ground": [0.52, 0.56, 0.63],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [33.05, -53.23, 2.17],
            "color": [0.98, 0.98, 0.98],
            "intensity": 1.65,
            "cast_shadows": True,
            "shadow_strength": 0.62,
        },
        "shadows": default_shadows(
            shadow_ambient=0.56,
            shadow_tint=[0.72, 0.80, 0.96],
            contact_ao=0.36,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 1.10,
        "dir_scale": 1.00,
        "spec_scale": 0.30,
        "tonemap_knee": 1.42,
        "max_local_lights": 127,
    },
    "sn5": {
        "theme_key": "sn5",
        "stage_id": "act17side_05",
        "stage_code": "SN-5",
        "title": "格兰法洛灯塔 · 灯塔控制室 (Gran Faro Overcast Lighthouse)",
        "mood": "twilight_blue",
        "rationale": (
            "Fixes warm-brown legacy drift on Gran Faro's stormy maritime masonry "
            "(vanilla RGB [72.5,74.6,81.4] vs legacy [75.2,71.6,70.5], MAE 18.61). "
            "Replaces amber raw sun ([1.0,0.81,0.60], int=1.9) with cool overcast ocean "
            "daylight ([0.92,0.94,0.98], int=0.95, shadow_strength=0.52) and slate-blue "
            "Trilight ambient ([0.54,0.62,0.78]) while keeping the 2 amber lamp Points."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.24,
        "ambient": {
            "sky": [0.68, 0.76, 0.92],
            "equator": [0.56, 0.63, 0.76],
            "ground": [0.39, 0.44, 0.53],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [34.56, -44.04, 20.41],
            "color": [0.92, 0.94, 0.98],
            "intensity": 1.25,
            "cast_shadows": True,
            "shadow_strength": 0.48,
        },
        "shadows": default_shadows(
            shadow_ambient=0.50,
            shadow_tint=[0.68, 0.78, 0.96],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 0.95,
        "dir_scale": 0.92,
        "spec_scale": 0.30,
        "tonemap_knee": 1.20,
        "max_local_lights": 127,
    },
    "bp6": {
        "theme_key": "bp6",
        "stage_id": "act34side_06",
        "stage_code": "BP-6",
        "title": "阿戈尔海巢 · 阿戈尔失格 (Aegir Deep-Sea Nest Platform)",
        "mood": "sci_fi_lab",
        "rationale": (
            "Restores luminous bioluminescent deep-sea violet-blue tone darkened in "
            "legacy (vanilla RGB [92.7,90.6,112.9] vs dark legacy [84.5,77.8,94.9], "
            "MAE 21.35). Compensates albedo_gain=1.38 + 8 huge overlapping Area panels "
            "(up to 96 range) with exposure=0.82, area_scale=0.24, vibrant abyssal-blue "
            "Trilight ([0.74,0.80,1.12]), and crisp metallic specular (spec_scale=0.36)."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.48,
        "ambient": {
            "sky": [0.94, 0.98, 1.28],
            "equator": [0.78, 0.81, 1.06],
            "ground": [0.55, 0.57, 0.74],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [31.24, 5.39, -160.73],
            "color": [0.96, 0.92, 1.00],
            "intensity": 1.55,
            "cast_shadows": True,
            "shadow_strength": 0.48,
        },
        "shadows": default_shadows(
            shadow_ambient=0.54,
            shadow_tint=[0.68, 0.76, 0.98],
            contact_ao=0.32,
            macro_ao=0.20,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.62,
        "point_scale": 1.50,
        "dir_scale": 0.95,
        "spec_scale": 0.36,
        "tonemap_knee": 1.38,
        "max_local_lights": 127,
    },
    "m11_11": {
        "theme_key": "m11_11",
        "stage_id": "main_11-11",
        "stage_code": "11-13",
        "title": "维多利亚墓园 · 无法停止 (Victorian Rainy Cemetery)",
        "mood": "twilight_blue",
        "rationale": (
            "Fixes severe +25 RGB over-brightening in legacy (vanilla RGB "
            "[74.5,78.9,74.0] vs washed-out legacy [99.3,100.0,90.3], MAE 21.94). Pairs "
            "explicit exposure=0.72 with moody mossy-slate Trilight ([0.48,0.58,0.58]), "
            "muted overcast directional light ([0.92,0.96,0.92], int=0.82, "
            "shadow_strength=0.48), and low area_scale=0.24 across the 5 wide Area fills."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.72,
        "ambient": {
            "sky": [0.48, 0.58, 0.58],
            "equator": [0.40, 0.48, 0.48],
            "ground": [0.28, 0.34, 0.34],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [19.56, 0.70, -174.53],
            "color": [0.92, 0.96, 0.92],
            "intensity": 0.82,
            "cast_shadows": True,
            "shadow_strength": 0.48,
        },
        "shadows": default_shadows(
            shadow_ambient=0.42,
            shadow_tint=[0.70, 0.78, 0.82],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.24,
        "point_scale": 0.85,
        "dir_scale": 0.90,
        "spec_scale": 0.24,
        "tonemap_knee": 1.15,
        "max_local_lights": 127,
    },
    "ra1_105": {
        "theme_key": "ra1_105",
        "stage_id": "obt/sandbox/sandbox_1/level_sandbox1_105",
        "stage_code": "RA1-105",
        "title": "生息演算 · 绿洲浅滩 (Reclamation Algorithm Desert Oasis)",
        "mood": "daylight_crisp",
        "rationale": (
            "Restores warm sunlit ochre riverbank & crisp desert contrast dulled in "
            "legacy (vanilla RGB [107.7,94.3,76.7] vs dark legacy [91.2,85.0,69.7], "
            "MAE 22.39). Keeps RA1-105's high desert sun angle with golden daylight "
            "([1.0,0.93,0.82], int=1.35, shadow_strength=0.66) and warm-sand Trilight "
            "ambient ([0.84,0.78,0.72]) at exposure=0.94 (0 local lights)."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.28,
        "ambient": {
            "sky": [0.94, 0.90, 0.92],
            "equator": [0.78, 0.75, 0.76],
            "ground": [0.55, 0.52, 0.53],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [26.49, -23.80, 87.90],
            "color": [1.00, 0.96, 0.92],
            "intensity": 1.55,
            "cast_shadows": True,
            "shadow_strength": 0.64,
        },
        "shadows": default_shadows(
            shadow_ambient=0.54,
            shadow_tint=[0.76, 0.80, 0.88],
            contact_ao=0.36,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 0.90,
        "dir_scale": 1.05,
        "spec_scale": 0.28,
        "tonemap_knee": 1.42,
        "max_local_lights": 127,
    },

    # -----------------------------------------------------------------------
    # Desert / Sand, Golden Daylight & Ink-Wash (10)
    # -----------------------------------------------------------------------
    "zt1": {
        "theme_key": "zt1",
        "stage_id": "act29side_01",
        "stage_code": "ZT-1",
        "title": "莱塔尼亚 · 崔林特尔梅之金 (Leithanien Golden Courtyard)",
        "mood": "daylight_crisp",
        "rationale": (
            "Sharpens golden sunlight & architectural relief over legacy (vanilla RGB "
            "[90.1,84.2,75.3] vs flat legacy [87.9,82.5,74.5], MAE 18.27). Keeps ZT-1's "
            "diagonal sun angle with warm autumn-gold daylight ([1.0,0.92,0.80], "
            "int=1.38, shadow_strength=0.62) and balanced stone-sky Trilight "
            "([0.66,0.66,0.68]) at exposure=1.08 (0 local lights)."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.24,
        "ambient": {
            "sky": [0.68, 0.76, 0.90],
            "equator": [0.56, 0.63, 0.75],
            "ground": [0.39, 0.44, 0.52],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [30.61, -30.10, 35.52],
            "color": [0.98, 0.96, 0.92],
            "intensity": 1.38,
            "cast_shadows": True,
            "shadow_strength": 0.62,
        },
        "shadows": default_shadows(
            shadow_ambient=0.48,
            shadow_tint=[0.74, 0.78, 0.90],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 0.90,
        "dir_scale": 1.00,
        "spec_scale": 0.28,
        "tonemap_knee": 1.28,
        "max_local_lights": 127,
    },
    "wb8": {
        "theme_key": "wb8",
        "stage_id": "act23side_08",
        "stage_code": "WB-8",
        "title": "炎国玉门 · 旷古边关 (Yumen Frontier Fortress)",
        "mood": "daylight_crisp",
        "rationale": (
            "Tames +11 R over-brightening in legacy (vanilla RGB [116.5,99.9,80.1] vs "
            "legacy [127.2,106.7,82.3], MAE 18.01) while controlling 11 huge overlapping "
            "sandstone Area lights (up to 28x20 size, range 63) + 7 Points. Explicit "
            "exposure=0.78, area_scale=0.14, point_scale=0.65, warm frontier sun "
            "([1.0,0.90,0.74], int=1.25, shadow_strength=0.66), and warm desert-dust "
            "Trilight ([0.76,0.68,0.60]) carve crisp rampart shadows."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.78,
        "ambient": {
            "sky": [0.76, 0.68, 0.60],
            "equator": [0.63, 0.56, 0.50],
            "ground": [0.44, 0.39, 0.35],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [30.53, 41.14, 162.45],
            "color": [1.00, 0.90, 0.74],
            "intensity": 1.25,
            "cast_shadows": True,
            "shadow_strength": 0.66,
        },
        "shadows": default_shadows(
            shadow_ambient=0.44,
            shadow_tint=[0.76, 0.78, 0.86],
            contact_ao=0.38,
            macro_ao=0.26,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.14,
        "point_scale": 0.65,
        "dir_scale": 0.98,
        "spec_scale": 0.26,
        "tonemap_knee": 1.32,
        "max_local_lights": 127,
    },
    "sn6": {
        "theme_key": "sn6",
        "stage_id": "act17side_06",
        "stage_code": "SN-6",
        "title": "伊比利亚 · 愚人号黄金战舰 (Stultifera Navis Gilded Deck)",
        "mood": "lantern_courtyard",
        "rationale": (
            "Restores rich gilded-bronze deck luster darkened in legacy (vanilla RGB "
            "[76.8,65.1,51.0] vs dim legacy [65.9,57.2,47.8], MAE 14.29). With 12 giant "
            "overhead deck Area panels (up to 59x44 size, range 80), area_scale=0.12 "
            "prevents washout while exposure=0.78, warm bronze Trilight ([0.56,0.48,0.38]), "
            "and soft overhead sun ([1.0,0.90,0.74], int=0.72, shadow_strength=0.48) "
            "recreate the opulent dim warship deck."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.96,
        "ambient": {
            "sky": [0.52, 0.44, 0.34],
            "equator": [0.36, 0.31, 0.24],
            "ground": [0.24, 0.20, 0.16],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [23.52, 0.00, 19.33],
            "color": [1.00, 0.91, 0.76],
            "intensity": 1.25,
            "cast_shadows": True,
            "shadow_strength": 0.46,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.46,
            shadow_tint=[0.74, 0.72, 0.78],
            contact_ao=0.36,
            macro_ao=0.22,
            local_occlusion=0.38,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.06,
        "point_scale": 0.80,
        "dir_scale": 1.05,
        "spec_scale": 0.34,
        "tonemap_knee": 1.28,
        "max_local_lights": 127,
    },
    "cv7": {
        "theme_key": "cv7",
        "stage_id": "act28side_07",
        "stage_code": "CV-7",
        "title": "黑钢 · 白热拓荒镇 (Blacksteel Frontier Mining Town)",
        "mood": "golden_sunset",
        "rationale": (
            "Eliminates extreme orange washout in legacy (vanilla RGB [91.6,79.6,74.1] "
            "vs oversaturated legacy [111.1,87.6,63.5], MAE 23.64) caused by raw amber "
            "sun ([1.0,0.76,0.21]) + 6 orange Area lights. Rebalances sun to warm dusty "
            "daylight ([1.0,0.91,0.80], int=1.05, shadow_strength=0.62), cool slate-dust "
            "Trilight ([0.64,0.62,0.70]), and restrained area_scale=0.18 at exposure=0.72."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.72,
        "ambient": {
            "sky": [0.64, 0.62, 0.70],
            "equator": [0.53, 0.51, 0.58],
            "ground": [0.37, 0.36, 0.41],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [39.08, -44.95, 84.60],
            "color": [1.00, 0.91, 0.80],
            "intensity": 1.05,
            "cast_shadows": True,
            "shadow_strength": 0.62,
        },
        "shadows": default_shadows(
            shadow_ambient=0.44,
            shadow_tint=[0.74, 0.78, 0.90],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.18,
        "point_scale": 0.75,
        "dir_scale": 0.95,
        "spec_scale": 0.26,
        "tonemap_knee": 1.25,
        "max_local_lights": 127,
    },
    "bb10": {
        "theme_key": "bb10",
        "stage_id": "act33side_10",
        "stage_code": "BB-10",
        "title": "巴别塔终章 · 特蕾西娅圣殿 (Theresa's Babel Sanctuary)",
        "mood": "sci_fi_lab",
        "rationale": (
            "Restores cool silver-azure luminosity over legacy (vanilla RGB "
            "[98.8,103.0,112.6] vs dim legacy [94.9,96.7,101.8], MAE 12.83). Keeps "
            "BB-10's near-vertical sanctuary key angle with crisp cool-white sun "
            "([0.95,0.97,1.0], int=0.95, shadow_strength=0.50), cool cerulean Trilight "
            "([0.66,0.74,0.92]), and balanced area_scale=0.25 for the 8 ceiling/pillar "
            "Area lights at exposure=0.76."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.10,
        "ambient": {
            "sky": [0.88, 0.94, 1.04],
            "equator": [0.74, 0.79, 0.87],
            "ground": [0.53, 0.56, 0.62],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [-6.28, 0.00, -90.00],
            "color": [0.98, 0.98, 1.00],
            "intensity": 0.80,
            "cast_shadows": True,
            "shadow_strength": 0.36,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.62,
            shadow_tint=[0.72, 0.80, 0.96],
            contact_ao=0.22,
            macro_ao=0.12,
            local_occlusion=0.25,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.14,
        "point_scale": 0.90,
        "dir_scale": 0.92,
        "spec_scale": 0.32,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "go8": {
        "theme_key": "go8",
        "stage_id": "act37side_08",
        "stage_code": "GO-8",
        "title": "维多利亚 · 圣殿王庭 (Victoria Royal Cathedral Court)",
        "mood": "crimson_ruin",
        "rationale": (
            "Fixes +11 RGB over-brightening in legacy (vanilla RGB [76.2,62.2,61.1] vs "
            "washed legacy [87.0,72.9,68.3], MAE 22.08). Pairs exposure=0.94 with moody "
            "crimson-slate cathedral Trilight ([0.48,0.42,0.50]), warm stained-glass "
            "directional beam ([1.0,0.90,0.82], int=1.10, shadow_strength=0.54), and "
            "controlled area_scale=0.28 for the 96-range hall fill light."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.24,
        "ambient": {
            "sky": [0.60, 0.54, 0.62],
            "equator": [0.50, 0.45, 0.51],
            "ground": [0.35, 0.31, 0.36],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [-15.93, -12.53, -154.70],
            "color": [1.00, 0.90, 0.82],
            "intensity": 1.32,
            "cast_shadows": True,
            "shadow_strength": 0.54,
        },
        "shadows": default_shadows(
            shadow_ambient=0.44,
            shadow_tint=[0.72, 0.74, 0.90],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.42,
        "point_scale": 0.90,
        "dir_scale": 0.92,
        "spec_scale": 0.28,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "ep6": {
        "theme_key": "ep6",
        "stage_id": "act39side_06",
        "stage_code": "EP-6",
        "title": "流沙船坞 · 若退路在燃烧 (Hamada Quicksand Dockyard)",
        "mood": "daylight_crisp",
        "rationale": (
            "Eliminates +18-22 RGB blown-out over-brightening in legacy (vanilla RGB "
            "[122.1,108.7,97.7] vs washed legacy [139.8,128.2,119.3], MAE 27.20). Keeps "
            "EP-6's desert sun angle with clean warm daylight ([1.0,0.95,0.87], int=1.38, "
            "shadow_strength=0.60), cool slate shadow-fill Trilight ([0.54,0.56,0.62]), "
            "and controlled area_scale=0.28 for the 85-range dock Area fill."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.84,
        "ambient": {
            "sky": [0.54, 0.56, 0.62],
            "equator": [0.45, 0.46, 0.51],
            "ground": [0.31, 0.32, 0.36],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [31.11, 45.00, 162.47],
            "color": [1.00, 0.95, 0.87],
            "intensity": 1.20,
            "cast_shadows": True,
            "shadow_strength": 0.60,
        },
        "shadows": default_shadows(
            shadow_ambient=0.42,
            shadow_tint=[0.72, 0.78, 0.92],
            contact_ao=0.36,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.20,
        "point_scale": 0.90,
        "dir_scale": 1.00,
        "spec_scale": 0.28,
        "tonemap_knee": 1.28,
        "max_local_lights": 127,
    },
    "ea8": {
        "theme_key": "ea8",
        "stage_id": "act41side_08",
        "stage_code": "EA-8",
        "title": "萨尔贡遗迹 · 夜尽之时 (Sargon Relic Settlement Dawn)",
        "mood": "crimson_ruin",
        "rationale": (
            "Matches vanilla dusty golden-brown relic settlement (vanilla RGB "
            "[80.2,73.1,58.6], legacy MAE 14.97) while adding crisp real-time shadows "
            "across the terraced ruins. Controls 13 high-intensity wide-range amber Area "
            "lights (up to int=8.0, range 97) via area_scale=0.12, paired with exposure=0.72, "
            "earthy olive-sand Trilight ([0.56,0.58,0.54]), and warm dawn sun."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.18,
        "ambient": {
            "sky": [0.70, 0.76, 0.92],
            "equator": [0.58, 0.63, 0.76],
            "ground": [0.41, 0.44, 0.53],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [12.45, -17.91, -158.32],
            "color": [0.98, 0.97, 0.94],
            "intensity": 1.28,
            "cast_shadows": True,
            "shadow_strength": 0.54,
        },
        "shadows": default_shadows(
            shadow_ambient=0.52,
            shadow_tint=[0.74, 0.78, 0.84],
            contact_ao=0.34,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.28,
        "point_scale": 0.80,
        "dir_scale": 0.95,
        "spec_scale": 0.26,
        "tonemap_knee": 1.22,
        "max_local_lights": 127,
    },
    "wr10": {
        "theme_key": "wr10",
        "stage_id": "act16d5_10",
        "stage_code": "WR-10",
        "title": "炎国水墨 · 夕（画中人） (Who Is Real Ink-Scroll World)",
        "mood": "daylight_crisp",
        "rationale": (
            "WR-10's vanilla StandardToon scene has NO directional sun (raw_sun=None), "
            "relying on bright rice-paper ambient ([0.96,0.96,0.97]) + 2 warm lantern Area "
            "lights (vanilla RGB [120.8,119.4,123.0], legacy MAE 18.31). Uses explicit "
            "sun_policy='override' with a gentle high-angle paper-daylight key "
            "([0.98,0.98,1.0], int=0.55, shadow_strength=0.40, shadow_ambient=0.58) and "
            "clean scroll-white Trilight ([0.86,0.87,0.92]) so ink outlines stay airy."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.06,
        "ambient": {
            "sky": [0.96, 0.97, 1.02],
            "equator": [0.80, 0.81, 0.85],
            "ground": [0.56, 0.56, 0.59],
        },
        "sun_policy": "override",
        "sun": {
            "euler_deg": [26.00, -32.00, 0.00],
            "color": [0.98, 0.98, 1.00],
            "intensity": 0.72,
            "cast_shadows": True,
            "shadow_strength": 0.40,
        },
        "shadows": default_shadows(
            shadow_ambient=0.64,
            shadow_tint=[0.78, 0.80, 0.88],
            contact_ao=0.26,
            macro_ao=0.16,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.35,
        "point_scale": 0.80,
        "dir_scale": 0.85,
        "spec_scale": 0.18,
        "tonemap_knee": 1.42,
        "max_local_lights": 127,
    },
    "wd7": {
        "theme_key": "wd7",
        "stage_id": "act18d0_07",
        "stage_code": "WD-7",
        "title": "萨尔贡古城 · 家园 (Sargon Sun-Baked Desert Citadel)",
        "mood": "daylight_crisp",
        "rationale": (
            "Lifts bright warm desert citadel radiance & crisp shadow relief over legacy "
            "(vanilla RGB [155.0,122.5,84.4] vs legacy [149.6,116.8,79.2], MAE 21.05). "
            "Keeps WD-7's real desert sun angle with blazing warm-white sunlight "
            "([1.0,0.94,0.82], int=1.38, shadow_strength=0.68), high tonemap_knee=1.48, "
            "and warm desert-sky Trilight ([0.90,0.82,0.72]) at exposure=0.96 (0 local lights)."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.96,
        "ambient": {
            "sky": [0.88, 0.86, 0.88],
            "equator": [0.73, 0.71, 0.73],
            "ground": [0.51, 0.50, 0.51],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [26.49, -23.80, 87.90],
            "color": [0.98, 0.96, 0.92],
            "intensity": 1.38,
            "cast_shadows": True,
            "shadow_strength": 0.68,
        },
        "shadows": default_shadows(
            shadow_ambient=0.48,
            shadow_tint=[0.76, 0.78, 0.86],
            contact_ao=0.36,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 0.90,
        "dir_scale": 1.05,
        "spec_scale": 0.26,
        "tonemap_knee": 1.48,
        "max_local_lights": 127,
    },

    # -----------------------------------------------------------------------
    # Industrial, Urban & Ruins (12)
    # -----------------------------------------------------------------------
    "m14_12": {
        "theme_key": "m14_12",
        "stage_id": "main_14-12",
        "stage_code": "14-14",
        "title": "伦蒂尼姆飞艇 · 高空拒阻行动 (Londinium Airship Flight Deck)",
        "mood": "crimson_ruin",
        "rationale": (
            "Lifts severe dark legacy collapse on the airship deck (vanilla RGB "
            "[80.1,69.9,64.1] vs dark legacy [65.2,58.7,56.8], MAE 23.35). With 33 "
            "high-intensity warm deck Area strips (up to int=8.48, range 72), explicit "
            "area_scale=0.08 lets searchlights pool naturally without clipping while "
            "exposure=1.10, overcast steel-sky Trilight ([0.46,0.48,0.56]), and neutral "
            "sun ([0.95,0.92,0.88], int=0.95) restore metallic hull contrast."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.16,
        "ambient": {
            "sky": [0.52, 0.50, 0.54],
            "equator": [0.43, 0.42, 0.45],
            "ground": [0.30, 0.29, 0.31],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [18.95, 0.55, 111.25],
            "color": [1.00, 0.94, 0.88],
            "intensity": 1.02,
            "cast_shadows": True,
            "shadow_strength": 0.48,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.46,
            shadow_tint=[0.72, 0.78, 0.90],
            contact_ao=0.34,
            macro_ao=0.20,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.10,
        "point_scale": 0.85,
        "dir_scale": 0.95,
        "spec_scale": 0.32,
        "tonemap_knee": 1.22,
        "max_local_lights": 127,
    },
    "m10_09": {
        "theme_key": "m10_09",
        "stage_id": "main_10-09",
        "stage_code": "10-10",
        "title": "伦蒂尼姆城墙 · 旧日之影 (Londinium Fortress Ramparts)",
        "mood": "crimson_ruin",
        "rationale": (
            "Fixes warm-red over-brightening in legacy (vanilla RGB [88.5,85.0,86.5] vs "
            "warm legacy [98.2,90.9,84.6], MAE 20.39) caused by orange raw sun "
            "([0.99,0.83,0.50]) + 8 intense Area panels (up to int=9.0). Rebalances sun "
            "to neutral overcast daylight ([0.98,0.96,0.94], int=0.95, shadow_strength=0.54), "
            "cool masonry-slate Trilight ([0.64,0.66,0.74]), and area_scale=0.14 at exposure=0.72."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.12,
        "ambient": {
            "sky": [0.76, 0.80, 0.88],
            "equator": [0.63, 0.66, 0.73],
            "ground": [0.44, 0.46, 0.51],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [17.28, -36.45, 62.40],
            "color": [0.98, 0.96, 0.94],
            "intensity": 1.35,
            "cast_shadows": True,
            "shadow_strength": 0.60,
        },
        "shadows": default_shadows(
            shadow_ambient=0.48,
            shadow_tint=[0.74, 0.78, 0.88],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.28,
        "point_scale": 0.80,
        "dir_scale": 0.92,
        "spec_scale": 0.28,
        "tonemap_knee": 1.32,
        "max_local_lights": 127,
    },
    "mt9": {
        "theme_key": "mt9",
        "stage_id": "act42side_09",
        "stage_code": "MT-9",
        "title": "拉特兰圣堂 · 解经 (Laterano Azure Sanctuary Hall)",
        "mood": "daylight_crisp",
        "rationale": (
            "Fixes yellow-marble shift from raw amber sun ([1.0,0.87,0.58], int=1.92) "
            "in legacy (vanilla RGB [110.4,116.0,128.2] vs warm legacy [116.0,118.4,125.3], "
            "MAE 22.41). Keeps MT-9's grazing cathedral sun angle with crisp cool-white "
            "daylight ([0.96,0.97,1.0], int=1.35, shadow_strength=0.66), clean azure "
            "Trilight ([0.66,0.78,0.96]), and area_scale=0.45 for the 3 skylight Area panels."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.03,
        "ambient": {
            "sky": [0.84, 0.89, 0.97],
            "equator": [0.71, 0.75, 0.82],
            "ground": [0.50, 0.53, 0.58],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [5.47, 60.72, -149.86],
            "color": [1.00, 0.98, 0.98],
            "intensity": 0.94,
            "cast_shadows": True,
            "shadow_strength": 0.36,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.64,
            shadow_tint=[0.74, 0.82, 0.96],
            contact_ao=0.22,
            macro_ao=0.12,
            local_occlusion=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.12,
        "point_scale": 0.90,
        "dir_scale": 0.96,
        "spec_scale": 0.28,
        "tonemap_knee": 1.32,
        "max_local_lights": 127,
    },
    "m11_08": {
        "theme_key": "m11_08",
        "stage_id": "main_11-08",
        "stage_code": "11-9",
        "title": "伦蒂尼姆街头 · 以命换命 (Londinium Wartime Cobblestone Street)",
        "mood": "crimson_ruin",
        "rationale": (
            "Tames +7 R over-brightening in legacy (vanilla RGB [76.4,72.7,73.4] vs "
            "legacy [83.8,77.0,75.1], MAE 15.91) while controlling 23 long narrow street "
            "Area strips (range 34-92). Explicit exposure=0.92, area_scale=0.14, cool "
            "overcast slate Trilight ([0.46,0.49,0.56]), and restrained directional light "
            "([0.96,0.92,0.88], int=0.90, shadow_strength=0.50) preserve wartime mood."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.16,
        "ambient": {
            "sky": [0.58, 0.62, 0.68],
            "equator": [0.48, 0.51, 0.56],
            "ground": [0.34, 0.36, 0.39],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [37.80, 38.19, -179.64],
            "color": [0.96, 0.92, 0.88],
            "intensity": 1.15,
            "cast_shadows": True,
            "shadow_strength": 0.50,
        },
        "shadows": default_shadows(
            shadow_ambient=0.46,
            shadow_tint=[0.74, 0.78, 0.88],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.24,
        "point_scale": 0.80,
        "dir_scale": 0.90,
        "spec_scale": 0.26,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "go7": {
        "theme_key": "go7",
        "stage_id": "act37side_07",
        "stage_code": "GO-7",
        "title": "伦蒂尼姆黄昏 · 锈王冠 (Londinium Amber Dusk Avenue)",
        "mood": "golden_sunset",
        "rationale": (
            "Restores dramatic rust-gold Londinium dusk warmth darkened in legacy "
            "(vanilla RGB [91.6,75.6,69.3] vs dim legacy [77.0,66.5,60.6], MAE 22.36). "
            "Keeps GO-7's low grazing dusk sun angle (fwd.z=+0.35) with rich amber beam "
            "([1.0,0.82,0.66], int=1.85, shadow_strength=0.52), dusk rose-slate Trilight "
            "([0.62,0.52,0.52]), and area_scale=0.16 across the 26 warm street Area lights."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.16,
        "ambient": {
            "sky": [0.62, 0.52, 0.52],
            "equator": [0.51, 0.43, 0.43],
            "ground": [0.36, 0.30, 0.30],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [48.54, 58.57, 160.12],
            "color": [1.00, 0.82, 0.66],
            "intensity": 1.85,
            "cast_shadows": True,
            "shadow_strength": 0.52,
        },
        "shadows": default_shadows(
            shadow_ambient=0.42,
            shadow_tint=[0.74, 0.72, 0.86],
            contact_ao=0.36,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.16,
        "point_scale": 0.85,
        "dir_scale": 1.05,
        "spec_scale": 0.28,
        "tonemap_knee": 1.24,
        "max_local_lights": 127,
    },
    "mb8": {
        "theme_key": "mb8",
        "stage_id": "act15d0_08",
        "stage_code": "MB-8",
        "title": "曼斯菲尔德监狱 · 激战之末 (Mansfield Prison Interior Hall)",
        "mood": "sci_fi_lab",
        "rationale": (
            "Matches Mansfield Prison's warm fluorescent concrete interior (vanilla RGB "
            "[88.8,78.5,73.6], strong legacy baseline MAE 8.94) while adding subtle real-time "
            "shadow depth. Tightly controls 24 massive overlapping ceiling Area banks (up to "
            "116x23 size, range 78) with area_scale=0.06, paired with warm concrete Trilight "
            "([0.56,0.50,0.46]) and soft overhead key (int=0.55, shadow_strength=0.42)."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.35,
        "ambient": {
            "sky": [0.96, 0.84, 0.76],
            "equator": [0.46, 0.40, 0.37],
            "ground": [0.30, 0.26, 0.24],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [3.18, -14.58, -28.68],
            "color": [1.00, 0.93, 0.84],
            "intensity": 1.75,
            "cast_shadows": True,
            "shadow_strength": 0.32,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.58,
            shadow_tint=[0.76, 0.74, 0.80],
            contact_ao=0.22,
            macro_ao=0.12,
            local_occlusion=0.20,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.14,
        "point_scale": 0.80,
        "dir_scale": 1.15,
        "spec_scale": 0.26,
        "tonemap_knee": 1.30,
        "max_local_lights": 127,
    },
    "m17_05": {
        "theme_key": "m17_05",
        "stage_id": "main_17-05",
        "stage_code": "17-6",
        "title": "维多利亚卫星站 · 风波暗涌 (Victorian Satellite Relay Station)",
        "mood": "sci_fi_lab",
        "rationale": (
            "Fixes severe drab legacy mismatch (vanilla RGB [101.9,112.3,110.4] vs muted "
            "legacy [98.5,103.8,100.6], MAE 34.97) on low-albedo_gain=1.03 metallic decks. "
            "Explicit exposure=1.18, cool teal-steel Trilight ([0.62,0.78,0.82]), crisp "
            "daylight key ([0.96,0.99,1.0], int=1.28, shadow_strength=0.56), and clean "
            "area_scale=0.65 for the 4 compact station Area lights restore hi-tech sheen."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.94,
        "ambient": {
            "sky": [0.58, 0.68, 0.72],
            "equator": [0.48, 0.56, 0.60],
            "ground": [0.34, 0.39, 0.42],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [45.97, 22.45, 35.41],
            "color": [0.96, 0.99, 1.00],
            "intensity": 1.12,
            "cast_shadows": True,
            "shadow_strength": 0.56,
        },
        "shadows": default_shadows(
            shadow_ambient=0.46,
            shadow_tint=[0.70, 0.82, 0.92],
            contact_ao=0.36,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.45,
        "point_scale": 0.95,
        "dir_scale": 1.00,
        "spec_scale": 0.34,
        "tonemap_knee": 1.25,
        "max_local_lights": 127,
    },
    "m16_11": {
        "theme_key": "m16_11",
        "stage_id": "main_16-11",
        "stage_code": "16-12",
        "title": "乌萨斯矿井 · 深埋地底 (Ursus Deep Underground Mine)",
        "mood": "sci_fi_lab",
        "rationale": (
            "Restores cool subterranean steel-blue contrast over warm-flat legacy "
            "(vanilla RGB [87.1,86.6,94.1] vs legacy [85.1,83.1,87.4], MAE 15.63). Pairs "
            "exposure=1.08 with cool cavern-blue Trilight ([0.52,0.58,0.72]), crisp "
            "overhead work-shaft directional key ([0.96,0.97,1.0], int=1.10, "
            "shadow_strength=0.46), and balanced area_scale=0.35 / point_scale=1.00 for "
            "the 8 mixed cool/warm worklamp Area panels + 6 Point lamps."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.08,
        "ambient": {
            "sky": [0.48, 0.58, 0.76],
            "equator": [0.38, 0.46, 0.61],
            "ground": [0.26, 0.32, 0.42],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [6.76, 5.05, 90.54],
            "color": [0.96, 0.98, 1.00],
            "intensity": 1.60,
            "cast_shadows": True,
            "shadow_strength": 0.44,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.46,
            shadow_tint=[0.70, 0.78, 0.94],
            contact_ao=0.32,
            macro_ao=0.18,
            local_occlusion=0.30,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.36,
        "point_scale": 1.15,
        "dir_scale": 1.10,
        "spec_scale": 0.34,
        "tonemap_knee": 1.42,
        "max_local_lights": 127,
    },
    "m12_09": {
        "theme_key": "m12_09",
        "stage_id": "main_12-09",
        "stage_code": "12-10",
        "title": "伦蒂尼姆战区 · 广播热线正繁忙 (Londinium Overcast Warzone)",
        "mood": "crimson_ruin",
        "rationale": (
            "Corrects +8-9 RGB over-brightening in legacy (vanilla RGB [70.2,69.5,69.9] "
            "vs bright legacy [79.7,77.3,76.2], MAE 14.50). Explicit exposure=0.84, "
            "neutral ash-grey Trilight ([0.46,0.49,0.53]), overcast directional light "
            "([0.98,0.96,0.94], int=0.95, shadow_strength=0.52), and vivid point_scale=1.15 "
            "for the 4 compact ember Point fires restore bleak wartime grit."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.04,
        "ambient": {
            "sky": [0.58, 0.62, 0.66],
            "equator": [0.48, 0.51, 0.55],
            "ground": [0.34, 0.36, 0.38],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [22.24, 44.83, -165.48],
            "color": [0.98, 0.96, 0.94],
            "intensity": 1.12,
            "cast_shadows": True,
            "shadow_strength": 0.48,
        },
        "shadows": default_shadows(
            shadow_ambient=0.46,
            shadow_tint=[0.74, 0.78, 0.86],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.50,
        "point_scale": 1.15,
        "dir_scale": 0.92,
        "spec_scale": 0.26,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "dm8": {
        "theme_key": "dm8",
        "stage_id": "act9d0_08",
        "stage_code": "DM-8",
        "title": "卡兹戴尔荒野 · 离散 (Kazdel Sun-Bleached Badlands)",
        "mood": "daylight_crisp",
        "rationale": (
            "Fixes severe yellow/orange saturation & -14 B drop in legacy (vanilla RGB "
            "[150.1,124.3,96.8] vs orange legacy [144.4,112.9,82.9], MAE 24.14) caused by "
            "raw orange sun ([0.99,0.77,0.51]). Rebalances sun to crisp warm badlands "
            "daylight ([1.0,0.94,0.84], int=1.35, shadow_strength=0.66), dusty neutral-sky "
            "Trilight ([0.86,0.84,0.84]), and restrained area_scale=0.28 for the wide yellow Area."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.94,
        "ambient": {
            "sky": [0.86, 0.84, 0.84],
            "equator": [0.71, 0.70, 0.70],
            "ground": [0.50, 0.49, 0.49],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [27.47, -30.39, 50.48],
            "color": [1.00, 0.94, 0.84],
            "intensity": 1.35,
            "cast_shadows": True,
            "shadow_strength": 0.66,
        },
        "shadows": default_shadows(
            shadow_ambient=0.48,
            shadow_tint=[0.76, 0.80, 0.90],
            contact_ao=0.36,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.28,
        "point_scale": 0.80,
        "dir_scale": 1.02,
        "spec_scale": 0.26,
        "tonemap_knee": 1.45,
        "max_local_lights": 127,
    },
    "mn8": {
        "theme_key": "mn8",
        "stage_id": "act13d5_08",
        "stage_code": "MN-8",
        "title": "卡西米尔大骑士领 · 商业联合 (Kazimierz Major Arena Plaza)",
        "mood": "daylight_crisp",
        "rationale": (
            "Fixes severe -22 B / -11 G yellow washout in legacy (vanilla RGB "
            "[99.4,99.6,105.9] vs muddy legacy [97.6,88.4,84.0], MAE 32.18) caused by "
            "orange raw sun ([1.0,0.77,0.57]) under Gamma pow(2.2). Keeps MN-8's real "
            "arena sun direction with clean cool-white daylight ([0.97,0.98,1.0], "
            "int=1.20, shadow_strength=0.66) and bright azure sky Trilight ([0.66,0.78,0.96])."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.14,
        "ambient": {
            "sky": [0.78, 0.84, 0.96],
            "equator": [0.65, 0.70, 0.80],
            "ground": [0.45, 0.49, 0.56],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [23.73, -33.57, 119.34],
            "color": [0.99, 0.98, 0.98],
            "intensity": 1.35,
            "cast_shadows": True,
            "shadow_strength": 0.66,
        },
        "shadows": default_shadows(
            shadow_ambient=0.50,
            shadow_tint=[0.70, 0.80, 0.98],
            contact_ao=0.36,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 0.90,
        "dir_scale": 1.00,
        "spec_scale": 0.30,
        "tonemap_knee": 1.32,
        "max_local_lights": 127,
    },
    "h14_4": {
        "theme_key": "h14_4",
        "stage_id": "hard_14-04",
        "stage_code": "H14-4",
        "title": "源石内部 · 灯塔行动-4 (Assimilated Universe Originium Interior)",
        "mood": "crimson_ruin",
        "rationale": (
            "Lifts dim legacy output inside the luminous Originium crystal space "
            "(vanilla RGB [137.8,108.1,93.8] vs dark legacy [123.0,97.7,86.2], MAE 14.77). "
            "Explicit exposure=1.24, warm amber-rose crystal Trilight ([0.84,0.72,0.72]), "
            "radiant directional key ([1.0,0.92,0.80], int=1.38, shadow_strength=0.56), "
            "and high tonemap_knee=1.42 preserve translucent crystal glow and depth."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.24,
        "ambient": {
            "sky": [0.84, 0.80, 0.86],
            "equator": [0.70, 0.66, 0.71],
            "ground": [0.49, 0.46, 0.50],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [35.91, 49.90, 63.44],
            "color": [1.00, 0.97, 0.92],
            "intensity": 1.38,
            "cast_shadows": True,
            "shadow_strength": 0.56,
        },
        "shadows": default_shadows(
            shadow_ambient=0.50,
            shadow_tint=[0.78, 0.76, 0.88],
            contact_ao=0.36,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.50,
        "point_scale": 0.95,
        "dir_scale": 1.02,
        "spec_scale": 0.32,
        "tonemap_knee": 1.42,
        "max_local_lights": 127,
    },
}
