#!/usr/bin/env python3
"""Benchmark #28 — Zero-Donor Triple-Mechanic Mix: `act48side` Asenus Fountains × `act53side` Rabbit-Hole Burrows & `act54side` Relay Replace Tiles.

Demonstrates a sunlit Mediterranean marble sanctuary combining THREE verified PC 2.8.01 mechanisms
on a 100% zero-donor 12x8 arena (`campaign`/`camp_r_34` marble courtyard + mounted `act53side_08`
& `act54side_08` props):
  - Pure structured `CustomLevelBuilder(12, 8)` (zero `from_ascii`, zero donor backdrop)
  - **Wing A (`act48side` / `camp_r_34` 雅赛努斯喷泉)**:
    * Official `env_040_act48side` + `map_tags=["water"]` via `apply_theme_mechanics("campaign", level)`
    * 4 raised marble fountain basins (`tile_act48side`) topped with official `trap_279_pirene`
      (`hp_ratio=0.5`, matching `camp_r_34` verbatim!) + Minoan `act48side` enemies!
  - **Wing B (`act53side` 兔子洞 + `act54side` 交接替换)**:
    * Verbatim coordinate-grounded 3D rabbit-hole burrow shafts: `tile_rabbithole_in_1` (green-rimmed
      burrow entrance), `tile_rabbithole_out_1`, and `tile_rabbithole_out_2` (`act53side_08`)!
    * Official `act54side` instant-relay replaceable tiles: `tile_replace_road` (melee) &
      `tile_replace_wall` (highland ranged) (`act54side_08`)!
  - Live 30Hz combat deploys Hoshiguma & Myrtle on `tile_replace_road` and Eyjafjalla on
    `tile_replace_wall` defending the `trap_279_pirene` fountain basins as `act48side` Minoan
    warriors advance across the rabbit-hole burrows!

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_28_fountain_rabbit_relay.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_28_fountain_rabbit_relay.py --slot sw_b1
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
from arkbattle.session import list_warm_players, stop_warm_players  # noqa: E402
from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402
from custom_map_kit.render_custom_map import (  # noqa: E402
    DEFAULT_OPS,
    TMP_QA_ROOT,
    _mae,
    _png_is_valid,
    _rgb_mean,
)
from custom_map_kit.runtime_helpers import EMPTY_BATTLE_SCENE  # noqa: E402

V2_ROOT = ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview/custom_map_v2"
IMAGES_DIR = V2_ROOT / "images"
PRE_PNG = IMAGES_DIR / "mech_28_fountain_rabbit_relay_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_28_fountain_rabbit_relay_live.png"
META_PATH = V2_ROOT / "mech_28_meta.json"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports/custom_map_bundles/mech_28_fountain_rabbit_relay"

LUA_FOUNTAIN_RABBIT_TELEMETRY = r"""
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Map) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Tile) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Entity) end)
pcall(function() xlua.private_accessible(CS.Torappu.Battle.Unit) end)

local m = CS.Torappu.Battle.Map.instance
local fnt_tiles, r_in, r_out1, r_out2, rep_road, rep_wall = 0, 0, 0, 0, 0, 0
if m ~= nil then
    for r = 0, m.height - 1 do
        for c = 0, m.width - 1 do
            local t = m:GetTile(CS.Torappu.GridPosition(r, c))
            if t ~= nil then
                local tk = t.tileKey
                if tk == "tile_act48side" then fnt_tiles = fnt_tiles + 1
                elseif tk == "tile_rabbithole_in_1" then r_in = r_in + 1
                elseif tk == "tile_rabbithole_out_1" then r_out1 = r_out1 + 1
                elseif tk == "tile_rabbithole_out_2" then r_out2 = r_out2 + 1
                elseif tk == "tile_replace_road" then rep_road = rep_road + 1
                elseif tk == "tile_replace_wall" then rep_wall = rep_wall + 1
                end
            end
        end
    end
end

