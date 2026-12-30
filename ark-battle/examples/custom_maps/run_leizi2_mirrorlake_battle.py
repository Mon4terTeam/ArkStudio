#!/usr/bin/env python3
"""Reusable stage runner & deterministic 30Hz headless verification harness for:
  **Boss「司霆惊蛰」(`enemy_boss_leizi2`) + 28×8「赤镜水榭 × 怀黍离真水导电」双幕关卡 + 9 人全明星阵容**

Usage:
  # Run full end-to-end headless 30Hz verification (single slot w1):
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/run_leizi2_mirrorlake_battle.py --slot w1

  # Run full verification + w1 fast vs w2 realtime determinism check:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/run_leizi2_mirrorlake_battle.py --verify-determinism
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))
sys.path.insert(0, str(ARK_BATTLE_ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from arkbattle import BattleSession  # noqa: E402
from arkbattle.session import DevChannelError  # noqa: E402
from custom_map_kit.runtime_helpers import EMPTY_BATTLE_SCENE  # noqa: E402
from build_boss_leizi2_stage import (  # noqa: E402
    MANIFEST_OUT_PATH,
    OFFICIAL_7_OPERATORS,
    SHOWCASE_PACK_IDS,
    SQUAD_9_OPERATOR_IDS,
    build_boss_leizi2_manifest,
    compile_leizi2_stage_level_and_map,
)

TMP_OUT_DIR = (ARK_BATTLE_ROOT / "state" / "tmp_qa" / "boss_leizi2_battle").resolve()

LUA_STAGE_PROBE = r"""
local cam = CS.UnityEngine.Camera.main
local cx, cy, cz = 0, 0, 0
if cam then
    local cp = cam.transform.position
    cx, cy, cz = cp.x, cp.y, cp.z
end
local m = CS.Torappu.Battle.Map.instance
local wb, eb = "?", "?"
if m then
    local tw = m:GetTile(4, 7)
    local te = m:GetTile(3, 20)
    if tw then wb = tostring(tw.buildableType) end
    if te then eb = tostring(te.buildableType) end
