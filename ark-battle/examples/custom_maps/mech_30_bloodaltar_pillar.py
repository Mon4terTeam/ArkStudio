#!/usr/bin/env python3
"""Benchmark #30 — Dual-Mechanic Zero-Donor Mix: `main_13` Blood Altar & Bomb Payload × `main_09` Collapsible Pillars & Blasting.

Demonstrates TWO classic mainline Arknights mechanisms running side-by-side on a 100% zero-donor
12x8 arena (`main_13` dark Sarkaz bone-steel citadel visuals):
  - **West Wing (`main_13` 恶兆湍流 · 唤血祭坛 / 沥血王座 / 炸弹载荷点)**:
      * `map_tags=["main_13"]`
      * `trap_125_bonore` (唤血祭坛 — auto blood bolts + `bonore_dfello` branch / `enemy_1367_dseed`)
      * `trap_127_bldore` (沥血王座 — auto crimson shockwave + `bldore_dfello` branch)
      * `trap_126_outset` (炸弹载荷点 — launches `enemy_1370_bmbcar2` along `"bmbcar"` branch straight at the Blood Altar!)
      * Live Chapter 13 Sarkaz enemies (`enemy_1363_spnshd`, `enemy_1360_dfello`, `enemy_1361_dthrow`, `enemy_1220_dzoms`)
  - **East Wing (`main_09` 风暴瞭望 · 破碎支柱坍塌与爆破)**:
      * 3 pre-placed `trap_043_dupilr` (破碎支柱 — tall cracked stone monoliths that collapse into `trap_044_duruin` rubble roadblocks!)
      * Deployable `trap_045_dublst` (爆破装置, `initial_cnt=3`) — deployed live facing a pillar to detonate and topple it onto marching Dublinn enemies!
      * Live Chapter 9 Dublinn enemies (`enemy_1166_dusbr`, `enemy_1169_duphlx`, `enemy_1170_dushld`, `enemy_1172_dugago`)

Usage:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_30_bloodaltar_pillar.py --dry-run
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/mech_30_bloodaltar_pillar.py --slot sw_b3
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

V2_DIR = ARK_BATTLE_ROOT / "exports" / "video_preview" / "custom_map_preview" / "custom_map_v2"
IMAGES_DIR = V2_DIR / "images"
BUNDLE_DIR = ARK_BATTLE_ROOT / "exports" / "custom_map_bundles" / "mech_30_bloodaltar_pillar"
PRE_PNG = IMAGES_DIR / "mech_30_bloodaltar_pillar_pre.png"
LIVE_PNG = IMAGES_DIR / "mech_30_bloodaltar_pillar_live.png"
META_PATH = V2_DIR / "mech_30_meta.json"

LUA_BLOOD_PILLAR_TELEMETRY = r"""
local bonore, bldore, outset, pillars, ruins, blasts = 0, 0, 0, 0, 0, 0
local ok_tr, traps = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
end)
if ok_tr and traps then
  for i = 0, traps.Length - 1 do
    local tr = traps[i]
    if tr and tr.data then
      local k = tostring(tr.data.id or "")
      local alive = true
      pcall(function() alive = tr.isAlive end)
      if alive then
        if k == "trap_125_bonore" then bonore = bonore + 1
        elseif k == "trap_127_bldore" then bldore = bldore + 1
        elseif k == "trap_126_outset" then outset = outset + 1
        elseif k == "trap_043_dupilr" then pillars = pillars + 1
        elseif k == "trap_044_duruin" then ruins = ruins + 1
        elseif k == "trap_045_dublst" then blasts = blasts + 1
        end
      end
    end
  end
end

local bmbcars, dseeds, gargoyles = 0, 0, 0
local ok_en, enemies = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Enemy))
end)
if ok_en and enemies then
  for i = 0, enemies.Length - 1 do
    local e = enemies[i]
    if e then
      local k = ""
      pcall(function() k = tostring(e.id or "") end)
      if k == "" then pcall(function() k = tostring(e.data.key or "") end) end
      if k == "enemy_1370_bmbcar2" or k == "enemy_1369_bmbcar1" then bmbcars = bmbcars + 1
      elseif k == "enemy_1367_dseed" then dseeds = dseeds + 1
      elseif k == "enemy_1172_dugago" then gargoyles = gargoyles + 1
      end
    end
  end
end