local pirene_cnt, ops_cnt, enemies_cnt = 0, 0, 0
local units = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Unit))
for i = 0, units.Length - 1 do
    local u = units[i]
    if u ~= nil and u.gameObject.activeInHierarchy then
        local cls = u:GetType().Name
        local tid = ""
        pcall(function() tid = tostring(u.data.templateKey or "") end)
        if tid == "" then pcall(function() tid = tostring(u.data.id or "") end) end
        if string.find(tid, "trap_279_pirene", 1, true) then pirene_cnt = pirene_cnt + 1 end
        if cls == "Character" then ops_cnt = ops_cnt + 1
        elseif cls == "Enemy" then enemies_cnt = enemies_cnt + 1 end
    end
end

local env48 = 0
local trs = CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.UnityEngine.Transform))
for i = 0, trs.Length - 1 do
    local nm = string.lower(trs[i].name)
    if string.find(nm, "act48side", 1, true) then
        env48 = env48 + 1
    end
end

return string.format(
    "FRR_TELEM|fnt=%d|rin=%d|rout1=%d|rout2=%d|rroad=%d|rwall=%d|pirene=%d|ops=%d|enemies=%d|env48=%d",
    fnt_tiles, r_in, r_out1, r_out2, rep_road, rep_wall, pirene_cnt, ops_cnt, enemies_cnt, env48
)
"""


def _parse_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            res[k] = int(v)
    return res


def build_fountain_rabbit_level() -> CustomLevelBuilder:
    """Build a structured 12x8 sunlit marble arena: West `act48side` Fountains × East Rabbit-Holes & Relay Tiles."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_28_fountain_rabbit_relay",
        bgm_event="bat_act48side_01",
        initial_cost=80,
        max_cost=99,
        life_points=10,
        character_limit=8,
        random_seed=404853,
    )

    # 1. Outer Mediterranean marble rim (row 0, row 7, col 0, col 11)
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")

    # 2. Inner raised stone plaza & twin combat lanes (rows 1..6, cols 1..10)
    #    Keep inner courtyard wide open (rows 2..5, cols 2..9) like camp_r_34_vanilla.png!
    level.fill_rect(1, 1, 6, 10, "tile_wall")
    level.fill_rect(2, 2, 5, 9, "tile_road")
    level.fill_rect(5, 1, 5, 10, "tile_road")
    level.fill_rect(2, 1, 2, 10, "tile_road")

    # --- WING A (Cols 2..5): `act48side` Asenus Marble Fountains (`tile_act48side` + `trap_279_pirene`) ---
    fountain_coords = [(4, 3), (4, 4), (3, 3), (3, 4)]
    for idx, (fr, fc) in enumerate(fountain_coords, start=1):
        level.set_functional_tile(fr, fc, "tile_act48side")
        level.add_trap(
            "trap_279_pirene",
            fr,
            fc,
            direction="UP",
            skill_index=0,
            alias=f"trap_279_pirene#{idx}",
            extra_bb=[{"key": "hp_ratio", "value": 0.5, "valueStr": None}],
        )

    # --- WING B (Cols 5..9): `act53side` 3D Rabbit-Hole Burrows + `act54side` Instant-Relay Tiles ---
    # 3D Recessed Rabbit-Hole Burrow Portals (matching `hist_rabbit_vanilla.png`!)
    level.set_functional_tile(5, 8, "tile_rabbithole_in_1")
    level.set_functional_tile(2, 8, "tile_rabbithole_in_1")
    level.set_functional_tile(5, 6, "tile_rabbithole_out_1")
    level.set_functional_tile(2, 6, "tile_rabbithole_out_2")

    # Official `act54side` Replaceable Relay Tiles (`tile_replace_road` MELEE & `tile_replace_wall` RANGED!)
    for r, c in [(5, 5), (5, 3), (2, 5), (2, 3)]:
        level.set_functional_tile(r, c, "tile_replace_road")
    for r, c in [(4, 7), (3, 7), (6, 6), (1, 6)]:
        level.set_functional_tile(r, c, "tile_replace_wall")

    # 3. Gates: East Red Spawns (5,10) & (2,10) -> West Blue Boxes (5,1) & (2,1)
    level.set_tile(5, 10, "tile_start")
    level.set_tile(2, 10, "tile_start")
    level.set_tile(5, 1, "tile_end")
    level.set_tile(2, 1, "tile_end")

    # 4. Auto-routes + authentic `act48side` (`camp_r_34`) Minoan enemies!
    level.auto_routes()
    level.add_spawn("enemy_10155_mntjsd", count=3, pre_delay=0.8, interval=1.8, route_index=0)
    level.add_spawn("enemy_10156_mncrer", count=2, pre_delay=2.0, interval=2.2, route_index=0)
    level.add_spawn("enemy_10158_mnzeno", count=2, pre_delay=3.4, interval=2.4, route_index=0)
    level.add_spawn("enemy_10155_mntjsd", count=3, pre_delay=0.8, interval=1.8, route_index=1)
    level.add_spawn("enemy_10157_mnggyl", count=2, pre_delay=2.0, interval=2.2, route_index=1)
    level.add_spawn("enemy_10159_mntrjn", count=2, pre_delay=3.4, interval=2.4, route_index=1)
    return level


