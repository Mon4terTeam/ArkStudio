"""Seed Core Declarative Theme Lighting Adapters (Original 18 Verified Arknights Themes).

Auto-loaded by ``theme_adapters.presets.discover_preset_adapters()`` into
``theme_adapters.theme_lighting_presets.THEME_LIGHTING_ADAPTERS``.

Contains the 10 original benchmark maps (``ga2``, ``wd8``, ``iw4``, ``at7``, ``pv7``,
``tl9``, ``bp7``, ``cw8``, ``bb8``, ``at8``) plus the 8 second-batch verified themes
(``dv8``, ``ds8``, ``ic6``, ``he8``, ``m15_15``, ``sl6``, ``bi1``, ``lt6``).
"""
from __future__ import annotations

from typing import Any

from . import default_shadows, zero_fill_light

ADAPTERS: dict[str, dict[str, Any]] = {
    "ga2": {
        "theme_key": "ga2",
        "stage_id": "act16side_02",
        "stage_code": "GA-2",
        "title": "拉特兰 · 吾导先路 (Laterano White-Stone Daylight)",
        "mood": "daylight_crisp",
        "rationale": (
            "Fixes yellow/orange marble washout from the old auto-solver (vanilla RGB "
            "[121,123,125] vs old RT [140,130,117]). Unity's raw MainLight ([1.0,0.788,0.471] "
            "at int=1.7) gets raised to pow(2.2) in Gamma-mode _LightColor0 -> [3.21,1.90,0.61], "
            "turning Laterano white marble orange. We keep GA-2's real sun angle, rebalance "
            "sun to crisp warm-white daylight ([1.0,0.97,0.93], int=1.05, dir_scale=0.78), "
            "pair with clean azure cathedral Trilight ambient ([0.72,0.78,0.90]), and dial "
            "down the 11 peach under-arch Area lights (area_scale=0.45)."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.22,
        "ambient": {
            "sky": [0.80, 0.84, 0.92],
            "equator": [0.64, 0.68, 0.75],
            "ground": [0.44, 0.47, 0.53],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [2.13, -48.46, -55.82],
            "color": [1.00, 0.97, 0.93],
            "intensity": 1.22,
            "cast_shadows": True,
            "shadow_strength": 0.68,
        },
        "fill_light": zero_fill_light(),
        "area_scale": 0.45,
        "point_scale": 0.80,
        "dir_scale": 0.95,
        "spec_scale": 0.25,
        "tonemap_knee": 1.35,
        "max_local_lights": 128,
    },
    "wd8": {
        "theme_key": "wd8",
        "stage_id": "act18d0_08",
        "stage_code": "WD-8",
        "title": "切尔诺伯格 · 大雪将至 (Ursus Arctic Snowfield)",
        "mood": "arctic_snow",
        "rationale": (
            "Fixes severe dark-snow regression (vanilla RGB [124,119,138] vs old RT [77,73,79], "
            "MAE +18.08). `TX_Qcity_iceN_A_opaque.png` is authored with mean albedo 0.132 "
            "(plus 0.9 material tint), which vanilla Unity compensated in Gamma space with "
            "m_AmbientIntensity=1.40 + bright lightmaps. In linear PBR, WD-8 explicitly declares "
            "exposure=1.15 alongside crisp cool-white snow Trilight ambient ([1.20,1.15,1.44]) "
            "and bright winter daylight sun ([0.97,0.97,1.00], int=1.32, dir_scale=1.05) while "
            "keeping tonemap_knee=1.35 so sunlit snow stays crisp without flat clipping."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.28,
        "ambient": {
            "sky": [1.20, 1.15, 1.44],
            "equator": [0.99, 0.95, 1.20],
            "ground": [0.71, 0.68, 0.88],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [28.74, -48.08, 97.77],
            "color": [0.97, 0.97, 1.00],
            "intensity": 1.32,
            "cast_shadows": True,
            "shadow_strength": 0.52,
        },
        "shadows": default_shadows(shadow_ambient=0.34),
        "fill_light": zero_fill_light(),
        "area_scale": 0.75,
        "point_scale": 1.15,
        "dir_scale": 1.05,
        "spec_scale": 0.24,
        "tonemap_knee": 1.35,
        "max_local_lights": 128,
    },
    "iw4": {
        "theme_key": "iw4",
        "stage_id": "act15side_04",
        "stage_code": "IW-4",
        "title": "尚蜀古城 · 秉烛 (Shangshu Lantern Courtyard, 119 Lights)",
        "mood": "lantern_courtyard",
        "rationale": (
            "Preserves the -13.58 MAE win (vanilla [97,81,69] vs RT [94,79,65]). IW-4's "
            "m_AmbientProbe is corrupted (4.48e+19) and the scene packs 94 high-overlap "
            "golden lantern Area lights + 24 Point + 1 Spot. Explicit area_scale=0.065 prevents "
            "lantern overlap blowout while dusk warm-slate Trilight ([0.66,0.60,0.56]) + raw "
            "cool moonlight MainLight preserves dramatic courtyard contrast."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.16,
        "ambient": {
            "sky": [0.71, 0.65, 0.60],
            "equator": [0.60, 0.55, 0.51],
            "ground": [0.45, 0.41, 0.38],
        },
        "sun_policy": "use_raw",
        "sun": {
            "euler_deg": [-20.63, 34.02, -3.18],
            "color": [0.5314, 0.5719, 0.6691],
            "intensity": 0.20,
            "cast_shadows": True,
            "shadow_strength": 0.35,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            contact_ao=0.30,
            macro_ao=0.18,
            local_occlusion=0.32,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.075,
        "point_scale": 1.15,
        "dir_scale": 1.00,
        "spec_scale": 0.28,
        "tonemap_knee": 1.10,
        "max_local_lights": 128,
    },
    "at7": {
        "theme_key": "at7",
        "stage_id": "act44side_07",
        "stage_code": "AT-7",
        "title": "东国夜市 · 冷月 (Higashi Neon Night Market, 48 Lights)",
        "mood": "neon_night",
        "rationale": (
            "Improves on the -2.57 MAE win while fixing slight warm-storefront dimness "
            "(vanilla [82,74,72] vs old RT [73,68,75]). Trims over-saturated cobalt sky from "
            "0.91 -> 0.82, lifts area_scale=1.55 and point_scale=1.80 so neon booths, vending "
            "machines, and warm shrine lamps pop against cool moonlit asphalt."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.18,
        "ambient": {
            "sky": [0.68, 0.69, 0.79],
            "equator": [0.56, 0.57, 0.66],
            "ground": [0.41, 0.42, 0.48],
        },
        "sun_policy": "use_raw",
        "sun": {
            "euler_deg": [-3.91, 0.52, 111.04],
            "color": [0.0136, 0.0338, 0.0868],
            "intensity": 2.00,
            "cast_shadows": True,
            "shadow_strength": 0.35,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            contact_ao=0.30,
            macro_ao=0.18,
            local_occlusion=0.34,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 1.65,
        "point_scale": 1.90,
        "dir_scale": 1.00,
        "spec_scale": 0.38,
        "tonemap_knee": 1.15,
        "max_local_lights": 128,
    },
    "pv7": {
        "theme_key": "pv7",
        "stage_id": "act38side_07",
        "stage_code": "PV-7",
        "title": "叙拉古新篇 · 地铁站厅 (Siracusa Evening Metro Plaza, 45 Lights)",
        "mood": "twilight_blue",
        "rationale": (
            "Lifts warm café umbrella Area lights (36) and station Spot lights (9) to match "
            "vanilla [106,91,80] (old auto-RT was dim at [94,81,74]; higher local gains in "
            "rt_lights_demo cut MAE further to 18.31). Balances cool metro hall Trilight "
            "([0.66,0.66,0.74]) with area_scale=1.75, point_scale=2.10, exposure=1.08."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.08,
        "ambient": {
            "sky": [0.66, 0.66, 0.74],
            "equator": [0.55, 0.55, 0.62],
            "ground": [0.40, 0.40, 0.46],
        },
        "sun_policy": "use_raw",
        "sun": {
            "euler_deg": [1.91, 0.22, -59.61],
            "color": [0.5294, 0.5538, 0.6706],
            "intensity": 0.30,
            "cast_shadows": True,
            "shadow_strength": 0.68,
        },
        "fill_light": zero_fill_light(),
        "area_scale": 1.75,
        "point_scale": 2.10,
        "dir_scale": 1.10,
        "spec_scale": 0.35,
        "tonemap_knee": 1.20,
        "max_local_lights": 128,
    },
    "tl9": {
        "theme_key": "tl9",
        "stage_id": "act55side_09",
        "stage_code": "TL-9",
        "title": "花园广场 · 自由的黄昏 (Dusk Lantern Garden Plaza, 111 Lights)",
        "mood": "twilight_blue",
        "rationale": (
            "Tames the +11 RGB over-brightening from old auto-RT (vanilla [64,66,69] vs old "
            "RT [75,77,77]). With 42 warm stall Area lights and 69 perimeter Point lights, "
            "explicit exposure=0.90, cool dusk Trilight ([0.46,0.50,0.59]), area_scale=0.95, "
            "and point_scale=0.32 keep warm lantern pools rich without washing out hedges."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.90,
        "ambient": {
            "sky": [0.46, 0.50, 0.59],
            "equator": [0.38, 0.42, 0.49],
            "ground": [0.27, 0.30, 0.36],
        },
        "sun_policy": "use_raw",
        "sun": {
            "euler_deg": [2.55, 10.64, 120.34],
            "color": [0.0645, 0.0833, 0.1321],
            "intensity": 2.00,
            "cast_shadows": True,
            "shadow_strength": 0.35,
        },
        "fill_light": zero_fill_light(),
        "area_scale": 0.95,
        "point_scale": 0.32,
        "dir_scale": 1.00,
        "spec_scale": 0.26,
        "tonemap_knee": 1.05,
        "max_local_lights": 128,
    },
    "bp7": {
        "theme_key": "bp7",
        "stage_id": "act34side_07",
        "stage_code": "BP-7",
        "title": "阿戈尔 · 深海之城 (Aegir Deep-Sea Metallic City, 38 Lights)",
        "mood": "sci_fi_lab",
        "rationale": (
            "Preserves the -8.64 MAE win while tightening blue/red channel balance (vanilla "
            "[73,79,85] vs old RT [66,80,95]). `TX_AGE_opaque.png` has dark metallic albedo "
            "0.147 (metallic=1.0, m_AmbientIntensity=1.40). Explicit exposure=1.20 + balanced "
            "deep-sea slate Trilight ([0.90,1.02,1.14]) + area_scale=0.38 avoids blowout from "
            "the 8 high-overlap Area panels while letting the 30 Point accents glint on steel."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.66,
        "ambient": {
            "sky": [0.88, 0.94, 1.02],
            "equator": [0.74, 0.79, 0.86],
            "ground": [0.54, 0.58, 0.64],
        },
        "sun_policy": "use_raw",
        "sun": {
            "euler_deg": [33.67, -25.18, -160.73],
            "color": [0.8168, 0.8382, 0.7828],
            "intensity": 1.20,
            "cast_shadows": True,
            "shadow_strength": 0.68,
        },
        "fill_light": zero_fill_light(),
        "area_scale": 0.38,
        "point_scale": 1.45,
        "dir_scale": 0.95,
        "spec_scale": 0.36,
        "tonemap_knee": 1.25,
        "max_local_lights": 128,
    },
    "cw8": {
        "theme_key": "cw8",
        "stage_id": "act25side_08",
        "stage_code": "CW-8",
        "title": "哥伦比亚 · 孤星实验室 (Lone Trail Sci-Fi Lab, 8 Area Lights)",
        "mood": "sci_fi_lab",
        "rationale": (
            "Matches vanilla sterile warm-white lab lighting ([122,117,107] vs old RT "
            "[121,119,112] which was slightly cool/cyan). Compensates m_AmbientIntensity=1.40 "
            "explicitly via exposure=0.70 + neutral-warm overhead Trilight ([0.96,0.97,0.94]) "
            "+ clean warm-white directional light ([0.98,0.90,0.80], int=0.92) + area_scale=0.90 "
            "for the 8 overhead ceiling panels."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.70,
        "ambient": {
            "sky": [0.96, 0.97, 0.94],
            "equator": [0.80, 0.81, 0.78],
            "ground": [0.58, 0.59, 0.57],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [14.88, 32.08, -159.70],
            "color": [0.98, 0.90, 0.80],
            "intensity": 0.92,
            "cast_shadows": True,
            "shadow_strength": 0.36,
        },
        "fill_light": zero_fill_light(),
        "area_scale": 0.90,
        "point_scale": 1.00,
        "dir_scale": 0.95,
        "spec_scale": 0.32,
        "tonemap_knee": 1.25,
        "max_local_lights": 128,
    },
    "bb8": {
        "theme_key": "bb8",
        "stage_id": "act33side_08",
        "stage_code": "BB-8",
        "title": "卡兹戴尔 · 巴别塔废墟 (Kazdel Babel Scorched Ruins, 25 Area Lights)",
        "mood": "crimson_ruin",
        "rationale": (
            "Fixes the +5.02 MAE over-bright washed-out regression (vanilla [99,80,74] vs old "
            "RT [119,98,90]). Old auto-RT gave milky cool-grey ambient ([0.70,0.72,0.79]) and "
            "area_scale=1.30 on a dark m_AmbientIntensity=0.50 ruin. Explicit exposure=1.14, "
            "dusty slate-warm Trilight ([0.54,0.50,0.53]), crisp diagonal sunbeams "
            "(int=1.45, dir_scale=0.90), and controlled ember Area lights (area_scale=0.62) "
            "restore dramatic Kazdel light-and-shadow contrast."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.24,
        "ambient": {
            "sky": [0.55, 0.52, 0.56],
            "equator": [0.46, 0.43, 0.47],
            "ground": [0.33, 0.31, 0.34],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [57.71, -49.47, 40.18],
            "color": [0.95, 0.87, 0.78],
            "intensity": 1.52,
            "cast_shadows": True,
            "shadow_strength": 0.48,
        },
        "shadows": default_shadows(
            shadow_ambient=0.38,
            contact_ao=0.34,
            macro_ao=0.22,
            local_occlusion=0.42,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.62,
        "point_scale": 0.90,
        "dir_scale": 0.90,
        "spec_scale": 0.26,
        "tonemap_knee": 1.15,
        "max_local_lights": 128,
    },
    "at8": {
        "theme_key": "at8",
        "stage_id": "act44side_08",
        "stage_code": "AT-8",
        "title": "东国昭和街 · 逝川 (Showa Amber Sunset Festival, 41 Lights)",
        "mood": "golden_sunset",
        "rationale": (
            "Fixes the +4.43 MAE milky-haze over-bright regression (vanilla [91,69,58] vs old "
            "RT [112,88,83]). Old auto-RT injected lavender-blue ambient ([0.62,0.56,0.60]) "
            "and over-drove central Area/Point lamps, turning the stone lane pale grey. "
            "Explicit exposure=0.58, warm amber-plum sunset Trilight ([0.51,0.42,0.40] — zero "
            "milky blue IBL haze), warm grazing sunset sun, and controlled local scales "
            "(area_scale=0.42, point_scale=0.44) restore rich twilight festival warmth."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.66,
        "ambient": {
            "sky": [0.54, 0.46, 0.44],
            "equator": [0.45, 0.39, 0.37],
            "ground": [0.32, 0.28, 0.26],
        },
        "sun_policy": "override",
        "sun": {
            "euler_deg": [-26.0, 48.0, 0.0],
            "color": [1.00, 0.72, 0.46],
            "intensity": 0.56,
            "cast_shadows": True,
            "shadow_strength": 0.40,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.32,
            contact_ao=0.30,
            macro_ao=0.18,
            local_occlusion=0.38,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.46,
        "point_scale": 0.48,
        "dir_scale": 0.95,
        "spec_scale": 0.24,
        "tonemap_knee": 1.10,
        "max_local_lights": 128,
    },
    "dv8": {
        "theme_key": "dv8",
        "stage_id": "act19side_08",
        "stage_code": "DV-8",
        "title": "莱茵工厂 · 连接内心 (Rhine Lab Industrial Factory)",
        "mood": "sci_fi_lab",
        "rationale": (
            "Fixes dark, flat brownish legacy scene_native output (vanilla RGB [103.5,94.4,96.6] "
            "vs legacy [85.5,76.0,73.2], MAE 32.70). Raw MainLight ([1.0,0.7838,0.6176], int=1.64) "
            "turns overly orange after Gamma pow(2.2), so override_keep_angle preserves the real "
            "factory sun direction while softening to warm cream-peach ([1.0,0.89,0.86], int=1.55, "
            "dir_scale=1.02). Exposure 1.18 and cool slate-blue Trilight ambient ([0.64,0.66,0.81]) "
            "match vanilla brightness while restoring sunlit factory roof vs cool steel shadow contrast."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.25,
        "ambient": {
            "sky": [0.64, 0.66, 0.81],
            "equator": [0.53, 0.55, 0.68],
            "ground": [0.38, 0.39, 0.48],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [40.72, 45.37, 22.11],
            "color": [1.0, 0.89, 0.86],
            "intensity": 1.55,
            "cast_shadows": True,
            "shadow_strength": 0.68,
        },
        "area_scale": 0.42,
        "point_scale": 0.9,
        "dir_scale": 1.02,
        "spec_scale": 0.3,
        "tonemap_knee": 1.32,
        "max_local_lights": 127,
        "fill_light": zero_fill_light(),
    },
    "ds8": {
        "theme_key": "ds8",
        "stage_id": "act56side_08",
        "stage_code": "DS-8",
        "title": "梦境街区 · 奇妙夜 (Dream District Neon Night)",
        "mood": "neon_night",
        "rationale": (
            "Restores the luminous mint-cyan dreamy night atmosphere missing in legacy "
            "scene_native (vanilla RGB [89.4,108.2,106.6] vs legacy [70.4,79.8,77.2], MAE 28.00). "
            "Raw sun ([0.251,0.2288,0.1897]) is muddy warm-grey, so override_keep_angle preserves "
            "its angle while replacing it with clean cool-white moonlight ([0.94,0.96,0.99], int=0.92). "
            "Exposure (1.18) with slightly warmer mint-cyan Trilight ambient ([0.74,0.88,0.88]) "
            "balances the R channel gap while keeping vivid emerald grass and iridescent high-ground "
            "glow (area_scale=0.95, point_scale=1.25)."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.18,
        "ambient": {
            "sky": [0.74, 0.88, 0.88],
            "equator": [0.62, 0.74, 0.74],
            "ground": [0.44, 0.53, 0.53],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [18.89, 15.75, -86.27],
            "color": [0.94, 0.96, 0.99],
            "intensity": 0.92,
            "cast_shadows": True,
            "shadow_strength": 0.3,
        },
        "area_scale": 0.95,
        "point_scale": 1.25,
        "dir_scale": 0.95,
        "spec_scale": 0.34,
        "tonemap_knee": 1.25,
        "max_local_lights": 127,
        "fill_light": zero_fill_light(),
    },
    "ic6": {
        "theme_key": "ic6",
        "stage_id": "act20side_06",
        "stage_code": "IC-6",
        "title": "杜林 · 理想城水乐园 (Durin Ideal City Waterpark)",
        "mood": "daylight_crisp",
        "rationale": (
            "Fixes warm-beige flat washout in legacy scene_native (vanilla RGB [111.8,128.6,126.8] "
            "vs legacy [126.5,132.9,117.1], MAE 29.26). Balanced between R1 (under-lit deck) and R2 "
            "(over-bright pool bed): exposure=1.26, tonemap_knee=1.42, strong crisp cool-white daylight "
            "([0.95,0.98,1.0], int=1.72, dir_scale=1.15, shadow_strength=0.48) keeping raw sun angle, "
            "cool pool-sky Trilight ambient ([0.58,0.78,0.98]), and restrained warm local lights "
            "(area_scale=0.42, point_scale=0.30) to keep marble crisp white and water turquoise."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.26,
        "ambient": {
            "sky": [0.58, 0.78, 0.98],
            "equator": [0.47, 0.64, 0.81],
            "ground": [0.33, 0.45, 0.57],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [1.59, -46.88, -56.88],
            "color": [0.95, 0.98, 1.0],
            "intensity": 1.72,
            "cast_shadows": True,
            "shadow_strength": 0.68,
        },
        "area_scale": 0.42,
        "point_scale": 0.3,
        "dir_scale": 1.15,
        "spec_scale": 0.3,
        "tonemap_knee": 1.42,
        "max_local_lights": 127,
        "fill_light": zero_fill_light(),
    },
    "he8": {
        "theme_key": "he8",
        "stage_id": "act26side_08",
        "stage_code": "HE-8",
        "title": "拉特兰 · 空想花庭修道院 (Hortus de Escapismo Monastery)",
        "mood": "lantern_courtyard",
        "rationale": (
            "Fixes over-bright flat tan legacy scene_native output (vanilla RGB [61.0,60.0,59.5] "
            "vs legacy [78.1,75.8,74.4], MAE 25.54). R2 achieved MAE 12.40 (-13.14) with RGB "
            "[54.4,52.8,52.9]. Nudging exposure to 1.13, cool-slate Trilight ambient to "
            "[0.43,0.50,0.58], and local scales to area_scale=0.38, point_scale=1.10, "
            "sun.intensity=1.08 brings brightness cleanly onto vanilla while preserving deep "
            "monastery shadows and crisp warm spotlight pools."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.24,
        "ambient": {
            "sky": [0.43, 0.5, 0.58],
            "equator": [0.35, 0.41, 0.48],
            "ground": [0.25, 0.29, 0.34],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [37.79, 24.77, -154.13],
            "color": [0.98, 0.93, 0.87],
            "intensity": 1.08,
            "cast_shadows": True,
            "shadow_strength": 0.44,
        },
        "shadows": default_shadows(shadow_ambient=0.30, contact_ao=0.32, macro_ao=0.20),
        "area_scale": 0.38,
        "point_scale": 1.1,
        "dir_scale": 0.9,
        "spec_scale": 0.26,
        "tonemap_knee": 1.2,
        "max_local_lights": 127,
        "fill_light": zero_fill_light(),
    },
    "m15_15": {
        "theme_key": "m15_15",
        "stage_id": "main_15-15",
        "stage_code": "15-17",
        "title": "主线15-17 · 洁白密室 (Pure White Secret Chamber, 6 Area Lights)",
        "mood": "sci_fi_lab",
        "rationale": (
            "Fixes warm beige shift and muted contrast in legacy scene_native (vanilla RGB "
            "[123.9,120.4,118.7] vs legacy [121.5,114.4,109.3], MAE 30.12). Raw MainLight "
            "[0.882,0.823,0.720] tinted the white chamber yellow; keeping its exact angle while "
            "rebalancing sun to crisp sterile white ([0.98,0.98,1.00], int=0.85), pairing "
            "cool-neutral Trilight ambient ([0.84,0.85,0.89]), and dialing down the 6 large "
            "overlapping white Area panels (area_scale=0.32) preserves the iconic clean white "
            "chamber look."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.90,
        "ambient": {
            "sky": [0.82, 0.85, 0.88],
            "equator": [0.68, 0.71, 0.74],
            "ground": [0.48, 0.50, 0.52],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [26.31, 0.0, -90.0],
            "color": [0.99, 0.99, 1.00],
            "intensity": 1.02,
            "cast_shadows": True,
            "shadow_strength": 0.30,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.22,
            contact_ao=0.24,
            macro_ao=0.14,
            local_occlusion=0.30,
        ),
        "area_scale": 0.30,
        "point_scale": 0.9,
        "dir_scale": 0.85,
        "spec_scale": 0.28,
        "tonemap_knee": 1.32,
        "max_local_lights": 127,
        "fill_light": zero_fill_light(),
    },
    "sl6": {
        "theme_key": "sl6",
        "stage_id": "act27side_06",
        "stage_code": "SL-6",
        "title": "汐斯塔 · 火山旅梦温泉 (Siesta Volcanic Pink-Violet Resort, 5 Area Lights)",
        "mood": "golden_sunset",
        "rationale": (
            "Restores SL-6's signature pink-magenta sunset & lavender hot-spring atmosphere lost "
            "in legacy (vanilla RGB [113.1,85.8,104.7] vs legacy [94.9,74.6,90.9], MAE 24.79, "
            "where legacy atmosphere dropped to drab brown [0.405,0.337,0.316]). Uses raw "
            "pink-magenta sun angle/tint ([0.95,0.64,0.86], int=1.45, soft shadow_strength=0.18 "
            "matching raw 0.01 feel), rich violet Trilight ambient ([0.68,0.49,0.78]), and "
            "controlled warm/cyan pool Area lights (area_scale=0.35)."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.11,
        "ambient": {
            "sky": [0.74, 0.52, 0.76],
            "equator": [0.62, 0.44, 0.64],
            "ground": [0.44, 0.31, 0.46],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [5.75, 58.83, -167.47],
            "color": [1.0, 0.69, 0.85],
            "intensity": 1.40,
            "cast_shadows": True,
            "shadow_strength": 0.24,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            contact_ao=0.32,
            macro_ao=0.20,
            local_occlusion=0.40,
        ),
        "area_scale": 0.42,
        "point_scale": 0.9,
        "dir_scale": 1.05,
        "spec_scale": 0.3,
        "tonemap_knee": 1.24,
        "max_local_lights": 127,
        "fill_light": zero_fill_light(),
    },
    "bi1": {
        "theme_key": "bi1",
        "stage_id": "act14side_01",
        "stage_code": "BI-1",
        "title": "谢拉格 · 风雪过境 (Kjerag Glacial Snowfield, 0 Local Lights)",
        "mood": "arctic_snow",
        "rationale": (
            "Demonstrates realtime_pbr excellence on a 0-local-light scene. Legacy snow drifts "
            "clipped to flat blown-out white (vanilla RGB [116.2,140.0,153.1] vs legacy "
            "[135.9,154.9,165.7], MAE 33.22). Keeps BI-1's real sun angle with gentle "
            "neutral-white daylight ([0.98,0.96,0.94], int=0.95, shadow_strength=0.38) and raw "
            "Kjerag glacial cyan-blue Trilight ambient ([0.46,0.68,0.86]) at exposure=0.92 so "
            "sunlit snow and cool ice shadows stay sculpted without clipping."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.96,
        "ambient": {
            "sky": [0.66, 0.86, 1.00],
            "equator": [0.54, 0.72, 0.84],
            "ground": [0.39, 0.52, 0.62],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [34.65, -31.85, -14.28],
            "color": [0.95, 0.98, 1.0],
            "intensity": 1.18,
            "cast_shadows": True,
            "shadow_strength": 0.44,
        },
        "shadows": default_shadows(
            shadow_ambient=0.36,
            contact_ao=0.34,
            macro_ao=0.22,
        ),
        "area_scale": 0.75,
        "point_scale": 1.0,
        "dir_scale": 1.0,
        "spec_scale": 0.34,
        "tonemap_knee": 1.32,
        "max_local_lights": 127,
        "fill_light": zero_fill_light(),
    },
    "lt6": {
        "theme_key": "lt6",
        "stage_id": "lt_19_06",
        "stage_code": "LT-6",
        "title": "保全博物馆 · 特别顾客 (Glass Atrium Museum, 6 Lights)",
        "mood": "daylight_crisp",
        "rationale": (
            "Restores the bright airy skylight museum atrium & crisp diagonal shadows that legacy "
            "darkened and muddied (vanilla RGB [119.1,115.4,116.4] vs legacy [110.6,104.1,100.5], "
            "MAE 32.57). Keeps LT-6's raw sun angle for true atrium beam direction "
            "([1.00,0.96,0.90], int=1.25, shadow_strength=0.45), lifts cool daylight Trilight "
            "ambient ([0.74,0.80,0.90]), scales down the huge 119-range overhead Area light "
            "(area_scale=0.35) to protect shadow contrast, and keeps the 3 display-case Point "
            "accents crisp (point_scale=1.10)."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.98,
        "ambient": {
            "sky": [0.74, 0.83, 0.95],
            "equator": [0.61, 0.69, 0.79],
            "ground": [0.43, 0.49, 0.56],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [23.16, -34.19, -34.68],
            "color": [0.98, 0.98, 1.0],
            "intensity": 1.45,
            "cast_shadows": True,
            "shadow_strength": 0.72,
        },
        "area_scale": 0.22,
        "point_scale": 1.15,
        "dir_scale": 1.1,
        "spec_scale": 0.3,
        "tonemap_knee": 1.28,
        "max_local_lights": 127,
        "fill_light": zero_fill_light(),
    },
}
