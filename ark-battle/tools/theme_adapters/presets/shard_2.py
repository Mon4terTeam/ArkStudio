"""Shard 2 Declarative Theme Lighting Adapters (34 Themes: 8 Ice/Snow + 26 Night/Twilight/Neon/Volcano).

Auto-loaded by ``theme_adapters.presets.discover_preset_adapters()`` into
``theme_adapters.theme_lighting_presets.THEME_LIGHTING_ADAPTERS``.

Contains:
  - All 8 remaining Ice/Snow & Alpine themes:
    ``rs8``, ``os10``, ``r8_10``, ``tl8``, ``m06_09``, ``ro3_4_7``, ``ro3_b4b``, ``ro6_b7``
  - 26 Standard Night, Twilight, Neon, Cave & Volcano themes:
    ``nl1``, ``is8``, ``le7``, ``or9``, ``m13_08``, ``sv9``, ``m14_08``, ``ad6``,
    ``m09_08``, ``cb10``, ``m17_17``, ``m07_08``, ``mt10``, ``jt8_3``, ``m15_09``,
    ``m17_09``, ``of8``, ``pm6``, ``cb_ex8``, ``m01_12``, ``m02_03``, ``tw_ex8``,
    ``m02_06``, ``cc_v2_05``, ``mem_mh``, ``ro1_ev5``
"""
from __future__ import annotations

from typing import Any

from . import default_shadows, zero_fill_light