end
return string.format("STAGE|cam=(%.2f,%.2f,%.2f)|wb=%s|eb=%s", cx, cy, cz, wb, eb)
"""


def _parse_stage_probe(raw: str) -> dict[str, Any]:
    out: dict[str, Any] = {"raw": raw}
    for part in str(raw).split("|")[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k == "cam":
            nums = v.strip("()").split(",")
            out["cam_x"] = float(nums[0])
            out["cam_y"] = float(nums[1])
            out["cam_z"] = float(nums[2])
        else:
            out[k] = v
    return out


def _extract_respawn_map(state: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for bucket in ("hand", "cards", "deck"):
        items = state.get(bucket)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            cid = item.get("char_id") or item.get("id")
            if cid and "respawn_remaining" in item:
                out[str(cid)] = round(float(item["respawn_remaining"]), 2)
    return out


def _find_enemy(state: dict[str, Any], enemy_id: str) -> dict[str, Any] | None:
    for e in state.get("enemies") or []:
        if e.get("id") == enemy_id:
            return e
    return None


def _deploy_if_ready(
    sess: BattleSession,
    char_id: str,
    row: int,
    col: int,
    direction: str,
    log: list[str],
    *,
    fallbacks: tuple[tuple[int, int, str], ...] = (),
) -> bool:
    st = sess.state()
    for ch in st.get("characters") or []:
        if ch.get("id") == char_id:
            return True
    hand = {c.get("char_id"): c for c in (st.get("hand") or [])}
    card = hand.get(char_id)
    if not card or not card.get("ready_to_spawn"):
        return False
    candidates = ((row, col, direction),) + tuple(fallbacks)
    for tr, tc, td in candidates:
        try:
            res = sess.deploy(char_id, tr, tc, td)
        except DevChannelError as exc:
            if "tile_not_buildable" in str(exc) or "not_buildable" in str(exc):
                continue
            raise
        ok = bool(res.get("ok", True)) if isinstance(res, dict) else True
        if ok:
            log.append(f"f{st.get('frame')}: deploy {char_id} @ ({tr},{tc}) dir={td}")
            return True
    return False


def _cast_skill_if_ready(
    sess: BattleSession,
    char_id: str,
    log: list[str],
    *,
    boost_sp: bool = False,
    step_mode: str = "fast",
) -> bool:
    st = sess.state()
    deployed = {c.get("id"): c for c in (st.get("characters") or [])}
    if char_id not in deployed:
        return False
    ch = deployed[char_id]
    if ch.get("skill_active") or ch.get("in_skill") or ch.get("is_in_skill"):
        return False
    # Suspendable/toggle skills (e.g. `char_custom_ember_cantor` S3 `CastSkillWithSuspendable`, `switch_to_state=False`)
    # stay `in_skill=False` while `skill_ready=True` (for manual early close!) — check `unit_detail` so we NEVER toggle OFF!
    if char_id == "char_custom_ember_cantor":
        try:
            ud = sess.unit_detail(int(ch["instance_uid"]))
            sk = ud.get("skill") or {}
            if sk.get("is_affecting") or sk.get("in_skill") or float(sk.get("remaining_time") or 0.0) > 0.05:
                return False
        except Exception:
            pass
    if boost_sp:
        try:
            sess.set_sp(char_id, None)
            sess.step(frames=2, mode=step_mode, include_trace=False)
        except Exception:
            pass
    try:
        res = sess.skill(char_id)
        if isinstance(res, dict) and res.get("ok", False):
            log.append(f"f{sess.state().get('frame')}: skill {char_id}")
            return True
    except Exception:
        pass
    return False


def run_full_battle(
    *,
    worker_slot: str = "w1",
    step_mode: str = "fast",
    seed: int = 20261226,
    max_frames: int = 8400,
    rebuild_manifest: bool = True,
    verbose: bool = True,
) -> dict[str, Any]:
    """Run the complete P1 West -> 20s Revive & Camera Pan -> P2 East 9-Operator Boss Battle."""
    t0 = time.monotonic()
    if rebuild_manifest or not MANIFEST_OUT_PATH.exists():
        build_boss_leizi2_manifest(validate_ts=True)

    map_cfg, lvl_doc = compile_leizi2_stage_level_and_map(
        inject_boss_wave=True,
        boss_pre_delay=1.0,
        initial_cost=80,
        max_life_point=30,
    )
    scene_name = EMPTY_BATTLE_SCENE

    action_log: list[str] = []
    deployed_seen: set[str] = set()
    skills_cast: set[str] = set()
    east_enemies_seen: set[str] = set()
    west_enemies_seen: set[str] = set()
    checkpoints: dict[str, Any] = {}

    def _record_units(st: dict[str, Any]) -> None:
        for ch in st.get("characters") or []:
            cid = ch.get("id")
            if cid and str(cid).startswith("char_"):
                deployed_seen.add(str(cid))
        for en in st.get("enemies") or []:
            eid = str(en.get("id") or "")
            gp = en.get("grid_pos") or {}
            col = int(gp.get("col", -1))
            if col >= 17:
                east_enemies_seen.add(eid)
            elif col >= 0:
                west_enemies_seen.add(eid)

    battle_ended = False

    def _step(sess: BattleSession, frames: int) -> dict[str, Any]:
        nonlocal battle_ended
        if not battle_ended:
            try:
                sess.step(frames=frames, mode=step_mode, include_trace=False)
            except DevChannelError as exc:
                if "battle_not_playing" in str(exc):
                    battle_ended = True
                    checkpoints["battle_ended_exc"] = str(exc)
                else:
                    raise
        st = sess.state()
        _record_units(st)
        return st

    with BattleSession.start(
        stage="custom_leizi2_mirrorlake_boss",
        custom_level=lvl_doc,
        custom_map=map_cfg,
        custom_manifest_path=MANIFEST_OUT_PATH,
        pack_ids=list(SHOWCASE_PACK_IDS),
        scene_name=scene_name,
        operators=OFFICIAL_7_OPERATORS,
        seed=seed,
        headless=True,
        pause_on_start=True,
        worker_slot=worker_slot,
        trace=False,
    ) as sess:
        # Let frame-0 custom_map + battle_start director settle cleanly
        st = _step(sess, 12)
        checkpoints["p1_init_probe"] = _parse_stage_probe(str(sess.lua_eval(LUA_STAGE_PROBE)))
        sess.set_cost(99)

        # =====================================================================
        # ACT 1 — PHASE 1 WEST ARENA (`30x9` Asymmetric Mirror Courtyard):
        #   - Boss P1 enters from North Pavilion S_BOSS=(7,4) -> (6,4) -> (6,5) [5s pause].
        #   - Open ONLY with ops > 3.0 tiles from (7,4)/(6,4) so Boss P1 walks cleanly onto (6,5)
        #     instead of stopping on unbuildable (6,4)!
        #   - The moment Boss P1 arrives at col >= 5 ((6,5)), deploy Nightingale @(5,4) FIRST and
        #     Morphs @(5,6) SECOND (last-deployed!) -> Boss P1 locks onto (5,6) and chains diagonally
        #     (5,6) Morphs -> (4,7) SilverAsh -> (3,6) Kristen (3 hits, 2 diagonal hops, 0 backtrack!).
        #   - After >= 2 3-hop chains + >= 1 Passive「正霆」(150% vs Disorder break), drop Talulah
        #     @(6,5) right onto Boss P1 -> resets 「通雷」 & takes exact native 200% Physical Skill_3_Loop!
        # =====================================================================
        west_open_deploys = [
            ("char_1045_svash2", 4, 7, "left"),          # Grand Courtyard anchor (dist > 3.0 from (6,4), diagonal to (5,6) & (3,6)!)
            ("char_krst", 3, 6, "left"),                 # Greedy Center-South Dual Pier (diagonal to (4,7)!)
            ("char_4244_tocka", 7, 9, "down"),           # NE Moated Chain-Safe Island (covers Courtyard + 便符!)
        ]
        for cid, r, c, d in west_open_deploys:
            sess.set_cost(99)
            if _deploy_if_ready(sess, cid, r, c, d, action_log):
                _step(sess, 2)

        p1_revive_frame = 0
        p1_chain_bait_deployed = False
        p1_blocker_deployed = False
        p1_burst_deployed = False
        p1_oxi_s3_cast = False
        p1_tonglei_peak_seen = 0.0
        for step_i in range(70):
            st = _step(sess, 30)
            f = int(st.get("frame", 0))
            snap = sess.custom_snapshot()
            sc_m = (snap.get("script") or {}).get("metrics") or {}
            b_p1 = _find_enemy(st, "enemy_boss_leizi2")

            # As soon as Boss P1 steps onto (6,5) (col >= 5) — or step_i >= 7 safety — deploy Nightingale @(5,4) FIRST,
            # then Morphs @(5,6) LAST so Boss P1 targets (5,6) -> (4,7) -> (3,6) 3-hop double-diagonal chain!
            # (Eyja Alter is intentionally held until after Disorder breaks so passive Element Heal doesn't prevent break!)
            b_p1_col = int(((b_p1 or {}).get("grid_pos") or {}).get("col", -1))
            if not p1_chain_bait_deployed and (b_p1_col >= 5 or step_i >= 7):
                p1_chain_bait_deployed = True
                for cid, r, c, d in (
                    ("char_179_cgbird", 4, 4, "right"),  # West Center-Left Pavilion (y-2 covers rows 3..5 cols 4..7: heals ALL 3 chain ops (5,6),(4,7),(3,6)!)
                    ("char_4152_morphs", 5, 6, "left"),  # Greedy Center-North Throne (LAST DEPLOYED -> primary chain target!)
                ):
                    sess.set_cost(99)
                    if _deploy_if_ready(sess, cid, r, c, d, action_log):
                        _step(sess, 2)
                if _cast_skill_if_ready(sess, "char_179_cgbird", action_log, boost_sp=True):
                    skills_cast.add("char_179_cgbird")

            if p1_chain_bait_deployed and step_i in (6, 12, 22):
                if _cast_skill_if_ready(sess, "char_179_cgbird", action_log, boost_sp=True):
                    skills_cast.add("char_179_cgbird")
            if step_i == 5:
                if _cast_skill_if_ready(sess, "char_krst", action_log, boost_sp=True):
                    skills_cast.add("char_krst")
            if step_i == 7:
                if _cast_skill_if_ready(sess, "char_4244_tocka", action_log, boost_sp=True):
                    skills_cast.add("char_4244_tocka")
            # Wait until Boss P1 lands >= 1 Passive「正霆」(150% vs Disorder break) + >= 2 3-hop chains + ally palsy while unblocked,
            # THEN drop Shu (`char_2025_shu`) right onto Boss P1's tile ((6,5)) + Eyja Alter @(1,6) + Mlynar @(4,6)
            # -> resets 「通雷」 to 30, turns OFF 70% DR & takes exact native 200% Physical Skill_3_Loop (`1360` ATK)!
            if not p1_blocker_deployed and p1_chain_bait_deployed and (
                (
                    sc_m.get("boss_disorder_150pct_procs", 0) >= 1
                    and sc_m.get("p1_chain_triple_hit_volleys", 0) >= 2
                    and sc_m.get("ally_disorder_palsy_cancels", 0) >= 1
                )
                or step_i >= 22
            ):
                p1_blocker_deployed = True
                sess.set_cost(99)
                gp = (b_p1 or {}).get("grid_pos") or {}
                b_r, b_c = int(gp.get("row", 6)), int(gp.get("col", 5))
                blk_r, blk_c = (b_r, b_c) if (b_r, b_c) in ((6, 5), (4, 5), (4, 6), (4, 8)) else (6, 5)
                if _deploy_if_ready(sess, "char_1016_agoat2", 1, 6, "up", action_log):
                    _step(sess, 2)
                sess.set_cost(99)
                if _deploy_if_ready(
                    sess,
                    "char_2025_shu",
                    blk_r,
                    blk_c,
                    "left",
                    action_log,
                    fallbacks=((6, 5, "left"), (6, 6, "left"), (4, 5, "up"), (4, 6, "up"), (4, 8, "left")),
                ):
                    _step(sess, 2)
                sess.set_cost(99)
                if _deploy_if_ready(
                    sess,
                    "char_4064_mlynar",
                    4,
                    6,
                    "up",
                    action_log,
                    fallbacks=((4, 5, "up"), (6, 6, "left"), (4, 8, "left"), (3, 8, "up")),
                ):
                    _step(sess, 2)
                for cid in ("char_1016_agoat2", "char_179_cgbird", "char_2025_shu"):
                    if _cast_skill_if_ready(sess, cid, action_log, boost_sp=True):
                        skills_cast.add(cid)

            # Track live Boss EP_RESISTANCE via unit_detail while unblocked!
            if b_p1 and sc_m.get("tonglei_cur_res", 0) > p1_tonglei_peak_seen:
                try:
                    ud = sess.unit_detail(int(b_p1["instance_uid"]))
                    attrs = ud.get("attributes") or {}
                    ep_obj = attrs.get("EP_RESISTANCE") or attrs.get("ep_resistance") or {}
                    ep_res = float(ep_obj.get("cur", 0.0) if isinstance(ep_obj, dict) else ep_obj)
                    if ep_res > p1_tonglei_peak_seen:
                        p1_tonglei_peak_seen = ep_res
                except Exception:
                    pass

            # Once Boss P1 has fired >= 2 3-hop chains + 150% Disorder bonus + >= 1 physical melee hit, burst down!
            if not p1_burst_deployed and p1_blocker_deployed and (
                (
                    sc_m.get("p1_chain_triple_hit_volleys", 0) >= 2
                    and sc_m.get("boss_disorder_150pct_procs", 0) >= 1
                    and sc_m.get("boss_p1_melee_hits", 0) >= 1
                )
                or step_i >= 28
            ):
                p1_burst_deployed = True
                sess.set_cost(99)
                if _deploy_if_ready(sess, "char_custom_ember_cantor", 7, 8, "down", action_log):
                    _step(sess, 2)
                for sk_cid in (
                    "char_1016_agoat2",
                    "char_179_cgbird",
                    "char_2025_shu",
                    "char_1045_svash2",
                    "char_4152_morphs",
                    "char_4064_mlynar",
                    "char_custom_ember_cantor",
                    "char_krst",
                    "char_4244_tocka",
                ):
                    if _cast_skill_if_ready(sess, sk_cid, action_log, boost_sp=True):
                        skills_cast.add(sk_cid)
            elif p1_burst_deployed and step_i in (26, 32, 38, 44, 50, 56, 62):
                for sk_cid in (
                    "char_1016_agoat2",
                    "char_179_cgbird",
                    "char_2025_shu",
                    "char_4064_mlynar",
                    "char_custom_ember_cantor",
                    "char_4152_morphs",
                    "char_1045_svash2",
                    "char_krst",
                    "char_4244_tocka",
                ):
                    if _cast_skill_if_ready(sess, sk_cid, action_log, boost_sp=True):
                        skills_cast.add(sk_cid)

            if battle_ended or sc_m.get("boss_p1_revive_started", 0) >= 1:
                p1_revive_frame = f
                checkpoints["p1_revive_frame"] = f
                checkpoints["p1_tonglei_peak_attr_ep_res"] = round(p1_tonglei_peak_seen, 1)
                break

        if not p1_revive_frame:
            # Ensure P1 finishes cleanly if Boss still had residual HP
            st = sess.state()
            b_p1 = _find_enemy(st, "enemy_boss_leizi2")
            if b_p1:
                sess.kill(int(b_p1["instance_uid"]), mode="hp_zero")
                st = _step(sess, 10)
                p1_revive_frame = int(st.get("frame", 0))
                checkpoints["p1_revive_frame"] = p1_revive_frame
                checkpoints["p1_forced_finish"] = True

        # =====================================================================
        # ACT 2 — 奎隆-STYLE 5.0s WEST WAIT + 4.5s SMOOTH CAMERA PAN TO EAST ARENA:
        #   - t = 0.0s: West mobs cleared, allies force-withdrawn (0.0s CD), +40 DP;
        #               Boss P1 stays visibly in West for 5.0s (camera stays at x=-7.50).
        #   - t = 4.5s (+135f): Boss P1 ascends visibly into the sky (`Skill_2_End` + height 2.2).
        #   - t = 5.0s (+150f): East unlocked, smooth 4.5s camera glide (`-7.50 -> +8.00`), lighting & BGM shift.
        #   - t = 9.5s (+285f): Camera arrives in East Arena; Boss P2 enters at exact t = 20.0s (+600f).
        # =====================================================================
        st = _step(sess, 30)
        checkpoints["p2_west_wait_probe"] = _parse_stage_probe(str(sess.lua_eval(LUA_STAGE_PROBE)))
        checkpoints["p2_respawn_after_withdraw"] = _extract_respawn_map(st)
        checkpoints["p2_cost_after_dp_refill"] = round(float(st.get("cost", 0.0)), 1)
        checkpoints["p2_west_nonboss_after_clear"] = sum(
            1
            for en in (st.get("enemies") or [])
            if en.get("id") != "enemy_boss_leizi2" and int((en.get("grid_pos") or {}).get("col", -1)) <= 12
        )

        # Wait through the remaining 5.0s West hold + Boss P1 sky ascension + 3.5s smooth camera pan (total 300f = 10.0s!)
        st = _step(sess, 270)
        checkpoints["p2_mid_pan_probe"] = _parse_stage_probe(str(sess.lua_eval(LUA_STAGE_PROBE)))

        # Immediately redeploy ALL 9 operators into the East Arena Converging Killbox + Safe-Radius Sanctuary formation:
        #   - `char_2025_shu` @(4,21) is the closest ground operator to Boss P2's sky patrol -> guaranteed 3-block
        #     landing anchor keeping Boss P2 BLOCKED (70% DR OFF!) + S3 (+25% ATK/+25% ASPD) aura covering the whole box!
        #   - ALL 5 DPS operators (`Mlynar @(3,20) right`, `SilverAsh @(2,20) up`, `Morphs @(7,21) down`,
        #     `Tocka @(4,18) right`, `Kristen @(5,23) left`) converge directly onto `(4,21)` AND East Sky Patrol!
        #   - ALL 6 ranged operators stand on verified `R` tiles >= 2.24 tiles from `(4,21)` (immune to `executeP2Zhuize`)
        #     with ZERO orthogonal adjacency among ranged ops (immune to 2.0s Cross Lightning double-hits)!
        east_deploys = [
            ("char_2025_shu", 4, 21, "left"),            # West Crimson Paddy M (3-block landing anchor + S3 +25% ATK/ASPD aura!)
            ("char_4064_mlynar", 3, 20, "right"),        # West Crimson Paddy M (S3 `3-18` RIGHT blasts (4,21)+(4,22)+(3,22) + True dmg!)
            ("char_1045_svash2", 2, 20, "up"),           # West Crimson Paddy M (dist 2.24 safe; S3 `3-1` UP hits (4,21) + 30% Fragile!)
            ("char_179_cgbird", 4, 19, "right"),         # West Terrace R (dist 2.00 safe; S3 `y-4` RIGHT covers Shu @(4,21), Mlynar @(3,20), SilverAsh @(2,20)!)
            ("char_1016_agoat2", 1, 22, "up"),           # South Pier R (dist 3.16 safe; INSIDE Nightingale S3 + global S3 Element Heal!)
            ("char_4152_morphs", 5, 24, "left"),         # East Balcony R (dist 3.16 safe; S3 `3-21` LEFT hits (4,21)+(4,23)+(6,21..24)!)
            ("char_4244_tocka", 4, 18, "right"),         # West Balcony Edge R (dist 3.0 safe; S3 `3-18` RIGHT hits (4,21)!)
            ("char_krst", 5, 23, "left"),                # Grand Balcony Center R (dist 2.24 safe; `3-1` LEFT hits (4,21)+(4,23)+(6,21..23)!)
            ("char_custom_ember_cantor", 7, 24, "down"), # NE Perch R (dist 4.24 safe; 45s S3 Frenzy aura + NE spawn!)
        ]
        for cid, r, c, d in east_deploys:
            sess.set_cost(99)
            if _deploy_if_ready(sess, cid, r, c, d, action_log):
                _step(sess, 2)

        # Pre-warm early East mob control (`Tocka`, `Kristen`), and hold defensive S3s (`Nightingale`, `Eyja2`, `Shu`)
        # until Boss P2 actually enters so all 3 defensive S3 durations stay active right through Landing #1!
        for cid in ("char_4244_tocka", "char_krst"):
            if _cast_skill_if_ready(sess, cid, action_log, boost_sp=True):
                skills_cast.add(cid)

        p2_born_frame = 0
        east_eyja_s3_cast = True
        for _ in range(30):
            st = _step(sess, 30)
            snap = sess.custom_snapshot()
            sc_m = (snap.get("script") or {}).get("metrics") or {}
            if sc_m.get("boss_p2_uid", 0) > 0:
                p2_born_frame = int(st.get("frame", 0))
                checkpoints["p2_boss_born_frame"] = p2_born_frame
                checkpoints["p2_post_pan_probe"] = _parse_stage_probe(str(sess.lua_eval(LUA_STAGE_PROBE)))
                for cid, r, c, d in east_deploys:
                    sess.set_cost(99)
                    _deploy_if_ready(sess, cid, r, c, d, action_log)
                for cid in ("char_1016_agoat2", "char_2025_shu"):
                    if _cast_skill_if_ready(sess, cid, action_log, boost_sp=True):
                        skills_cast.add(cid)
                break

        # =====================================================================
        # ACT 3 — PHASE 2 EAST ARENA FULL MECHANICS SHOWCASE:
        #   1. Let Boss P2 patrol East Arena airborne (`FLY`) for ~4.5s so:
        #      - Takeoff 「摄威」 (-50% ATK / 20s) fires on highest-ATK ally!
        #      - 3s ATK stacks accumulate!
        #      - 2.0s 5-tile Cross Lightning (`leizi2_talent_02_hit_02`) fires >= 2 times!
        #   2. Keep Sanctuary + Shu S3 + Eyja2 S3 up while Kristen + Ember Cantor + Mlynar +
        #      Morphs + Tocka break Boss P2's 70% unblocked DR & drop 20% airborne HP ->
        #      triggers 「通雷」 break reset to 30 + 4-way rebounding「雷霆」+ 2.0s Invincible +
        #      eased Dive + overhead Lift (+1.25) + rapid Meteor Slam (0.0) into West Crimson Paddy!
        #   3. In 降临态 (GROUND) inside West Crimson Paddy `(3,20)`:
        #      - 10% Max HP native Barrier (`13,000` HP) granted on landing & cleared on takeoff!
        #      - Landing 「摄威」 + 「追责」 1.5-tile strike (Arts + 600 Disorder EP + 3s 战栗)!
        #      - Boss「通明」 + Ally Disorder Break trigger 100/s linear conduction (strictly non-stacking)!
        #      - Frontline tanks full Combo_3 -> stack decay/kill triggers Re-Takeoff (clears Barrier, +1 stack)!
        #   4. Unleash ALL 9 operators' S3 bursts to cross 60%/40%/20% rebound thresholds & defeat Boss P2!
        # =====================================================================
        p2_cycle_skills_fired = False
        p2_finisher_fired = False
        p2_landed_seen_frame = 0
        last_east_landing_seen = 0
        last_east_dive_seen = 0
        p2_retakeoff_seen = False
        last_east_redeploy_f = 0
        last_east_burst_f = 0

        while not battle_ended and int(st.get("frame", 0)) < max_frames:
            st = _step(sess, 30)
            if battle_ended:
                break
            f = int(st.get("frame", 0))
            snap = sess.custom_snapshot()
            sc_m = (snap.get("script") or {}).get("metrics") or {}

            # Always redeploy any fallen East operators cleanly & maintain Element Heal / Shu S3!
            # Hold Nightingale S3 (`圣域`) until Boss starts diving so Sanctuary (+150% MR) directly counters
            # the high-stack 「追责 + post-slam 4-way」 tactical burst!
            cur_east_dives = int(sc_m.get("p2_eased_dives", 0))
            if cur_east_dives > last_east_dive_seen:
                last_east_dive_seen = cur_east_dives
                for cid in ("char_179_cgbird", "char_2025_shu", "char_1016_agoat2"):
                    if _cast_skill_if_ready(sess, cid, action_log, boost_sp=True):
                        skills_cast.add(cid)

            if p2_born_frame > 0 and f - last_east_redeploy_f >= 60:
                last_east_redeploy_f = f
                for cid, r, c, d in east_deploys:
                    sess.set_cost(99)
                    _deploy_if_ready(sess, cid, r, c, d, action_log)
                for cid in ("char_2025_shu",):
                    if _cast_skill_if_ready(sess, cid, action_log, boost_sp=True):
                        skills_cast.add(cid)
                if cur_east_dives >= 1 and _cast_skill_if_ready(sess, "char_179_cgbird", action_log, boost_sp=True):
                    skills_cast.add("char_179_cgbird")
                if east_eyja_s3_cast and _cast_skill_if_ready(sess, "char_1016_agoat2", action_log, boost_sp=True):
                    skills_cast.add("char_1016_agoat2")

            # Wait for at least 2 sky cross lightnings (2.0s cadence -> ~4.5s after P2 born) before heavy anti-air burst!
            if (
                not p2_cycle_skills_fired
                and p2_born_frame > 0
                and (sc_m.get("p2_sky_cross_casts", 0) >= 2 or f - p2_born_frame >= 150)
            ):
                p2_cycle_skills_fired = True
                east_eyja_s3_cast = True
                last_east_burst_f = f
                for cid in (
                    "char_1016_agoat2",
                    "char_2025_shu",
                    "char_custom_ember_cantor",
                    "char_krst",
                    "char_4064_mlynar",
                    "char_1045_svash2",
                    "char_4152_morphs",
                    "char_4244_tocka",
                ):
                    if _cast_skill_if_ready(sess, cid, action_log, boost_sp=True):
                        skills_cast.add(cid)
            elif p2_cycle_skills_fired and not p2_finisher_fired and f - last_east_burst_f >= 90:
                # Keep continuous anti-air Element Break & True/Burst DPS pressure up across airborne & first landing!
                last_east_burst_f = f
                for cid in (
                    "char_1016_agoat2",
                    "char_2025_shu",
                    "char_custom_ember_cantor",
                    "char_krst",
                    "char_4064_mlynar",
                    "char_1045_svash2",
                    "char_4152_morphs",
                    "char_4244_tocka",
                ):
                    if _cast_skill_if_ready(sess, cid, action_log, boost_sp=True):
                        skills_cast.add(cid)

            cur_east_landings = int(sc_m.get("p2_landing_count", 0))
            if cur_east_landings > last_east_landing_seen:
                last_east_landing_seen = cur_east_landings
                if p2_landed_seen_frame == 0:
                    p2_landed_seen_frame = f
                    checkpoints["p2_first_landing_frame"] = f
                east_eyja_s3_cast = True
                for cid in (
                    "char_179_cgbird",
                    "char_1016_agoat2",
                    "char_2025_shu",
                    "char_1045_svash2",
                    "char_4064_mlynar",
                    "char_4152_morphs",
                    "char_4244_tocka",
                    "char_krst",
                ):
                    if _cast_skill_if_ready(sess, cid, action_log, boost_sp=True):
                        skills_cast.add(cid)

            if sc_m.get("p2_takeoff_count", 0) >= 2 and not p2_retakeoff_seen:
                p2_retakeoff_seen = True
                checkpoints["p2_retakeoff_frame"] = f

            # Once we've observed landing + melee 3-hit + water conduction + 「通明」 + re-takeoff (or 360f after landing), unleash finisher!
            if (
                not p2_finisher_fired
                and p2_landed_seen_frame > 0
                and (
                    (
                        p2_retakeoff_seen
                        and sc_m.get("p2_melee_combo_full_3hits", 0) >= 1
                        and sc_m.get("water_conduction_polluted_pulses", 0) >= 1
                        and sc_m.get("boss_tongming_ally_hits", 0) >= 1
                    )
                    or (f - p2_landed_seen_frame >= 360)
                )
            ):
                p2_finisher_fired = True
                last_east_burst_f = f
                for cid in (
                    "char_4064_mlynar",
                    "char_4152_morphs",
                    "char_1045_svash2",
                    "char_krst",
                    "char_4244_tocka",
                    "char_custom_ember_cantor",
                    "char_2025_shu",
                    "char_179_cgbird",
                    "char_1016_agoat2",
                ):
                    if _cast_skill_if_ready(sess, cid, action_log, boost_sp=True):
                        skills_cast.add(cid)

            # Periodically re-boost ALL skills (using elapsed delta, NEVER exact modulo!) until Boss P2 falls!
            if p2_finisher_fired and f - last_east_burst_f >= 60:
                last_east_burst_f = f
                for cid, r, c, d in east_deploys:
                    sess.set_cost(99)
                    _deploy_if_ready(sess, cid, r, c, d, action_log)
                st = sess.state()
                for cid in (
                    "char_4064_mlynar",
                    "char_4152_morphs",
                    "char_1045_svash2",
                    "char_krst",
                    "char_4244_tocka",
                    "char_custom_ember_cantor",
                    "char_2025_shu",
                    "char_179_cgbird",
                    "char_1016_agoat2",
                ):
                    if _cast_skill_if_ready(sess, cid, action_log, boost_sp=True):
                        skills_cast.add(cid)

            if sc_m.get("boss_p2_defeated", 0) >= 1:
                checkpoints["p2_boss_defeated_frame"] = f
                break

        checkpoints["p2_final_probe"] = _parse_stage_probe(str(sess.lua_eval(LUA_STAGE_PROBE)))
        final_snap = sess.custom_snapshot()
        final_cm = sess.client.request({"cmd": "custom_map_status"})
        final_state = sess.state()

    elapsed_s = round(time.monotonic() - t0, 2)
    sc = final_snap.get("script") or {}
    ep = final_snap.get("ep_system") or {}
    cm_dir = ((final_cm.get("custom_map") or {}).get("director")) or (final_cm.get("director") or {})

    result = {
        "mode": step_mode,
        "seed": seed,
        "elapsed_wall_sec": elapsed_s,
        "final_frame": int(final_state.get("frame", 0)),
        "life_point": int(final_state.get("life_point", 0)),
        "deployed_operators": sorted(deployed_seen),
        "skills_cast": sorted(skills_cast),
        "west_enemies_seen": sorted(west_enemies_seen),
        "east_enemies_seen": sorted(east_enemies_seen),
        "checkpoints": checkpoints,
        "director": cm_dir,
        "metrics": sc.get("metrics") or {},
        "events": sc.get("events") or [],
        "runtime_errors": final_snap.get("errors") or [],
        "script_errors": sc.get("errors") or [],
        "ep_errors": ep.get("errors") or [],
        "scripts_loaded": sc.get("scripts_loaded") or [],
        "action_log": action_log,
    }
    if verbose:
        _print_summary(result)
    return result


def run_cropland_isolation_and_edge_probe(
    *,
    worker_slot: str = "w1",
    seed: int = 20261227,
) -> dict[str, Any]:
    """Two fast (~25s each), deterministic 30Hz unit probes using the exact unmodified `boss_leizi2.manifest.json`
    + `leizi2_mirrorlake_arena.json` (with trash mobs omitted & sluices intact so West Basin stays strictly
    `areaIndex=2 / 100%` and East Basin stays strictly `areaIndex=3 / 0%`):
      - Probe A (`tonglei_70_and_clean_zero`): verifies Passive「通雷」reaches exact cap `70` (`EP_RESISTANCE=70`)
        while airborne + resets on block/break, AND clean pool (`areaIndex=3, areaRatio=0.0`) conducts strictly `0/s`!
      - Probe B (`cross_pool_isolation`): verifies polluted pool (`areaIndex=2, areaRatio=1.0`) conducts ONLY
        within `areaIndex=2` and strictly skips live operators standing in `areaIndex=3` (`cross_pool_skipped >= 1`)!
    """
    scene_name = EMPTY_BATTLE_SCENE

    def _run_subprobe(
        *,
        stage_tag: str,
        sub_seed: int,
        svash_col: int,
        shu_col: int,
        ember_steps: tuple[int, ...],
        stop_fn: Any,
        deploy_mlynar: bool = False,
    ) -> dict[str, Any]:
        map_cfg, lvl_doc = compile_leizi2_stage_level_and_map(
            inject_boss_wave=True,
            boss_pre_delay=0.3,
            initial_cost=99,
            max_life_point=30,
        )
        east_actions = lvl_doc["branches"]["east_phase2_wave"]["phases"][0]["actions"]
        lvl_doc["branches"]["east_phase2_wave"]["phases"][0]["actions"] = [
            a for a in east_actions if a.get("key") == "enemy_boss_leizi2_p2"
        ]
        lvl_doc["waves"][0]["fragments"][0]["actions"] = [
            a for a in lvl_doc["waves"][0]["fragments"][0]["actions"] if a.get("key") == "enemy_boss_leizi2"
        ]
        with BattleSession.start(
            stage=stage_tag,
            custom_level=lvl_doc,
            custom_map=map_cfg,
            custom_manifest_path=MANIFEST_OUT_PATH,
            pack_ids=list(SHOWCASE_PACK_IDS),
            scene_name=scene_name,
            operators=OFFICIAL_7_OPERATORS,
            seed=sub_seed,
            headless=True,
            pause_on_start=True,
            worker_slot=worker_slot,
            trace=False,
        ) as sess:
            sess.step(frames=12, mode="fast", include_trace=False)
            sess.set_cost(99)
            for _ in range(15):
                sess.step(frames=10, mode="fast", include_trace=False)
                if _find_enemy(sess.state(), "enemy_boss_leizi2"):
                    break
            b = _find_enemy(sess.state(), "enemy_boss_leizi2")
            assert b is not None, "P1 Boss did not spawn"
            sess.kill(int(b["instance_uid"]), mode="hp_zero")
            # Wait 170f (5.67s) so the 5.0s West wait completes & East Arena unlocks for deployment!
            sess.step(frames=170, mode="fast", include_trace=False)

            # Keep all 3 `trap_139_dhtl` sluices intact in this isolated probe so West Crimson (100%)
            # and East Clean (0%) remain strictly sealed across the entire unit test.
            for ch in sess.state().get("characters") or []:
                if ch.get("id") == "trap_139_dhtl":
                    try:
                        sess.set_god_mode(int(ch["instance_uid"]), True)
                    except Exception:
                        pass

            sess.set_cost(99)
            sess.deploy("char_1045_svash2", 3, svash_col, "left")
            sess.step(frames=2, mode="fast", include_trace=False)
            sess.set_cost(99)
            sess.deploy("char_179_cgbird", 4, 22, "right" if svash_col >= 23 else "left")
            sess.step(frames=2, mode="fast", include_trace=False)
            sess.set_sp("char_179_cgbird", None)
            sess.step(frames=2, mode="fast", include_trace=False)
            sess.skill("char_179_cgbird")
            sess.set_cost(99)
            sess.deploy("char_1016_agoat2", 2, 26, "left")
            sess.step(frames=2, mode="fast", include_trace=False)
            sess.set_cost(99)
            sess.deploy("char_custom_ember_cantor", 2, 22, "right" if svash_col >= 23 else "left")
            sess.step(frames=2, mode="fast", include_trace=False)
            sess.set_cost(99)
            sess.deploy("char_krst", 5, 22, "down")
            sess.step(frames=2, mode="fast", include_trace=False)
            sess.set_cost(99)
            sess.deploy("char_4244_tocka", 5, 23, "down")
            sess.step(frames=2, mode="fast", include_trace=False)
            sess.set_cost(99)
            sess.deploy("char_4152_morphs", 5, 24, "down")
            sess.step(frames=2, mode="fast", include_trace=False)
            if deploy_mlynar:
                # Deploy Mlynar inside West CRIMSON Paddy `(2, 20)` (NOT Dry Veranda `(6, 21)`!) so Boss P2
                # ALWAYS lands inside West Crimson Paddy (`polluted_pulses >= 1`, `boss_tongming >= 1`, `cross_pool_skipped >= 1`)!
                sess.set_cost(99)
                sess.deploy("char_4064_mlynar", 2, 20, "right")
                sess.step(frames=2, mode="fast", include_trace=False)
            # Keep frontline & supports alive in isolated hydrology probes so Boss P2 lands cleanly into target basin!
            for ch in sess.state().get("characters") or []:
                if ch.get("id") in (
                    "char_1045_svash2",
                    "char_179_cgbird",
                    "char_1016_agoat2",
                    "char_4064_mlynar",
                    "char_krst",
                    "char_custom_ember_cantor",
                ):
                    try:
                        sess.set_god_mode(int(ch["instance_uid"]), True)
                    except Exception:
                        pass

            # Remaining ~15s (450f) until Boss P2 spawns at exact t = 20.0s!
            sess.step(frames=450, mode="fast", include_trace=False)

            tonglei_75_attr_verified = 0.0
            last_landing_seen = 0
            for step_i in range(95):
                try:
                    sess.step(frames=30, mode="fast", include_trace=False)
                except DevChannelError:
                    break
                if (not deploy_mlynar and step_i == 18) or (deploy_mlynar and int((sess.custom_snapshot().get("script") or {}).get("metrics", {}).get("p2_landing_count", 0)) >= 1):
                    sess.set_cost(99)
                    _deploy_if_ready(sess, "char_2025_shu", 3, shu_col, "left", [])
                    if deploy_mlynar:
                        for ch in sess.state().get("characters") or []:
                            if ch.get("id") == "char_2025_shu":
                                try:
                                    sess.set_god_mode(int(ch["instance_uid"]), True)
                                except Exception:
                                    pass
                m = (sess.custom_snapshot().get("script") or {}).get("metrics") or {}
                cur_landings = int(m.get("p2_landing_count", 0))
                if step_i in (1, 12, 24, 36, 48, 60, 72) or cur_landings > last_landing_seen:
                    last_landing_seen = cur_landings
                    skill_cids = (
                        ("char_179_cgbird", "char_1016_agoat2", "char_1045_svash2", "char_2025_shu", "char_krst", "char_4064_mlynar", "char_4244_tocka")
                        if deploy_mlynar
                        else ("char_179_cgbird", "char_1016_agoat2", "char_1045_svash2", "char_2025_shu", "char_krst", "char_4244_tocka")
                    )
                    for cid in skill_cids:
                        try:
                            sess.set_sp(cid, None)
                            sess.step(frames=2, mode="fast", include_trace=False)
                            sess.skill(cid)
                        except Exception:
                            pass
                if step_i in ember_steps:
                    try:
                        sess.set_sp("char_custom_ember_cantor", None)
                        sess.step(frames=2, mode="fast", include_trace=False)
                        sess.skill("char_custom_ember_cantor")
                    except Exception:
                        pass
                m = (sess.custom_snapshot().get("script") or {}).get("metrics") or {}
                if m.get("tonglei_cur_res", 0) >= 75.0 and tonglei_75_attr_verified < 75.0:
                    bp2 = _find_enemy(sess.state(), "enemy_boss_leizi2_p2")
                    if bp2:
                        try:
                            ud = sess.unit_detail(int(bp2["instance_uid"]))
                            attrs = ud.get("attributes") or {}
                            ep_obj = attrs.get("EP_RESISTANCE") or attrs.get("ep_resistance") or {}
                            tonglei_75_attr_verified = float(ep_obj.get("cur", 0.0) if isinstance(ep_obj, dict) else ep_obj)
                        except Exception:
                            pass
                if stop_fn(m, tonglei_75_attr_verified):
                    break

            snap = sess.custom_snapshot()
            return {
                "tonglei_75_attr_verified": round(tonglei_75_attr_verified, 1),
                "metrics": (snap.get("script") or {}).get("metrics") or {},
                "events": (snap.get("script") or {}).get("events") or [],
                "runtime_errors": snap.get("errors") or [],
                "script_errors": (snap.get("script") or {}).get("errors") or [],
                "ep_errors": (snap.get("ep_system") or {}).get("errors") or [],
            }

    probe_a = _run_subprobe(
        stage_tag="custom_leizi2_probe_tonglei_clean",
        sub_seed=seed,
        svash_col=25,  # Both SilverAsh (3,25) & Shu (3,24) squarely in East CLEAN Basin (0% blight)!
        shu_col=24,
        ember_steps=(1, 10, 18, 26, 35),
        stop_fn=lambda m, tv: (
            tv >= 75.0
            and m.get("tonglei_cap_75_reached", 0) >= 1
            and m.get("tonglei_reset_on_break_nonzero", 0) >= 1
            and m.get("water_conduction_clean_zero_pulses", 0) >= 1
            and m.get("p2_landing_count", 0) >= 1
        ),
    )
    probe_b = _run_subprobe(
        stage_tag="custom_leizi2_probe_cross_pool",
        sub_seed=seed,
        svash_col=20,  # SilverAsh (3,20) squarely in West CRIMSON Basin (100%) vs Shu (3,25) in East CLEAN Basin (0%)!
        shu_col=25,
        ember_steps=(1, 18, 35),
        stop_fn=lambda m, _tv: (
            m.get("water_conduction_polluted_pulses", 0) >= 1
            and m.get("boss_tongming_ally_hits", 0) >= 1
            and m.get("water_conduction_cross_pool_skipped", 0) >= 1
        ),
        deploy_mlynar=True,
    )

    # Probe C: Strict P2 landing target priority (ground operator > ground summon > skip when none exist!)
    def _run_landing_priority_probe() -> dict[str, Any]:
        map_cfg, lvl_doc = compile_leizi2_stage_level_and_map(
            inject_boss_wave=True,
            boss_pre_delay=0.5,
            initial_cost=99,
            max_life_point=30,
        )
        east_actions = lvl_doc["branches"]["east_phase2_wave"]["phases"][0]["actions"]
        lvl_doc["branches"]["east_phase2_wave"]["phases"][0]["actions"] = [
            a for a in east_actions if a.get("key") == "enemy_boss_leizi2_p2"
        ]
        lvl_doc["waves"][0]["fragments"][0]["actions"] = [
            a for a in lvl_doc["waves"][0]["fragments"][0]["actions"] if a.get("key") == "enemy_boss_leizi2"
        ]
        with BattleSession.start(
            stage="custom_leizi2_probe_landing_priority",
            custom_level=lvl_doc,
            custom_map=map_cfg,
            custom_manifest_path=MANIFEST_OUT_PATH,
            pack_ids=list(SHOWCASE_PACK_IDS),
            scene_name=scene_name,
            operators=OFFICIAL_7_OPERATORS,
            seed=seed + 7,
            headless=True,
            pause_on_start=True,
            worker_slot=worker_slot,
            trace=False,
        ) as sess:
            sess.step(frames=12, mode="fast", include_trace=False)
            sess.set_cost(99)
            for _ in range(15):
                sess.step(frames=10, mode="fast", include_trace=False)
                if _find_enemy(sess.state(), "enemy_boss_leizi2"):
                    break
            b = _find_enemy(sess.state(), "enemy_boss_leizi2")
            assert b is not None
            sess.kill(int(b["instance_uid"]), mode="hp_zero")
            sess.step(frames=170, mode="fast", include_trace=False)

            # Phase 1 of Probe C: Deploy ONLY highground operators (Nightingale + Eyja2 + Tocka + Kristen)
            # PLUS a `blockCnt == 0` ground summon (Nightingale Birdcage @ (3, 25)) -> ZERO blockable ground units!
            # Boss P2 MUST STILL SKIP LANDING (even with Birdcage on the ground!) so she never lands on block=0 units!
            for cid, r, c, d in [
                ("char_179_cgbird", 4, 22, "right"),
                ("char_1016_agoat2", 5, 22, "right"),
                ("char_4244_tocka", 5, 23, "down"),
                ("char_krst", 5, 24, "down"),
            ]:
                sess.set_cost(99)
                sess.deploy(cid, r, c, d)
                sess.step(frames=2, mode="fast", include_trace=False)
            sess.set_cost(99)
            sess.deploy("token_10003_cgbird_bird", 3, 25, "left")
            sess.step(frames=2, mode="fast", include_trace=False)
            for ch in sess.state().get("characters") or []:
                if ch.get("id") in ("char_179_cgbird", "char_1016_agoat2", "char_4244_tocka", "char_krst", "token_10003_cgbird_bird"):
                    try:
                        sess.set_god_mode(int(ch["instance_uid"]), True)
                    except Exception:
                        pass
            # Wait for Boss P2 spawn
            sess.step(frames=460, mode="fast", include_trace=False)
            bp2 = _find_enemy(sess.state(), "enemy_boss_leizi2_p2")
            assert bp2 is not None, "P2 Boss did not spawn in Probe C"
            # Fire Tocka + Kristen skills to cross 20% airborne HP loss with ONLY highground + block=0 Birdcage -> MUST SKIP!
            for cid in ("char_4244_tocka", "char_krst", "char_1016_agoat2", "char_179_cgbird"):
                try:
                    sess.set_sp(cid, None)
                    sess.step(frames=2, mode="fast", include_trace=False)
                    sess.skill(cid)
                except Exception:
                    pass
            skipped_while_no_ground = 0
            landings_while_no_ground = 0
            for step_p1 in range(65):
                sess.step(frames=30, mode="fast", include_trace=False)
                if step_p1 in (15, 35, 50):
                    for cid in ("char_4244_tocka", "char_krst"):
                        try:
                            sess.set_sp(cid, None)
                            sess.step(frames=2, mode="fast", include_trace=False)
                            sess.skill(cid)
                        except Exception:
                            pass
                m = (sess.custom_snapshot().get("script") or {}).get("metrics") or {}
                skipped_while_no_ground = int(m.get("p2_landing_skipped_no_ground_target", 0))
                landings_while_no_ground = int(m.get("p2_landing_count", 0))
                if skipped_while_no_ground >= 1:
                    break

            # Phase 2 of Probe C: Deploy Morphs freshly on East highground `(2, 22)` facing right
            # (zero prior Disorder EP!) and cast S3 to summon 4 `blockCnt = 1` ground Kalton ghosts
            # (`token_10073_morphs_ghost`) on East lowland with ZERO `blockCnt > 0` ground operators
            # -> MUST land directly on a Kalton ghost (`targetTier == "summon"`)!
            sess.set_cost(99)
            sess.deploy("char_4152_morphs", 2, 22, "right")
            sess.step(frames=4, mode="fast", include_trace=False)
            for ch in sess.state().get("characters") or []:
                if ch.get("id") == "char_4152_morphs":
                    try:
                        sess.set_god_mode(int(ch["instance_uid"]), True)
                    except Exception:
                        pass
            kalton_uids: list[int] = []
            for _attempt in range(3):
                try:
                    sess.set_sp("char_4152_morphs", None)
                    sess.step(frames=2, mode="fast", include_trace=False)
                    sess.skill("char_4152_morphs")
                except Exception:
                    pass
                sess.step(frames=25, mode="fast", include_trace=False)
                kalton_uids = [
                    int(ch["instance_uid"])
                    for ch in (sess.state().get("characters") or [])
                    if ch.get("id") == "token_10073_morphs_ghost"
                ]
                if kalton_uids:
                    break
            assert len(kalton_uids) >= 1, f"Morphs S3 did not summon any Kalton ghosts! chars={[c.get('id') for c in (sess.state().get('characters') or [])]}"
            for kuid in kalton_uids:
                try:
                    sess.set_god_mode(kuid, True)
                except Exception:
                    pass
            # Wait for Boss P2 to descend onto a Kalton ghost (`targetTier == "summon"`).
            # Keep Boss HP safely above death (never raising above current airborne baseline prematurely)
            # so Morphs S3 + Tocka + Kristen don't kill Boss mid-probe!
            summon_tier_seen = False
            for step_p2 in range(75):
                bp2_cur = _find_enemy(sess.state(), "enemy_boss_leizi2_p2")
                if bp2_cur and float(bp2_cur.get("hp", 130000)) < 36000:
                    sess.set_hp(int(bp2_cur["instance_uid"]), 125000)
                try:
                    sess.step(frames=30, mode="fast", include_trace=False)
                except DevChannelError:
                    break
                if step_p2 in (0, 12, 24, 38, 52):
                    for cid in ("char_4244_tocka", "char_krst"):
                        try:
                            sess.set_sp(cid, None)
                            sess.step(frames=2, mode="fast", include_trace=False)
                            sess.skill(cid)
                        except Exception:
                            pass
                snap = sess.custom_snapshot()
                evs = (snap.get("script") or {}).get("events") or []
                for ev in evs:
                    if ev.get("ev") == "boss_p2_descent_start" and ev.get("targetTier") == "summon":
                        summon_tier_seen = True
                if summon_tier_seen and int(((snap.get("script") or {}).get("metrics") or {}).get("p2_landing_skill_finishes", 0)) >= 1:
                    break

            # Phase 3 of Probe C: Unset god_mode on ALL Kalton ghosts EXCEPT 1 kept alive as closer summon bait
            # (so Boss kills 2 ghosts to drop stacks `20 -> 10 -> 0` and immediately re-takes off, clearing Barrier!),
            # THEN deploy `blockCnt > 0` ground operator (`char_1045_svash2` @ (3,20)) while the remaining Kalton ghost
            # stays alive closer to Boss -> burst 20% airborne HP -> Boss P2 MUST prioritize operator (`targetTier == "operator"`)!
            landed_kalton_uid = 0
            for ev in ((sess.custom_snapshot().get("script") or {}).get("events") or []):
                if ev.get("ev") == "boss_p2_descent_start" and ev.get("targetTier") == "summon":
                    landed_kalton_uid = int(ev.get("targetUid") or 0)
            # Keep the furthest Kalton alive (god_mode=True) and unprotect all others so Boss kills 2 and re-takes off fast!
            kept_bait_uid = 0
            for k in kalton_uids:
                if k != landed_kalton_uid:
                    kept_bait_uid = k
                    break
            for k in kalton_uids:
                if k != kept_bait_uid:
                    try:
                        sess.set_god_mode(k, False)
                    except Exception:
                        pass
            svash_deployed_p3 = False
            op_tier_seen = False
            op_landed_fin = int(((sess.custom_snapshot().get("script") or {}).get("metrics") or {}).get("p2_landing_skill_finishes", 0))
            p3_airborne_burst_step = -1
            for step_j in range(110):
                bp2_cur = _find_enemy(sess.state(), "enemy_boss_leizi2_p2")
                if bp2_cur and float(bp2_cur.get("hp", 130000)) < 42000:
                    sess.set_hp(int(bp2_cur["instance_uid"]), 125000)
                try:
                    sess.step(frames=30, mode="fast", include_trace=False)
                except DevChannelError:
                    break
                snap = sess.custom_snapshot()
                m_now = (snap.get("script") or {}).get("metrics") or {}
                evs = (snap.get("script") or {}).get("events") or []
                # Once Boss P2 re-takes off (`p2_takeoff_count >= 2`), deploy SilverAsh @(3,20) while Kalton bait stays alive,
                # and fire Tocka + Kristen + Morphs to cross 20% airborne HP!
                if int(m_now.get("p2_takeoff_count", 0)) >= 2:
                    if not svash_deployed_p3:
                        svash_deployed_p3 = True
                        sess.set_cost(99)
                        _deploy_if_ready(sess, "char_1045_svash2", 3, 20, "right", [])
                        sess.step(frames=2, mode="fast", include_trace=False)
                        for ch in sess.state().get("characters") or []:
                            if ch.get("id") == "char_1045_svash2":
                                try:
                                    sess.set_god_mode(int(ch["instance_uid"]), True)
                                except Exception:
                                    pass
                    if p3_airborne_burst_step < 0 or (step_j - p3_airborne_burst_step) in (6, 14, 24, 36, 48):
                        if p3_airborne_burst_step < 0:
                            p3_airborne_burst_step = step_j
                        for cid in ("char_4244_tocka", "char_krst", "char_4152_morphs", "char_1045_svash2"):
                            try:
                                sess.set_sp(cid, None)
                                sess.step(frames=2, mode="fast", include_trace=False)
                                sess.skill(cid)
                            except Exception:
                                pass
                for ev in evs:
                    if ev.get("ev") == "boss_p2_descent_start" and ev.get("targetTier") == "operator":
                        op_tier_seen = True
                cur_fin = int(m_now.get("p2_landing_skill_finishes", 0))
                if op_tier_seen and cur_fin > op_landed_fin:
                    break

            # Phase 4 of Probe C: Once Boss P2 has landed on SilverAsh (`GROUND` state), withdraw
            # SilverAsh so Boss P2 is UNBLOCKED on ground -> MUST fire native P2 ranged chain!
            p2_unblocked_chain_seen = False
            if op_tier_seen:
                bp2_cur = _find_enemy(sess.state(), "enemy_boss_leizi2_p2")
                if bp2_cur:
                    sess.set_hp(int(bp2_cur["instance_uid"]), 125000)
                try:
                    sess.withdraw("char_1045_svash2")
                    sess.step(frames=2, mode="fast", include_trace=False)
                except Exception:
                    pass
                for _ in range(12):
                    try:
                        sess.step(frames=30, mode="fast", include_trace=False)
                    except DevChannelError:
                        break
                    m_mid = (sess.custom_snapshot().get("script") or {}).get("metrics") or {}
                    if int(m_mid.get("p2_chain_volleys", 0)) >= 1 or int(m_mid.get("p2_chain_casts", 0)) >= 1:
                        p2_unblocked_chain_seen = True
                        break

            snap = sess.custom_snapshot()
            evs = (snap.get("script") or {}).get("events") or []
            return {
                "skipped_while_no_ground": skipped_while_no_ground,
                "landings_while_no_ground": landings_while_no_ground,
                "summon_tier_seen": summon_tier_seen,
                "p2_unblocked_chain_seen": p2_unblocked_chain_seen,
                "op_tier_seen": op_tier_seen,
                "metrics": (snap.get("script") or {}).get("metrics") or {},
                "descent_events": [e for e in evs if e.get("ev") in ("boss_p2_landing_skipped", "boss_p2_descent_start", "boss_p2_landed")],
                "runtime_errors": snap.get("errors") or [],
                "script_errors": (snap.get("script") or {}).get("errors") or [],
                "ep_errors": (snap.get("ep_system") or {}).get("errors") or [],
            }

    probe_c = _run_landing_priority_probe()

    merged_metrics: dict[str, float] = {}
    for k in sorted(set(probe_a["metrics"].keys()) | set(probe_b["metrics"].keys()) | set(probe_c["metrics"].keys())):
        merged_metrics[k] = max(
            float(probe_a["metrics"].get(k, 0.0)),
            float(probe_b["metrics"].get(k, 0.0)),
            float(probe_c["metrics"].get(k, 0.0)),
        )
    return {
        "tonglei_75_attr_verified": max(probe_a["tonglei_75_attr_verified"], probe_b["tonglei_75_attr_verified"]),
        "metrics": merged_metrics,
        "probe_a_tonglei_clean": probe_a,
        "probe_b_cross_pool": probe_b,
        "probe_c_landing_priority": probe_c,
        "runtime_errors": list(probe_a["runtime_errors"]) + list(probe_b["runtime_errors"]) + list(probe_c["runtime_errors"]),
        "script_errors": list(probe_a["script_errors"]) + list(probe_b["script_errors"]) + list(probe_c["script_errors"]),
        "ep_errors": list(probe_a["ep_errors"]) + list(probe_b["ep_errors"]) + list(probe_c["ep_errors"]),
    }


def run_determinism_check(
    *,
    slot_fast: str = "w1",
    slot_rt: str = "w2",
    seed: int = 20261228,
    stop_frame: int = 1050,
) -> dict[str, Any]:
    """Compare identical frame-indexed battle plan in `w1 fast` vs `w2 realtime` and verify 0 logical diffs!"""
    map_cfg, lvl_doc = compile_leizi2_stage_level_and_map(
        inject_boss_wave=True,
        boss_pre_delay=0.5,
        initial_cost=99,
        max_life_point=30,
    )
    scene_name = EMPTY_BATTLE_SCENE

    plan: dict[int, list[tuple[Any, ...]]] = {
        15: [("cost", 99), ("deploy", "char_1045_svash2", 4, 7, "left")],
        20: [("cost", 99), ("deploy", "char_4152_morphs", 5, 6, "left")],
        25: [("cost", 99), ("deploy", "char_krst", 3, 6, "left")],
        30: [("cost", 99), ("deploy", "char_179_cgbird", 5, 4, "right")],
        35: [("cost", 99), ("deploy", "char_4244_tocka", 7, 9, "down")],
        40: [("cost", 99), ("deploy", "char_1016_agoat2", 1, 7, "up")],
        60: [("sp", "char_179_cgbird", None), ("sp", "char_krst", None), ("sp", "char_1016_agoat2", None)],
        65: [("skill", "char_179_cgbird"), ("skill", "char_1016_agoat2")],
        70: [("skill", "char_krst")],
        120: [("sp", "char_4244_tocka", None)],
        125: [("skill", "char_4244_tocka")],
        600: [("cost", 99), ("deploy", "char_2025_shu", 3, 8, "left")],
        610: [("cost", 99), ("deploy", "char_4064_mlynar", 4, 6, "up")],
        620: [("sp", "char_4064_mlynar", None), ("sp", "char_2025_shu", None)],
        625: [("skill", "char_4064_mlynar")],
        630: [("skill", "char_2025_shu")],
    }

    def _run_one(slot: str, mode: str) -> dict[str, Any]:
        t0 = time.monotonic()
        with BattleSession.start(
            stage="custom_leizi2_determinism",
            custom_level=lvl_doc,
            custom_map=map_cfg,
            custom_manifest_path=MANIFEST_OUT_PATH,
            pack_ids=list(SHOWCASE_PACK_IDS),
            scene_name=scene_name,
            operators=OFFICIAL_7_OPERATORS,
            seed=seed,
            headless=True,
            pause_on_start=True,
            worker_slot=slot,
            trace=False,
        ) as sess:
            sess.set_cost(99)
            sess.run_plan(plan, stop_frame=stop_frame, mode=mode)
            snap = sess.custom_snapshot()
            st = sess.state()
            return {
                "wall_sec": round(time.monotonic() - t0, 2),
                "frame": int(st.get("frame", 0)),
                "metrics": (snap.get("script") or {}).get("metrics") or {},
                "events": (snap.get("script") or {}).get("events") or [],
                "runtime_errors": snap.get("errors") or [],
                "script_errors": (snap.get("script") or {}).get("errors") or [],
                "ep_errors": (snap.get("ep_system") or {}).get("errors") or [],
            }

    r_fast = _run_one(slot_fast, "fast")
    r_rt = _run_one(slot_rt, "realtime")
    m_diffs = {
        k: (r_fast["metrics"].get(k), r_rt["metrics"].get(k))
        for k in sorted(set(r_fast["metrics"].keys()) | set(r_rt["metrics"].keys()))
        if r_fast["metrics"].get(k) != r_rt["metrics"].get(k)
    }
    ev_diff = len(r_fast["events"]) != len(r_rt["events"]) or r_fast["events"] != r_rt["events"]
    return {
        "stop_frame": stop_frame,
        "fast_frame": r_fast["frame"],
        "realtime_frame": r_rt["frame"],
        "fast_wall_sec": r_fast["wall_sec"],
        "realtime_wall_sec": r_rt["wall_sec"],
        "metric_count": len(r_fast["metrics"]),
        "event_count": len(r_fast["events"]),
        "metric_diffs": m_diffs,
        "event_diff": ev_diff,
        "errors_fast": len(r_fast["runtime_errors"]) + len(r_fast["script_errors"]) + len(r_fast["ep_errors"]),
        "errors_rt": len(r_rt["runtime_errors"]) + len(r_rt["script_errors"]) + len(r_rt["ep_errors"]),
        "zero_diff_pass": (
            r_fast["frame"] == r_rt["frame"]
            and len(m_diffs) == 0
            and not ev_diff
            and len(r_fast["runtime_errors"]) == 0
            and len(r_rt["runtime_errors"]) == 0
        ),
    }


def _print_summary(res: dict[str, Any]) -> None:
    m = res["metrics"]
    print(f"\n=== Boss「司霆惊蛰」30×9 Dual-Arena Battle Summary ({res['mode']}, wall={res['elapsed_wall_sec']}s) ===")
    print(f"  Final frame: {res['final_frame']} | Life: {res['life_point']} | Scripts: {res['scripts_loaded']}")
    print(f"  Errors: runtime={len(res['runtime_errors'])}, script={len(res['script_errors'])}, ep={len(res['ep_errors'])}")
    print(f"  Operators deployed ({len(res['deployed_operators'])}/9): {res['deployed_operators']}")
    print(f"  Skills cast ({len(res['skills_cast'])}/9): {res['skills_cast']}")
    print(f"  West enemies seen: {res['west_enemies_seen']}")
    print(f"  East enemies seen: {res['east_enemies_seen']}")
    print(f"  Checkpoints: {json.dumps(res['checkpoints'], ensure_ascii=False)}")
    print(f"  Director: {json.dumps(res['director'], ensure_ascii=False)}")
    print("  Key Mechanics Metrics:")
    for k in sorted(m.keys()):
        print(f"    {k}: {m[k]}")
    if res["runtime_errors"] or res["script_errors"] or res["ep_errors"]:
        print("  ERRORS:", res["runtime_errors"], res["script_errors"], res["ep_errors"])


def verify_all_checks(bundle: dict[str, Any]) -> list[tuple[str, bool, str]]:
    """Run quantitative pass/fail checks across main_battle (+ edge_probe & determinism when present)."""
    mb = bundle["main_battle"]
    m = mb["metrics"]
    em = (bundle.get("edge_probe") or {}).get("metrics") or {}
    cp = mb["checkpoints"]
    dr = mb["director"]

    def _max_m(key: str) -> float:
        return max(float(m.get(key, 0.0)), float(em.get(key, 0.0)))

    resp = cp.get("p2_respawn_after_withdraw") or {}
    all_9_zero_cd = all(float(resp.get(cid, -1.0)) == 0.0 for cid in SQUAD_9_OPERATOR_IDS)

    all_events: list[dict[str, Any]] = list(mb.get("events") or [])
    ep_bundle = bundle.get("edge_probe") or {}
    for pk in ("probe_a_tonglei_clean", "probe_b_cross_pool"):
        if isinstance(ep_bundle.get(pk), dict):
            all_events.extend(ep_bundle[pk].get("events") or [])

    # Verify exact numerical EP_RESISTANCE reduction (`30 -> 45 -> 60 -> 75`) on Kristen's raw 300.0 Disorder EP!
    krst_tonglei_steps: dict[int, list[float]] = {}
    for ev in all_events:
        if ev.get("ev") == "tonglei_gain" and ev.get("sourceId") == "char_krst":
            r_used = int(round(float(ev.get("epResUsed", -1))))
            krst_tonglei_steps.setdefault(r_used, []).append(float(ev.get("epVal", 0.0)))
    ep_res_math_pairs = {
        r: (round(vals[0], 1), round(300.0 * (1.0 - r / 100.0), 1))
        for r, vals in sorted(krst_tonglei_steps.items())
        if vals
    }
    ep_res_math_ok = len(ep_res_math_pairs) >= 3 and all(
        abs(obs - exp) <= 1.0 for obs, exp in ep_res_math_pairs.values()
    )

    # Verify reset returns to 30 (NOT 0!)
    reset_events = [ev for ev in all_events if ev.get("ev") == "tonglei_reset"]
    reset_to_30_ok = len(reset_events) >= 1 and all(
        abs(float(ev.get("afterRes", -1.0)) - 30.0) <= 0.5 for ev in reset_events
    )

    # Verify 70% unblocked Phys/Mag DR ON (~0.30), OFF (~1.00), and Pure/Elem bypass (>=0.99)
    dr_on_ratios = [
        float(ev["ratio"]) for ev in all_events if ev.get("ev") == "tonglei_dr_sample" and ev.get("kind") == "phys_mag_on"
    ]
    dr_off_ratios = [
        float(ev["ratio"]) for ev in all_events if ev.get("ev") == "tonglei_dr_sample" and ev.get("kind") == "phys_mag_off"
    ]
    dr_bypass_ratios = [
        float(ev["ratio"]) for ev in all_events if ev.get("ev") == "tonglei_dr_sample" and ev.get("kind") == "elem_pure_bypass_while_on"
    ]
    dr_70_ok = (
        len(dr_on_ratios) >= 1
        and all(0.28 <= r <= 0.32 for r in dr_on_ratios)
        and len(dr_off_ratios) >= 1
        and all(0.95 <= r <= 1.05 for r in dr_off_ratios)
        and len(dr_bypass_ratios) >= 1
        and all(r >= 0.98 for r in dr_bypass_ratios)
    )

    # Verify 2026 EX Boss Stats (`P1: 80000 / epRes 30 / 680*2=1360 melee`, `P2: 130000 / epRes 30`)
    p1_born_evs = [ev for ev in (mb.get("events") or []) if ev.get("ev") == "boss_p1_born"]
    p2_born_evs = [ev for ev in (mb.get("events") or []) if ev.get("ev") == "boss_p2_born"]
    ex_stats_ok = (
        len(p1_born_evs) >= 1
        and abs(float(p1_born_evs[0].get("maxHp", 0)) - 80000.0) < 1.0
        and abs(float(p1_born_evs[0].get("epRes", 0)) - 30.0) < 0.5
        and len(p2_born_evs) >= 1
        and abs(float(p2_born_evs[0].get("maxHp", 0)) - 130000.0) < 1.0
        and abs(float(p2_born_evs[0].get("epRes", 0)) - 30.0) < 0.5
    )

    # Verify Scheme B strictly cast-level ATTACK/COMBAT (0 rebound self-nuke) + non-stacking 1.3x weak[limit]
    backlash_evs = [ev for ev in (mb.get("events") or []) if ev.get("ev") == "enemy_disorder_backlash"]
    scheme_b_clean_ok = (
        len(backlash_evs) >= 1
        and all(int(ev.get("familyGroup", -1)) in (0, 1) for ev in backlash_evs)
        and all(
            abs(float(t.get("weakScale", 0.0)) - 1.3) < 1e-4
            for ev in backlash_evs
            for t in (ev.get("targets") or [])
        )
    )

    # Verify P2 Landing 10% Max HP official `shield_all` Barrier (13,000) granted, absorbed, and cleared on Takeoff!
    p2_landed_evs = [ev for ev in all_events if ev.get("ev") == "boss_p2_landed"]
    p2_takeoff_evs = [ev for ev in all_events if ev.get("ev") == "boss_p2_takeoff"]
    barrier_ok = (
        m.get("p2_landing_barrier_grants", 0) >= 1
        and len(p2_landed_evs) >= 1
        and all(bool(ev.get("barrierActive")) and abs(float(ev.get("barrierAmt", 0.0)) - 13000.0) < 1.0 for ev in p2_landed_evs)
        and m.get("p2_landing_barrier_absorb_hits", 0) >= 1
        and m.get("p2_takeoff_barrier_clear_calls", 0) >= 2
        and all(not bool(ev.get("barrierAfter", True)) for ev in p2_takeoff_evs)
    )

    # Verify 4-Way Rebound 2.0s Invincibility (active + 0 HP loss + non-freezing movement!)
    rebound_evs = [ev for ev in (mb.get("events") or []) if ev.get("ev") == "boss_rebound_currents"]
    rebound_invi_ok = (
        m.get("rebound_invincible_procs", 0) >= 3
        and _max_m("rebound_invincible_verified_active") >= 1
        and _max_m("rebound_invincible_zero_hp_loss_checks") >= 1
        and _max_m("rebound_invincible_moved_while_invi") >= 1
        and len(rebound_evs) >= 3
        and all(bool(ev.get("invincibleApplied")) and abs(float(ev.get("invincibleSec", 0.0)) - 2.0) < 1e-3 for ev in rebound_evs)
    )

    # Verify Eased Sky Dive + Overhead Anticipation Lift (+1.25) + Rapid Meteor Slam (0.0 at OnAttack)
    descent_evs = [ev for ev in (mb.get("events") or []) if ev.get("ev") == "boss_p2_descent_start"]
    slam_evs = [ev for ev in (mb.get("events") or []) if ev.get("ev") == "boss_p2_meteor_slam"]
    zhuize_evs = [ev for ev in (mb.get("events") or []) if ev.get("ev") == "boss_p2_zhuize"]
    dive_lift_slam_ok = (
        len(descent_evs) >= 1
        and all(
            ev.get("diveEasing") == "ease_in_out_cubic" and 0.44 <= float(ev.get("diveDurationSec", 0.0)) <= 0.71
            for ev in descent_evs
        )
        and len(slam_evs) >= 1
        and all(float(ev.get("apexHeight", 0.0)) >= 1.15 and ev.get("slamEasing") == "ease_in_cubic" for ev in slam_evs)
        and len(zhuize_evs) >= 1
        and all(float(ev.get("impactHeight", 99.0)) <= 0.15 for ev in zhuize_evs)
    )

    checks: list[tuple[str, bool, str]] = [
        (
            "zero_errors",
            len(mb["runtime_errors"]) == 0
            and len(mb["script_errors"]) == 0
            and len(mb["ep_errors"]) == 0
            and len((bundle.get("edge_probe") or {}).get("runtime_errors") or []) == 0
            and len((bundle.get("edge_probe") or {}).get("script_errors") or []) == 0
            and len((bundle.get("edge_probe") or {}).get("ep_errors") or []) == 0,
            f"main=({len(mb['runtime_errors'])},{len(mb['script_errors'])},{len(mb['ep_errors'])})",
        ),
        (
            "squad_9_clean_deployed_and_skills",
            set(SQUAD_9_OPERATOR_IDS).issubset(set(mb["deployed_operators"]))
            and set(SQUAD_9_OPERATOR_IDS).issubset(set(mb["skills_cast"]))
            and "char_4247_oxi" not in SQUAD_9_OPERATOR_IDS
            and "char_1035_wisdel" not in SQUAD_9_OPERATOR_IDS,
            f"deployed={len(mb['deployed_operators'])}/9, skills={len(mb['skills_cast'])}/9, squad={SQUAD_9_OPERATOR_IDS}",
        ),
        (
            "ex_2026_boss_stats",
            ex_stats_ok,
            f"P1=({p1_born_evs[0].get('maxHp') if p1_born_evs else 0}, epRes={p1_born_evs[0].get('epRes') if p1_born_evs else 0}), P2=({p2_born_evs[0].get('maxHp') if p2_born_evs else 0}, epRes={p2_born_evs[0].get('epRes') if p2_born_evs else 0})",
        ),
        (
            "p1_chain_3hop_diag_no_backtrack",
            m.get("p1_chain_triple_hit_volleys", 0) >= 1
            and m.get("p1_chain_diagonal_hops", 0) >= 1
            and m.get("p1_chain_backtracks", 0) == 0
            and all(
                bool(ev.get("validCheb", False))
                for ev in (mb.get("events") or [])
                if ev.get("ev") == "boss_p1_chain_volley"
            ),
            f"triples={m.get('p1_chain_triple_hit_volleys', 0)}, diag={m.get('p1_chain_diagonal_hops', 0)}, backtracks={m.get('p1_chain_backtracks', 0)}, validCheb={all(bool(ev.get('validCheb', False)) for ev in (mb.get('events') or []) if ev.get('ev') == 'boss_p1_chain_volley')}",
        ),
        (
            "p1_melee_physical_200pct",
            m.get("boss_p1_melee_hits", 0) >= 1
            and all(
                int(ev.get("dmgType", 0)) == 1 and abs(float(ev.get("originAtk", 0.0)) - 1360.0) < 1.0
                for ev in (mb.get("events") or [])
                if ev.get("ev") == "boss_p1_melee_hit"
            ),
            f"melee_hits={m.get('boss_p1_melee_hits', 0)}, dmg_total={round(float(m.get('boss_p1_melee_dmg_total', 0.0)), 1)}, originAtks={[ev.get('originAtk') for ev in (mb.get('events') or []) if ev.get('ev') == 'boss_p1_melee_hit'][:3]}",
        ),
        (
            "boss_150pct_vs_disorder_break",
            m.get("boss_disorder_150pct_procs", 0) >= 1,
            f"procs={m.get('boss_disorder_150pct_procs', 0)}",
        ),
        (
            "tonglei_ep_res_30_to_75_math_and_reset_30",
            _max_m("tonglei_max_res") >= 75.0
            and _max_m("tonglei_cap_75_reached") >= 1
            and _max_m("tonglei_reset_on_block") >= 1
            and _max_m("tonglei_reset_on_break_nonzero") >= 1
            and ep_res_math_ok
            and reset_to_30_ok,
            f"max_res={_max_m('tonglei_max_res')}, cap75={_max_m('tonglei_cap_75_reached')}, blk_rst={_max_m('tonglei_reset_on_block')}, brk_rst={_max_m('tonglei_reset_on_break_nonzero')}, reset30={reset_to_30_ok}, krst_ep_obs_vs_exp={ep_res_math_pairs}",
        ),
        (
            "tonglei_unblocked_70pct_dr_and_bypass",
            dr_70_ok
            and _max_m("tonglei_dr_off_blocked") >= 1
            and _max_m("tonglei_dr_off_break") >= 1,
            f"on_ratios={dr_on_ratios[:4]}, off_ratios={dr_off_ratios[:4]}, bypass_ratios={dr_bypass_ratios[:4]}, off_blk={_max_m('tonglei_dr_off_blocked')}, off_brk={_max_m('tonglei_dr_off_break')}",
        ),
        (
            "p2_landing_barrier_10pct_and_takeoff_clear",
            barrier_ok,
            f"grants={m.get('p2_landing_barrier_grants', 0)}, amt={m.get('p2_landing_barrier_last_granted', 0)}, absorb_hits={m.get('p2_landing_barrier_absorb_hits', 0)}, absorbed={round(float(m.get('p2_landing_barrier_absorbed_total', 0.0)), 1)}, finishes={m.get('p2_landing_barrier_finishes', 0)}, clear_calls={m.get('p2_takeoff_barrier_clear_calls', 0)}, clear_nonzero={_max_m('p2_takeoff_barrier_cleared_nonzero')}",
        ),
        (
            "p2_eased_dive_lift_and_meteor_slam",
            dive_lift_slam_ok,
            f"dives={len(descent_evs)} ({[ev.get('diveDurationSec') for ev in descent_evs][:3]}), apexH={[ev.get('apexHeight') for ev in slam_evs][:3]}, impactH={[ev.get('impactHeight') for ev in zhuize_evs][:3]}",
        ),
        (
            "shewei_takeoff_and_landing",
            m.get("shewei_takeoff_procs", 0) >= 1
            and m.get("shewei_landing_procs", 0) >= 1
            and abs(float(m.get("shewei_last_atk_after", 0)) - 0.5 * float(m.get("shewei_last_atk_before", 1))) < 1.0,
            f"takeoff={m.get('shewei_takeoff_procs', 0)}, landing={m.get('shewei_landing_procs', 0)}, {m.get('shewei_last_atk_before')}->{m.get('shewei_last_atk_after')}",
        ),
        (
            "p1_to_p2_20s_revive_dual_arena_switch",
            m.get("boss_p1_revive_elapsed_frames", 0) >= 599
            and m.get("boss_p1_ascended", 0) >= 1
            and all_9_zero_cd
            and int(cp.get("p2_west_nonboss_after_clear", 99)) == 0
            and float((cp.get("p1_init_probe") or {}).get("cam_x", 0)) <= -7.0
            and float((cp.get("p2_west_wait_probe") or {}).get("cam_x", 0)) <= -7.0
            and float((cp.get("p2_post_pan_probe") or {}).get("cam_x", 0)) >= 7.5
            and float((cp.get("p2_final_probe") or {}).get("cam_x", 0)) >= 7.5
            and dr.get("camera_moves", 0) >= 1
            and dr.get("lighting_updates", 0) >= 1
            and dr.get("audio_switches", 0) >= 1
            and dr.get("branch_triggers", 0) >= 1,
            f"revive_f={m.get('boss_p1_revive_elapsed_frames')}, asc={m.get('boss_p1_ascended')}, west_left={cp.get('p2_west_nonboss_after_clear')}, zero_cd={all_9_zero_cd}, cam={cp.get('p1_init_probe',{}).get('cam_x')}->{cp.get('p2_west_wait_probe',{}).get('cam_x')}->{cp.get('p2_post_pan_probe',{}).get('cam_x')}",
        ),
        (
            "east_shu_and_yan_waves",
            {"enemy_1390_dhsbr", "enemy_1391_dhbow", "enemy_1392_dhshld", "enemy_1394_dhzts", "enemy_1395_dhxts", "enemy_2103_dykens", "enemy_2104_dycast", "enemy_10165_tjggb"}.issubset(
                set(mb["east_enemies_seen"])
            ),
            f"east_count={len(mb['east_enemies_seen'])}",
        ),
        (
            "cropland_linear_conduction_and_boss_tongming",
            _max_m("water_conduction_polluted_pulses") >= 1
            and _max_m("water_conduction_ally_hits") >= 1
            and _max_m("boss_tongming_ally_hits") >= 1
            and (not em or (_max_m("water_conduction_cross_pool_skipped") >= 1 and _max_m("water_conduction_clean_zero_pulses") >= 1)),
            f"polluted_pulses={_max_m('water_conduction_polluted_pulses')}, ally_hits={_max_m('water_conduction_ally_hits')}, tongming_hits={_max_m('boss_tongming_ally_hits')}, dedup={_max_m('water_conduction_nonstack_dedup')}, clean_zero={_max_m('water_conduction_clean_zero_pulses')}, cross_skip={_max_m('water_conduction_cross_pool_skipped')}",
        ),
        (
            "p2_sky_descent_zhuize_melee3_retakeoff",
            m.get("p2_sky_atk_stack_gains", 0) >= 1
            and m.get("p2_sky_cross_casts", 0) >= 2
            and m.get("p2_zhuize_tremble_applied", 0) >= 1
            and m.get("p2_melee_combo_full_3hits", 0) >= 1
            and m.get("p2_takeoff_count", 0) >= 2
            and m.get("p2_retakeoff_init_stack", 0) >= 1
            and m.get("boss_p2_defeated", 0) >= 1,
            f"stacks_max={_max_m('p2_max_atk_stacks')}, cross={m.get('p2_sky_cross_casts')}, zhuize_tremble={m.get('p2_zhuize_tremble_applied')}, melee3={m.get('p2_melee_combo_full_3hits')}, takeoffs={m.get('p2_takeoff_count')}, retakeoff_init={m.get('p2_retakeoff_init_stack')}, defeated={m.get('boss_p2_defeated')}",
        ),
        (
            "p2_native_landing_skill_and_on_target_killed",
            m.get("p2_landing_skill_casts", 0) >= 2
            and m.get("p2_landing_skill_finishes", 0) >= 2
            and m.get("p2_landing_skill_fallback", 0) == 0
            and m.get("boss_p2_ally_kills", 0) >= 1
            and m.get("p2_kill_stack_drops", 0) >= 1
            and all(
                not (int(ev.get("col", -1)) == 22 and int(ev.get("row", -1)) in (2, 3, 4))
                for ev in (mb.get("events") or [])
                if ev.get("ev") == "boss_p2_landed"
            ),
            f"skill_casts={m.get('p2_landing_skill_casts', 0)}, skill_fin={m.get('p2_landing_skill_finishes', 0)}, fallback={m.get('p2_landing_skill_fallback', 0)}, kills={m.get('boss_p2_ally_kills', 0)}, kill_drops={m.get('p2_kill_stack_drops', 0)}",
        ),
        (
            "p2_4way_rebound_currents_and_2s_invincible",
            m.get("rebound_volleys", 0) >= 3
            and (m.get("rebound_volleys", 0) + m.get("rebound_cooldown_skipped", 0)) >= 4
            and rebound_invi_ok
            and m.get("rebound_pillar_uid_count", 0) == 4
            and m.get("rebound_bounce_highland", 0) >= 1
            and m.get("rebound_bounce_obstacle", 0) >= 1
            and m.get("rebound_bounce_source", 0) >= 1
            and m.get("rebound_ally_hits", 0) >= 1,
            f"volleys={m.get('rebound_volleys')} (+{m.get('rebound_cooldown_skipped', 0)} cd_skip), invi={m.get('rebound_invincible_procs', 0)} (active={_max_m('rebound_invincible_verified_active')}, 0hp_loss={_max_m('rebound_invincible_zero_hp_loss_checks')}, moved={_max_m('rebound_invincible_moved_while_invi')}), bounces={m.get('rebound_bounces_total')} (hi={m.get('rebound_bounce_highland')}, obs={m.get('rebound_bounce_obstacle')}, src={m.get('rebound_bounce_source')}, bnd={m.get('rebound_bounce_bounds', 0)}), pillars={m.get('rebound_pillar_uid_count')}, hits={m.get('rebound_ally_hits')}",
        ),
        (
            "disorder_scheme_b_cast_only_nonstack_weak_and_ally_palsy",
            scheme_b_clean_ok
            and m.get("enemy_disorder_procs", 0) >= 1
            and m.get("enemy_disorder_triple_target_procs", 0) >= 1
            and m.get("enemy_disorder_fragile_applied", 0) >= 1
            and _max_m("ally_disorder_palsy_cancels") >= 1,
            f"procs={m.get('enemy_disorder_procs')}, triples={m.get('enemy_disorder_triple_target_procs')}, fragile_1.3x={m.get('enemy_disorder_fragile_applied')}, famGroups={sorted({ev.get('familyGroup') for ev in backlash_evs})}, ally_palsy={_max_m('ally_disorder_palsy_cancels')}",
        ),
    ]
    if "edge_probe" in bundle and isinstance(bundle["edge_probe"].get("probe_c_landing_priority"), dict):
        pc = bundle["edge_probe"]["probe_c_landing_priority"]
        checks.append(
            (
                "p2_landing_priority_op_gt_summon_gt_skip_and_unblocked_chain",
                pc.get("skipped_while_no_ground", 0) >= 1
                and pc.get("landings_while_no_ground", 99) == 0
                and bool(pc.get("summon_tier_seen"))
                and bool(pc.get("op_tier_seen"))
                and (bool(pc.get("p2_unblocked_chain_seen")) or _max_m("p2_chain_volleys") >= 1),
                f"skip={pc.get('skipped_while_no_ground')}, landings_no_ground={pc.get('landings_while_no_ground')}, summon_tier={pc.get('summon_tier_seen')}, op_tier={pc.get('op_tier_seen')}, p2_chain={pc.get('p2_unblocked_chain_seen')} (volleys={_max_m('p2_chain_volleys')})",
            )
        )
    if "determinism" in bundle:
        det = bundle["determinism"]
        checks.append(
            (
                "determinism_w1_fast_eq_w2_realtime",
                bool(det.get("zero_diff_pass")),
                f"fast={det.get('fast_frame')}f vs rt={det.get('realtime_frame')}f, m_diffs={len(det.get('metric_diffs') or {})}, ev_diff={det.get('event_diff')}",
            )
        )
    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Boss「司霆惊蛰」28×8 Dual-Arena Battle Runner & Verification Harness")
    parser.add_argument("--slot", default="w1", help="Worker slot (default: w1)")
    parser.add_argument("--mode", default="fast", choices=["fast", "realtime"], help="Step mode")
    parser.add_argument("--seed", type=int, default=20261226, help="Deterministic RNG seed")
    parser.add_argument("--max-frames", type=int, default=8400, help="Max battle frames")
    parser.add_argument("--edge-probe", action="store_true", help="Also run focused clean/polluted/kill edge probe")
    parser.add_argument("--verify-determinism", action="store_true", help="Compare w1 fast == w2 realtime (0 diffs)")
    parser.add_argument("--json-out", default="", help="Optional JSON telemetry output path")
    args = parser.parse_args(argv)

    TMP_OUT_DIR.mkdir(parents=True, exist_ok=True)
    res = run_full_battle(
        worker_slot=args.slot,
        step_mode=args.mode,
        seed=args.seed,
        max_frames=args.max_frames,
    )

    out_bundle: dict[str, Any] = {"main_battle": res}
    if args.edge_probe:
        edge = run_cropland_isolation_and_edge_probe(worker_slot=args.slot, seed=args.seed + 1)
        out_bundle["edge_probe"] = edge
        print("\n=== Edge Probe Metrics ===")
        for k in sorted(edge["metrics"].keys()):
            print(f"  {k}: {edge['metrics'][k]}")

    if args.verify_determinism:
        print("\n=== Running Determinism Comparison: w1 fast vs w2 realtime ===", flush=True)
        det = run_determinism_check(slot_fast="w1", slot_rt="w2", seed=args.seed + 2, stop_frame=1050)
        print(
            f"  Determinism ({det['stop_frame']}f): fast={det['fast_frame']}f ({det['fast_wall_sec']}s) vs "
            f"rt={det['realtime_frame']}f ({det['realtime_wall_sec']}s), "
            f"metrics={det['metric_count']}, events={det['event_count']}, "
            f"metric_diffs={len(det['metric_diffs'])}, event_diff={det['event_diff']}, "
            f"PASS={det['zero_diff_pass']}",
            flush=True,
        )
        if det["metric_diffs"]:
            print("  METRIC DIFFS:", det["metric_diffs"], flush=True)
        out_bundle["determinism"] = det

    out_path = Path(args.json_out) if args.json_out else (TMP_OUT_DIR / "last_run_telemetry.json")
    checks = verify_all_checks(out_bundle)
    out_bundle["checks"] = [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks]
    out_path.write_text(json.dumps(out_bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("\n=== VERIFICATION CHECKLIST ===", flush=True)
    all_ok = True
    for name, ok, detail in checks:
        mark = "PASS" if ok else "FAIL"
        if not ok:
            all_ok = False
        print(f"  [{mark}] {name}: {detail}", flush=True)
    print(f"\nSaved telemetry -> {out_path}", flush=True)
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
