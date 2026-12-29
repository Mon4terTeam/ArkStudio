"""Shard 3 Declarative Theme Lighting Adapters (34 Arknights Themes).

Auto-loaded by ``theme_adapters.presets.discover_preset_adapters()`` into
``theme_adapters.theme_lighting_presets.THEME_LIGHTING_ADAPTERS``.

Contains:
  - All 14 Historical ``native_hist`` / ``standalone`` themes + ``mem_nasiti`` twin (15):
    ``ur8``, ``mem_nasiti``, ``hist_mazerelic``, ``hist_mujika``, ``hist_suiling``,
    ``hist_bamboo``, ``hist_caveruins``, ``hist_construct``, ``hist_klms``,
    ``hist_rabbit``, ``hist_mirrorsky``, ``hist_latstreet``, ``hist_latfuneral``,
    ``hist_autochess``, ``hist_chesssand``.
  - Roguelike IS2–IS7 themes (19):
    ``ro1_b8``, ``ro1_1_5``, ``ro2_b7``, ``ro3_2_3``, ``ro4_t1``, ``ro4_b3c``,
    ``ro4_b4b``, ``ro4_b6``, ``ro4_b8``, ``ro4_b7``, ``ro5_2_2``, ``ro5_b10``,
    ``ro5_4_3``, ``ro5_t4``, ``ro6_b5b``, ``ro6_3_6``, ``ro6_4_5``, ``ro6_c2``,
    ``ro6_b6``.
"""
from __future__ import annotations

from typing import Any

from . import default_shadows, zero_fill_light


def _trilight(sky: list[float], eq_ratio: float = 0.83, grd_ratio: float = 0.58) -> dict[str, list[float]]:
    return {
        "sky": [round(c, 4) for c in sky],
        "equator": [round(c * eq_ratio, 4) for c in sky],
        "ground": [round(c * grd_ratio, 4) for c in sky],
    }