ADAPTERS: dict[str, dict[str, Any]] = {
    # =========================================================================
    # Group A: All 8 Remaining Ice / Snow / Alpine Themes
    # =========================================================================
    "rs8": {
        "theme_key": "rs8",
        "stage_id": "act30side_08",
        "stage_code": "RS-8",
        "title": "谢拉格 · 银心湖雪村 (Kjerag Silverheart Frozen Lake)",
        "mood": "arctic_snow",
        "rationale": (
            "Balances RS-8's translucent cracked frozen lake (13 transparent tiles) and "
            "metallic snow-rimmed platforms against vanilla RGB [89.7,97.3,109.0] (legacy "
            "[82.2,89.0,96.4], MAE 16.80). Cool glacial Trilight ambient ([0.71,0.79,0.94]) "
            "with exposure=1.06, crisp winter daylight keeping raw sun angle (int=1.12, "
            "shadow_strength=0.52), glacial shadow_ambient=0.34, and area_scale=0.56 keeps "
            "snow bright and lake depths richly translucent without clipping."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.06,
        "ambient": {
            "sky": [0.71, 0.79, 0.94],
            "equator": [0.59, 0.66, 0.79],
            "ground": [0.42, 0.47, 0.57],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [29.07, 51.98, 79.82],
            "color": [0.96, 0.98, 1.00],
            "intensity": 1.12,
            "cast_shadows": True,
            "shadow_strength": 0.52,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.68, 0.80, 0.98],
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.56,
        "point_scale": 1.05,
        "dir_scale": 1.00,
        "spec_scale": 0.30,
        "tonemap_knee": 1.32,
        "max_local_lights": 127,
    },
    "os10": {
        "theme_key": "os10",
        "stage_id": "act46side_10",
        "stage_code": "OS-10",
        "title": "谢拉格圣山 · 耶拉冈德在上 (Kjerag Stormy Sacred Peak)",
        "mood": "arctic_snow",
        "rationale": (
            "Captures OS-10's moody overcast storm lighting over high-metallic Kjerag "
            "shrine reliefs (metallic~0.58) and cracked cyan ice tiles (vanilla RGB "
            "[89.3,100.9,114.4] vs over-bright legacy [96.0,107.6,120.3], MAE 20.30). "
            "Raw sun is nearly overhead (NdotL~1.0), so exposure=0.86, balanced storm-snow "
            "Trilight ([0.51,0.58,0.71]), neutral-cool overcast key (int=0.74, "
            "shadow_strength=0.48), and cast_from_backdrop=False keep snow ledges crisp "
            "without clipping while Fresnel ice bevels and braziers gleam."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.86,
        "ambient": {
            "sky": [0.51, 0.58, 0.71],
            "equator": [0.42, 0.48, 0.59],
            "ground": [0.30, 0.34, 0.43],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [-3.91, 0.52, 111.04],
            "color": [0.92, 0.95, 0.98],
            "intensity": 0.74,
            "cast_shadows": True,
            "shadow_strength": 0.48,
        },
        "shadows": default_shadows(
            shadow_ambient=0.32,
            shadow_tint=[0.66, 0.78, 0.98],
            cast_from_backdrop=False,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.48,
        "point_scale": 1.20,
        "dir_scale": 0.95,
        "spec_scale": 0.32,
        "tonemap_knee": 1.32,
        "max_local_lights": 127,
    },
    "r8_10": {
        "theme_key": "r8_10",
        "stage_id": "main_08-11",
        "stage_code": "R8-10",
        "title": "乌萨斯冰原 · 沉默的屠夫 (Ursus Glacial Icefield, 0 Local Lights)",
        "mood": "arctic_snow",
        "rationale": (
            "Restores R8-10's luminous arctic cyan-white snowfield & crystal ice slabs "
            "that legacy dimmed and desaturated (vanilla [123.1,143.2,166.6] vs legacy "
            "[118.6,126.9,138.5], MAE 27.83). Exposure=0.96 with high-chroma glacial "
            "sky Trilight ([0.72,0.98,1.30]), crisp polar sun keeping raw angle "
            "([0.90,0.96,1.00], int=1.24, shadow_strength=0.56), tonemap_knee=1.34, and "
            "azure shadow_tint ([0.62,0.78,0.99]) eliminate R1 snow-cliff highlight "
            "clipping while preserving rich blue ice faces."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.96,
        "ambient": {
            "sky": [0.72, 0.98, 1.30],
            "equator": [0.60, 0.82, 1.09],
            "ground": [0.43, 0.59, 0.80],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [14.12, 43.98, 70.96],
            "color": [0.90, 0.96, 1.00],
            "intensity": 1.24,
            "cast_shadows": True,
            "shadow_strength": 0.56,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.62, 0.78, 0.99],
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.75,
        "point_scale": 1.00,
        "dir_scale": 1.00,
        "spec_scale": 0.32,
        "tonemap_knee": 1.34,
        "max_local_lights": 127,
    },
    "tl8": {
        "theme_key": "tl8",
        "stage_id": "act55side_08",
        "stage_code": "TL-8",
        "title": "冻原战壕 · 潮湿的火焰 (Frost Trench, 28 Lights)",
        "mood": "arctic_snow",
        "rationale": (
            "Fixes severe legacy under-exposure on TL-8's frozen mossy tundra trenches "
            "(vanilla [72.4,79.9,82.1] vs legacy [55.2,58.2,60.2], MAE 21.34). Pairs "
            "overcast frost-teal Trilight ([0.72,0.84,0.92]) and gentle winter key sun "
            "(int=0.78, shadow_strength=0.50) at exposure=0.80 with controlled area_scale="
            "0.28 so the 24 warm trench Area strips accent wooden dugouts without "
            "over-brightening icy mossy slabs."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.80,
        "ambient": {
            "sky": [0.72, 0.84, 0.92],
            "equator": [0.60, 0.70, 0.77],
            "ground": [0.43, 0.50, 0.55],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [14.28, -28.73, 70.54],
            "color": [0.94, 0.96, 1.00],
            "intensity": 0.78,
            "cast_shadows": True,
            "shadow_strength": 0.50,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.68, 0.80, 0.94],
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.28,
        "point_scale": 0.95,
        "dir_scale": 0.95,
        "spec_scale": 0.26,
        "tonemap_knee": 1.28,
        "max_local_lights": 127,
    },
    "m06_09": {
        "theme_key": "m06_09",
        "stage_id": "main_06-09",
        "stage_code": "6-10",
        "title": "龙门冰街 · 解开铃铛 (Lungmen Frost Street)",
        "mood": "arctic_snow",
        "rationale": (
            "Restores 6-10's iconic vivid glacial cyan-blue frost illumination and crisp "
            "diagonal ice shadows lost in muted legacy output (vanilla [81.1,107.2,129.8] "
            "vs legacy [77.1,94.5,108.7], MAE 27.94). Semi-metallic frosted concrete "
            "(metallic~0.55) pairs Fresnel/Hemisphere-IBL with bright cyan-blue Trilight "
            "([0.82,1.16,1.46]), crisp winter sun (int=1.66, shadow_strength=0.52), "
            "exposure=1.78, and tonemap_knee=1.45."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.78,
        "ambient": {
            "sky": [0.82, 1.16, 1.46],
            "equator": [0.68, 0.96, 1.22],
            "ground": [0.49, 0.70, 0.89],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [21.2, 51.56, 74.2],
            "color": [0.94, 0.97, 1.00],
            "intensity": 1.66,
            "cast_shadows": True,
            "shadow_strength": 0.52,
        },
        "shadows": default_shadows(
            shadow_ambient=0.32,
            shadow_tint=[0.58, 0.78, 0.98],
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.75,
        "point_scale": 1.10,
        "dir_scale": 1.08,
        "spec_scale": 0.34,
        "tonemap_knee": 1.45,
        "max_local_lights": 127,
    },
    "ro3_4_7": {
        "theme_key": "ro3_4_7",
        "stage_id": "obt/roguelike/ro3/level_rogue3_4-7",
        "stage_code": "IS4-4-7",
        "title": "萨米肉鸽 · 萨米冰原禁区 (Sami Misty Tundra, 0 Local Lights)",
        "mood": "arctic_snow",
        "rationale": (
            "Corrects legacy warm-reddish shift on IS4-4-7's misty Sami moss-and-ice "
            "tundra (vanilla [79.2,83.4,86.3] vs legacy [86.9,76.8,78.8], MAE 12.51). "
            "Calibrated on mossy stone & ice terrain: exposure=1.04, luminous misty "
            "teal-blue Trilight ([0.64,0.90,1.04]), overcast cool key ([0.86,0.98,1.00], "
            "int=0.90, shadow_strength=0.46), and cast_from_backdrop=False preserve cool "
            "tundra clarity (note: 2 additional Sami drone sensor rings spawn after settle)."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.04,
        "ambient": {
            "sky": [0.64, 0.90, 1.04],
            "equator": [0.53, 0.75, 0.87],
            "ground": [0.38, 0.54, 0.63],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [14.28, 43.9, 70.54],
            "color": [0.86, 0.98, 1.00],
            "intensity": 0.90,
            "cast_shadows": True,
            "shadow_strength": 0.46,
        },
        "shadows": default_shadows(
            shadow_ambient=0.30,
            shadow_tint=[0.66, 0.80, 0.94],
            cast_from_backdrop=False,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.75,
        "point_scale": 1.00,
        "dir_scale": 0.95,
        "spec_scale": 0.28,
        "tonemap_knee": 1.30,
        "max_local_lights": 127,
    },
    "ro3_b4b": {
        "theme_key": "ro3_b4b",
        "stage_id": "obt/roguelike/ro3/level_rogue3_b-4-b",
        "stage_code": "IS4-B4",
        "title": "萨米肉鸽 · 萨米冰园尽头 (Sami Glacial Abyss Cliff, 4 Spots)",
        "mood": "arctic_snow",
        "rationale": (
            "Balances IS4-B4's translucent frosted Sami ice catwalks (46 lowland glass "
            "tiles, 19 highland ice slab tops, 23x17 abyss ice sheet) against its dark "
            "misty snow cliffs (vanilla [80.9,87.5,99.0] vs legacy [113.7,116.4,124.3], "
            "MAE 42.21). With preserved backdrop HG_LIGHTMAP blowout and transparent ice "
            "shading fixed in engine/HLSL, exposure=0.83, luminous glacial Trilight "
            "([0.56,0.65,0.78]), crisp cool key sun ([0.92,0.96,1.00], int=0.98, "
            "shadow_strength=0.48), and tonemap_knee=1.36 keep frosted slabs gleaming "
            "while preserving deep misty abyss contrast."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.83,
        "ambient": {
            "sky": [0.56, 0.65, 0.78],
            "equator": [0.46, 0.54, 0.65],
            "ground": [0.33, 0.39, 0.47],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [37.44, 28.86, 75.97],
            "color": [0.92, 0.96, 1.00],
            "intensity": 0.98,
            "cast_shadows": True,
            "shadow_strength": 0.48,
        },
        "shadows": default_shadows(
            shadow_ambient=0.32,
            shadow_tint=[0.64, 0.78, 0.98],
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.75,
        "point_scale": 1.00,
        "dir_scale": 0.98,
        "spec_scale": 0.34,
        "tonemap_knee": 1.36,
        "max_local_lights": 127,
    },
    "ro6_b7": {
        "theme_key": "ro6_b7",
        "stage_id": "obt/roguelike/ro6/level_rogue6_b-7",
        "stage_code": "IS7-B7",
        "title": "界园肉鸽 · 山巅遗迹 (Alpine Summit Sunlit Ruins, 2 Area Lights)",
        "mood": "daylight_crisp",
        "rationale": (
            "Balances IS7-B7's bright high-altitude sunlit sandstone plaza against its "
            "crisp icy-blue shaded pillars (vanilla [133.1,120.4,107.3] vs legacy "
            "[138.0,126.0,111.5], MAE 25.21). Exposure=0.98 paired with warm alpine sun "
            "([1.00,0.96,0.90], int=1.36, shadow_strength=0.58), bright mountain-sky "
            "Trilight ([0.76,0.84,1.00]), and cool shadow_tint ([0.66,0.78,0.98]) nails "
            "luminous sunlit stone vs crisp azure shadows."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.98,
        "ambient": {
            "sky": [0.76, 0.84, 1.00],
            "equator": [0.63, 0.70, 0.84],
            "ground": [0.46, 0.50, 0.61],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [38.8, 52.89, -150.53],
            "color": [1.00, 0.96, 0.90],
            "intensity": 1.36,
            "cast_shadows": True,
            "shadow_strength": 0.58,
        },
        "shadows": default_shadows(
            shadow_ambient=0.36,
            shadow_tint=[0.66, 0.78, 0.98],
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.55,
        "point_scale": 0.90,
        "dir_scale": 1.05,
        "spec_scale": 0.28,
        "tonemap_knee": 1.38,
        "max_local_lights": 127,
    },

    # =========================================================================
    # Group B: 26 Standard Night / Twilight / Neon / Dark / Volcano Themes
    # =========================================================================
    "nl1": {
        "theme_key": "nl1",
        "stage_id": "act13side_01",
        "stage_code": "NL-1",
        "title": "卡西米尔 · 长夜临光 (Kazimierz Near Light Neon Arena, 29 Lights)",
        "mood": "neon_night",
        "rationale": (
            "Lifts NL-1's nocturnal Kazimierz street from dim legacy output (vanilla "
            "[50.5,49.6,55.3] vs legacy [42.8,42.4,45.9], MAE 11.05) and pairs native "
            "HighlightCamera knight-pylon illumination (_HGHighlightMap) with all 27 "
            "Kazimierz neon Area strips (area_scale=0.95). Exposure=1.22, night-indigo "
            "Trilight ([0.64,0.68,0.74]), soft moon key (int=0.78, shadow_strength=0.34), "
            "and raised tonemap_knee=1.30 let lit pylon tiles gleam crisply while keeping "
            "unlit asphalt lanes moody and readable."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.22,
        "ambient": {
            "sky": [0.64, 0.68, 0.74],
            "equator": [0.53, 0.56, 0.61],
            "ground": [0.38, 0.40, 0.44],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [26.01, 34.32, 172.11],
            "color": [0.86, 0.90, 0.96],
            "intensity": 0.78,
            "cast_shadows": True,
            "shadow_strength": 0.34,
        },
        "shadows": default_shadows(
            shadow_ambient=0.30,
            contact_ao=0.30,
            macro_ao=0.18,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.95,
        "point_scale": 1.25,
        "dir_scale": 0.90,
        "spec_scale": 0.34,
        "tonemap_knee": 1.30,
        "max_local_lights": 127,
    },
    "is8": {
        "theme_key": "is8",
        "stage_id": "act21side_08",
        "stage_code": "IS-8",
        "title": "叙拉古 · 雨夜街头 (Siracusa Rainy Night Boulevard, 4 Lights)",
        "mood": "twilight_blue",
        "rationale": (
            "Balances IS-8's rain-slicked cobblestones onto vanilla's moody noir contrast "
            "(vanilla [63.9,63.5,67.0] vs legacy [69.3,70.0,72.3], MAE 12.73). Disabling "
            "enclosing building backdrop shadow casting (cast_from_backdrop=False) with "
            "soft AO, exposure=0.90, cool slate Trilight ([0.64,0.64,0.74]), subdued "
            "street-key sun (int=0.72, shadow_strength=0.28), and area_scale=0.55 keeps "
            "the center boulevard even and rain sheen rich."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.90,
        "ambient": {
            "sky": [0.64, 0.64, 0.74],
            "equator": [0.53, 0.53, 0.62],
            "ground": [0.38, 0.38, 0.44],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [27.96, -19.6, 96.18],
            "color": [0.92, 0.90, 0.92],
            "intensity": 0.72,
            "cast_shadows": True,
            "shadow_strength": 0.28,
        },
        "shadows": default_shadows(
            shadow_ambient=0.26,
            contact_ao=0.22,
            macro_ao=0.14,
            cast_from_backdrop=False,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.55,
        "point_scale": 1.25,
        "dir_scale": 0.90,
        "spec_scale": 0.34,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "le7": {
        "theme_key": "le7",
        "stage_id": "act18side_07",
        "stage_code": "LE-7",
        "title": "莱塔尼亚 · 升华之夜 (Leithanien Lavender Twilight Bridge, 5 Lights)",
        "mood": "twilight_blue",
        "rationale": (
            "Restores LE-7's signature lavender-violet twilight glow that legacy turned "
            "flat brownish-tan (vanilla [91.7,84.1,90.7] vs legacy [89.0,78.0,69.6], "
            "MAE 23.98 — 21pt blue deficit). High-metallic spire stone (metallic~0.63) "
            "and canal water pair with balanced lavender Trilight ([0.74,0.74,0.88]), "
            "exposure=0.54 (taming gain=1.38 over-brightening), warm dusk key sun "
            "([0.96,0.90,0.84], int=0.70), and area_scale=0.28."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.54,
        "ambient": {
            "sky": [0.74, 0.74, 0.88],
            "equator": [0.61, 0.61, 0.74],
            "ground": [0.44, 0.44, 0.53],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [35.17, 29.06, -149.26],
            "color": [0.96, 0.90, 0.84],
            "intensity": 0.70,
            "cast_shadows": True,
            "shadow_strength": 0.40,
        },
        "shadows": default_shadows(
            shadow_ambient=0.36,
            shadow_tint=[0.72, 0.74, 0.94],
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.28,
        "point_scale": 0.90,
        "dir_scale": 0.95,
        "spec_scale": 0.30,
        "tonemap_knee": 1.22,
        "max_local_lights": 127,
    },
    "or9": {
        "theme_key": "or9",
        "stage_id": "act40side_09",
        "stage_code": "OR-9",
        "title": "炎国庭院 · 长寿面 (Yan Dusk Lantern Courtyard, 29 Lights)",
        "mood": "lantern_courtyard",
        "rationale": (
            "Lifts OR-9's dusty mauve-slate stone courtyard and emerald pond from dim "
            "legacy output (vanilla [93.4,82.0,79.8] vs legacy [86.2,76.5,72.7], MAE "
            "17.00). Uses exposure=0.78 (compensating gain=1.38), soft warm-mauve dusk "
            "Trilight ([0.84,0.78,0.84]), gentle dusk sun (int=0.58, shadow_strength=0.38), "
            "and balanced local gains (area_scale=0.38, point_scale=0.65) so the 8 warm "
            "eave Area lights and 21 courtyard lanterns glow without blowing out stone."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.78,
        "ambient": {
            "sky": [0.84, 0.78, 0.84],
            "equator": [0.70, 0.65, 0.70],
            "ground": [0.50, 0.46, 0.50],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [21.72, 17.59, -144.84],
            "color": [0.94, 0.88, 0.92],
            "intensity": 0.58,
            "cast_shadows": True,
            "shadow_strength": 0.38,
        },
        "shadows": default_shadows(
            shadow_ambient=0.36,
            shadow_tint=[0.74, 0.74, 0.88],
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.38,
        "point_scale": 0.65,
        "dir_scale": 0.90,
        "spec_scale": 0.28,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "m13_08": {
        "theme_key": "m13_08",
        "stage_id": "main_13-08",
        "stage_code": "13-10",
        "title": "伦蒂尼姆血殿 · 幻境迁流 (Londinium Bone Sanctum, 4 Lights)",
        "mood": "twilight_blue",
        "rationale": (
            "Matches 13-10's moody gothic sanctuary lighting over dark bone-ribbed "
            "stone and semi-metallic armor slabs (metallic~0.39, vanilla [73.3,72.7,77.5] "
            "vs legacy [75.7,75.7,77.2], MAE 12.27). Disabling enclosing bone-rib backdrop "
            "shadow casting (cast_from_backdrop=False) with exposure=1.30, cool-slate "
            "Trilight ([0.80,0.84,1.02]), overhead key (int=0.98, shadow_strength=0.32), "
            "and soft AO lifts dark side lanes evenly onto vanilla."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.30,
        "ambient": {
            "sky": [0.80, 0.84, 1.02],
            "equator": [0.66, 0.70, 0.85],
            "ground": [0.47, 0.50, 0.61],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [19.56, 0.7, -174.53],
            "color": [0.92, 0.92, 0.96],
            "intensity": 0.98,
            "cast_shadows": True,
            "shadow_strength": 0.32,
        },
        "shadows": default_shadows(
            shadow_ambient=0.28,
            contact_ao=0.24,
            macro_ao=0.14,
            cast_from_backdrop=False,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 1.10,
        "dir_scale": 0.95,
        "spec_scale": 0.32,
        "tonemap_knee": 1.22,
        "max_local_lights": 127,
    },
    "sv9": {
        "theme_key": "sv9",
        "stage_id": "act18d3_09",
        "stage_code": "SV-9",
        "title": "伊比利亚海窟 · 笃信者 (Iberian Bioluminescent Sea Cave, 36 Lights)",
        "mood": "lantern_courtyard",
        "rationale": (
            "Fixes legacy over-brightening and blue shift in SV-9's dark mossy sea cave "
            "(vanilla [59.6,63.8,60.3] vs legacy [68.6,72.9,75.5], MAE 20.34). Uses "
            "eerie muted sea-moss Trilight ([0.62,0.68,0.62]), subdued cool-olive key "
            "sun (int=0.62, shadow_strength=0.36), exposure=0.98, and restrained local "
            "gains (area_scale=0.38, point_scale=0.65) so the 30 cave Point lamps and "
            "5 blue Area panels illuminate wet moss & water without blowing out shadows."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.98,
        "ambient": {
            "sky": [0.62, 0.68, 0.62],
            "equator": [0.51, 0.56, 0.51],
            "ground": [0.36, 0.40, 0.36],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [1.27, -21.24, 94.76],
            "color": [0.84, 0.88, 0.82],
            "intensity": 0.62,
            "cast_shadows": True,
            "shadow_strength": 0.36,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.68, 0.76, 0.74],
            contact_ao=0.34,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.38,
        "point_scale": 0.65,
        "dir_scale": 0.90,
        "spec_scale": 0.28,
        "tonemap_knee": 1.12,
        "max_local_lights": 127,
    },
    "m14_08": {
        "theme_key": "m14_08",
        "stage_id": "main_14-08",
        "stage_code": "14-9",
        "title": "伦蒂尼姆焦土 · 应对饱和打击 (Londinium Crimson Scorched Ruins, 14 Lights)",
        "mood": "crimson_ruin",
        "rationale": (
            "Tames +10 RGB over-brightening in legacy output (vanilla [80.3,52.8,62.3] "
            "vs legacy [91.7,61.2,71.1], MAE 21.57) on 14-9's dramatic crimson-corrupted "
            "rubble and semi-metallic silver slabs (metallic~0.51). Exposure=0.82 (with "
            "gain=1.38), balanced plum-slate Trilight ([0.68,0.62,0.66]), rose-neutral "
            "key sun (int=0.84, shadow_strength=0.40), and controlled area_scale=0.32 "
            "keep the 4 huge crimson Area beams rich without washing out metallic tiles."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.82,
        "ambient": {
            "sky": [0.68, 0.62, 0.66],
            "equator": [0.56, 0.51, 0.55],
            "ground": [0.40, 0.36, 0.39],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [27.51, -29.63, 82.08],
            "color": [0.96, 0.88, 0.86],
            "intensity": 0.84,
            "cast_shadows": True,
            "shadow_strength": 0.40,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.82, 0.66, 0.76],
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.32,
        "point_scale": 0.90,
        "dir_scale": 0.90,
        "spec_scale": 0.30,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "ad6": {
        "theme_key": "ad6",
        "stage_id": "act43side_06",
        "stage_code": "AD-6",
        "title": "电影片场 · 倒带独白 (Film Studio Soundstage, 24 Lights)",
        "mood": "sci_fi_lab",
        "rationale": (
            "Lifts AD-6's dim legacy soundstage output onto vanilla's crisp studio-lit "
            "concrete clarity (vanilla [83.9,79.4,79.2] vs legacy [70.2,65.7,66.4], "
            "MAE 18.92). Raw sun is grazing (NdotL~0.22), so clean studio-cool Trilight "
            "([0.70,0.72,0.80]), neutral key light (int=1.05, shadow_strength=0.38), "
            "exposure=1.22, and area_scale=0.48 / point_scale=1.10 let the 15 studio "
            "softboxes and 9 spot/point lamps illuminate the set evenly."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.22,
        "ambient": {
            "sky": [0.70, 0.72, 0.80],
            "equator": [0.58, 0.60, 0.66],
            "ground": [0.41, 0.42, 0.48],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [-30.2, 75.41, 93.41],
            "color": [0.98, 0.96, 0.98],
            "intensity": 1.05,
            "cast_shadows": True,
            "shadow_strength": 0.38,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.48,
        "point_scale": 1.10,
        "dir_scale": 0.95,
        "spec_scale": 0.30,
        "tonemap_knee": 1.24,
        "max_local_lights": 127,
    },
    "m09_08": {
        "theme_key": "m09_08",
        "stage_id": "main_09-08",
        "stage_code": "9-10",
        "title": "维多利亚雨夜 · 雷声轰鸣 (Victoria Stormy Ruin Courtyard, 5 Lights)",
        "mood": "twilight_blue",
        "rationale": (
            "Lifts 9-10's overcast Victorian stone courtyard onto vanilla's cool storm "
            "neutrality (vanilla [84.5,82.9,83.7] vs legacy [78.5,77.1,78.0], MAE 14.59). "
            "Exposure=1.26 with cool storm-slate Trilight ([0.76,0.83,0.96]), overcast "
            "daylight key ([0.88,0.94,1.00], int=0.88, shadow_strength=0.32), "
            "cast_from_backdrop=False, and crisp streetlamp Points sculpt weathered pillars."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.26,
        "ambient": {
            "sky": [0.76, 0.83, 0.96],
            "equator": [0.63, 0.69, 0.80],
            "ground": [0.45, 0.49, 0.58],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [25.53, -21.37, 153.51],
            "color": [0.88, 0.94, 1.00],
            "intensity": 0.88,
            "cast_shadows": True,
            "shadow_strength": 0.32,
        },
        "shadows": default_shadows(
            shadow_ambient=0.28,
            contact_ao=0.26,
            macro_ao=0.16,
            cast_from_backdrop=False,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.95,
        "point_scale": 1.25,
        "dir_scale": 0.95,
        "spec_scale": 0.30,
        "tonemap_knee": 1.22,
        "max_local_lights": 127,
    },
    "cb10": {
        "theme_key": "cb10",
        "stage_id": "act5d0_10",
        "stage_code": "CB-10",
        "title": "龙门近郊 · 1:11A.M. (Lungmen Midnight Neon Expressway, 28 Lights)",
        "mood": "neon_night",
        "rationale": (
            "Preserves CB-10's iconic deep electric-blue Lungmen midnight palette and "
            "warm amber platform under-glow (vanilla [66.4,85.8,110.4] vs legacy "
            "[62.0,80.3,106.0], MAE 13.67). Exposure=1.08 (with gain=1.38), vibrant "
            "cobalt-cyan Trilight ([0.54,0.74,0.98]), neon-blue moon key ([0.56,0.80,1.00], "
            "int=0.86, shadow_strength=0.34), and area_scale=0.52 let the 24 cyan neon "
            "Area lights and 3 sign Spots shine vibrantly onto vanilla RGB."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.08,
        "ambient": {
            "sky": [0.54, 0.74, 0.98],
            "equator": [0.45, 0.61, 0.82],
            "ground": [0.32, 0.44, 0.59],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [28.98, 23.86, 147.81],
            "color": [0.56, 0.80, 1.00],
            "intensity": 0.86,
            "cast_shadows": True,
            "shadow_strength": 0.34,
        },
        "shadows": default_shadows(
            shadow_ambient=0.30,
            shadow_tint=[0.58, 0.74, 0.98],
            contact_ao=0.30,
            macro_ao=0.18,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.52,
        "point_scale": 1.35,
        "dir_scale": 0.95,
        "spec_scale": 0.36,
        "tonemap_knee": 1.26,
        "max_local_lights": 127,
    },
    "m17_17": {
        "theme_key": "m17_17",
        "stage_id": "main_17-17",
        "stage_code": "17-18",
        "title": "协议网络 · 灵魂悄然 (Protocol Network Cleanroom Bay, 31 Lights)",
        "mood": "sci_fi_lab",
        "rationale": (
            "Fixes dim dull-grey legacy rendering on 17-18's bright sterile white-metal "
            "protocol deck (vanilla [96.0,96.7,96.6] vs legacy [84.5,81.8,81.0], MAE "
            "26.39). Base textures are dark (~0.17) while 29 overlapping cyan Area panels "
            "have high raw intensity (6..12), so bright neutral-white Trilight "
            "([1.04,1.10,1.12]), crisp overhead key ([0.96,1.00,1.00], int=1.14), "
            "exposure=1.32, and tamed area_scale=0.22 restore clean sterile white decks."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.32,
        "ambient": {
            "sky": [1.04, 1.10, 1.12],
            "equator": [0.86, 0.91, 0.93],
            "ground": [0.62, 0.65, 0.67],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [27.05, 0.0, -90.0],
            "color": [0.96, 1.00, 1.00],
            "intensity": 1.14,
            "cast_shadows": True,
            "shadow_strength": 0.38,
        },
        "shadows": default_shadows(
            shadow_ambient=0.32,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.22,
        "point_scale": 0.95,
        "dir_scale": 0.95,
        "spec_scale": 0.34,
        "tonemap_knee": 1.38,
        "max_local_lights": 127,
    },
    "m07_08": {
        "theme_key": "m07_08",
        "stage_id": "main_07-08",
        "stage_code": "7-10",
        "title": "切尔诺伯格核心 · 暗淡者之火 (Chernobog Core Dark Hall, 7 Lights)",
        "mood": "twilight_blue",
        "rationale": (
            "Compensates 7-10's ultra-dark charcoal concrete albedo (~0.11) to hit "
            "vanilla's cool slate-blue contrast with glowing lava fissures (vanilla "
            "[61.8,60.7,67.5] vs legacy [58.0,57.3,61.7], MAE 13.06). Exposure=1.42, "
            "cool slate-blue Trilight ([0.88,0.98,1.22]), cool key light (int=1.26, "
            "shadow_strength=0.34), soft shadow_ambient=0.30, and point_scale=1.35 keep "
            "dark core lanes crisp while orange fissure Points stand out."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.42,
        "ambient": {
            "sky": [0.88, 0.98, 1.22],
            "equator": [0.73, 0.81, 1.02],
            "ground": [0.52, 0.58, 0.74],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [3.72, -61.31, 159.88],
            "color": [0.88, 0.94, 1.00],
            "intensity": 1.26,
            "cast_shadows": True,
            "shadow_strength": 0.34,
        },
        "shadows": default_shadows(
            shadow_ambient=0.30,
            contact_ao=0.30,
            macro_ao=0.18,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 1.35,
        "dir_scale": 0.95,
        "spec_scale": 0.30,
        "tonemap_knee": 1.24,
        "max_local_lights": 127,
    },
    "mt10": {
        "theme_key": "mt10",
        "stage_id": "act42side_10",
        "stage_code": "MT-10",
        "title": "拉特兰梦境 · 降生 (Laterano Cloud-Sky Dream Sanctuary, 23 Lights)",
        "mood": "daylight_crisp",
        "rationale": (
            "Fixes catastrophic -40 RGB dark brown collapse in legacy output (vanilla "
            "[121.4,118.9,130.4] vs legacy [87.5,79.4,76.9], MAE 46.09). MT-10 floats in "
            "a luminous pearl-lavender sky with reflective glass-sky tiles and 17 bright "
            "overhead Area lights; exposure=1.20, ethereal periwinkle-white Trilight "
            "([0.88,0.92,1.18]), soft sunlit key (int=0.98, shadow_strength=0.34), soft "
            "AO, area_scale=0.58, and tonemap_knee=1.42 restore radiant cloud-temple tones."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.20,
        "ambient": {
            "sky": [0.88, 0.92, 1.18],
            "equator": [0.73, 0.77, 0.99],
            "ground": [0.53, 0.56, 0.72],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [-24.67, -78.14, 86.28],
            "color": [0.94, 0.96, 1.00],
            "intensity": 0.98,
            "cast_shadows": True,
            "shadow_strength": 0.34,
        },
        "shadows": default_shadows(
            shadow_ambient=0.30,
            shadow_tint=[0.74, 0.80, 0.98],
            contact_ao=0.28,
            macro_ao=0.18,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.58,
        "point_scale": 0.95,
        "dir_scale": 0.95,
        "spec_scale": 0.32,
        "tonemap_knee": 1.42,
        "max_local_lights": 127,
    },
    "jt8_3": {
        "theme_key": "jt8_3",
        "stage_id": "main_08-17",
        "stage_code": "JT8-3",
        "title": "切尔诺伯格舰桥 · 昂首，足践烈焰 (Chernobog Burning Bridge Deck, 7 Lights)",
        "mood": "crimson_ruin",
        "rationale": (
            "Restores JT8-3's dramatic smoldering amber firelight across dark industrial "
            "deck plates (vanilla [77.5,62.4,55.5] vs dim legacy [67.5,55.4,50.1], MAE "
            "15.29). Keeping exact bridge shadow angles with rich amber fire-sun "
            "([1.00,0.76,0.54], int=1.70, shadow_strength=0.40), smoky warm Trilight "
            "([1.00,0.85,0.77]), exposure=1.62, area_scale=0.78, and point_scale=1.35 "
            "hits vanilla's fiery glow while keeping cyan console vents crisp."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.62,
        "ambient": {
            "sky": [1.00, 0.85, 0.77],
            "equator": [0.83, 0.71, 0.64],
            "ground": [0.59, 0.50, 0.46],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [29.5, -62.7, -169.73],
            "color": [1.00, 0.76, 0.54],
            "intensity": 1.70,
            "cast_shadows": True,
            "shadow_strength": 0.40,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.80, 0.72, 0.68],
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.78,
        "point_scale": 1.35,
        "dir_scale": 1.00,
        "spec_scale": 0.32,
        "tonemap_knee": 1.30,
        "max_local_lights": 127,
    },
    "m15_09": {
        "theme_key": "m15_09",
        "stage_id": "main_15-09",
        "stage_code": "15-10",
        "title": "隔离走廊 · 隔离净空 (Containment Corridor Metallic Deck, 4 Area Lights)",
        "mood": "sci_fi_lab",
        "rationale": (
            "Restores 15-10's high-metallic industrial deck sheen (metallic~0.83) and "
            "red containment warning pools lost in flat legacy output (vanilla "
            "[79.1,68.9,68.8] vs legacy [73.8,71.8,72.2], MAE 19.89). Multi-scattering "
            "metallic IBL paired with warm-steel Trilight ([0.76,0.72,0.76]), crisp "
            "overhead key (int=0.96, shadow_strength=0.38), exposure=1.20, and "
            "area_scale=0.62 lets the 4 crimson Area warning lights glow along steel borders."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.20,
        "ambient": {
            "sky": [0.76, 0.72, 0.76],
            "equator": [0.63, 0.60, 0.63],
            "ground": [0.45, 0.43, 0.45],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [18.95, 0.55, 111.25],
            "color": [0.98, 0.94, 0.96],
            "intensity": 0.96,
            "cast_shadows": True,
            "shadow_strength": 0.38,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.78, 0.72, 0.76],
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.62,
        "point_scale": 0.95,
        "dir_scale": 0.95,
        "spec_scale": 0.36,
        "tonemap_knee": 1.26,
        "max_local_lights": 127,
    },
    "m17_09": {
        "theme_key": "m17_09",
        "stage_id": "main_17-09",
        "stage_code": "17-10",
        "title": "维多利亚反应堆 · 爱的尺度 (Victorian Teal Reactor Core, 17 Lights)",
        "mood": "neon_night",
        "rationale": (
            "Lifts 17-10's eerie teal-emerald reactor pit and copper central platforms "
            "onto vanilla's vivid cool-cyan glow (vanilla [70.6,76.8,74.5] vs legacy "
            "[63.7,71.2,66.8], MAE 13.99). Dialing area_scale=0.06 prevents the 16 giant "
            "warm-amber Area panels from washing out copper bridges, while disabling "
            "enclosing pit-wall backdrop shadows (cast_from_backdrop=False), bright teal "
            "Trilight ([0.84,1.02,1.14]), and soft AO restore even emerald trench glow."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.08,
        "ambient": {
            "sky": [0.84, 1.02, 1.14],
            "equator": [0.70, 0.85, 0.95],
            "ground": [0.50, 0.60, 0.68],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [9.36, 7.81, 143.16],
            "color": [0.68, 0.82, 0.86],
            "intensity": 0.72,
            "cast_shadows": True,
            "shadow_strength": 0.28,
        },
        "shadows": default_shadows(
            shadow_ambient=0.26,
            shadow_tint=[0.64, 0.80, 0.78],
            contact_ao=0.22,
            macro_ao=0.14,
            cast_from_backdrop=False,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.06,
        "point_scale": 0.90,
        "dir_scale": 0.90,
        "spec_scale": 0.32,
        "tonemap_knee": 1.22,
        "max_local_lights": 127,
    },
    "of8": {
        "theme_key": "of8",
        "stage_id": "a003_08",
        "stage_code": "OF-8",
        "title": "汐斯塔火山 · 汐斯塔狂想曲 (Siesta Obsidian Volcano Caldera, 14 Lights)",
        "mood": "crimson_ruin",
        "rationale": (
            "Beats OF-8's tight legacy baseline (vanilla [66.0,53.0,50.6], legacy MAE "
            "8.89 -> v2 8.01). Base basalt albedo is ultra-dark (~0.08), so warm ash "
            "Trilight ([0.90,0.82,0.82]), warm ember sun ([1.00,0.78,0.68], int=0.88, "
            "shadow_strength=0.38), exposure=1.08, soft volcanic AO, and point_scale=0.85 "
            "let the 12 orange magma Point lights and 2 crimson Spots illuminate dark rock."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.08,
        "ambient": {
            "sky": [0.90, 0.82, 0.82],
            "equator": [0.75, 0.68, 0.68],
            "ground": [0.53, 0.48, 0.48],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [27.51, -29.63, 82.08],
            "color": [1.00, 0.78, 0.68],
            "intensity": 0.88,
            "cast_shadows": True,
            "shadow_strength": 0.38,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.80, 0.70, 0.70],
            contact_ao=0.30,
            macro_ao=0.18,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 0.85,
        "dir_scale": 0.90,
        "spec_scale": 0.26,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "pm6": {
        "theme_key": "pm6",
        "stage_id": "act1museum_m2_03",
        "stage_code": "PM-6",
        "title": "幽暗晶洞 · 硬壳游行 (Deep Indigo Crystal Cavern, 26 Lights)",
        "mood": "neon_night",
        "rationale": (
            "Eliminates +15 RGB over-bright haze in legacy output (vanilla [51.0,55.8,65.0] "
            "vs legacy [67.7,68.7,79.3], MAE 19.50). Over ultra-dark cavern rock (~0.08), "
            "exposure=1.12, sapphire-indigo Trilight ([0.72,0.86,1.02]), cool indigo key "
            "(int=0.86, shadow_strength=0.34), soft cavern AO, and point_scale=0.80 let "
            "the 25 glowing blue crystal Point lights sparkle cleanly onto vanilla RGB."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.12,
        "ambient": {
            "sky": [0.72, 0.86, 1.02],
            "equator": [0.60, 0.71, 0.85],
            "ground": [0.43, 0.51, 0.61],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [27.51, -29.63, 82.08],
            "color": [0.84, 0.92, 1.00],
            "intensity": 0.86,
            "cast_shadows": True,
            "shadow_strength": 0.34,
        },
        "shadows": default_shadows(
            shadow_ambient=0.30,
            shadow_tint=[0.62, 0.72, 0.94],
            contact_ao=0.30,
            macro_ao=0.18,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.60,
        "point_scale": 0.80,
        "dir_scale": 0.90,
        "spec_scale": 0.32,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "cb_ex8": {
        "theme_key": "cb_ex8",
        "stage_id": "act5d0_ex08",
        "stage_code": "CB-EX8",
        "title": "切尔诺伯格废墟 · 日常 (Chernobog Nocturnal Overpass, 5 Lights)",
        "mood": "twilight_blue",
        "rationale": (
            "Corrects +16 RGB legacy over-brightening on CB-EX8's dark nocturnal street "
            "(vanilla [63.7,64.9,75.8] vs legacy [82.0,81.0,87.9], MAE 22.18) while "
            "compensating dark asphalt albedo (~0.16). Exposure=1.36, crisp midnight-blue "
            "Trilight ([0.94,1.04,1.30]), moonlight key (int=1.42, shadow_strength=0.38), "
            "area_scale=0.78, and point_scale=1.25 illuminate ramp pools cleanly."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.36,
        "ambient": {
            "sky": [0.94, 1.04, 1.30],
            "equator": [0.78, 0.86, 1.08],
            "ground": [0.55, 0.61, 0.78],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [0.46, -55.49, -2.18],
            "color": [0.92, 0.96, 1.00],
            "intensity": 1.42,
            "cast_shadows": True,
            "shadow_strength": 0.38,
        },
        "shadows": default_shadows(
            shadow_ambient=0.32,
            contact_ao=0.32,
            macro_ao=0.20,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.78,
        "point_scale": 1.25,
        "dir_scale": 0.95,
        "spec_scale": 0.30,
        "tonemap_knee": 1.26,
        "max_local_lights": 127,
    },
    "m01_12": {
        "theme_key": "m01_12",
        "stage_id": "main_01-12",
        "stage_code": "1-12",
        "title": "切尔诺伯格灾区 · 代价 (Chernobog Dusk Ruin Sunbeams, 7 Lights)",
        "mood": "golden_sunset",
        "rationale": (
            "Carves 1-12's signature high-contrast diagonal golden dusk sunbeams and warm "
            "olive-slate ruin shadows (vanilla [95.7,77.0,61.5] vs legacy [101.5,76.0,59.9], "
            "MAE 22.48). Over dark (~0.17) ruin albedo at grazing NdotL~0.43, exposure=1.88, "
            "golden sunset sun ([1.00,0.80,0.54], int=2.30, dir_scale=1.10, shadow_strength="
            "0.44), luminous warm-ash Trilight ([1.18,1.10,0.92]), soft shadow_ambient=0.30, "
            "and area_scale=0.62 nail sunlit golden beams and legible warm shadows."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.88,
        "ambient": {
            "sky": [1.18, 1.10, 0.92],
            "equator": [0.98, 0.91, 0.76],
            "ground": [0.70, 0.65, 0.54],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [38.34, 57.05, 155.7],
            "color": [1.00, 0.80, 0.54],
            "intensity": 2.30,
            "cast_shadows": True,
            "shadow_strength": 0.44,
        },
        "shadows": default_shadows(
            shadow_ambient=0.30,
            shadow_tint=[0.74, 0.76, 0.72],
            contact_ao=0.28,
            macro_ao=0.16,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.62,
        "point_scale": 1.10,
        "dir_scale": 1.10,
        "spec_scale": 0.28,
        "tonemap_knee": 1.42,
        "max_local_lights": 127,
    },
    "m02_03": {
        "theme_key": "m02_03",
        "stage_id": "main_02-03",
        "stage_code": "2-3",
        "title": "龙门市区 · 无罪推定 (Lungmen Steel-Blue Night Plaza, 8 Lights)",
        "mood": "twilight_blue",
        "rationale": (
            "Balances 2-3's cool steel-blue Lungmen alley with semi-metallic concrete "
            "platforms (metallic~0.67, vanilla [71.7,75.7,87.8] vs legacy [68.3,72.9,86.3], "
            "MAE 16.38). Disabling enclosing wall backdrop shadows (cast_from_backdrop=False) "
            "with exposure=1.54, bright steel-indigo Trilight ([0.90,0.98,1.24]), cool "
            "moonlight sun (int=1.42, shadow_strength=0.34), and area_scale=0.68 lifts "
            "shaded street lanes cleanly onto vanilla."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.54,
        "ambient": {
            "sky": [0.90, 0.98, 1.24],
            "equator": [0.75, 0.81, 1.03],
            "ground": [0.53, 0.58, 0.74],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [26.27, 33.02, -167.68],
            "color": [0.76, 0.84, 1.00],
            "intensity": 1.42,
            "cast_shadows": True,
            "shadow_strength": 0.34,
        },
        "shadows": default_shadows(
            shadow_ambient=0.28,
            shadow_tint=[0.66, 0.74, 0.94],
            contact_ao=0.26,
            macro_ao=0.16,
            cast_from_backdrop=False,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.68,
        "point_scale": 1.25,
        "dir_scale": 0.95,
        "spec_scale": 0.34,
        "tonemap_knee": 1.30,
        "max_local_lights": 127,
    },
    "tw_ex8": {
        "theme_key": "tw_ex8",
        "stage_id": "act11d0_ex08",
        "stage_code": "TW-EX-8",
        "title": "莱塔尼亚夜城 · 守望远方 (Wolumonde Moonlit Night Street, 13 Lights)",
        "mood": "twilight_blue",
        "rationale": (
            "Lifts TW-EX-8's deep blue moonlit cobblestone street from dark legacy output "
            "(vanilla [62.7,66.2,84.4] vs legacy [51.0,56.4,72.2], MAE 16.93). Exposure="
            "1.42, luminous midnight-cobalt Trilight ([0.82,1.02,1.48]), cool moon key "
            "([0.68,0.84,1.00], int=1.14, shadow_strength=0.32), restrained area_scale="
            "0.28, and point_scale=1.15 restore deep sapphire night tones with warm windows."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.42,
        "ambient": {
            "sky": [0.82, 1.02, 1.48],
            "equator": [0.68, 0.85, 1.23],
            "ground": [0.48, 0.60, 0.89],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [21.93, -28.86, 36.85],
            "color": [0.68, 0.84, 1.00],
            "intensity": 1.14,
            "cast_shadows": True,
            "shadow_strength": 0.32,
        },
        "shadows": default_shadows(
            shadow_ambient=0.28,
            shadow_tint=[0.60, 0.70, 0.96],
            contact_ao=0.28,
            macro_ao=0.16,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.28,
        "point_scale": 1.15,
        "dir_scale": 0.95,
        "spec_scale": 0.30,
        "tonemap_knee": 1.26,
        "max_local_lights": 127,
    },
    "m02_06": {
        "theme_key": "m02_06",
        "stage_id": "main_02-06",
        "stage_code": "2-6",
        "title": "龙门天台 · 握紧扶手 (Lungmen Neon Night Rooftop, 20 Lights)",
        "mood": "neon_night",
        "rationale": (
            "Balances 2-6's semi-metallic slate rooftop (metallic~0.43) and 18 massive "
            "overlapping tem_light Area panels against vanilla RGB [75.7,81.2,85.2] "
            "(legacy over-bright at [75.9,87.4,90.9], MAE 16.17). Exposure=0.96, cool "
            "night-sky Trilight ([0.64,0.76,0.92]), cyan-slate moon key (int=1.00, "
            "shadow_strength=0.38), and area_scale=0.22 keep roof tiles and amber ledges sharp."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.96,
        "ambient": {
            "sky": [0.64, 0.76, 0.92],
            "equator": [0.53, 0.63, 0.77],
            "ground": [0.38, 0.45, 0.55],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [31.36, -43.18, 91.2],
            "color": [0.76, 0.90, 0.98],
            "intensity": 1.00,
            "cast_shadows": True,
            "shadow_strength": 0.38,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.66, 0.78, 0.94],
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.22,
        "point_scale": 0.95,
        "dir_scale": 0.95,
        "spec_scale": 0.32,
        "tonemap_knee": 1.24,
        "max_local_lights": 127,
    },
    "cc_v2_05": {
        "theme_key": "cc_v2_05",
        "stage_id": "obt/crisis/v2/level_crisis_v2_05-01",
        "stage_code": "CC-V2-05",
        "title": "危机合约V2 · 镜中天穹 (Mirror Firmament Night Deck, 33 Lights)",
        "mood": "neon_night",
        "rationale": (
            "Leverages multi-scattering metallic IBL on CC-V2-05's nearly pure-metallic "
            "(metallic~0.95) burgundy-and-obsidian sky deck (vanilla [72.1,65.2,69.9] vs "
            "legacy [70.3,63.9,66.7], MAE 12.01). Disabling perimeter backdrop shadows "
            "(cast_from_backdrop=False) with exposure=1.42, dusk-plum Trilight "
            "([0.88,0.90,0.94]), neutral key (int=1.22, shadow_strength=0.30), soft AO, "
            "and area_scale=0.65 / point_scale=0.95 evens dark metallic lanes."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.42,
        "ambient": {
            "sky": [0.88, 0.90, 0.94],
            "equator": [0.73, 0.75, 0.78],
            "ground": [0.52, 0.53, 0.56],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [35.82, -22.71, -22.75],
            "color": [0.96, 0.96, 0.92],
            "intensity": 1.22,
            "cast_shadows": True,
            "shadow_strength": 0.30,
        },
        "shadows": default_shadows(
            shadow_ambient=0.26,
            contact_ao=0.22,
            macro_ao=0.14,
            cast_from_backdrop=False,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.65,
        "point_scale": 0.95,
        "dir_scale": 0.92,
        "spec_scale": 0.36,
        "tonemap_knee": 1.28,
        "max_local_lights": 127,
    },
    "mem_mh": {
        "theme_key": "mem_mh",
        "stage_id": "obt/memory/level_memory_chimes_1",
        "stage_code": "MEM-CHIMES",
        "title": "悖论模拟 · 铎铃秋林石径 (Autumn Dusk Forest Trail, 8 Area Lights)",
        "mood": "golden_sunset",
        "rationale": (
            "Tames +11 R over-brightening in legacy output on MEM-CHIMES's dark mossy "
            "autumn stone path (vanilla [78.6,66.1,49.8] vs legacy [89.8,69.5,49.3], "
            "MAE 16.58). Over dark forest rock (~0.08 albedo, gain=1.38), exposure=1.14, "
            "balanced woodland Trilight ([0.88,0.94,0.96]), soft golden sun "
            "([0.98,0.94,0.84], int=1.02, shadow_strength=0.40), and area_scale=0.32 "
            "restore natural mossy stone greens and golden foliage contrast."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.14,
        "ambient": {
            "sky": [0.88, 0.94, 0.96],
            "equator": [0.73, 0.78, 0.80],
            "ground": [0.52, 0.56, 0.57],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [14.88, 32.08, -159.7],
            "color": [0.98, 0.94, 0.84],
            "intensity": 1.02,
            "cast_shadows": True,
            "shadow_strength": 0.40,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.74, 0.76, 0.70],
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.32,
        "point_scale": 0.90,
        "dir_scale": 0.95,
        "spec_scale": 0.28,
        "tonemap_knee": 1.24,
        "max_local_lights": 127,
    },
    "ro1_ev5": {
        "theme_key": "ro1_ev5",
        "stage_id": "obt/roguelike/ro1/level_rogue1_ev-5",
        "stage_code": "IS2-EV5",
        "title": "傀影肉鸽 · 古堡墓园 (Crimson Solitaire Castle Graveyard, 28 Lights)",
        "mood": "twilight_blue",
        "rationale": (
            "Fixes legacy warm-bright drift on IS2-EV5's moody gothic castle graveyard "
            "(vanilla [63.7,61.6,62.8] vs legacy [73.6,65.0,59.1], MAE 12.97). Exposure="
            "1.12, cool moonlit-slate Trilight ([0.60,0.70,0.82]), neutral-cool key sun "
            "(int=0.92, shadow_strength=0.36), controlled area_scale=0.30, and "
            "point_scale=0.82 keep the 24 perimeter candle Points atmospheric while "
            "matching vanilla's cool grey-slate stone."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.12,
        "ambient": {
            "sky": [0.60, 0.70, 0.82],
            "equator": [0.50, 0.58, 0.68],
            "ground": [0.36, 0.41, 0.49],
        },
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [0.45, -51.61, 38.64],
            "color": [0.88, 0.92, 0.96],
            "intensity": 0.92,
            "cast_shadows": True,
            "shadow_strength": 0.36,
        },
        "shadows": default_shadows(
            shadow_ambient=0.32,
            shadow_tint=[0.68, 0.76, 0.86],
            contact_ao=0.32,
            macro_ao=0.20,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.30,
        "point_scale": 0.82,
        "dir_scale": 0.90,
        "spec_scale": 0.28,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
}