def build_fountain_rabbit_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `campaign` (`camp_r_34`) Mediterranean marble courtyard + `act53side_08` & `act54side_08` props."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("campaign", mode="standalone", map_size=(w, h))
        .mount_theme_pack("act53side_08")
        .mount_theme_pack("act54side_08")
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.19, 0.22, 0.23])
        .set_albedo_gain(1.06)
        .apply_theme_mechanics("campaign", level)
        # Verbatim camp_r_34 S_outworld_pool266 carved mossy quatrefoil basins auto-installed by
        # enable_functional_tile_fallbacks(level) (`has_vanilla_effect` seats carved rim flush at
        # z=-0.396), paired with TropicalWater recessed 0.12u INSIDE the carved quatrefoil rims
        # (`surface_z=-0.28`) so the mossy marble rims rise dry & crisp around the turquoise pools!
        .add_water_region(
            3,
            3,
            4,
            4,
            water="campaign:MT_MinosGarden_poolwater",
            surface_z=-0.28,
            basin_depth=0.0,
            spine_intersect=False,
            name="asenus_fountain_pool",
        )
        .enable_functional_tile_fallbacks(level)
    )
    # Keep white Mediterranean marble balustrade cleanly on the outer courtyard rim (`arena_outer`)
    # so the inner marble courtyard, turquoise fountains & rabbit burrows stay 100% open & unobstructed!
    for trim in builder._cfg.get("edge_trims") or []:
        if isinstance(trim, dict) and trim.get("match") == "highland_outer":
            trim["match"] = "arena_outer"

    # West Wing (`campaign` / `camp_r_34` sunlit Minoan flowerbeds, greenery & courtyard lamps!)
    builder.place_prop("s_outworld_plant_02c2e2d69b", 7, 2, theme="campaign", scale=0.88, name="garden_plant_nw")
    builder.place_prop("s_outworld_plant_02c2e2d69b", 0, 2, theme="campaign", scale=0.88, name="garden_plant_sw")
    builder.place_prop("s_outworld_flowerbed_75d080bd19", 7, 4, theme="campaign", scale=0.88, name="flowerbed_n")
    builder.place_prop("s_outworld_flowerbed_75d080bd19", 0, 4, theme="campaign", scale=0.88, name="flowerbed_s")
    builder.place_prop("s_outworld_light_1a9955725a", 6, 2, theme="campaign", scale=0.85, name="courtyard_lamp_nw")
    builder.place_prop("s_outworld_light_1a9955725a", 1, 2, theme="campaign", scale=0.85, name="courtyard_lamp_sw")

    # East Wing (`act53side_08` timber burrow fences & `act54side_08` Laterano cathedral railings!)
    builder.place_prop("s_outworld_fence_13e2bb59a3", 7, 8, theme="act53side_08", scale=1.0, name="burrow_fence_ne")
    builder.place_prop("s_outworld_fence_cb967261cf", 0, 8, theme="act53side_08", scale=1.0, name="burrow_fence_se")
    builder.place_prop("s_outworld_langan_f04517d454", 7, 6, theme="act54side_08", scale=0.95, name="relay_rail_n")
    builder.place_prop("s_outworld_langan_7eebbd0473", 0, 6, theme="act54side_08", scale=0.95, name="relay_rail_s")

    # Crisp Mediterranean daylight lamps highlighting turquoise fountains (West) & green burrows (East)
    builder.add_lamp_at_tile(4, 3, color=[0.84, 0.98, 1.0], intensity=1.20, range_=5.2, height=2.2, kind="point", name="fountain_aqua")
    builder.add_lamp_at_tile(4, 7, color=[1.0, 0.94, 0.80], intensity=1.15, range_=5.2, height=2.2, kind="point", name="relay_warm")
    return builder