return string.format(
  "BP30|bonore=%d|bldore=%d|outset=%d|pillars=%d|ruins=%d|blasts=%d|bmbcars=%d|dseeds=%d|gargoyles=%d",
  bonore, bldore, outset, pillars, ruins, blasts, bmbcars, dseeds, gargoyles
)
"""

LUA_TRIGGER_OUTSET = r"""
local ok_tr, traps = pcall(function()
  return CS.UnityEngine.Object.FindObjectsOfType(typeof(CS.Torappu.Battle.Trap))
end)
if not ok_tr or not traps then return "NO_TRAPS" end
for i = 0, traps.Length - 1 do
  local tr = traps[i]
  if tr and tr.data and tostring(tr.data.id) == "trap_126_outset" then
    local sp_v = -1
    pcall(function() sp_v = tr.sp:AsFloat() end)
    return string.format("OUTSET_FOUND|sp=%.1f", sp_v)
  end
end
return "NO_OUTSET"
"""


def _parse_bp_telem(raw: str) -> dict[str, Any]:
    res: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        try:
            res[k] = int(v)
        except ValueError:
            res[k] = v
    return res


def build_bloodaltar_pillar_level() -> CustomLevelBuilder:
    """Build a 12x8 Zero-Donor Sarkaz Blood Citadel & Dublinn Pillar Ruin Arena."""
    level = CustomLevelBuilder(
        12,
        8,
        level_id="Custom/mech_30_bloodaltar_pillar",
        bgm_event="bat_m13_01",
        initial_cost=85,
        max_cost=99,
        life_points=10,
        character_limit=9,
        random_seed=301309,
    )

    # 1. Outer forbidden perimeter & raised Gothic steel highland
    level.fill_rect(0, 0, 7, 11, "tile_forbidden")
    level.fill_rect(1, 1, 6, 10, "tile_wall")

    # 2. Symmetric dual-lane battlefield (Row 5 North Avenue + Row 2 South Avenue + cross connectors)
    level.fill_rect(5, 1, 5, 10, "tile_road")
    level.fill_rect(2, 1, 2, 10, "tile_road")
    level.fill_rect(2, 2, 5, 2, "tile_road")
    level.fill_rect(2, 5, 5, 5, "tile_road")
    level.fill_rect(2, 9, 5, 9, "tile_road")
    level.fill_rect(3, 6, 4, 8, "tile_road")  # Open East courtyard so toppled pillars re-route enemies!
    level.fill_rect(1, 6, 2, 6, "tile_road")  # Throat to Blue Box (1,6)

    # 3. Red Spawn Gates & Shared Blue Objective:
    #    - West Red Gate (5,0): Chapter 13 Sarkaz vanguard marching past the Blood Altar & Throne
    #    - East Red Gate (5,11): Chapter 9 Dublinn Phalanx & Gargoyles marching past Collapsible Pillars
    #    - South-Center Blue Box (1,6)
    level.set_tile(5, 0, "tile_start")
    level.set_tile(5, 11, "tile_start")
    level.set_tile(1, 6, "tile_end")

    # 4. West Wing Traps (`main_13` Blood Altar, Blood Throne & Bomb Payload Launcher):
    #    - `trap_125_bonore` (唤血祭坛) on highland pedestal (4,3)
    #    - `trap_127_bldore` (沥血王座) on highland pedestal (3,3)
    #    - `trap_126_outset` (炸弹载荷点) at (2,5) launching `enemy_1370_bmbcar2` straight to (5,3)!
    level.add_trap("trap_125_bonore", 4, 3, direction="right", alias="blood_altar_nw")
    level.add_trap("trap_127_bldore", 3, 3, direction="right", alias="blood_throne_sw")
    level.add_trap(
        "trap_126_outset",
        2,
        5,
        direction="up",
        alias="bomb_outset_center",
        extra_bb=[
            {"key": "branch_id", "value": 0.0, "valueStr": "bmbcar"},
            {"key": "cost", "value": 10.0, "valueStr": None},
        ],
    )

    # 5. East Wing Traps (`main_09` Collapsible Stone Pillars & Blasting Devices):
    #    - 3 towering `trap_043_dupilr` monoliths facing DOWN/LEFT onto the Dublinn approach roads
    #    - Deploy `trap_045_dublst` at (5,7) facing RIGHT -> blasts `trap_043_dupilr@(5,8)` into `trap_044_duruin`!
    level.add_trap("trap_043_dupilr", 5, 8, direction="right", alias="pillar_ne")
    level.add_trap("trap_043_dupilr", 3, 8, direction="right", alias="pillar_mid")
    level.add_trap("trap_043_dupilr", 2, 8, direction="right", alias="pillar_se")
    level.add_token_card("trap_045_dublst", initial_cnt=3)

    # 6. Auto-routes (Route 0 West -> Blue, Route 1 East -> Blue) + dedicated Bomb Payload route (Route 2)
    level.auto_routes()
    bmb_route = level.add_route(
        (2, 5),
        (5, 2),
        checkpoints=[(2, 5), (5, 5), (5, 3), (5, 2)],
        auto_bfs=False,
    )
    altar_route = level.add_route(
        (5, 3),
        (1, 6),
        checkpoints=[(5, 3), (5, 5), (2, 5), (2, 6), (1, 6)],
        auto_bfs=False,
    )

    # 7. Register authentic `main_13` branches & enemyDbRefs
    level.add_enemy_ref("enemy_1367_dseed")
    level.add_enemy_ref("enemy_1369_bmbcar1")
    level.add_branch(
        "bmbcar",
        [{"preDelay": 0.0, "actions": [{"actionType": 0, "key": "enemy_1370_bmbcar2", "routeIndex": bmb_route, "count": 1}]}],
    )
    level.add_branch(
        "bonore_dfello",
        [{"preDelay": 0.0, "actions": [{"actionType": 0, "key": "enemy_1360_dfello", "routeIndex": altar_route, "count": 1}]}],
    )
    level.add_branch(
        "bldore_dfello",
        [{"preDelay": 0.0, "actions": [{"actionType": 0, "key": "enemy_1360_dfello", "routeIndex": altar_route, "count": 1}]}],
    )

    # 8. Spawn Chapter 13 Sarkaz (Route 0) & Chapter 9 Dublinn (Route 1) waves starting at t=35s so
    #    `trap_126_outset` naturally charges to 40/40 SP with zero SP cheats right as the clash peaks!
    level.add_spawn("enemy_1363_spnshd", count=2, pre_delay=35.0, interval=2.8, route_index=0)
    level.add_spawn("enemy_1360_dfello", count=3, pre_delay=35.8, interval=2.0, route_index=0)
    level.add_spawn("enemy_1361_dthrow", count=2, pre_delay=36.8, interval=2.4, route_index=0)
    level.add_spawn("enemy_1220_dzoms", count=2, pre_delay=38.0, interval=2.6, route_index=0)

    level.add_spawn("enemy_1172_dugago", count=2, pre_delay=35.2, interval=3.2, route_index=1)
    level.add_spawn("enemy_1169_duphlx", count=3, pre_delay=35.8, interval=1.9, route_index=1)
    level.add_spawn("enemy_1170_dushld", count=2, pre_delay=37.0, interval=2.4, route_index=1)
    level.add_spawn("enemy_1166_dusbr", count=3, pre_delay=36.3, interval=2.0, route_index=1)
    return level


def build_bloodaltar_pillar_map(level: CustomLevelBuilder) -> CustomMapBuilder:
    """Zero-donor `main_13` dark Sarkaz bone-steel visuals + `main_13` × `main_09` mechanics."""
    w, h = level.size
    builder = (
        CustomMapBuilder.from_theme_pack("main_13", mode="standalone", map_size=(w, h))
        .set_preserve_backdrop(False, preserve_animated_props=False)
        .set_void_policy("explicit")
        .set_backdrop_color([0.07, 0.08, 0.11])
        .set_albedo_gain(1.20)
        .apply_theme_mechanics("main_13", level)
        .apply_theme_mechanics("main_09", level)
        .enable_functional_tile_fallbacks(level)
    )
    return builder


def run_benchmark(
    *,
    slot: str = "sw_b3",
    display: str = "auto",
    keep_warm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    level = build_bloodaltar_pillar_level()
    builder = build_bloodaltar_pillar_map(level)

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
    bw = CustomMapBuilder.from_config_file(cfg_path).validate(check_files=True)
    if bw:
        raise AssertionError(f"Bundle validation failed: {bw}")

    print(
        f"[#30 BloodAltar x Pillar] Exported bundle -> {bundle_dir} "
        f"(tags={level.to_level_dict()['mapData']['tags']}, branches={sorted((level.to_level_dict().get('branches') or {}).keys())}, warnings=0)",
        flush=True,
    )
    if dry_run:
        return {"dry_run": True, "bundle_dir": str(bundle_dir)}

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["asset_root"] = str(bundle_dir.resolve())
    lvl_doc = json.loads(lvl_path.read_text(encoding="utf-8"))

    safe_slot = str(slot).strip().replace("/", "_") or "sw_b3"
    slot_tmp_dir = TMP_QA_ROOT / safe_slot
    slot_tmp_dir.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {}
    try:
        scene_name = EMPTY_BATTLE_SCENE
        with BattleSession.start(
            stage="custom_mech_30_bloodaltar_pillar",
            custom_level=lvl_doc,
            scene_name=scene_name,
            operators=list(DEFAULT_OPS),
            headless=False,
            warm=bool(keep_warm),
            warm_key=safe_slot,
            worker_slot=safe_slot,
            display=display,
            trace=False,
        ) as sess:
            cam_note = "native_camera_auto"
            sess.step(frames=6, mode="realtime")
            time.sleep(0.25)

            resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
            cm = resp.get("custom_map") or {}
            if cm.get("errors"):
                raise AssertionError(f"C++ rebuild errors: {cm['errors']}")

            # Step 24 frames (0.8s) -> PRE shows glowing Blood Altar, Blood Throne, Bomb Outset, and 3 standing Pillars!
            sess.step(frames=24, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(PRE_PNG)
            assert _png_is_valid(PRE_PNG), f"Invalid PRE screenshot: {PRE_PNG}"
            pre_rgb = _rgb_mean(PRE_PNG)
            pre_telem = _parse_bp_telem(str(sess.lua_eval(LUA_BLOOD_PILLAR_TELEMETRY)))
            st_pre = sess.state()

            # Fast-forward 1050 frames (35.0s at 30Hz fast mode -> ~0.2s wall time) so trap_126_outset
            # charges naturally toward 40/40 SP right as the Sarkaz & Dublinn waves emerge!
            sess.step(frames=1050, mode="fast", include_trace=False)

            # Deploy operators in center holding both lanes
            d_eyja = sess.deploy("char_180_amgoat", 4, 4, direction="left", commit=True)
            d_hosh = sess.deploy("char_136_hsguma", 5, 5, direction="right", commit=True)
            d_myrt = sess.deploy("char_151_myrtle", 2, 6, direction="right", commit=True)

            # Step 156 frames (5.2s) in realtime so Dublinn Gargoyle/Phalanx reach the Pillars,
            # Blood Throne fires crimson rings, and trap_126_outset hits 40/40 SP naturally!
            step_res: dict[str, Any] = {}
            for _ in range(6):
                step_res = sess.step(frames=26, mode="realtime", include_trace=False)

            # Trigger `trap_126_outset` via official PlayerOp_TrigSkill to launch `enemy_1370_bmbcar2`!
            outset_probe = str(sess.lua_eval(LUA_TRIGGER_OUTSET))
            try:
                sk_o = sess.skill("trap_126_outset", commit=True)
                outset_res = f"{outset_probe}|sess_skill={sk_o.get('ok', True)}"
            except Exception as exc:
                outset_res = f"{outset_probe}|sess_err={exc}"
            print(f"  [outset] trigger -> {outset_res}", flush=True)

            # Deploy `trap_045_dublst` (爆破装置) right next to `trap_043_dupilr@(5,8)` facing RIGHT
            # -> instant explosion collapsing the stone pillar into `trap_044_duruin` rubble on top of Dublinn Gargoyle!
            dep_blasts: list[dict[str, Any]] = []
            for target_cell in [(5, 7)]:
                try:
                    bt_d = sess.buildable_tiles("trap_045_dublst").get("tiles") or []
                    bt_dset = {(int(t["row"]), int(t["col"])) for t in bt_d}
                    if target_cell in bt_dset:
                        rb = sess.deploy("trap_045_dublst", target_cell[0], target_cell[1], direction="right", commit=True)
                        dep_blasts.append({"pos": list(target_cell), "dir": "right", "ok": bool(rb.get("ok", True))})
                    else:
                        dep_blasts.append({"pos": list(target_cell), "ok": False, "buildable_cnt": len(bt_dset)})
                except Exception as exc:
                    dep_blasts.append({"pos": list(target_cell), "ok": False, "error": str(exc)})
            print(f"  [deploy] eyja={d_eyja.get('ok')} hosh={d_hosh.get('ok')} myrtle={d_myrt.get('ok')} blasts={dep_blasts}", flush=True)

            # Step 45 frames (1.5s) so the newly launched Anti-Witchcraft Bomb Payload (`enemy_1370_bmbcar2`)
            # is caught mid-roll across the central lane right as the blasted pillar collapses in smoke & rubble!
            for _ in range(3):
                step_res = sess.step(frames=15, mode="realtime", include_trace=False)
            time.sleep(0.35)
            sess.screenshot(LIVE_PNG)
            assert _png_is_valid(LIVE_PNG), f"Invalid LIVE screenshot: {LIVE_PNG}"
            live_rgb = _rgb_mean(LIVE_PNG)
            mae_pre_live = _mae(PRE_PNG, LIVE_PNG)
            live_telem = _parse_bp_telem(str(sess.lua_eval(LUA_BLOOD_PILLAR_TELEMETRY)))
            st_live = step_res.get("state") or sess.state()

            meta = {
                "benchmark_id": "mech_30_bloodaltar_pillar",
                "title": "基准 ㉚ · 恶兆湍流唤血祭坛/载荷炸弹 × 风暴瞭望破碎支柱爆破双机制混搭 (main_13 × main_09 · Tier 0)",
                "subtitle": "零宿主 12×8 萨卡兹骨钢要塞双机制实战（唤血祭坛/沥血王座/反巫术变位炸弹 × 破碎支柱坍塌废墟/爆破装置）",
                "tier": 0,
                "grid_size": [level.width, level.height],
                "scene_name": EMPTY_BATTLE_SCENE,
                "visual_theme": "main_13",
                "mechanics_themes": ["main_13", "main_09"],
                "env_systems": [],
                "images": {
                    "pre": f"images/{PRE_PNG.name}",
                    "live": f"images/{LIVE_PNG.name}",
                },
                "rgb_mean": {
                    "pre": [round(x, 1) for x in pre_rgb],
                    "live": [round(x, 1) for x in live_rgb],
                },
                "mae_pre_vs_live": round(mae_pre_live, 2),
                "camera_note": cam_note,
                "bundle_dir": str(bundle_dir.relative_to(REPO_ROOT)),
                "validation_warnings": [],
                "runtime": {
                    "realtime_shader_loaded": cm.get("realtime_shader_loaded"),
                    "heightfield_uploaded": cm.get("heightfield_uploaded"),
                    "qs_shadows": cm.get("qs_shadows"),
                    "errors": cm.get("errors") or [],
                },
                "blood_pillar_telemetry": {
                    "pre": pre_telem,
                    "live": live_telem,
                    "outset_launch": outset_res,
                    "deployments": {
                        "char_180_amgoat": {"pos": [4, 4], "ok": bool(d_eyja.get("ok", True))},
                        "char_136_hsguma": {"pos": [5, 5], "ok": bool(d_hosh.get("ok", True))},
                        "char_151_myrtle": {"pos": [2, 6], "ok": bool(d_myrt.get("ok", True))},
                        "trap_045_dublst": dep_blasts,
                    },
                    "pre_frame": int(st_pre.get("frame") or 0),
                    "end_frame": int(st_live.get("frame") or 0),
                    "characters_count": len(st_live.get("characters") or []),
                    "enemies_count": len(st_live.get("enemies") or []),
                    "kill_count": int(st_live.get("kill_count") or 0),
                },
                "elapsed_seconds": round(time.monotonic() - t0, 2),
            }
            META_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(
                f"DONE [#30 BloodAltar x Pillar] ({meta['elapsed_seconds']}s): "
                f"bonore={live_telem.get('bonore')} bldore={live_telem.get('bldore')} outset={outset_res} bmbcars={live_telem.get('bmbcars')} dseeds={live_telem.get('dseeds')} | "
                f"pillars={pre_telem.get('pillars')}->{live_telem.get('pillars')} ruins={pre_telem.get('ruins')}->{live_telem.get('ruins')} | "
                f"enemies={meta['blood_pillar_telemetry']['enemies_count']} kills={meta['blood_pillar_telemetry']['kill_count']} "
                f"mae={meta['mae_pre_vs_live']} errs={meta['runtime']['errors']}",
                flush=True,
            )
    finally:
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark #30: Zero-Donor main_13 Blood Altar x main_09 Collapsible Pillars")
    ap.add_argument("--slot", default="sw_b3", help="Warm slot name (default: sw_b3)")
    ap.add_argument("--display", default="auto", help="Xvfb display (default: auto)")
    ap.add_argument("--keep-warm", action="store_true", help="Keep warm Unity player alive after run")
    ap.add_argument("--dry-run", action="store_true", help="Validate & export portable bundle without Unity")
    args = ap.parse_args()
    run_benchmark(slot=args.slot, display=args.display, keep_warm=args.keep_warm, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