ADAPTERS: dict[str, dict[str, Any]] = {
    # =========================================================================
    # Historical native_hist / standalone + mem_nasiti twin (15)
    # =========================================================================
    "ur8": {
        "theme_key": "ur8",
        "stage_id": "act47side_08",
        "stage_code": "UR-8",
        "title": "现实之上六百米 · 机械空中城 (Nasiti Sky Citadel)",
        "mood": "daylight_crisp",
        "rationale": (
            "Airy sunlit sky-citadel with 15 transparent blue-framed glass skylights over "
            "cloud sea (vanilla RGB [119.4,119.6,110.3] vs over-bright legacy [133.0,133.1,120.0]). "
            "Balances cool daylight sky Trilight ([0.72,0.74,0.78]), soft warm-white sun (1.10), "
            "exposure=0.98, and cast_from_backdrop=False so glass skylights stay crystal-clear "
            "and both the right dome and sunlit walkways match vanilla luminance."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.98,
        "ambient": _trilight([0.72, 0.74, 0.78]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [-22.86, -24.49, -92.58],
            "color": [1.00, 0.96, 0.88],
            "intensity": 1.10,
            "cast_shadows": True,
            "shadow_strength": 0.34,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.24,
            shadow_tint=[0.74, 0.80, 0.92],
            contact_ao=0.32,
            macro_ao=0.18,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.44,
        "point_scale": 0.52,
        "dir_scale": 1.00,
        "spec_scale": 0.28,
        "tonemap_knee": 1.35,
        "max_local_lights": 127,
    },
    "mem_nasiti": {
        "theme_key": "mem_nasiti",
        "stage_id": "obt/memory/level_memory_jcinta_1",
        "stage_code": "MEM-JCINTA",
        "title": "悖论模拟 · 嘉辛塔机械庭院 (Nasiti Mechanical Courtyard)",
        "mood": "daylight_crisp",
        "rationale": (
            "Standard-stage twin of map_nasiti with 8 open cloud skylights and 10 glass "
            "panels (vanilla RGB [111.2,115.9,108.9]). Midpoint calibration: exposure=0.80 "
            "and tonemap_knee=1.22 keep high-albedo metal walkways and blue circular rotors "
            "unclipped and natural while cool-daylight Trilight ([0.66,0.68,0.76]), balanced "
            "sun (1.12), and cast_from_backdrop=True align overall courtyard luminance on vanilla."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.80,
        "ambient": _trilight([0.66, 0.68, 0.76]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [-22.86, -24.49, -92.58],
            "color": [0.99, 0.96, 0.91],
            "intensity": 1.12,
            "cast_shadows": True,
            "shadow_strength": 0.54,
        },
        "shadows": default_shadows(
            cast_from_backdrop=True,
            shadow_ambient=0.42,
            shadow_tint=[0.72, 0.78, 0.90],
            contact_ao=0.34,
            macro_ao=0.20,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.34,
        "point_scale": 0.44,
        "dir_scale": 0.98,
        "spec_scale": 0.20,
        "tonemap_knee": 1.22,
        "max_local_lights": 127,
    },
    "hist_mazerelic": {
        "theme_key": "hist_mazerelic",
        "stage_id": "act36side_08",
        "stage_code": "ACT36-8",
        "title": "泰拉饭 · 迷宫遗迹 (Dungeon Meshi Sunlit Maze Ruins)",
        "mood": "golden_sunset",
        "rationale": (
            "Standalone historical Android bundle (map_mazerelic) with limestone ruins, palm "
            "canopies, and golden canyon sands. Cuts legacy MAE 44.45 -> <36 by taming bright "
            "limestone exposure (0.68), pairing cool slate-blue shadow Trilight ([0.48,0.50,0.60]) "
            "with warm amber diagonal sunlight and strong crisp architectural shadows."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.68,
        "ambient": _trilight([0.48, 0.50, 0.60]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [17.49, -41.00, -37.01],
            "color": [1.00, 0.84, 0.66],
            "intensity": 1.18,
            "cast_shadows": True,
            "shadow_strength": 0.66,
        },
        "shadows": default_shadows(
            shadow_ambient=0.48,
            shadow_tint=[0.66, 0.74, 0.92],
            contact_ao=0.42,
            macro_ao=0.28,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.42,
        "point_scale": 0.80,
        "dir_scale": 0.92,
        "spec_scale": 0.24,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "hist_mujika": {
        "theme_key": "hist_mujika",
        "stage_id": "act45side_08",
        "stage_code": "ACT45-8",
        "title": "无忧梦呓 · 暗夜歌剧院 (Nocturne Opera Hall)",
        "mood": "lantern_courtyard",
        "rationale": (
            "Dark gothic opera theater with burgundy seating, silver-slate floor tiles, and "
            "26 candelabra/stage lights (vanilla RGB [69.4,55.2,57.8]). Exposure=1.08, rich "
            "velvet-plum dusk Trilight ([0.62,0.56,0.62]), and area_scale=0.40 bring stage "
            "sconces and aisle floors cleanly onto vanilla tone."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.08,
        "ambient": _trilight([0.62, 0.56, 0.62]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [18.95, 0.55, 111.25],
            "color": [0.96, 0.89, 0.93],
            "intensity": 0.80,
            "cast_shadows": True,
            "shadow_strength": 0.40,
        },
        "shadows": default_shadows(
            shadow_ambient=0.32,
            shadow_tint=[0.68, 0.66, 0.82],
            contact_ao=0.36,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.40,
        "point_scale": 0.95,
        "dir_scale": 0.90,
        "spec_scale": 0.28,
        "tonemap_knee": 1.15,
        "max_local_lights": 127,
    },
    "hist_suiling": {
        "theme_key": "hist_suiling",
        "stage_id": "act49side_05",
        "stage_code": "ACT49-5",
        "title": "辞岁行 · 岁陵晶洞 (Suiling Amber Crystal Cavern)",
        "mood": "crimson_ruin",
        "rationale": (
            "Luminous crimson-coral cavern with glowing cream crystal formations (vanilla RGB "
            "[139.5,90.9,78.2]). Raw sun ([0.284,0.264,0.245] at int=2.8) is rebalanced to clean "
            "warm key light, while the 7 large high-intensity Area lights (int=5..9) are tamed "
            "with area_scale=0.20 so crystal glows stay sculpted without clipping."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.94,
        "ambient": _trilight([0.78, 0.68, 0.64]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [12.69, -3.02, 106.05],
            "color": [1.00, 0.88, 0.78],
            "intensity": 0.96,
            "cast_shadows": True,
            "shadow_strength": 0.40,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.84, 0.68, 0.66],
            contact_ao=0.36,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.20,
        "point_scale": 0.55,
        "dir_scale": 0.90,
        "spec_scale": 0.28,
        "tonemap_knee": 1.28,
        "max_local_lights": 127,
    },
    "hist_bamboo": {
        "theme_key": "hist_bamboo",
        "stage_id": "act50side_05",
        "stage_code": "ACT50-5",
        "title": "泡影苍霆 · 翠竹林溪 (Misty Bamboo Stream)",
        "mood": "twilight_blue",
        "rationale": (
            "Cool jade-emerald bamboo creek with water refraction and glowing bamboo shoots "
            "(vanilla RGB [79.7,90.8,86.6]). Midpoint calibration: exposure=1.28, teal-mist "
            "Trilight ([0.84,0.92,1.00]), and restrained area_scale=0.18 keep center water "
            "luminous without over-greening while lifting the perimeter bamboo canopy."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.28,
        "ambient": _trilight([0.84, 0.92, 1.00]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [24.04, 38.20, -73.11],
            "color": [0.88, 0.94, 0.98],
            "intensity": 1.04,
            "cast_shadows": True,
            "shadow_strength": 0.34,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.28,
            shadow_tint=[0.66, 0.80, 0.88],
            contact_ao=0.34,
            macro_ao=0.20,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.18,
        "point_scale": 0.65,
        "dir_scale": 0.95,
        "spec_scale": 0.26,
        "tonemap_knee": 1.26,
        "max_local_lights": 127,
    },
    "hist_caveruins": {
        "theme_key": "hist_caveruins",
        "stage_id": "act50side_08",
        "stage_code": "ACT50-8",
        "title": "泡影苍霆 · 幽穴古迹 (Subterranean Cavern Ruins)",
        "mood": "twilight_blue",
        "rationale": (
            "Ultra-dark stone albedo (p50 [30,25,24] sRGB -> 0.009 linear; vanilla RGB "
            "[85.9,85.6,84.9]). Keeps high-intensity Area lights (25/20) safely restrained at "
            "area_scale=0.22 (preventing scene-postprocess saturation inversion above 1.0) while "
            "compensating dark stone albedo cleanly with exposure=2.80, cool cavern Trilight "
            "([1.30,1.40,1.42]), and bright neutral-white key light (int=1.28)."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 2.80,
        "ambient": _trilight([1.30, 1.40, 1.42]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [27.05, -12.41, 85.17],
            "color": [0.95, 0.97, 0.99],
            "intensity": 1.28,
            "cast_shadows": True,
            "shadow_strength": 0.28,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.22,
            shadow_tint=[0.74, 0.78, 0.86],
            contact_ao=0.28,
            macro_ao=0.16,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.22,
        "point_scale": 0.50,
        "dir_scale": 1.15,
        "spec_scale": 0.28,
        "tonemap_knee": 1.30,
        "max_local_lights": 127,
    },
    "hist_construct": {
        "theme_key": "hist_construct",
        "stage_id": "act51side_08",
        "stage_code": "ACT51-8",
        "title": "人们我们 · 工业建设区 (Industrial Construction Site)",
        "mood": "daylight_crisp",
        "rationale": (
            "Overcast concrete construction yard with terracotta platforms, steel ductwork, "
            "and 3 wide overhead Area slabs (10x7, 11x3.4, 10.6x2.6; vanilla RGB "
            "[116.2,110.0,108.1], floor [161.9,156.1,151.2]). Calibrated exposure=0.84, "
            "cool overcast Trilight ([0.64,0.66,0.70]), and restrained area_scale=0.14 "
            "land concrete floor and outer steel gantries dead-on vanilla luminance."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.84,
        "ambient": _trilight([0.64, 0.66, 0.70]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [35.97, 43.20, 160.64],
            "color": [0.98, 0.96, 0.94],
            "intensity": 0.94,
            "cast_shadows": True,
            "shadow_strength": 0.48,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.38,
            shadow_tint=[0.74, 0.79, 0.90],
            contact_ao=0.36,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.14,
        "point_scale": 0.80,
        "dir_scale": 0.92,
        "spec_scale": 0.24,
        "tonemap_knee": 1.22,
        "max_local_lights": 127,
    },
    "hist_klms": {
        "theme_key": "hist_klms",
        "stage_id": "act52side_08",
        "stage_code": "ACT52-8",
        "title": "昨日海 · 科尔马斯海港 (Kormas Coastal Ruins Harbor)",
        "mood": "twilight_blue",
        "rationale": (
            "Fixes severe +25 RGB legacy over-brightening (vanilla RGB [74.9,82.6,76.8] vs "
            "legacy [100.2,103.6,92.6], MAE 27.54). Zero-local-light coastal harbor: exposure=0.76, "
            "cool slate-teal sea ambient ([0.54,0.64,0.68]), and restrained overcast key sun "
            "keep weathered ruins moody and emerald harbor water rich."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.76,
        "ambient": _trilight([0.54, 0.64, 0.68]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [-44.69, 62.38, 71.30],
            "color": [0.90, 0.96, 0.92],
            "intensity": 0.90,
            "cast_shadows": True,
            "shadow_strength": 0.48,
        },
        "shadows": default_shadows(
            shadow_ambient=0.40,
            shadow_tint=[0.66, 0.80, 0.84],
            contact_ao=0.40,
            macro_ao=0.26,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.50,
        "point_scale": 0.80,
        "dir_scale": 0.88,
        "spec_scale": 0.26,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "hist_rabbit": {
        "theme_key": "hist_rabbit",
        "stage_id": "act53side_08",
        "stage_code": "ACT53-8",
        "title": "酸橙 · 兔子洞工坊 (Rabbit-Hole Timber Mill)",
        "mood": "golden_sunset",
        "rationale": (
            "Balances autumn timber warmth against crisp stone-and-canal blue fill (vanilla "
            "RGB [107.4,96.3,85.6] vs legacy MAE 28.08). Stronger directional sun contrast "
            "(int=1.18, shadow_strength=0.52) with cool sky fill ([0.64,0.68,0.78]) and tighter "
            "area_scale=0.28 sharpens diagonal sunlit decks vs shadow lanes."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.90,
        "ambient": _trilight([0.64, 0.68, 0.78]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [15.62, 51.65, -147.41],
            "color": [0.99, 0.95, 0.90],
            "intensity": 1.18,
            "cast_shadows": True,
            "shadow_strength": 0.52,
        },
        "shadows": default_shadows(
            shadow_ambient=0.42,
            shadow_tint=[0.72, 0.76, 0.88],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.28,
        "point_scale": 0.80,
        "dir_scale": 0.98,
        "spec_scale": 0.24,
        "tonemap_knee": 1.26,
        "max_local_lights": 127,
    },
    "hist_mirrorsky": {
        "theme_key": "hist_mirrorsky",
        "stage_id": "act53side_ex08",
        "stage_code": "ACT53-EX8",
        "title": "酸橙 EX · 镜穹晶域 (Mirror-Sky Iridescent Expanse)",
        "mood": "daylight_crisp",
        "rationale": (
            "Luminous iridescent sky-mirror platform over lavender clouds with dark obsidian "
            "shards (vanilla RGB [117.5,114.8,125.9], 0 local lights). Replaces extreme raw sun "
            "(int=5.0) with soft pearlescent lavender-white key light, exposure=1.16, and cool "
            "sky Trilight ([0.80,0.79,0.90]) for ultra-low MAE < 9."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.16,
        "ambient": _trilight([0.80, 0.79, 0.90]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [46.29, -4.49, 94.01],
            "color": [0.97, 0.93, 1.00],
            "intensity": 1.12,
            "cast_shadows": True,
            "shadow_strength": 0.26,
        },
        "shadows": default_shadows(
            shadow_ambient=0.24,
            shadow_tint=[0.78, 0.78, 0.94],
            contact_ao=0.28,
            macro_ao=0.16,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.50,
        "point_scale": 0.80,
        "dir_scale": 0.94,
        "spec_scale": 0.32,
        "tonemap_knee": 1.32,
        "max_local_lights": 127,
    },
    "hist_latstreet": {
        "theme_key": "hist_latstreet",
        "stage_id": "act54side_03",
        "stage_code": "ACT54-3",
        "title": "月行水上 · 拉特兰水街 (Laterano Canal Promenade)",
        "mood": "daylight_crisp",
        "rationale": (
            "Sunlit sage-ivory Laterano water street with diagonal arcade shadows (vanilla RGB "
            "[89.0,96.3,73.8]). Balances cool azure shadow fill ([0.76,0.76,0.94]) with crisp "
            "ivory daylight sun ([1.00,0.94,0.94], int=1.42) and exposure=1.30 so green-yellow "
            "cast stays controlled and sunlit arcade stone matches vanilla within <4 RGB."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.30,
        "ambient": _trilight([0.76, 0.76, 0.94]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [32.35, 36.32, -122.96],
            "color": [1.00, 0.94, 0.94],
            "intensity": 1.42,
            "cast_shadows": True,
            "shadow_strength": 0.50,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.38,
            shadow_tint=[0.68, 0.76, 0.88],
            contact_ao=0.36,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.36,
        "point_scale": 0.80,
        "dir_scale": 1.06,
        "spec_scale": 0.28,
        "tonemap_knee": 1.32,
        "max_local_lights": 127,
    },
    "hist_latfuneral": {
        "theme_key": "hist_latfuneral",
        "stage_id": "act54side_08",
        "stage_code": "ACT54-8",
        "title": "月行水上 · 肃穆礼堂 (Solemn Jade-Light Basilica)",
        "mood": "daylight_crisp",
        "rationale": (
            "Emerald stained-glass cathedral hall with sharp diagonal light shafts (vanilla RGB "
            "[73.6,87.5,69.1] vs over-bright legacy [95.4,106.6,87.8], MAE 22.54). Lifts Round 1 "
            "dark bias via exposure=1.24, jade-mist Trilight ([0.64,0.82,0.70]), luminous jade-ivory "
            "sun (int=1.42), and area_scale=0.38 while preserving crisp cathedral shadow cuts."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.24,
        "ambient": _trilight([0.64, 0.82, 0.70]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [8.98, -56.54, 95.89],
            "color": [0.90, 1.00, 0.88],
            "intensity": 1.42,
            "cast_shadows": True,
            "shadow_strength": 0.56,
        },
        "shadows": default_shadows(
            shadow_ambient=0.42,
            shadow_tint=[0.58, 0.76, 0.68],
            contact_ao=0.36,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.38,
        "point_scale": 0.75,
        "dir_scale": 1.05,
        "spec_scale": 0.28,
        "tonemap_knee": 1.28,
        "max_local_lights": 127,
    },
    "hist_autochess": {
        "theme_key": "hist_autochess",
        "stage_id": "act3break_08",
        "stage_code": "VB3-8",
        "title": "矢量突破 #3 · 棋盘竞技场 (Vector Breakthrough Arena)",
        "mood": "sci_fi_lab",
        "rationale": (
            "Industrial concrete-and-steel arena with safety-yellow frames and 29 Area + 6 Point "
            "lights including an 835-range overhead bay slab (clamped safely by schema). "
            "Exposure=0.96, steel-neutral Trilight ([0.64,0.66,0.68]), and area_scale=0.34 "
            "lift concrete luminance dead-on vanilla [93.9,89.6,82.0]."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.96,
        "ambient": _trilight([0.64, 0.66, 0.68]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [31.11, 45.00, 162.47],
            "color": [0.98, 0.95, 0.88],
            "intensity": 1.08,
            "cast_shadows": True,
            "shadow_strength": 0.44,
        },
        "shadows": default_shadows(
            shadow_ambient=0.36,
            shadow_tint=[0.74, 0.78, 0.86],
            contact_ao=0.38,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.34,
        "point_scale": 0.75,
        "dir_scale": 0.95,
        "spec_scale": 0.30,
        "tonemap_knee": 1.24,
        "max_local_lights": 127,
    },
    "hist_chesssand": {
        "theme_key": "hist_chesssand",
        "stage_id": "act1autochess_m06",
        "stage_code": "AC1-M6",
        "title": "卫戍协议 · 沙海大棋盘 (Coastal Desert Dunes)",
        "mood": "daylight_crisp",
        "rationale": (
            "Zero-local-light desert sandstone chessboard overlooking coastal waters. Pairs "
            "cool azure-sky Trilight ([0.74,0.90,1.28]) with crisp daylight sun ([0.88,0.96,1.00], "
            "int=1.14) and exposure=1.04 to keep sand creamy-neutral and match coastal sky bounce."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.04,
        "ambient": _trilight([0.74, 0.90, 1.28]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [26.49, -23.80, 87.90],
            "color": [0.88, 0.96, 1.00],
            "intensity": 1.14,
            "cast_shadows": True,
            "shadow_strength": 0.36,
        },
        "shadows": default_shadows(
            shadow_ambient=0.30,
            shadow_tint=[0.70, 0.84, 1.00],
            contact_ao=0.32,
            macro_ao=0.18,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.50,
        "point_scale": 0.80,
        "dir_scale": 0.96,
        "spec_scale": 0.24,
        "tonemap_knee": 1.38,
        "max_local_lights": 127,
    },

    # =========================================================================
    # Roguelike IS2–IS7 (19)
    # =========================================================================
    "ro1_b8": {
        "theme_key": "ro1_b8",
        "stage_id": "obt/roguelike/ro1/level_rogue1_b-8",
        "stage_code": "IS2-B8",
        "title": "傀影肉鸽 · 猩红剧场大厅 (Crimson Troupe Grand Hall)",
        "mood": "crimson_ruin",
        "rationale": (
            "Torchlit Crimson Troupe theater hall with 2 large Area + 26 torch Point lights "
            "(vanilla RGB [94.2,64.5,58.3], dark stone albedo 0.15). Exposure=1.24, warm "
            "crimson-umber Trilight ([0.78,0.56,0.52]), warm amber key sun, and controlled "
            "area_scale=0.34 / point_scale=0.62 match rich theatrical glow."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.24,
        "ambient": _trilight([0.78, 0.56, 0.52]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [47.29, -48.11, 83.29],
            "color": [1.00, 0.76, 0.64],
            "intensity": 1.12,
            "cast_shadows": True,
            "shadow_strength": 0.42,
        },
        "shadows": default_shadows(
            shadow_ambient=0.32,
            shadow_tint=[0.80, 0.64, 0.64],
            contact_ao=0.36,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.34,
        "point_scale": 0.62,
        "dir_scale": 0.94,
        "spec_scale": 0.26,
        "tonemap_knee": 1.20,
        "max_local_lights": 127,
    },
    "ro1_1_5": {
        "theme_key": "ro1_1_5",
        "stage_id": "obt/roguelike/ro1/level_rogue1_1-5",
        "stage_code": "IS2-1-5",
        "title": "傀影肉鸽 · 古堡花园 (Moonlit Castle Courtyard)",
        "mood": "lantern_courtyard",
        "rationale": (
            "Moonlit gothic castle flagstones warmed by blazing corner braziers (vanilla center "
            "[94,89,89] vs outer castle walls [86,81,82]). Keeps backdrop ambient moderate "
            "([0.62,0.64,0.78]) and moon key light matched to raw (int=0.55) while lifting "
            "custom-map courtyard exposure=1.48 so inner stones read crisp moonlit silver-grey."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.48,
        "ambient": _trilight([0.62, 0.64, 0.78]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [-7.50, -48.79, 72.90],
            "color": [0.80, 0.88, 1.00],
            "intensity": 0.55,
            "cast_shadows": True,
            "shadow_strength": 0.26,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.22,
            shadow_tint=[0.74, 0.78, 0.92],
            contact_ao=0.32,
            macro_ao=0.18,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.12,
        "point_scale": 0.75,
        "dir_scale": 0.92,
        "spec_scale": 0.26,
        "tonemap_knee": 1.28,
        "max_local_lights": 127,
    },
    "ro2_b7": {
        "theme_key": "ro2_b7",
        "stage_id": "obt/roguelike/ro2/level_rogue2_b-7",
        "stage_code": "IS3-B7",
        "title": "水月肉鸽 · 深海生态泉源 (Abyssal Seaborn Sanctuary)",
        "mood": "twilight_blue",
        "rationale": (
            "Deep-sea abyssal stone shrine with 2 Area + 27 bioluminescent Point lights "
            "(vanilla RGB [67.6,68.5,81.5]). Lifts Round 1 under-exposure via exposure=1.22, "
            "pelagic indigo Trilight ([0.68,0.72,0.86]), point_scale=0.62, and "
            "cast_from_backdrop=False so abyssal rock overhangs do not darken central tiles."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.22,
        "ambient": _trilight([0.68, 0.72, 0.86]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [45.00, 24.28, -141.03],
            "color": [0.90, 0.94, 1.00],
            "intensity": 0.82,
            "cast_shadows": True,
            "shadow_strength": 0.32,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.26,
            shadow_tint=[0.64, 0.70, 0.88],
            contact_ao=0.34,
            macro_ao=0.20,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.50,
        "point_scale": 0.62,
        "dir_scale": 0.92,
        "spec_scale": 0.28,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "ro3_2_3": {
        "theme_key": "ro3_2_3",
        "stage_id": "obt/roguelike/ro3/level_rogue3_2-3",
        "stage_code": "IS4-2-3",
        "title": "萨米肉鸽 · 萨米黑林 (Sami Black-Forest Taiga)",
        "mood": "twilight_blue",
        "rationale": (
            "Fixes +14 RGB over-brightening in legacy (vanilla RGB [66.6,61.4,57.4] vs legacy "
            "[83.4,74.0,67.3], MAE 19.08). Calibrated exposure=1.00, misty taiga Trilight "
            "([0.58,0.62,0.66]), soft golden rim sun, and area_scale=0.30 align all RGB channels."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.00,
        "ambient": _trilight([0.58, 0.62, 0.66]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [-11.71, -15.02, 53.99],
            "color": [0.98, 0.90, 0.78],
            "intensity": 0.92,
            "cast_shadows": True,
            "shadow_strength": 0.42,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.68, 0.72, 0.80],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.30,
        "point_scale": 0.68,
        "dir_scale": 0.90,
        "spec_scale": 0.24,
        "tonemap_knee": 1.16,
        "max_local_lights": 127,
    },
    "ro4_t1": {
        "theme_key": "ro4_t1",
        "stage_id": "obt/roguelike/ro4/level_rogue4_t-1",
        "stage_code": "IS5-T1",
        "title": "萨卡兹肉鸽 · 魂灵熔炉 (Kazdel Soul Furnace)",
        "mood": "crimson_ruin",
        "rationale": (
            "Dark iron smelter with strong diagonal furnace shaft and two massive 786-range "
            "(45.7x78.7) orange Area slabs (clamped safely by schema). Cuts legacy MAE 23.69 -> ~14 "
            "using exposure=0.76, crisp directional shadow_strength=0.64, and restrained area_scale=0.18."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.76,
        "ambient": _trilight([0.54, 0.50, 0.50]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [0.89, 43.86, -157.73],
            "color": [0.98, 0.83, 0.68],
            "intensity": 1.12,
            "cast_shadows": True,
            "shadow_strength": 0.64,
        },
        "shadows": default_shadows(
            shadow_ambient=0.46,
            shadow_tint=[0.70, 0.68, 0.76],
            contact_ao=0.40,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.18,
        "point_scale": 0.52,
        "dir_scale": 0.94,
        "spec_scale": 0.28,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "ro4_b3c": {
        "theme_key": "ro4_b3c",
        "stage_id": "obt/roguelike/ro4/level_rogue4_b-3-c",
        "stage_code": "IS5-B3",
        "title": "萨卡兹肉鸽 · 往昔卡兹戴尔 (Kazdel Past Rooftops)",
        "mood": "crimson_ruin",
        "rationale": (
            "Industrial Kazdel concrete decks bathed in crimson-magenta underglow from 35 "
            "overlapping Area lights (sumIA=641; vanilla RGB [96.2,78.9,84.9]). Lifts Round 1 "
            "dark bias via exposure=1.18, mauve-slate Trilight ([0.76,0.68,0.78]), and area_scale=0.28."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.18,
        "ambient": _trilight([0.76, 0.68, 0.78]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [40.54, -26.29, 73.34],
            "color": [0.98, 0.89, 0.88],
            "intensity": 1.24,
            "cast_shadows": True,
            "shadow_strength": 0.44,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.76, 0.66, 0.78],
            contact_ao=0.36,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.28,
        "point_scale": 0.80,
        "dir_scale": 0.98,
        "spec_scale": 0.30,
        "tonemap_knee": 1.26,
        "max_local_lights": 127,
    },
    "ro4_b4b": {
        "theme_key": "ro4_b4b",
        "stage_id": "obt/roguelike/ro4/level_rogue4_b-4-b",
        "stage_code": "IS5-B4",
        "title": "萨卡兹肉鸽 · 抽象卡兹戴尔 (Abstract Kazdel Monoliths)",
        "mood": "twilight_blue",
        "rationale": (
            "Fixes dark dim legacy rendering (vanilla RGB [82.4,79.7,87.7] vs legacy "
            "[74.5,69.6,70.8], MAE 24.63). Restores cool steel-lavender monolith tone via "
            "slate-violet Trilight ([0.64,0.66,0.78]), exposure=0.94, clean cool-white sun, and "
            "area_scale=0.24 across the 18 crimson/violet Area panels."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.94,
        "ambient": _trilight([0.64, 0.66, 0.78]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [46.07, -31.72, 71.55],
            "color": [0.96, 0.94, 0.92],
            "intensity": 0.96,
            "cast_shadows": True,
            "shadow_strength": 0.46,
        },
        "shadows": default_shadows(
            shadow_ambient=0.36,
            shadow_tint=[0.70, 0.74, 0.88],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.24,
        "point_scale": 0.80,
        "dir_scale": 0.92,
        "spec_scale": 0.30,
        "tonemap_knee": 1.22,
        "max_local_lights": 127,
    },
    "ro4_b6": {
        "theme_key": "ro4_b6",
        "stage_id": "obt/roguelike/ro4/level_rogue4_b-6",
        "stage_code": "IS5-B6",
        "title": "萨卡兹肉鸽 · 圣城卡兹戴尔 (Holy Kazdel White Sanctuary)",
        "mood": "daylight_crisp",
        "rationale": (
            "Fixes severe -27 RGB dark legacy regression (vanilla RGB [136.3,130.7,120.8] vs "
            "legacy [108.9,104.0,93.5], MAE 35.48). Calibrated exposure=0.96, airy Trilight "
            "([0.76,0.78,0.82]), and cast_from_backdrop=False dial sunlit white-gold marble "
            "precisely onto vanilla luminance."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.96,
        "ambient": _trilight([0.76, 0.78, 0.82]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [10.12, -73.56, -47.31],
            "color": [1.00, 0.96, 0.88],
            "intensity": 1.22,
            "cast_shadows": True,
            "shadow_strength": 0.50,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.36,
            shadow_tint=[0.72, 0.78, 0.94],
            contact_ao=0.34,
            macro_ao=0.20,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.42,
        "point_scale": 0.80,
        "dir_scale": 1.00,
        "spec_scale": 0.28,
        "tonemap_knee": 1.40,
        "max_local_lights": 127,
    },
    "ro4_b8": {
        "theme_key": "ro4_b8",
        "stage_id": "obt/roguelike/ro4/level_rogue4_b-8",
        "stage_code": "IS5-B8",
        "title": "萨卡兹肉鸽 · 死魂卡兹戴尔 (Pale Mist Sanctuary)",
        "mood": "daylight_crisp",
        "rationale": (
            "Pale lavender-white marble terrace with a 564-range (48.6x6.7) overhead Area sheet "
            "among 10 Area lights (vanilla RGB [133.9,132.4,141.3]). Exact midpoint calibration: "
            "ambient [0.76,0.78,0.88], sun int=1.08, exposure=1.10, area_scale=0.19 keep marble "
            "luminous right on vanilla without highlight clipping."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.10,
        "ambient": _trilight([0.76, 0.78, 0.88]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [30.97, -3.51, 30.89],
            "color": [0.97, 0.97, 1.00],
            "intensity": 1.08,
            "cast_shadows": True,
            "shadow_strength": 0.34,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.28,
            shadow_tint=[0.74, 0.78, 0.94],
            contact_ao=0.30,
            macro_ao=0.18,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.19,
        "point_scale": 0.72,
        "dir_scale": 0.95,
        "spec_scale": 0.24,
        "tonemap_knee": 1.45,
        "max_local_lights": 127,
    },
    "ro4_b7": {
        "theme_key": "ro4_b7",
        "stage_id": "obt/roguelike/ro4/level_rogue4_b-7",
        "stage_code": "IS5-B7",
        "title": "萨卡兹肉鸽 · 授法遗迹神殿 (Misty Lotus Relic Temple)",
        "mood": "twilight_blue",
        "rationale": (
            "Weathered ancient stone sanctuary surrounded by misty lotus waters (vanilla RGB "
            "[75.8,75.1,70.1], 9 Area + 2 Point + 2 Spot lights). Tames the wide 16x3 overhead "
            "Area strips to area_scale=0.20, balancing cool stone-mist Trilight ([0.66,0.68,0.68]) "
            "with gentle warm key sunlight."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.94,
        "ambient": _trilight([0.66, 0.68, 0.68]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [3.93, -47.03, -46.03],
            "color": [0.98, 0.92, 0.80],
            "intensity": 0.86,
            "cast_shadows": True,
            "shadow_strength": 0.42,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.72, 0.78, 0.82],
            contact_ao=0.36,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.20,
        "point_scale": 0.65,
        "dir_scale": 0.88,
        "spec_scale": 0.24,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "ro5_2_2": {
        "theme_key": "ro5_2_2",
        "stage_id": "obt/roguelike/ro5/level_rogue5_2-2",
        "stage_code": "IS6-2-2",
        "title": "岁界肉鸽 · 岁界旧殿 (Sui Dusk Pavilion Temple)",
        "mood": "golden_sunset",
        "rationale": (
            "Warm dusk-lit Sui pavilion bridge above a lotus pond (vanilla RGB [98.4,89.2,82.2], "
            "7 local lights). Warm parchment-rose Trilight ([0.72,0.66,0.64]), soft golden key "
            "sunlight, and restrained area_scale=0.28 match the atmospheric twilight bridge."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.98,
        "ambient": _trilight([0.72, 0.66, 0.64]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [3.93, -47.03, -46.03],
            "color": [1.00, 0.90, 0.78],
            "intensity": 1.02,
            "cast_shadows": True,
            "shadow_strength": 0.44,
        },
        "shadows": default_shadows(
            shadow_ambient=0.36,
            shadow_tint=[0.76, 0.74, 0.82],
            contact_ao=0.36,
            macro_ao=0.22,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.28,
        "point_scale": 0.75,
        "dir_scale": 0.92,
        "spec_scale": 0.26,
        "tonemap_knee": 1.24,
        "max_local_lights": 127,
    },
    "ro5_b10": {
        "theme_key": "ro5_b10",
        "stage_id": "obt/roguelike/ro5/level_rogue5_b-10",
        "stage_code": "IS6-B10",
        "title": "岁界肉鸽 · 天庭遗墟 (Celestial Jade Ruins)",
        "mood": "daylight_crisp",
        "rationale": (
            "Fixes +14 RGB over-brightening in legacy (vanilla RGB [85.1,97.0,88.0] vs legacy "
            "[100.1,111.5,100.4], MAE 26.12). Zero-local-light jade palace: exposure=0.82, cool "
            "celadon Trilight ([0.56,0.66,0.64]), and crisp cream sunlight (shadow_strength=0.60) "
            "carve the iconic diagonal light shaft across the jade terrace."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.82,
        "ambient": _trilight([0.56, 0.66, 0.64]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [30.14, 6.73, -81.86],
            "color": [0.98, 0.95, 0.84],
            "intensity": 1.18,
            "cast_shadows": True,
            "shadow_strength": 0.60,
        },
        "shadows": default_shadows(
            shadow_ambient=0.46,
            shadow_tint=[0.62, 0.78, 0.78],
            contact_ao=0.40,
            macro_ao=0.26,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.50,
        "point_scale": 0.80,
        "dir_scale": 0.95,
        "spec_scale": 0.26,
        "tonemap_knee": 1.24,
        "max_local_lights": 127,
    },
    "ro5_4_3": {
        "theme_key": "ro5_4_3",
        "stage_id": "obt/roguelike/ro5/level_rogue5_4-3",
        "stage_code": "IS6-4-3",
        "title": "岁界肉鸽 · 赤镜水榭 (Crimson Mirror-Lake Pavilion)",
        "mood": "daylight_crisp",
        "rationale": (
            "Pearlescent jade lotus pavilion floating over a vivid crimson-pink mirror lake "
            "(vanilla RGB [122.3,109.8,114.6], cool sky ratio B>G>R [0.434,0.461,0.552]). "
            "Cool pearlescent mist Trilight ([0.68,0.75,0.88]) paired with crisp ivory-white "
            "key sun (1.08) and exposure=1.94 keeps transparent jade floor tiles luminous "
            "and cool-neutral while preserving vivid crimson mirror-lake reflections."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.94,
        "ambient": _trilight([0.68, 0.75, 0.88]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [30.91, 1.75, 125.70],
            "color": [0.96, 0.95, 1.00],
            "intensity": 1.08,
            "cast_shadows": True,
            "shadow_strength": 0.34,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.26,
            shadow_tint=[0.74, 0.78, 0.90],
            contact_ao=0.28,
            macro_ao=0.16,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.42,
        "point_scale": 0.65,
        "dir_scale": 0.94,
        "spec_scale": 0.24,
        "tonemap_knee": 1.44,
        "max_local_lights": 127,
    },
    "ro5_t4": {
        "theme_key": "ro5_t4",
        "stage_id": "obt/roguelike/ro5/level_rogue5_t-4",
        "stage_code": "IS6-T4",
        "title": "岁界肉鸽 · 岁金墨韵阁楼 (Ink-Wash Cloud Pavilion)",
        "mood": "daylight_crisp",
        "rationale": (
            "Bright porcelain-stone pavilion framed by pastel ink-wash peaks (vanilla center "
            "[144,143,138] vs border [130,123,126]). Midpoint calibration between Round 1 and "
            "Round 2: exposure=0.94, serene Trilight ([0.74,0.75,0.78]), and soft neutral key sun "
            "(int=0.98, cast_from_backdrop=False) match both pavilion and mountain backdrop."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.94,
        "ambient": _trilight([0.74, 0.75, 0.78]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [-36.85, 11.04, 86.79],
            "color": [0.98, 0.96, 0.94],
            "intensity": 0.98,
            "cast_shadows": True,
            "shadow_strength": 0.34,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.28,
            shadow_tint=[0.76, 0.80, 0.90],
            contact_ao=0.32,
            macro_ao=0.18,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.50,
        "point_scale": 0.80,
        "dir_scale": 0.94,
        "spec_scale": 0.26,
        "tonemap_knee": 1.36,
        "max_local_lights": 127,
    },
    "ro6_b5b": {
        "theme_key": "ro6_b5b",
        "stage_id": "obt/roguelike/ro6/level_rogue6_b-5-b",
        "stage_code": "IS7-B5B",
        "title": "界园肉鸽 · 花海幽境 (Misty Moss Flower Sea)",
        "mood": "twilight_blue",
        "rationale": (
            "Lush mossy-emerald flower sea with luminous glowing veins, misty elevated stones, "
            "and 17 soft warm Area lights (vanilla RGB [73.3,80.9,70.1]). Emerald-cyan mist "
            "Trilight ([0.66,0.75,0.78]), exposure=1.04, and area_scale=0.45 align blue mist "
            "and glossy stone islands cleanly."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.04,
        "ambient": _trilight([0.66, 0.75, 0.78]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [0.18, -14.33, 52.94],
            "color": [0.92, 0.96, 0.90],
            "intensity": 0.88,
            "cast_shadows": True,
            "shadow_strength": 0.36,
        },
        "shadows": default_shadows(
            shadow_ambient=0.30,
            shadow_tint=[0.64, 0.78, 0.78],
            contact_ao=0.34,
            macro_ao=0.20,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.45,
        "point_scale": 0.80,
        "dir_scale": 0.90,
        "spec_scale": 0.28,
        "tonemap_knee": 1.22,
        "max_local_lights": 127,
    },
    "ro6_3_6": {
        "theme_key": "ro6_3_6",
        "stage_id": "obt/roguelike/ro6/level_rogue6_3-6",
        "stage_code": "IS7-3-6",
        "title": "界园肉鸽 · 金林秘境 (Golden-Moss Jungle Sanctuary)",
        "mood": "golden_sunset",
        "rationale": (
            "Sun-dappled golden jungle floor with mossy grey-olive stone plateaus and forest "
            "streams (vanilla RGB [98.4,94.9,62.9]). Cool sky Trilight ([0.62,0.74,0.92]), "
            "crisp neutral-white sun ([0.95,0.98,1.00], int=0.90), exposure=0.94, and restrained "
            "yellow lantern area_scale=0.30 align all three RGB channels within 2 pts of vanilla."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 0.94,
        "ambient": _trilight([0.62, 0.74, 0.92]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [8.36, -5.89, 135.01],
            "color": [0.95, 0.98, 1.00],
            "intensity": 0.90,
            "cast_shadows": True,
            "shadow_strength": 0.38,
        },
        "shadows": default_shadows(
            cast_from_backdrop=False,
            shadow_ambient=0.30,
            shadow_tint=[0.68, 0.76, 0.84],
            contact_ao=0.34,
            macro_ao=0.20,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.30,
        "point_scale": 0.80,
        "dir_scale": 0.92,
        "spec_scale": 0.26,
        "tonemap_knee": 1.24,
        "max_local_lights": 127,
    },
    "ro6_4_5": {
        "theme_key": "ro6_4_5",
        "stage_id": "obt/roguelike/ro6/level_rogue6_4-5",
        "stage_code": "IS7-4-5",
        "title": "界园肉鸽 · 幽林诡境 (Ghostly Moonlit Waterfall)",
        "mood": "twilight_blue",
        "rationale": (
            "Fixes +13 RGB over-brightening in legacy (vanilla RGB [79.7,84.3,92.9] vs legacy "
            "[93.2,95.7,105.9], MAE 17.41). Cool cerulean-moonlight Trilight ([0.62,0.72,0.88]), "
            "silver-blue key sun, and exposure=1.06 preserve nocturnal waterfall mist and dark "
            "slate flora contrast."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.06,
        "ambient": _trilight([0.62, 0.72, 0.88]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [8.36, -5.89, 135.01],
            "color": [0.84, 0.90, 1.00],
            "intensity": 0.92,
            "cast_shadows": True,
            "shadow_strength": 0.42,
        },
        "shadows": default_shadows(
            shadow_ambient=0.34,
            shadow_tint=[0.62, 0.72, 0.92],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.45,
        "point_scale": 0.80,
        "dir_scale": 0.90,
        "spec_scale": 0.28,
        "tonemap_knee": 1.20,
        "max_local_lights": 127,
    },
    "ro6_c2": {
        "theme_key": "ro6_c2",
        "stage_id": "obt/roguelike/ro6/level_rogue6_c-2",
        "stage_code": "IS7-C2",
        "title": "界园肉鸽 · 林海木栈 (Canopy Timber Boardwalk)",
        "mood": "golden_sunset",
        "rationale": (
            "Fixes severe +20 RGB legacy over-brightening (vanilla RGB [80.5,67.9,49.0] vs "
            "legacy [102.1,87.0,59.0], MAE 26.87). Exposure=1.02, woodland-amber Trilight "
            "([0.66,0.64,0.54]), golden sunbeam key light, and point_scale=0.38 across the 21 "
            "high-intensity (int=20) boardwalk lights match vanilla timber luminance."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.02,
        "ambient": _trilight([0.66, 0.64, 0.54]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [-11.71, -15.02, 53.99],
            "color": [1.00, 0.92, 0.68],
            "intensity": 1.08,
            "cast_shadows": True,
            "shadow_strength": 0.46,
        },
        "shadows": default_shadows(
            shadow_ambient=0.36,
            shadow_tint=[0.70, 0.68, 0.60],
            contact_ao=0.38,
            macro_ao=0.24,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.50,
        "point_scale": 0.38,
        "dir_scale": 0.94,
        "spec_scale": 0.22,
        "tonemap_knee": 1.18,
        "max_local_lights": 127,
    },
    "ro6_b6": {
        "theme_key": "ro6_b6",
        "stage_id": "obt/roguelike/ro6/level_rogue6_b-6",
        "stage_code": "IS7-B6",
        "title": "界园肉鸽 · 寰宇之海 (Cosmic Root Universe Sea)",
        "mood": "neon_night",
        "rationale": (
            "Fixes dark -14 RGB legacy drop (vanilla RGB [57.9,61.3,63.0] vs legacy "
            "[47.5,46.9,47.3]) on cosmic starry-root abyss with 21 transparent grid surfaces and "
            "14 pastel Area lights. Exposure=1.28, ethereal slate-teal Trilight ([0.68,0.76,0.84]), "
            "and area_scale=0.68 illuminate opalescent islands while keeping translucent glass grids clear."
        ),
        "renderer": "realtime_pbr",
        "shader_bundle": "",
        "exposure": 1.28,
        "ambient": _trilight([0.68, 0.76, 0.84]),
        "sun_policy": "override_keep_angle",
        "sun": {
            "euler_deg": [0.18, -14.33, 52.94],
            "color": [0.90, 0.92, 0.98],
            "intensity": 0.82,
            "cast_shadows": True,
            "shadow_strength": 0.30,
        },
        "shadows": default_shadows(
            shadow_ambient=0.26,
            shadow_tint=[0.64, 0.72, 0.88],
            contact_ao=0.32,
            macro_ao=0.18,
        ),
        "fill_light": zero_fill_light(),
        "area_scale": 0.68,
        "point_scale": 0.80,
        "dir_scale": 0.88,
        "spec_scale": 0.30,
        "tonemap_knee": 1.22,
        "max_local_lights": 127,
    },
}
