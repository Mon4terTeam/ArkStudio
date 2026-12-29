#!/usr/bin/env python3
"""Benchmark #21: Dual-Mechanic Mix — main_14 Originium Contamination Zone x main_10 Londinium Defense Cannon.

Zero-donor 12x8 Londinium siege arena authored purely via structured `CustomLevelBuilder` +
`CustomMapBuilder.from_theme_pack("main_14-08", mode="standalone")` +
dual `apply_theme_mechanics("main_14-08", lvl)` & `apply_theme_mechanics("main_10", lvl)`
(ZERO `from_ascii`, ZERO synthetic assets, `preserve_backdrop=False`):

  - **Wing A (`main_14` — 慈悲灯塔源石污染区)**:
    Verbatim crimson-corrupted `tile_toxic`, `tile_toxicroad` (`dynamic=1.0` active storm vs `dynamic=0.0`
    clean road), `tile_toxicwall` (`dynamic=1.0`), and `tile_toxichill` (native `DynamicBuffTileFixed`
    Z-flush protected in C++!) + `trap_162_lrctrl` contamination controller + deployable `trap_161_lrcage`
    Withered Altar + official Chapter 14 enemies (`enemy_1420_lrmm`, `enemy_1422_lrsldr`, `enemy_1427_lrnazg`)!
  - **Wing B (`main_10` — 伦蒂尼姆城防副炮)**:
    Official `map_tags=["main_10"]` + `trap_058_gunctrl` Londinium Secondary Defense Cannon (charged by
    time & official Chapter 10 Sarkaz enemies `enemy_1220_dzoms`, `enemy_1221_dzomg`, `enemy_1222_dpvt`,
    `enemy_1225_dkmage`) locking its massive glowing crimson orbital targeting reticle onto highest-block
    defender `char_136_hsguma` right inside the battlefield and unleashing an orbital artillery strike!

Outputs (under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/`):
  - `mech_21_toxic_cannon_pre.png`  (crimson Originium contamination tiles + clean West lanes + siege traps)
  - `mech_21_toxic_cannon_live.png` (live crimson Originium storm + Londinium Cannon orbital reticle/strike!)
  - `mech_21_meta.json`             (30Hz telemetry: toxic storm tiles, lrcage, gunctrl charge & targeting!)
  - Portable bundle: `ark-battle/exports/custom_map_bundles/mech_21_toxic_cannon/`

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_21_toxic_cannon.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_21_toxic_cannon.py --slot sw_b2
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))
sys.path.insert(0, str(ARK_BATTLE_ROOT / "tools"))

from arkbattle import BattleSession  # noqa: E402
from arkbattle.session import stop_warm_players  # noqa: E402
from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402
from custom_map_kit.render_custom_map import (  # noqa: E402
    TMP_QA_ROOT,
    _png_is_valid,
    _rgb_mean,
    _settle_and_snap,
)
from custom_map_kit.runtime_helpers import EMPTY_BATTLE_SCENE  # noqa: E402

V2_IMG_DIR = (
    ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2/images"
).resolve()
BUNDLE_DIR = (ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_21_toxic_cannon").resolve()

OPERATORS: list[dict[str, Any]] = [
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 0},
]

TOXIC_ACTIVE_BB: list[dict[str, Any]] = [
    {"key": "dynamic", "value": 1.0, "valueStr": None},
]


def build_toxic_cannon_level() -> CustomLevelBuilder:
    """Author a 12x8 Londinium Originium-storm siege arena combining main_14 contamination + main_10 cannon."""
    lvl = CustomLevelBuilder(
        12,
        8,
        default_tile="tile_road",
        level_id="Custom/mech_21_toxic_cannon",
        initial_cost=85,
        max_cost=99,
        life_points=99,
        character_limit=8,
        random_seed=211410,
    )

    # Outer dark Originium fortress walls & portals
    lvl.fill_rect(7, 1, 7, 10, "tile_wall")
    lvl.fill_rect(0, 1, 0, 10, "tile_wall")
    for r in range(8):
        lvl.set_tile(r, 0, "tile_forbidden")
        lvl.set_tile(r, 11, "tile_forbidden")

    # Sculpted tactical highland bastions (West clean steel + East corrupted `tile_toxicwall`!)
    lvl.set_tile(6, 2, "tile_wall")
    lvl.set_tile(6, 3, "tile_wall")
    lvl.set_tile(1, 2, "tile_wall")
    lvl.set_tile(1, 3, "tile_wall")
    lvl.set_tile(4, 4, "tile_wall")
    lvl.set_tile(3, 4, "tile_wall")

    # --- WING A (`main_14` Originium Contamination Zone — 1:1 parity vs `m14_08_vanilla.png`!) ---
    # Active crimson-corrupted `tile_toxicroad` (`dynamic=1.0`) across the East/Central storm front
    for r in (2, 3, 4, 5):
        for c in range(6, 10):
            lvl.set_functional_tile(r, c, "tile_toxicroad", height_type=0, buildable_type=1, blackboard=TOXIC_ACTIVE_BB)
    # Clean `tile_toxicroad` (mode 0) on col 5 (contrasting clean vs active crimson storm right next to it!)
    for r in (2, 3, 4, 5):
        lvl.set_functional_tile(r, 5, "tile_toxicroad", height_type=0, buildable_type=1)
    # Unbuildable active crimson `tile_toxic` storm vents framing North & South edges of the contamination zone
    for r in (1, 6):
        for c in (6, 7, 8, 9):
            lvl.set_functional_tile(r, c, "tile_toxic", height_type=0, buildable_type=0, blackboard=TOXIC_ACTIVE_BB)
    # Corrupted elevated sniper platforms `tile_toxicwall` (`dynamic=1.0`) overlooking the storm!
    for tr, tc in ((4, 7), (3, 7)):
        lvl.set_functional_tile(tr, tc, "tile_toxicwall", height_type=1, buildable_type=2, blackboard=TOXIC_ACTIVE_BB)
    # Verbatim `tile_toxichill` at (0, 0) beneath `trap_162_lrctrl` (matching `main_14-09`!)
    lvl.set_functional_tile(0, 0, "tile_toxichill", height_type=1, buildable_type=0)

    # Official `main_14` Contamination Controller (`trap_162_lrctrl`) + Core Amplifier (`trap_159_lrcore`)
    # + deployable Withered Altar (`trap_161_lrcage`) — ZERO `mainline14_enemy_sign_effect` marker buff!
    lvl.add_trap("trap_162_lrctrl", 0, 0, direction="UP", hidden=False, skill_index=0, alias="trap_162_lrctrl#1")
    lvl.add_trap("trap_159_lrcore", 4, 8, direction="LEFT", hidden=False, skill_index=0, alias="trap_159_lrcore#1")
    lvl.add_token_card("trap_161_lrcage", initial_cnt=2)

    # --- WING B (`main_10` Londinium Secondary Defense Cannon!) ---
    lvl.add_trap("trap_058_gunctrl", 7, 0, direction="RIGHT", hidden=False, skill_index=0, alias="trap_058_gunctrl#1")

    # Portals: West defense gate & East Londinium breach gates
    lvl.set_tile(5, 0, "tile_end")
    lvl.set_tile(2, 0, "tile_end")
    lvl.set_tile(5, 11, "tile_start")
    lvl.set_tile(2, 11, "tile_start")

    # Routes crossing through the crimson Originium storm directly into our blocking defenders
    r_north = lvl.add_route((5, 11), (5, 0), checkpoints=[(5, 9), (5, 7), (5, 5), (5, 3), (5, 1)])
    r_south = lvl.add_route((2, 11), (2, 0), checkpoints=[(2, 9), (2, 7), (2, 5), (2, 3), (2, 1)])
    r_mid = lvl.add_route((5, 11), (2, 0), checkpoints=[(4, 9), (4, 8), (2, 8), (2, 6), (2, 3), (2, 1)])

    # Register summoned sub-enemies in enemyDbRefs (`enemy_1420_lrmm` / `trap_161_lrcage` summon
    # `enemy_1421_lrchld` on death; Chapter 10 Reborn enemies may summon `enemy_1228_dslime`!)
    for sub_id in ("enemy_1421_lrchld", "enemy_1228_dslime", "enemy_1423_lrfkkt", "enemy_1424_lrboom"):
        lvl.add_enemy_ref(sub_id)

    # Balanced Chapter 10 Sarkaz + Chapter 14 Originium waves (vivid multi-lane clash without particle lag!)
    lvl.add_spawn("enemy_1220_dzoms", count=6, pre_delay=0.3, interval=3.0, route_index=r_north)
    lvl.add_spawn("enemy_1222_dpvt", count=5, pre_delay=0.8, interval=3.5, route_index=r_south)
    lvl.add_spawn("enemy_1420_lrmm", count=6, pre_delay=0.6, interval=3.2, route_index=r_mid)
    lvl.add_spawn("enemy_1422_lrsldr", count=5, pre_delay=1.5, interval=3.8, route_index=r_north)
    lvl.add_spawn("enemy_1221_dzomg", count=3, pre_delay=3.5, interval=5.5, route_index=r_south)
    lvl.add_spawn("enemy_1427_lrnazg", count=3, pre_delay=4.5, interval=6.5, route_index=r_mid)

    warns = lvl.validate()
    if warns:
        raise AssertionError(f"Benchmark #21 level validation failed: {warns}")
    return lvl


def build_toxic_cannon_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Build dramatic dark crimson Londinium Originium fortress combining `main_14-08` + `main_10`."""
    w, h = level.size
    b = (
        CustomMapBuilder.from_theme_pack("main_14-08", mode="standalone", map_size=(w, h))
        .set_void_policy("explicit")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_backdrop_color([0.24, 0.10, 0.14])  # Smoldering crimson Originium sky (14-9 parity)
        .set_albedo_gain(1.14)
    )
    # Apply BOTH Chapter 14 Originium Contamination & Chapter 10 Londinium Cannon presets!
    b.apply_theme_mechanics("main_14-08", level)
    b.apply_theme_mechanics("main_10", level)
    b.enable_functional_tile_fallbacks(level, style_mode="auto")

    # Moody crimson-dusk siege lighting so glowing toxic veins & red orbital cannon reticle pop vividly!
    b.apply_shadow_profile("night_lantern")
    b.set_sun(
        euler_deg=[28.0, -30.0, 80.0],
        color=[0.98, 0.88, 0.86],
        intensity=0.98,
        cast_shadows=True,
        shadow_strength=0.44,
    )
    b.set_ambient(
        sky=[0.70, 0.62, 0.66],
        equator=[0.58, 0.52, 0.56],
        ground=[0.42, 0.37, 0.40],
    )
    b.set_exposure(0.92)
    b.set_lighting_scales(tonemap_knee=1.28, spec_scale=0.34)

    warns = b.validate(check_files=True)
    if warns:
        raise AssertionError(f"Benchmark #21 map validation warnings: {warns}")
    return b