def _cleanup_slot(slot: str, slot_tmp_dir: Path, keep_warm: bool) -> None:
    if not keep_warm:
        for wp in list_warm_players():
            wkey = str(wp.get("key") or "")
            if (wkey == slot or wkey.startswith(f"{slot}-")) and wp.get("alive"):
                stop_warm_players(key=wkey)
        for p in (ARK_BATTLE_ROOT / "state" / "warm").glob(f"{slot}*.json"):
            p.unlink(missing_ok=True)
    if slot_tmp_dir.exists():
        shutil.rmtree(slot_tmp_dir, ignore_errors=True)


def _pick_free_display() -> str:
    for d in range(180, 240):
        if not Path(f"/tmp/.X{d}-lock").exists() and not Path(f"/tmp/.X11-unix/X{d}").exists():
            return f":{d}"
    return "auto"


def run_benchmark(
    *,
    slot: str = "sw_b1",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level = build_fountain_rabbit_level()
    builder = build_fountain_rabbit_map(level)

    lvl_warnings = level.validate()
    cfg_warnings = builder.validate(check_files=True)
    if lvl_warnings:
        raise AssertionError(f"Level warnings: {lvl_warnings}")
    if cfg_warnings:
        raise AssertionError(f"Builder warnings: {cfg_warnings}")

    if BUNDLE_DIR.exists():
        shutil.rmtree(BUNDLE_DIR)
    bundle_dir = builder.export_bundle(BUNDLE_DIR, custom_level=level)
    cfg_path = bundle_dir / "map_config.json"
    lvl_path = bundle_dir / "custom_level.json"
    bundle_warnings = CustomMapBuilder.from_config_file(cfg_path).validate(check_files=True)
    if bundle_warnings:
        raise AssertionError(f"Bundle warnings: {bundle_warnings}")

    print(
        f"[28 Fountain x Rabbit x Relay] Exported bundle -> {bundle_dir} "
        f"(fnt=4, rabbits=4, replace=8, warnings=0)",
        flush=True,
    )
    if dry_run:
        return {"dry_run": True, "bundle_dir": str(bundle_dir)}

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["asset_root"] = str(bundle_dir.resolve())
    lvl_doc = json.loads(lvl_path.read_text(encoding="utf-8"))

    safe_slot = str(slot).strip().replace("/", "_") or "sw_b1"
    slot_tmp_dir = TMP_QA_ROOT / safe_slot
    slot_tmp_dir.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {}
    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_28_fountain_rabbit_relay",
            custom_level=lvl_doc,
            scene_name=scene_name,
            operators=list(DEFAULT_OPS),
            headless=False,
            warm=True,
            warm_key=safe_slot,
            worker_slot=safe_slot,
            display=_pick_free_display(),
            trace=False,
        ) as sess:
            cam_note = "native_camera_auto"
            sess.step(frames=8, mode="realtime")
            time.sleep(0.25)

            resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
            cm = resp.get("custom_map") or {}
            if cm.get("errors"):
                raise AssertionError(f"C++ rebuild errors: {cm['errors']}")

            # Step 15 frames so marble fountains, rabbit burrows & relay pads settle cleanly on PRE
            sess.step(frames=15, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            if not _png_is_valid(PRE_PNG):
                raise RuntimeError(f"Invalid PNG: {PRE_PNG}")
            telem_pre = _parse_telem(str(sess.lua_eval(LUA_FOUNTAIN_RABBIT_TELEMETRY)))

            # Live 30Hz combat:
            # Deploy Hoshiguma & Myrtle onto `tile_replace_road` + Eyjafjalla onto `tile_replace_wall`!
            sess.set_cost(99)
            dep_hoshi = sess.deploy("char_136_hsguma", 5, 3, direction="right", commit=True)
            dep_myrtle = sess.deploy("char_151_myrtle", 2, 3, direction="right", commit=True)
            dep_amgoat = sess.deploy("char_180_amgoat", 4, 7, direction="right", commit=True)

            # Step 210 frames (~7.0s) so Minoan enemies advance past the rabbit-hole burrows into combat!
            step_res = sess.step(frames=210, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            if not _png_is_valid(LIVE_PNG):
                raise RuntimeError(f"Invalid PNG: {LIVE_PNG}")

            telem_live = _parse_telem(str(sess.lua_eval(LUA_FOUNTAIN_RABBIT_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            meta = {
                "benchmark_id": "mech_28_fountain_rabbit_relay",
                "title": "基准 ㉘ · 雅赛努斯喷泉 × 兔子洞地脉与交接替换三机制混搭 (act48side × act53side/act54side)",
                "subtitle": "西翼 act48side 雅赛努斯喷泉水池 + 东翼 act53side 3D兔子洞入口/出口 + act54side 交接替换地格实机混搭",
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "campaign",
                "mechanics_themes": ["campaign", "act53side_08", "act54side_08"],
                "images": {
                    "pre": "images/mech_28_fountain_rabbit_relay_pre.png",
                    "live": "images/mech_28_fountain_rabbit_relay_live.png",
                },
                "rgb_mean": {
                    "pre": _rgb_mean(PRE_PNG),
                    "live": _rgb_mean(LIVE_PNG),
                },
                "mae_pre_vs_live": mae_pre_live,
                "camera_note": cam_note,
                "runtime": {
                    "realtime_shader_loaded": cm.get("realtime_shader_loaded"),
                    "heightfield_uploaded": cm.get("heightfield_uploaded"),
                    "qs_shadows": cm.get("qs_shadows"),
                    "errors": cm.get("errors") or [],
                },
                "dual_telemetry": {
                    "pre": telem_pre,
                    "live": telem_live,
                    "deployments": {
                        "char_136_hsguma": {"pos": [5, 3], "tile": "tile_replace_road", "ok": bool(dep_hoshi.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 3], "tile": "tile_replace_road", "ok": bool(dep_myrtle.get("ok", True))},
                        "char_180_amgoat": {"pos": [4, 7], "tile": "tile_replace_wall", "ok": bool(dep_amgoat.get("ok", True))},
                    },
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "snippet": (
                    'builder = CustomMapBuilder.from_theme_pack("campaign", mode="standalone", map_size=(12, 8)).mount_theme_pack("act53side_08").mount_theme_pack("act54side_08")\n'
                    'builder.apply_theme_mechanics("campaign", level).enable_functional_tile_fallbacks(level)\n'
                    'level.set_functional_tile(4, 3, "tile_act48side").add_trap("trap_279_pirene", 4, 3, extra_bb={"hp_ratio": 0.5})\n'
                    'level.set_functional_tile(5, 8, "tile_rabbithole_in_1").set_functional_tile(5, 6, "tile_rabbithole_out_1").set_functional_tile(5, 3, "tile_replace_road")'
                ),
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(
                f"DONE [28 Fountain x Rabbit x Relay] ({meta['elapsed_seconds']}s): "
                f"fnt={telem_pre.get('fnt')} pirene={telem_pre.get('pirene')} "
                f"rabbits={telem_pre.get('rin')}/{telem_pre.get('rout1')}/{telem_pre.get('rout2')} "
                f"replace={telem_pre.get('rroad')}+{telem_pre.get('rwall')} env48={telem_live.get('env48')} "
                f"kills={meta['dual_telemetry']['kill_count']} mae={mae_pre_live} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        _cleanup_slot(safe_slot, slot_tmp_dir, keep_warm)
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark #28: act48side Fountains x act53side Rabbit-Holes & act54side Relay")
    parser.add_argument("--slot", default="sw_b1", help="Warm worker slot name")
    parser.add_argument("--keep-warm", action="store_true", help="Keep warm slot alive after run")
    parser.add_argument("--dry-run", action="store_true", help="Build & validate bundle only")
    args = parser.parse_args(argv)
    run_benchmark(slot=args.slot, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