LUA_CANNON_SP_CHECK = """
local fx_hits = {}
local lock_on = false
local red_alert = false
for _, path in ipairs({
    "BATTLE/GAME/Map/Anchor/DynamicObjects/Effects",
    "BATTLE/GAME/Map/Anchor/DynamicObjects/Characters",
}) do
    local root = CS.UnityEngine.GameObject.Find(path)
    if root then
        local trs = root:GetComponentsInChildren(typeof(CS.UnityEngine.Transform), false)
        for i = 0, trs.Length - 1 do
            local nm = trs[i].name
            local low = string.lower(nm)
            if string.find(low, "chengfangpao") then
                table.insert(fx_hits, nm)
                lock_on = true
                if string.find(low, "buff_02") or string.find(low, "start") or string.find(low, "screen") then
                    red_alert = true
                end
            end
        end
    end
end
local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
return string.format("lock=%s|alert=%s|enm=%d|fx=%s", tostring(lock_on), tostring(red_alert), enemies.Length, table.concat(fx_hits, ","))
"""

LUA_TOXIC_CANNON_PROBE = """
local traps = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
local t_counts = {}
for i = 0, traps.Length - 1 do
    local ok, tid = pcall(function() return traps[i].data.id end)
    if ok and tid then t_counts[tid] = (t_counts[tid] or 0) + 1 end
end
local tc_parts = {}
for k, v in pairs(t_counts) do table.insert(tc_parts, string.format("%s=%d", k, v)) end
table.sort(tc_parts)

-- Count active crimson Originium contamination tiles (DynamicBuffTileFixed modeIndex==1)
local toxic_active = 0
local toxic_total = 0
local m = CS.Torappu.Battle.Map.instance
if m then
    for r = 0, 7 do
        for c = 0, 11 do
            local tile = m:GetTile(r, c)
            if tile and string.find(tostring(tile.tileKey), "toxic") then
                toxic_total = toxic_total + 1
                local okm, mi = pcall(function() return tile.modeIndex end)
                if okm and mi and mi >= 1 then toxic_active = toxic_active + 1 end
            end
        end
    end
end

-- Active effects summary (cannon reticle/beam + toxic effects)
local fx_names = {}
local eroot = CS.UnityEngine.GameObject.Find("BATTLE/GAME/Map/Anchor/DynamicObjects/Effects")
if eroot then
    local t = eroot.transform
    for i = 0, t.childCount - 1 do
        local ch = t:GetChild(i)
        if ch.gameObject.activeInHierarchy then
            table.insert(fx_names, ch.name)
        end
    end
end

local chars = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Character))
local c_info = {}
for i = 0, chars.Length - 1 do
    local ch = chars[i]
    local ok, cid = pcall(function() return ch.data.id end)
    if ok and cid and string.sub(cid, 1, 5) == "char_" then
        local gp = ch.gridPosition
        local tile = m:GetTile(gp.row, gp.col)
        local tk = tile and tile.tileKey or "nil"
        table.insert(c_info, string.format("%s@(%d,%d:%s)", cid, gp.row, gp.col, tk))
    end
end

local enemies = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
return string.format("traps=[%s] toxic=%d/%d chars=%d[%s] enemies=%d fx=%d[%s]",
    table.concat(tc_parts, ","), toxic_active, toxic_total,
    #c_info, table.concat(c_info, "; "),
    enemies.Length, #fx_names, table.concat(fx_names, ","))
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark #21: Dual-Mechanic main_14 Originium Contamination x main_10 Londinium Cannon"
    )
    parser.add_argument("--slot", default="sw_b2", help="Warm-player slot (default: sw_b2)")
    parser.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    parser.add_argument("--dry-run", action="store_true", help="Validate & export bundle without rendering")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm player alive after run")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    level = build_toxic_cannon_level()
    builder = build_toxic_cannon_map(level)

    if BUNDLE_DIR.exists():
        shutil.rmtree(BUNDLE_DIR)
    bundle_path = builder.export_bundle(BUNDLE_DIR, custom_level=level)
    exported = CustomMapBuilder.from_config_file(bundle_path / "map_config.json")
    exported.set_map_size(*level.size)
    bundle_warns = exported.validate(check_files=True)
    if bundle_warns:
        raise AssertionError(f"Exported bundle warnings: {bundle_warns}")

    bundle_manifest = json.loads((bundle_path / "bundle_manifest.json").read_text(encoding="utf-8"))
    print(
        f"Exported bundle -> {bundle_path} (assets={bundle_manifest['total_assets']}, warns=0)",
        flush=True,
    )
    if args.dry_run:
        return 0

    cfg = exported.to_config()
    cfg["asset_root"] = str(bundle_path)
    lvl_doc = json.loads((bundle_path / "custom_level.json").read_text(encoding="utf-8"))

    V2_IMG_DIR.mkdir(parents=True, exist_ok=True)
    pre_png = V2_IMG_DIR / "mech_21_toxic_cannon_pre.png"
    live_png = V2_IMG_DIR / "mech_21_toxic_cannon_live.png"
    meta_out = V2_IMG_DIR / "mech_21_meta.json"
    slot_tmp = TMP_QA_ROOT / args.slot
    slot_tmp.mkdir(parents=True, exist_ok=True)
    pre_rebuild = slot_tmp / "mech21_pre_rebuild.png"

    cannon_trace: list[str] = []
    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_21_toxic_cannon",
            custom_level=lvl_doc,
            scene_name=scene_name,
            operators=OPERATORS,
            headless=False,
            warm=True,
            warm_key=args.slot,
            worker_slot=args.slot,
            display=args.display,
            trace=False,
        ) as sess:
            sess.step(frames=6, mode="realtime")
            time.sleep(0.25)
            sess.screenshot(pre_rebuild)

            resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
            cm = resp.get("custom_map") or {}
            if cm.get("errors"):
                raise AssertionError(f"custom_map_rebuild errors: {cm['errors']}")

            # 1. Pre-combat capture: crimson Originium contamination front + clean West bastion
            _settle_and_snap(sess, pre_png, pre_rebuild, frames=16)
            probe_pre = str(sess.lua_eval(LUA_TOXIC_CANNON_PROBE))

            # 2. Deploy Hoshiguma (block 3 -> primary Londinium Cannon target!) right on the active
            #    crimson storm edge `(5, 6)`, deploy `trap_161_lrcage` Withered Altar at `(2, 6)`,
            #    Myrtle at `(2, 5)`, and Eyjafjalla on corrupted `tile_toxicwall (4, 7)`!
            sess.deploy("char_136_hsguma", 5, 6, direction="right", commit=True)
            sess.deploy("trap_161_lrcage", 2, 6, direction="right", commit=True)
            sess.deploy("char_151_myrtle", 2, 5, direction="right", commit=True)
            sess.deploy("char_180_amgoat", 4, 7, direction="right", commit=True)

            # 3. Single deterministic realtime advance (~15s = 450 frames) so Chapter 10 Sarkaz & Chapter 14
            #    Originium enemies clash across the crimson contamination front while `trap_058_gunctrl`
            #    charges the top HUD bar & locks its 5x5 orbital targeting reticle (`map_027_chengfangpao_buff_01`)
            #    directly onto Hoshiguma!
            step_res = sess.step(frames=450, mode="realtime", include_trace=False)
            chk = str(sess.lua_eval(LUA_CANNON_SP_CHECK))
            cannon_trace.append(f"live:{chk}")
            cannon_hit = "lock=true" in chk
            cannon_alert = "alert=true" in chk
            time.sleep(0.35)
            sess.screenshot(live_png)
            probe_live = str(sess.lua_eval(LUA_TOXIC_CANNON_PROBE))
            st_live = step_res.get("state") or sess.state()
    finally:
        if not args.keep_warm:
            stop_warm_players(key=args.slot)
            if slot_tmp.exists():
                shutil.rmtree(slot_tmp, ignore_errors=True)

    for p in (pre_png, live_png):
        if not _png_is_valid(p):
            raise RuntimeError(f"Invalid PNG: {p}")

    meta = {
        "benchmark_id": "mech_21_toxic_cannon",
        "title": "Benchmark #21 — Dual-Mechanic main_14 Originium Contamination x main_10 Londinium Cannon (30Hz Live)",
        "tier": 1,
        "theme_visuals": "main_14-08",
        "theme_mechanics": ["main_14-08", "main_10"],
        "map_tags": ["main_10"],
        "global_buffs": [],
        "grid_size": list(level.size),
        "functional_elements": {
            "tiles": ["tile_toxic", "tile_toxicroad", "tile_toxicwall", "tile_toxichill"],
            "traps": ["trap_162_lrctrl", "trap_159_lrcore", "trap_161_lrcage", "trap_058_gunctrl"],
            "enemies": [
                "enemy_1220_dzoms", "enemy_1221_dzomg", "enemy_1222_dpvt",
                "enemy_1420_lrmm", "enemy_1422_lrsldr", "enemy_1427_lrnazg",
            ],
        },
        "pre_image": "images/mech_21_toxic_cannon_pre.png",
        "live_image": "images/mech_21_toxic_cannon_live.png",
        "pre_rgb_mean": _rgb_mean(pre_png),
        "live_rgb_mean": _rgb_mean(live_png),
        "bundle_dir": str(bundle_path),
        "bundle_assets": bundle_manifest["total_assets"],
        "validation_warnings": [],
        "runtime": {
            "errors": cm.get("errors") or [],
            "realtime_shader_loaded": cm.get("realtime_shader_loaded"),
            "heightfield_uploaded": cm.get("heightfield_uploaded"),
            "qs_shadows": cm.get("qs_shadows"),
            "vertices": cm.get("vertices"),
        },
        "dual_toxic_cannon_30hz_telemetry": {
            "frame_live": st_live.get("frame"),
            "probe_pre": probe_pre,
            "probe_live": probe_live,
            "cannon_trace_tail": cannon_trace[-6:],
            "cannon_fx_detected": cannon_hit,
            "cannon_red_alert_triggered": cannon_alert,
            "both_controllers_present": (
                "trap_162_lrctrl=1" in probe_live and "trap_058_gunctrl=1" in probe_live
            ),
            "toxic_tiles_active": "toxic=0/" not in probe_live,
        },
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }
    meta_out.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"DONE Benchmark #21 ({meta['elapsed_seconds']}s): PRE={meta['pre_rgb_mean']} LIVE={meta['live_rgb_mean']} "
        f"errs={meta['runtime']['errors']} cannon_hit={cannon_hit}\n"
        f"  PRE:  {probe_pre}\n  LIVE: {probe_live}\n  CANNON: {cannon_trace[-4:]}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
