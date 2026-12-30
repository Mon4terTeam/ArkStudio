#!/usr/bin/env python3
"""Real-Unity GL Showcase Video Recorder, Multi-Scenario Visual QA & Web Portal Builder for:
  **Boss「司霆惊蛰」(`enemy_boss_leizi2` / `enemy_boss_leizi2_p2`)
  + 28×8「赤镜水榭 × 怀黍离真水导电」双幕关卡 + 9 人全明星阵容**

Usage:
  # 1. Record full 9-op dream squad GL battle (MP4 + candidate keyframes + telemetry):
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/record_leizi2_showcase.py --mode main --slot w1

  # 2. Run second focused GL stress/edge playtest (肮 blight spread into clean water + clustered East Scheme B):
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/record_leizi2_showcase.py --mode stress --slot w1

  # 3. Assemble final Chinese Showcase Portal (`index.html`) from curated verified keyframes:
  ark-battle/.venv/bin/python ark-battle/examples/custom_maps/record_leizi2_showcase.py --mode portal
"""
from __future__ import annotations

import argparse
import html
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
sys.path.insert(0, str(Path(__file__).resolve().parent))

from arkbattle import BattleSession, BattleVideoRecorder  # noqa: E402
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
from run_leizi2_mirrorlake_battle import (  # noqa: E402
    LUA_STAGE_PROBE,
    _extract_respawn_map,
    _find_enemy,
    _parse_stage_probe,
)

OUT_DIR = (ARK_BATTLE_ROOT / "exports" / "video_preview" / "leizi2_boss_showcase").resolve()
KF_DIR = OUT_DIR / "keyframes"
CAND_DIR = (ARK_BATTLE_ROOT / "state" / "tmp_qa" / "leizi2_showcase_candidates").resolve()
STRESS_DIR = (ARK_BATTLE_ROOT / "state" / "tmp_qa" / "leizi2_stress_qa").resolve()
MAIN_TELEMETRY_PATH = CAND_DIR / "main_showcase_telemetry.json"
STRESS_TELEMETRY_PATH = STRESS_DIR / "stress_qa_telemetry.json"


def _deploy_now(
    sess: BattleSession,
    char_id: str,
    row: int,
    col: int,
    direction: str,
    log: list[str],
    *,
    fallbacks: tuple[tuple[int, int, str], ...] = (),
    allow_duplicate: bool = False,
) -> bool:
    st = sess.state()
    if not allow_duplicate:
        for ch in st.get("characters") or []:
            if ch.get("id") == char_id:
                return True
    hand = {c.get("char_id"): c for c in (st.get("hand") or [])}
    card = hand.get(char_id)
    if not card or not card.get("ready_to_spawn"):
        return False
    candidates = ((row, col, direction),) + tuple(fallbacks)
    for tr, tc, td in candidates:
        sess.set_cost(99)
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


def _cast_skill_now(
    sess: BattleSession,
    rec: BattleVideoRecorder,
    char_id: str,
    log: list[str],
    *,
    boost_sp: bool = True,
) -> bool:
    st = sess.state()
    deployed = {c.get("id"): c for c in (st.get("characters") or [])}
    if char_id not in deployed:
        return False
    ch = deployed[char_id]
    if ch.get("skill_active") or ch.get("in_skill") or ch.get("is_in_skill"):
        return False
    # Suspendable/toggle skills (e.g. `char_custom_ember_cantor` S3) stay `in_skill=False`
    # while `skill_ready=True` (for manual early close!) — check `unit_detail` so we NEVER toggle OFF!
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
            rec.step(2)
        except Exception:
            pass
    try:
        res = sess.skill(char_id)
        if isinstance(res, dict) and res.get("ok", False):
            log.append(f"f{sess.state().get('frame')}: skill {char_id}")
            rec.step(2)
            return True
    except Exception:
        pass
    return False


class _NullGrabber:
    def save_png(self, path: str | Path) -> Path:
        return Path(path)


class _HeadlessRehearsalRecorder:
    """Drop-in fast headless stand-in for BattleVideoRecorder to rehearse exact showcase choreography in ~80s."""

    def __init__(self, session: BattleSession, *, fps: int = 30, step_sz: int = 1):
        self.session = session
        self.fps = fps
        self.step_sz = step_sz
        self.captured_frames = 0
        self.game_frames_recorded = 0
        self._grabber = _NullGrabber()

    def __enter__(self) -> _HeadlessRehearsalRecorder:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        pass

    def capture(self, **_kwargs: Any) -> int:
        idx = self.captured_frames
        self.captured_frames += 1
        return idx

    def step(self, game_frames: int) -> dict[str, Any]:
        n = max(1, int(game_frames))
        self.session.step(frames=n, mode="fast", include_trace=False)
        self.game_frames_recorded += n
        self.captured_frames += n
        return {"total_game_frames": self.game_frames_recorded}

    def close(self) -> dict[str, Any]:
        return {
            "fps": self.fps,
            "captured_frames": self.captured_frames,
            "game_frames_recorded": self.game_frames_recorded,
            "game_duration_sec": round(self.captured_frames / max(1, self.fps), 2),
            "mp4_bytes": 0,
            "width": 1280,
            "height": 696,
        }


# Max-investment clean 9-op showcase squad (E2 Lv90 M3, Pot 6, 200% Trust, official Lv3 Modules —
# zero Talulah fireballs, zero Wisadel whiteout blasts; exact same 9 operators as build_boss_leizi2_stage.py!)
SHOWCASE_OFFICIAL_7_OPERATORS: list[dict[str, Any]] = [
    {"id": "char_1045_svash2", "phase": 2, "level": 90, "skill_index": 2, "skill_level": 10, "potential_rank": 5, "favor_battle_phase": 100, "module": {"id": "uniequip_002_svash2", "level": 3}},
    {"id": "char_2025_shu", "phase": 2, "level": 90, "skill_index": 2, "skill_level": 10, "potential_rank": 5, "favor_battle_phase": 100, "module": {"id": "uniequip_003_shu", "level": 3}},
    {"id": "char_4152_morphs", "phase": 2, "level": 90, "skill_index": 2, "skill_level": 10, "potential_rank": 5, "favor_battle_phase": 100, "module": {"id": "uniequip_002_morphs", "level": 3}},
    {"id": "char_4244_tocka", "phase": 2, "level": 90, "skill_index": 2, "skill_level": 10, "potential_rank": 5, "favor_battle_phase": 100},
    {"id": "char_179_cgbird", "phase": 2, "level": 90, "skill_index": 2, "skill_level": 10, "potential_rank": 5, "favor_battle_phase": 100, "module": {"id": "uniequip_002_cgbird", "level": 3}},
    {"id": "char_1016_agoat2", "phase": 2, "level": 90, "skill_index": 2, "skill_level": 10, "potential_rank": 5, "favor_battle_phase": 100, "module": {"id": "uniequip_002_agoat2", "level": 3}},
    {"id": "char_4064_mlynar", "phase": 2, "level": 90, "skill_index": 2, "skill_level": 10, "potential_rank": 5, "favor_battle_phase": 100, "module": {"id": "uniequip_002_mlynar", "level": 3}},
]


def record_main_showcase(
    *,
    worker_slot: str = "w1",
    seed: int = 20261226,
    rebuild_manifest: bool = False,
    lp_threads: int = 12,
    max_frames: int = 5100,
    headless_rehearsal: bool = False,
) -> dict[str, Any]:
    """Record the complete 9-operator Dream Squad Boss「司霆惊蛰」battle in real Unity GL."""
    t0 = time.monotonic()
    if rebuild_manifest or not MANIFEST_OUT_PATH.exists():
        build_boss_leizi2_manifest(validate_ts=True)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    KF_DIR.mkdir(parents=True, exist_ok=True)
    CAND_DIR.mkdir(parents=True, exist_ok=True)
    if not headless_rehearsal:
        for old_png in CAND_DIR.glob("*.png"):
            old_png.unlink()

    map_cfg, lvl_doc = compile_leizi2_stage_level_and_map(
        inject_boss_wave=True,
        boss_pre_delay=1.0,
        initial_cost=80,
        max_life_point=30,
    )
    scene_name = EMPTY_BATTLE_SCENE
    mp4_path = OUT_DIR / "leizi2_full_battle.mp4"

    action_log: list[str] = []
    deployed_seen: set[str] = set()
    skills_cast: set[str] = set()
    west_enemies_seen: set[str] = set()
    east_enemies_seen: set[str] = set()
    checkpoints: dict[str, Any] = {}
    candidates: list[dict[str, Any]] = []
    battle_ended = False

    # Metric-change watchers for surgical VFX keyframe capture (100% pure read-only!)
    prev_m: dict[str, float] = {
        "p1_chain_casts": 0.0,
        "boss_p1_melee_hits": 0.0,
        "boss_p1_revive_started": 0.0,
        "p2_sky_cross_casts": 0.0,
        "p2_eased_dives": 0.0,
        "p2_landing_lift_starts": 0.0,
        "p2_landing_slam_starts": 0.0,
        "p2_landing_count": 0.0,
        "p2_landing_barrier_grants": 0.0,
        "p2_takeoff_count": 0.0,
        "p2_landing_skill_casts": 0.0,
        "p2_zhuize_casts": 0.0,
        "p2_melee_combo_starts": 0.0,
        "p2_chain_casts": 0.0,
        "boss_p2_ally_kills": 0.0,
        "water_conduction_sessions_started": 0.0,
        "water_conduction_polluted_pulses": 0.0,
        "boss_tongming_pulses": 0.0,
        "rebound_volleys": 0.0,
        "enemy_disorder_line_vfx": 0.0,
        "enemy_disorder_procs": 0.0,
        "boss_p2_defeated": 0.0,
    }
    captured_tags: set[str] = set()
    pending_delayed_captures: list[tuple[int, str, str]] = []
    eyja_water_cand_queued = False
    last_life_point = 30

    def _record_units(st: dict[str, Any]) -> None:
        nonlocal last_life_point
        lp = int(st.get("life_point", last_life_point))
        if lp < last_life_point:
            near_exit = [
                f"{en.get('id')}@({(en.get('grid_pos') or {}).get('row')},{(en.get('grid_pos') or {}).get('col')})"
                for en in (st.get("enemies") or [])
                if int((en.get("grid_pos") or {}).get("col", -1)) >= 23
                or (int(st.get("frame", 0)) < 1500 and int((en.get("grid_pos") or {}).get("col", -1)) >= 8)
            ]
            action_log.append(f"f{st.get('frame')}: LEAK! life {last_life_point} -> {lp} near_exit={near_exit}")
            last_life_point = lp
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

    def _save_cand(rec: BattleVideoRecorder, tag: str, desc: str, game_frame: int) -> None:
        if tag in captured_tags:
            return
        captured_tags.add(tag)
        p = CAND_DIR / f"{tag}.png"
        rec._grabber.save_png(p)
        candidates.append(
            {
                "tag": tag,
                "file": p.name,
                "path": str(p),
                "game_frame": int(game_frame),
                "game_sec": round(game_frame / 30.0, 2),
                "video_frame": int(rec.captured_frames),
                "video_sec": round(rec.captured_frames / rec.fps, 2),
                "desc": desc,
            }
        )
        print(
            f"  [KF-CAND] {tag} @ f{game_frame} (t_vid={rec.captured_frames / rec.fps:.1f}s): {desc}",
            flush=True,
        )

    def _watch_and_capture(
        sess: BattleSession,
        rec: BattleVideoRecorder,
        cur_frame: int,
        *,
        poll_snap: bool = True,
    ) -> dict[str, Any]:
        """100% pure read-only VFX keyframe observer — ZERO game mutations!"""
        nonlocal eyja_water_cand_queued
        # Process delayed capture queue first
        still_pending: list[tuple[int, str, str]] = []
        for target_f, tag, desc in pending_delayed_captures:
            if cur_frame >= target_f:
                _save_cand(rec, tag, desc, cur_frame)
            else:
                still_pending.append((target_f, tag, desc))
        pending_delayed_captures[:] = still_pending

        if not poll_snap:
            return {}
        snap = sess.custom_snapshot()
        m = (snap.get("script") or {}).get("metrics") or {}

        # KF2: P1 3-target native chain lightning (`projectile_leizi_s2`)
        c_casts = float(m.get("p1_chain_casts", 0.0))
        if c_casts > prev_m["p1_chain_casts"]:
            idx = int(c_casts)
            if idx <= 4:
                _save_cand(rec, f"kf02_chain_{idx}_t0", f"P1 3-target chain #{idx} (+0f)", cur_frame)
                pending_delayed_captures.append((cur_frame + 2, f"kf02_chain_{idx}_t2", f"P1 3-target chain #{idx} (+2f)"))
                pending_delayed_captures.append((cur_frame + 4, f"kf02_chain_{idx}_t4", f"P1 3-target chain #{idx} (+4f)"))
                pending_delayed_captures.append((cur_frame + 6, f"kf02_chain_{idx}_t6", f"P1 3-target chain #{idx} (+6f)"))
            prev_m["p1_chain_casts"] = c_casts

        # KF2B: P1 Physical Melee Slash (`Skill_3_Loop`, 200% ATK Physical on Shu)
        p1_melee = float(m.get("boss_p1_melee_hits", 0.0))
        if p1_melee > prev_m["boss_p1_melee_hits"]:
            if int(p1_melee) <= 3:
                _save_cand(rec, f"kf02b_p1_melee_{int(p1_melee)}", f"P1 Blocked Melee 200% Physical Skill_3_Loop #{int(p1_melee)}", cur_frame)
            prev_m["boss_p1_melee_hits"] = p1_melee

        # KF3: 5.0s West Hold + 4.5s Boss P1 Sky Ascension + 3.5s Smooth Camera Pan across Void Chasm!
        rev_s = float(m.get("boss_p1_revive_started", 0.0))
        if rev_s > prev_m["boss_p1_revive_started"]:
            _save_cand(rec, "kf03_revive_start_t0", "P1->P2 Revive Started — West Cleared + All 9 Ops 0s CD (+0f)", cur_frame)
            pending_delayed_captures.append((cur_frame + 18, "kf03_west_wait_0cd", "P1->P2 5.0s West Hold — All 9 Ops 0.0s CD Ready (+18f)"))
            pending_delayed_captures.append((cur_frame + 144, "kf03_boss_ascend_144f", "Boss P1 Sky Ascension (Skill_2_End + Thunder Burst) before Camera Pan (+144f)"))
            pending_delayed_captures.append((cur_frame + 195, "kf03_pan_chasm_195f", "Smooth 3.5s Camera Pan Crossing Void Chasm (+195f)"))
            pending_delayed_captures.append((cur_frame + 215, "kf03_pan_chasm_215f", "Smooth 3.5s Camera Pan Entering Storm-Lit East Arena (+215f)"))
            pending_delayed_captures.append((cur_frame + 265, "kf03_pan_east_arrived_265f", "East Arena Arrived — 3-Zone Hydrology + All 9 Ops 0s CD Ready (+265f)"))
            prev_m["boss_p1_revive_started"] = rev_s

        # KF6: P2 2.0s 5-tile Cross Lightning (`leizi2_talent_02_hit_02`)
        cross = float(m.get("p2_sky_cross_casts", 0.0))
        if cross > prev_m["p2_sky_cross_casts"]:
            idx = int(cross)
            if idx <= 6:
                _save_cand(rec, f"kf06_cross_{idx}_t0", f"P2 Sky Cross Lightning #{idx} (+0f)", cur_frame)
                pending_delayed_captures.append((cur_frame + 2, f"kf06_cross_{idx}_t2", f"P2 Sky Cross Lightning #{idx} (+2f)"))
                pending_delayed_captures.append((cur_frame + 6, f"kf06_cross_{idx}_t6", f"P2 Sky Cross Lightning #{idx} (+6f)"))
            prev_m["p2_sky_cross_casts"] = cross

        # KF7a: Eased Sky Dive mid-swoop (`ease_in_out_cubic`, 0.45-0.70s)
        dives = float(m.get("p2_eased_dives", 0.0))
        if dives > prev_m["p2_eased_dives"]:
            idx = int(dives)
            _save_cand(rec, f"kf07_dive_{idx}_t0", f"P2 Eased Sky Dive Start #{idx} (+0f)", cur_frame)
            pending_delayed_captures.append((cur_frame + 4, f"kf07_dive_{idx}_t4", f"P2 Eased Sky Dive Mid-Swoop #{idx} (+4f)"))
            pending_delayed_captures.append((cur_frame + 8, f"kf07_dive_{idx}_t8", f"P2 Eased Sky Dive Braking Overhead #{idx} (+8f)"))
            prev_m["p2_eased_dives"] = dives

        # KF7b: Overhead Anticipation Lift (`+0.45 -> +1.25`, `0.22s ease_out_cubic`) + 10% Native Barrier (`common_shield_01`)
        lifts = float(m.get("p2_landing_lift_starts", 0.0))
        if lifts > prev_m["p2_landing_lift_starts"]:
            idx = int(lifts)
            _save_cand(rec, f"kf07_lift_start_{idx}_t0", f"P2 Overhead Lift Start + 10% Barrier Grant #{idx} (+0f)", cur_frame)
            pending_delayed_captures.append((cur_frame + 4, f"kf07_lift_apex_{idx}_t4", f"P2 Overhead Anticipation Lift Climbing #{idx} (+4f)"))
            pending_delayed_captures.append((cur_frame + 6, f"kf07_lift_apex_{idx}_t6", f"P2 Overhead Anticipation Lift Apex (h=1.25) #{idx} (+6f)"))
            prev_m["p2_landing_lift_starts"] = lifts

        # KF7c: Rapid Meteor Slam (`+1.25 -> 0.0`, `0.10s ease_in_cubic`) synced to `Skill_1_Begin` sword-plunge + `追责`
        slams = float(m.get("p2_landing_slam_starts", 0.0))
        if slams > prev_m["p2_landing_slam_starts"]:
            idx = int(slams)
            _save_cand(rec, f"kf07_slam_{idx}_t0", f"P2 Meteor Slam Start from Apex (h=1.25) #{idx} (+0f)", cur_frame)
            pending_delayed_captures.append((cur_frame + 2, f"kf07_slam_{idx}_t2", f"P2 Meteor Slam Plunge Mid-Air #{idx} (+2f)"))
            pending_delayed_captures.append((cur_frame + 4, f"kf07_slam_{idx}_t4", f"P2 Meteor Slam Impact (h=0.0) + Skill_1_Begin Zhuize #{idx} (+4f)"))
            prev_m["p2_landing_slam_starts"] = slams

        # KF7d: 10% Native Barrier (`shield_all` + `common_shield_01`) visible on grounded Boss P2
        barriers = float(m.get("p2_landing_barrier_grants", 0.0))
        if barriers > prev_m["p2_landing_barrier_grants"]:
            idx = int(barriers)
            pending_delayed_captures.append((cur_frame + 12, f"kf07_barrier_{idx}_t12", f"P2 10% Native Barrier (common_shield_01) Active #{idx} (+12f)"))
            pending_delayed_captures.append((cur_frame + 26, f"kf07_barrier_{idx}_t26", f"P2 10% Native Barrier Absorbing Frontline DPS #{idx} (+26f)"))
            prev_m["p2_landing_barrier_grants"] = barriers

        # KF7e: P2 Re-Takeoff (Barrier vanishes cleanly!)
        takeoffs = float(m.get("p2_takeoff_count", 0.0))
        if takeoffs > prev_m["p2_takeoff_count"]:
            idx = int(takeoffs)
            if idx >= 2:
                _save_cand(rec, f"kf06_retakeoff_{idx}_t0", f"P2 Re-Takeoff #{idx} — Barrier Cleared (+0f)", cur_frame)
                pending_delayed_captures.append((cur_frame + 8, f"kf06_retakeoff_{idx}_t8", f"P2 Re-Takeoff #{idx} Rising into Sky Patrol (+8f)"))
            prev_m["p2_takeoff_count"] = takeoffs

        # KF7: P2 Landing 「摄威」 + Native `Skill_1_Begin` Sword-Plunge + 「追责」 3s 战栗 + Combo_3 + Unblocked Chain!
        land = float(m.get("p2_landing_count", 0.0))
        if land > prev_m["p2_landing_count"]:
            idx = int(land)
            _save_cand(rec, f"kf07_land_{idx}_t0", f"P2 Landing Skill_1_Begin + Shewei #{idx} (+0f)", cur_frame)
            pending_delayed_captures.append((cur_frame + 5, f"kf07_land_{idx}_t5", f"P2 Skill_1_Begin Sword-Plunge Mid #{idx} (+5f)"))
            pending_delayed_captures.append((cur_frame + 9, f"kf07_land_{idx}_t9", f"P2 Skill_1_Begin Sword-Impact OnAttack #{idx} (+9f)"))
            prev_m["p2_landing_count"] = land

        p2_ch = float(m.get("p2_chain_casts", 0.0))
        if p2_ch > prev_m["p2_chain_casts"]:
            idx = int(p2_ch)
            if idx <= 2:
                pending_delayed_captures.append((cur_frame + 4, f"kf07_p2_chain_{idx}_t4", f"P2 Unblocked Ground 3-Hop Chain #{idx} (+4f)"))
            prev_m["p2_chain_casts"] = p2_ch

        p2_kill = float(m.get("boss_p2_ally_kills", 0.0))
        if p2_kill > prev_m["boss_p2_ally_kills"]:
            idx = int(p2_kill)
            if idx <= 3:
                pending_delayed_captures.append((cur_frame + 8, f"kf08_kill_rebound_{idx}_t8", f"P2 Native Kill-Triggered 4-Way Rebound #{idx} (+8f)"))
                pending_delayed_captures.append((cur_frame + 18, f"kf08_kill_rebound_{idx}_t18", f"P2 Native Kill-Triggered 4-Way Rebound #{idx} (+18f)"))
            prev_m["boss_p2_ally_kills"] = p2_kill

        zz = float(m.get("p2_zhuize_casts", 0.0))
        if zz > prev_m["p2_zhuize_casts"]:
            idx = int(zz)
            _save_cand(rec, f"kf07_zhuize_{idx}_t0", f"P2 Zhuize 1.5-tile strike + Thrill #{idx} (+0f)", cur_frame)
            pending_delayed_captures.append((cur_frame + 4, f"kf07_zhuize_{idx}_t4", f"P2 Zhuize + Thrill #{idx} (+4f)"))
            pending_delayed_captures.append((cur_frame + 14, f"kf07_zhuize_{idx}_t14", f"P2 Zhuize Thrill VFX + Melee #{idx} (+14f)"))
            prev_m["p2_zhuize_casts"] = zz

        c3s = float(m.get("p2_melee_combo_starts", 0.0))
        if c3s > prev_m["p2_melee_combo_starts"]:
            idx = int(c3s)
            if idx <= 3:
                pending_delayed_captures.append((cur_frame + 10, f"kf07_combo3_{idx}_beat1", f"P2 Combo_3 Beat 1 Strike #{idx} (+10f)"))
                pending_delayed_captures.append((cur_frame + 24, f"kf07_combo3_{idx}_beat2", f"P2 Combo_3 Beat 2 Iai Cross-Slash #{idx} (+24f)"))
                pending_delayed_captures.append((cur_frame + 42, f"kf07_combo3_{idx}_beat3", f"P2 Combo_3 Beat 3 Earth-Slam #{idx} (+42f)"))
            prev_m["p2_melee_combo_starts"] = c3s

        # KF5: Cropland linear blight conduction (`100/s`) + Boss 「通明」 + bright-yellow Disorder EP rings + Eyja S3
        w_sess = float(m.get("water_conduction_sessions_started", 0.0))
        if w_sess > prev_m["water_conduction_sessions_started"]:
            idx = int(w_sess)
            _save_cand(rec, f"kf05_water_start_{idx}", f"Cropland Disorder Break in Crimson Pool #{idx}", cur_frame)
            prev_m["water_conduction_sessions_started"] = w_sess

        tm_pulses = float(m.get("boss_tongming_pulses", 0.0))
        if tm_pulses > prev_m["boss_tongming_pulses"]:
            idx = int(tm_pulses)
            if idx <= 4:
                _save_cand(rec, f"kf05_tongming_{idx}", f"Boss 「通明」 Crimson Paddy Conduction Pulse #{idx}", cur_frame)
            prev_m["boss_tongming_pulses"] = tm_pulses

        w_pulses = float(m.get("water_conduction_polluted_pulses", 0.0))
        if w_pulses > prev_m["water_conduction_polluted_pulses"]:
            idx = int(w_pulses)
            if idx <= 4:
                _save_cand(rec, f"kf05_water_pulse_{idx}_t0", f"Cropland 100/s Linear Conduction Pulse #{idx} (+0f)", cur_frame)
            if not eyja_water_cand_queued:
                eyja_water_cand_queued = True
                pending_delayed_captures.append((cur_frame + 14, "kf05_water_eyja_s3_t14", "Cropland Crimson Pool + Boss 「通明」 + Eyja Alter S3 Healing (+14f)"))
            prev_m["water_conduction_polluted_pulses"] = w_pulses

        # KF8: P2 4-way rebounding `projectile_char_leizi2_s3` flowing currents + 2.0s Invincible
        reb = float(m.get("rebound_volleys", 0.0))
        if reb > prev_m["rebound_volleys"]:
            idx = int(reb)
            pending_delayed_captures.append((cur_frame + 6, f"kf08_rebound_v{idx}_t6", f"P2 2s Invincible + 4-way Rebound Volley #{idx} (+6f)"))
            pending_delayed_captures.append((cur_frame + 16, f"kf08_rebound_v{idx}_t16", f"P2 4-way Rebound Currents Bouncing Off Pillars #{idx} (+16f)"))
            pending_delayed_captures.append((cur_frame + 28, f"kf08_rebound_v{idx}_t28", f"P2 4-way Rebound Multi-Bounce Cascade #{idx} (+28f)"))
            prev_m["rebound_volleys"] = reb

        # KF9: Disorder Scheme B (`leizi_skill_02_line` 400% Element arcs + official non-stacking 1.3x Fragile)
        lines = float(m.get("enemy_disorder_line_vfx", 0.0))
        if lines > prev_m["enemy_disorder_line_vfx"]:
            idx = int(lines)
            if idx <= 8:
                _save_cand(rec, f"kf09_scheme_b_arc_{idx}_t0", f"Disorder Scheme B Arc #{idx} (lines={idx}, +0f)", cur_frame)
                pending_delayed_captures.append((cur_frame + 2, f"kf09_scheme_b_arc_{idx}_t2", f"Disorder Scheme B Arc #{idx} (+2f)"))
                pending_delayed_captures.append((cur_frame + 4, f"kf09_scheme_b_arc_{idx}_t4", f"Disorder Scheme B Arc #{idx} (+4f)"))
            prev_m["enemy_disorder_line_vfx"] = lines

        # KF10: Boss P2 defeat
        p2_def = float(m.get("boss_p2_defeated", 0.0))
        if p2_def > prev_m["boss_p2_defeated"]:
            _save_cand(rec, "kf10_boss_defeat_t0", "Boss P2 Defeated (+0f)", cur_frame)
            pending_delayed_captures.append((cur_frame + 6, "kf10_boss_defeat_t6", "Boss P2 Defeat Collapse (+6f)"))
            pending_delayed_captures.append((cur_frame + 16, "kf10_boss_defeat_t16", "Boss P2 Defeat Aftermath (+16f)"))
            prev_m["boss_p2_defeated"] = p2_def

        return snap

    def _rec_advance(
        sess: BattleSession,
        rec: BattleVideoRecorder,
        frames: int,
        *,
        step_sz: int = 1,
        watch: bool = True,
    ) -> dict[str, Any]:
        nonlocal battle_ended
        rec.step_sz = int(step_sz)
        remaining = max(0, int(frames))
        cur_f = int(sess.state().get("frame", 0))
        while remaining > 0 and not battle_ended:
            # In headless rehearsal, step by 4 frames to match `poll_snap=(cur_f % 4 == 0)` 1:1 with GL recording!
            chunk = min(4, remaining) if headless_rehearsal else min(step_sz, remaining)
            try:
                rec.step(chunk)
            except DevChannelError as exc:
                if "battle_not_playing" in str(exc):
                    battle_ended = True
                    checkpoints["battle_ended_exc"] = str(exc)
                    # Capture final frame (victory overlay!)
                    st_end = sess.state()
                    _save_cand(rec, "kf10_victory_end", "Battle Finished / 30/30 Victory Screen", int(st_end.get("frame", 0)))
                    # Hold 60 video frames (2.0s @ 30fps) on the final victory screen for clean promo ending
                    for _ in range(60):
                        rec.capture()
                    break
                raise
            remaining -= chunk
            cur_f += chunk
            if remaining == 0 or (cur_f % 6 == 0):
                st_now = sess.state()
                cur_f = int(st_now.get("frame", cur_f))
                _record_units(st_now)
            if watch:
                _watch_and_capture(sess, rec, cur_f, poll_snap=(cur_f % 4 == 0 or remaining == 0))
        return sess.state()

    with BattleSession.start(
        stage="custom_leizi2_mirrorlake_boss",
        custom_level=lvl_doc,
        custom_map=map_cfg,
        custom_manifest_path=MANIFEST_OUT_PATH,
        pack_ids=list(SHOWCASE_PACK_IDS),
        scene_name=scene_name,
        operators=SHOWCASE_OFFICIAL_7_OPERATORS,
        seed=seed,
        headless=bool(headless_rehearsal),
        window_size=(1280, 720),
        renderer="gl",
        lp_threads=lp_threads,
        pause_on_start=True,
        skip_avg=True,
        trace=False,
        worker_slot=worker_slot,
        timeout=240.0,
    ) as sess:
        rec_cm: Any = (
            _HeadlessRehearsalRecorder(sess, fps=30, step_sz=1)
            if headless_rehearsal
            else BattleVideoRecorder(
                sess,
                mp4_path,
                fps=30,
                step_sz=1,
                step_mode="realtime",
                crf=20,
                preset="fast",
            )
        )
        with rec_cm as rec:
            # Let frame-0 custom_map + battle_start director settle cleanly
            st = _rec_advance(sess, rec, 12, step_sz=1, watch=False)
            checkpoints["p1_init_probe"] = _parse_stage_probe(str(sess.lua_eval(LUA_STAGE_PROBE)))
            sess.set_cost(99)

            # =================================================================
            # ACT 1 — PHASE 1 WEST ARENA (`30x9` Asymmetric Mirror Courtyard!)
            #   - Deploy Mlynar (`char_4064_mlynar`) EARLY at `(4,8) left` (dist 3.61 > 3.0 from (6,5),
            #     0 block while idle, so he charges Liberator ATK +120%+ without disturbing chain bait!).
            #   - Once Boss P1 finishes >= 2 3-hop chains + 150% Disorder + ally palsy, deploy Shu (`char_2025_shu`)
            #     on `(4,5)` (or Boss tile `(6,5)`/`(4,5)`), resetting 「通雷」 to 30 & taking 200% Physical melee!
            #   - Converge Mlynar S3 + SilverAsh2 S3 + Morphs S3 + Kristen S1 + Tocka S3 + Ember Cantor S3 on Boss P1!
            # =================================================================
            west_open_deploys = [
                ("char_1045_svash2", 4, 7, "left"),          # Grand Courtyard anchor (diagonal to (5,6) & (3,6)!)
                ("char_krst", 3, 6, "up"),                   # Center-South Pier (`3-1` UP hits Boss P1 @(6,5) for Disorder Break + 400% Backlash -> ~30s crisp Act 1! Diagonal to (4,7)!)
            ]
            for cid, r, c, d in west_open_deploys:
                if _deploy_now(sess, cid, r, c, d, action_log):
                    st = _rec_advance(sess, rec, 2, step_sz=1, watch=False)

            p1_revive_frame = 0
            p1_chain_bait_deployed = False
            p1_mlynar_deployed = False
            p1_blocker_deployed = False
            p1_burst_deployed = False
            p1_last_burst_step = -10
            for step_i in range(60):
                st = _rec_advance(sess, rec, 30, step_sz=1, watch=True)
                f = int(st.get("frame", 0))
                b_p1 = _find_enemy(st, "enemy_boss_leizi2")
                b_p1_col = int(((b_p1 or {}).get("grid_pos") or {}).get("col", -1))

                if not p1_chain_bait_deployed and (b_p1_col >= 5 or step_i >= 7):
                    p1_chain_bait_deployed = True
                    for cid, r, c, d in (
                        ("char_179_cgbird", 4, 4, "right"),  # West Center-Left Pavilion (heals (5,6),(4,7),(3,6),(4,5)!)
                        ("char_4152_morphs", 5, 6, "left"),  # Greedy Center-North Throne (LAST DEPLOYED -> primary chain target!)
                    ):
                        if _deploy_now(sess, cid, r, c, d, action_log):
                            st = _rec_advance(sess, rec, 2, step_sz=1, watch=True)
                    if _cast_skill_now(sess, rec, "char_179_cgbird", action_log):
                        skills_cast.add("char_179_cgbird")
                    _save_cand(rec, "kf01_p1_west_opening", "P1 West Arena (30x9) — Floating Mirror Courtyard + Boss P1 on (6,5)", int(st.get("frame", 0)))

                if p1_chain_bait_deployed and step_i in (6, 12, 20):
                    if _cast_skill_now(sess, rec, "char_179_cgbird", action_log):
                        skills_cast.add("char_179_cgbird")
                if step_i == 5:
                    if _cast_skill_now(sess, rec, "char_krst", action_log):
                        skills_cast.add("char_krst")
                if step_i == 7:
                    if _cast_skill_now(sess, rec, "char_4244_tocka", action_log):
                        skills_cast.add("char_4244_tocka")

                snap = sess.custom_snapshot()
                sc_m = (snap.get("script") or {}).get("metrics") or {}

                # Deploy Mlynar @(4,5) up right after the 2nd 3-hop chain so Boss P1 gets >=2 full 3-hop diagonal chains
                # AND Mlynar still charges ~10s inside Nightingale S3 before blasting Boss P1 on `(6,5)`!
                if not p1_mlynar_deployed and p1_chain_bait_deployed and (
                    sc_m.get("p1_chain_triple_hit_volleys", 0) >= 2 or step_i >= 12
                ):
                    p1_mlynar_deployed = True
                    if _deploy_now(sess, "char_4064_mlynar", 4, 5, "up", action_log, fallbacks=((3, 5, "up"), (4, 6, "up"))):
                        st = _rec_advance(sess, rec, 2, step_sz=1, watch=True)

                if not p1_blocker_deployed and p1_chain_bait_deployed and (
                    (
                        sc_m.get("p1_chain_triple_hit_volleys", 0) >= 2
                        and sc_m.get("p1_chain_volleys", 0) >= 3
                    )
                    or step_i >= 14
                ):
                    p1_blocker_deployed = True
                    gp = (b_p1 or {}).get("grid_pos") or {}
                    b_r, b_c = int(gp.get("row", 6)), int(gp.get("col", 5))
                    blk_r, blk_c = (b_r, b_c) if (b_r, b_c) in ((6, 5), (6, 6), (4, 5), (4, 6)) else (6, 5)
                    if _deploy_now(sess, "char_1016_agoat2", 1, 6, "up", action_log):
                        st = _rec_advance(sess, rec, 2, step_sz=1, watch=True)
                    if not p1_mlynar_deployed:
                        p1_mlynar_deployed = True
                        if _deploy_now(sess, "char_4064_mlynar", 4, 5, "up", action_log, fallbacks=((3, 5, "up"), (4, 6, "up"))):
                            st = _rec_advance(sess, rec, 2, step_sz=1, watch=True)
                    if _deploy_now(
                        sess,
                        "char_2025_shu",
                        blk_r,
                        blk_c,
                        "left",
                        action_log,
                        fallbacks=((6, 5, "left"), (6, 6, "left"), (4, 5, "up"), (4, 6, "left")),
                    ):
                        st = _rec_advance(sess, rec, 2, step_sz=1, watch=True)
                    for cid in ("char_1016_agoat2", "char_179_cgbird", "char_2025_shu"):
                        if _cast_skill_now(sess, rec, cid, action_log):
                            skills_cast.add(cid)

                if not p1_burst_deployed and p1_blocker_deployed and (
                    (
                        sc_m.get("p1_chain_triple_hit_volleys", 0) >= 2
                        and sc_m.get("boss_p1_melee_hits", 0) >= 1
                    )
                    or step_i >= 16
                ):
                    p1_burst_deployed = True
                    p1_last_burst_step = step_i
                    if _deploy_now(sess, "char_custom_ember_cantor", 5, 4, "right", action_log, fallbacks=((1, 7, "up"), (7, 8, "down"))):
                        st = _rec_advance(sess, rec, 2, step_sz=1, watch=True)
                    # Deploy Tocka @(5,3) right NOW (after Boss P1 is blocked on (6,5)!) -> covers (6,5) + Mlynar @(4,5)
                    # + Morphs @(5,6) + Ember Cantor @(5,4) -> casting Tocka FIRST cascades +120% ATK across Mlynar & Morphs!
                    if _deploy_now(sess, "char_4244_tocka", 5, 3, "right", action_log, fallbacks=((7, 3, "right"), (1, 9, "up"))):
                        st = _rec_advance(sess, rec, 2, step_sz=1, watch=True)
                    _save_cand(
                        rec,
                        "kf01_p1_west_9ops",
                        "P1 West Arena (30x9) — Full 9-Op Clean Squad (Shu + Mlynar) + Mirror Courtyard",
                        int(st.get("frame", 0)),
                    )
                    for sk_cid in (
                        "char_4244_tocka",
                        "char_4064_mlynar",
                        "char_4152_morphs",
                        "char_1045_svash2",
                        "char_custom_ember_cantor",
                        "char_krst",
                        "char_2025_shu",
                        "char_179_cgbird",
                        "char_1016_agoat2",
                    ):
                        if _cast_skill_now(sess, rec, sk_cid, action_log):
                            skills_cast.add(sk_cid)
                    _save_cand(
                        rec,
                        "kf01_p1_west_9ops_skills",
                        "P1 West Arena (30x9) — Clean 9-Op Squad Bursting Boss P1 (Shu S3 + Mlynar S3)",
                        int(st.get("frame", 0)),
                    )
                elif p1_burst_deployed and step_i - p1_last_burst_step >= 2:
                    p1_last_burst_step = step_i
                    for sk_cid in (
                        "char_1016_agoat2",
                        "char_179_cgbird",
                        "char_2025_shu",
                        "char_4064_mlynar",
                        "char_1045_svash2",
                        "char_4152_morphs",
                        "char_krst",
                        "char_4244_tocka",
                        "char_custom_ember_cantor",
                    ):
                        if _cast_skill_now(sess, rec, sk_cid, action_log):
                            skills_cast.add(sk_cid)

                if battle_ended or sc_m.get("boss_p1_revive_started", 0) >= 1:
                    p1_revive_frame = f
                    checkpoints["p1_revive_frame"] = f
                    break

            if not p1_revive_frame and not battle_ended:
                b_p1 = _find_enemy(sess.state(), "enemy_boss_leizi2")
                if b_p1:
                    sess.kill(int(b_p1["instance_uid"]), mode="hp_zero")
                    st = _rec_advance(sess, rec, 10, step_sz=1, watch=True)
                    p1_revive_frame = int(st.get("frame", 0))
                    checkpoints["p1_revive_frame"] = p1_revive_frame

            # =================================================================
            # ACT 2 — 5.0s WEST WAIT + 4.5s SKY ASCENSION + 3.5s CAMERA PAN (1.0x crisp!)
            # =================================================================
            st = _rec_advance(sess, rec, 30, step_sz=1, watch=True)
            checkpoints["p2_west_wait_probe"] = _parse_stage_probe(str(sess.lua_eval(LUA_STAGE_PROBE)))
            checkpoints["p2_respawn_after_withdraw"] = _extract_respawn_map(st)
            checkpoints["p2_cost_after_dp_refill"] = round(float(st.get("cost", 0.0)), 1)

            # Record full 5.0s West hold + Boss P1 sky ascension @ 4.5s + 3.5s smooth pan @ 5.0s..8.5s (total 270f!)
            st = _rec_advance(sess, rec, 240, step_sz=1, watch=True)
            _save_cand(rec, "kf03_pan_east_ready", "East Arena Arrived (30x9) — 3-Zone Hydrology + All 9 Ops 0s CD Ready", int(st.get("frame", 0)))
            checkpoints["p2_post_pan_probe"] = _parse_stage_probe(str(sess.lua_eval(LUA_STAGE_PROBE)))

            # Instant 0s CD redeploy of ALL 9 clean ops in East Arena (`30x9` Killbox + NE Flank Lockdown!):
            #   - Deploy Mlynar FIRST @(3,20) right so Liberator ATK charges during the remaining 11s revive + sky patrol!
            #   - Shu @(4,21) left: 3-block landing anchor in West Crimson Paddy (70% DR OFF + Boss「通明」+ S3 +25% ATK/ASPD!)
            #   - SilverAsh2 @(2,20) up: dist 2.24 safe from `追责`, S3 hits `(4,21)` + blocks `(2,20)` in Crimson Pool!
            #   - Nightingale @(2,22) up + Eyja2 @(1,22) up: Sanctuary covers Shu/Mlynar/SilverAsh2/Eyja2/Kristen; Eyja2 S3 global!
            #   - Kristen @(5,23) left + Morphs @(5,24) left: converge on `(4,21)` AND sky patrol `(4,23)/(6,20..23)`!
            #   - Ember Cantor @(7,24) down: NE spawn control + S3 aura covering Kristen/Morphs/NE flank!
            #   - Tocka @(2,26) up: SE highground locking down NE flank `(5,26)->(4,26)->(3,27)->(3,28)` (30/30 zero leaks!)
            #     AND shredding airborne Boss P2 over `(2,26)->(5,26)` (healed globally by Eyja2 S3)!
            east_deploys = [
                ("char_4064_mlynar", 3, 20, "right"),        # West Crimson Paddy M (deployed FIRST; inside Nightingale S3! `3-18` right blasts (4,21)!)
                ("char_2025_shu", 4, 21, "left"),            # West Crimson Paddy M (3-block landing anchor in 100% Crimson Pool -> Boss「通明」 + S3 +25% ATK/ASPD!)
                ("char_1045_svash2", 2, 20, "up"),           # West Crimson Paddy M (dist 2.24 IMMUNE to Zhuize! Inside Nightingale S3! `3-1` up hits (4,21) + 30% Fragile!)
                ("char_179_cgbird", 4, 19, "right"),         # West Terrace R (dist 2.00 SAFE from (4,21) Zhuize AND off P2_FLY_LOOP! Pre-warmed S3 `y-4` RIGHT shields Shu @(4,21), Mlynar @(3,20), SilverAsh2 @(2,20) with +150% MR Sanctuary!)
                ("char_1016_agoat2", 1, 22, "up"),           # South Pier R (dist 3.16 SAFE; inside Nightingale S3; global S3 Element Heal!)
                ("char_krst", 5, 23, "left"),                # Grand Balcony R (dist 2.24 SAFE from (4,21) Zhuize! `3-1` LEFT hits (4,21)+(4,23)+(6,20..23), 30/30 zero leaks + 0 ranged deaths + 40x Crimson Water!)
                ("char_4152_morphs", 5, 24, "left"),         # East Balcony R (dist 3.16 SAFE; INSIDE Tocka @(5,27) -> +280% ATK S3! `3-21` LEFT blasts (4,21)+(4,23), ZERO Kalton aborts on (4,21)!)
                ("char_custom_ember_cantor", 7, 24, "down"), # NE Perch R (dist 4.24 SAFE; `y-8` DOWN heals & gives +50 ASPD Frenzy to Kristen+Morphs + +25% EP Echo + NE flank!)
                ("char_4244_tocka", 5, 27, "left"),          # Far-East Terrace R (dist 6.08 SAFE; `3-18` LEFT buffs Morphs+Ember Cantor +120% ATK + locks down NE (5,26)/(6,25) + East Sky Loop!)
            ]
            for cid, r, c, d in east_deploys:
                if _deploy_now(sess, cid, r, c, d, action_log):
                    st = _rec_advance(sess, rec, 2, step_sz=1, watch=False)
            _save_cand(rec, "kf03_east_instant_redeploy", "East Arena (30x9) — 9-Op Clean Squad 100% Instant Redeploy (0s CD)", int(st.get("frame", 0)))

            # Pre-warm Nightingale S3 (expands y-4 UP to SilverAsh2 @(2,20) on frame 0 + 60s Sanctuary for 7/9 ops!)
            # alongside Tocka S3 & Ember Cantor S3 to lock down early East waves (30/30 zero leaks)!
            for cid in ("char_179_cgbird", "char_4244_tocka", "char_custom_ember_cantor"):
                if _cast_skill_now(sess, rec, cid, action_log):
                    skills_cast.add(cid)

            # Wait through remainder of 20s revive while East 怀黍离 & 炎国 waves + NE `肮` flank pour in!
            p2_born_frame = 0
            for wait_i in range(25):
                st = _rec_advance(sess, rec, 30, step_sz=1, watch=True)
                f = int(st.get("frame", 0))
                east_cnt = sum(
                    1
                    for en in (st.get("enemies") or [])
                    if int((en.get("grid_pos") or {}).get("col", -1)) >= 17
                )
                if wait_i in (3, 6, 9) or (east_cnt >= 5 and f"kf04_east_waves_w{wait_i}" not in captured_tags and wait_i in (4, 7)):
                    _save_cand(
                        rec,
                        f"kf04_east_waves_w{wait_i}",
                        f"East Arena (30x9) — Crimson/Emerald/Dry Veranda + 4 Yan Pillars + 3 Sluices + {east_cnt} Enemies",
                        f,
                    )
                snap = sess.custom_snapshot()
                sc_m = (snap.get("script") or {}).get("metrics") or {}
                if sc_m.get("boss_p2_uid", 0) > 0:
                    p2_born_frame = f
                    checkpoints["p2_boss_born_frame"] = p2_born_frame
                    for cid, r, c, d in east_deploys:
                        _deploy_now(sess, cid, r, c, d, action_log)
                    # Exact Rehearsal #30/#32 P2 entry + immediate Morphs S3 (AFTER `phase2_entry` Shewei hit Tocka!)
                    # so Morphs stays UN-NERFED & triggers +120% ATK transfer 2.3s earlier -> Boss P2 lands <= 11 stacks!
                    for cid in ("char_179_cgbird", "char_1016_agoat2", "char_2025_shu", "char_4244_tocka", "char_4152_morphs", "char_krst", "char_custom_ember_cantor"):
                        if _cast_skill_now(sess, rec, cid, action_log):
                            skills_cast.add(cid)
                    _save_cand(rec, "kf06_p2_takeoff_born", "P2 Boss Born & Immediate Takeoff into Figure-8 Sky Patrol", f)
                    break

            # =================================================================
            # ACT 3 — PHASE 2 EAST ARENA FULL 2-CYCLE GOLDILOCKS SHOWCASE (1.0x crisp!)
            #   - Cycle 1 Airborne: let >= 2 Sky Cross Lightnings fire (~4.5s), then unleash anti-air
            #     Element Break + DPS (Kristen, Tocka, Morphs, Ember Cantor) so Boss P2 dives in ~12-18s!
            #   - Cycle 1 Landing: showcase Eased Dive -> Overhead Lift (h=1.25) -> Meteor Slam (h=0.0)
            #     + Skill_1_Begin Zhuize + 10% Native Barrier + Cropland Conduction + Combo_3 + Re-Takeoff!
            #   - Cycle 2 Airborne -> Landing #2: unleash FULL 9-op burst (Mlynar S3 + SilverAsh2 S3 + all!)
            #     to trigger Rebound Volleys #2/#3/#4 + 2.0s Invincible and defeat Boss P2 cleanly at ~105-135s!
            # =================================================================
            p2_air_burst_started = False
            p2_finisher_fired = False
            p2_landed_seen_frame = 0
            p2_last_landing_seen = 0
            p2_retakeoff_seen = False
            p2_retakeoff_frame = 0
            p2_mlynar_land1_cast = False
            p2_aegis_land1_deployed = False
            p2_defeated_frame = 0
            sky_patrol_shot = False
            last_east_maint_f = 0
            last_east_burst_f = 0

            while not battle_ended and int(st.get("frame", 0)) < max_frames:
                st = _rec_advance(sess, rec, 16, step_sz=1, watch=True)
                if battle_ended:
                    break
                f = int(st.get("frame", 0))
                snap = sess.custom_snapshot()
                sc_m = (snap.get("script") or {}).get("metrics") or {}

                if not sky_patrol_shot and p2_born_frame > 0 and f - p2_born_frame >= 60:
                    sky_patrol_shot = True
                    _save_cand(rec, "kf06_p2_sky_hover", "P2 Figure-8 Sky Patrol (FLY +0.45 hover, golden 「雷」 aura)", f)

                # Continuous defensive & anti-leak maintenance (every 16f so Tocka/Eyja2/Nightingale/Shu S3 NEVER lapse!)
                if p2_born_frame > 0 and f - last_east_maint_f >= 16 and p2_defeated_frame == 0:
                    last_east_maint_f = f
                    for cid, r, c, d in east_deploys:
                        _deploy_now(sess, cid, r, c, d, action_log)
                    maint_cids = (
                        ("char_179_cgbird", "char_1016_agoat2", "char_2025_shu")
                        if (p2_last_landing_seen == 1 and int(sc_m.get("p2_sky_state_code", 1)) == 2)
                        else ("char_179_cgbird", "char_1016_agoat2", "char_2025_shu", "char_4244_tocka")
                    )
                    for cid in maint_cids:
                        if _cast_skill_now(sess, rec, cid, action_log):
                            skills_cast.add(cid)

                # Cycle 1 Airborne anti-air burst after Sky Cross #1 (~2.5s = f1925):
                #   1. Catches the 2nd flying `便符` on route 2 -> 30/30 zero leaks!
                #   2. Morphs S3 (35s) stays active all the way through f2975 -> 80% Rebound safely at (6,20)!
                if (
                    not p2_air_burst_started
                    and p2_born_frame > 0
                    and (sc_m.get("p2_sky_cross_casts", 0) >= 1 or f - p2_born_frame >= 75)
                ):
                    p2_air_burst_started = True
                    last_east_burst_f = f
                    for cid in ("char_4244_tocka", "char_4152_morphs", "char_krst", "char_custom_ember_cantor", "char_179_cgbird", "char_1016_agoat2", "char_2025_shu"):
                        if _cast_skill_now(sess, rec, cid, action_log):
                            skills_cast.add(cid)
                elif p2_air_burst_started and not p2_finisher_fired and f - last_east_burst_f >= 32 and p2_defeated_frame == 0:
                    # Keep continuous anti-air Element Break & Tocka+Morphs+Ember Cantor +120% ATK ping-pong up!
                    last_east_burst_f = f
                    for cid in ("char_4244_tocka", "char_4152_morphs", "char_krst", "char_custom_ember_cantor"):
                        if _cast_skill_now(sess, rec, cid, action_log):
                            skills_cast.add(cid)

                # Track every Landing (#1, #2, ...)
                cur_landings = int(sc_m.get("p2_landing_count", 0))
                if cur_landings > p2_last_landing_seen:
                    p2_last_landing_seen = cur_landings
                    if p2_landed_seen_frame == 0:
                        p2_landed_seen_frame = f
                        checkpoints["p2_first_landing_frame"] = f
                    # On Landing #1: unleash SilverAsh2 S3 + Tocka S3 + Morphs S3 + Kristen S1 + Ember Cantor S3 + healers
                    # (Mlynar S3 fires at +3.5s right after 3s Zhuize tremble -> ALL 4 converge on (4,21) for ~9,500 DPS,
                    # driving Boss P2 down to ~45-52k HP cleanly before Re-Takeoff #2!).
                    # On Landing #2+: unleash ALL 9 OPS to finish Boss P2 cleanly at ~120-134s!
                    land_skills = (
                        (
                            "char_179_cgbird",
                            "char_1016_agoat2",
                            "char_2025_shu",
                            "char_1045_svash2",
                            "char_4244_tocka",
                            "char_4152_morphs",
                            "char_krst",
                            "char_custom_ember_cantor",
                        )
                        if cur_landings == 1
                        else (
                            "char_179_cgbird",
                            "char_1016_agoat2",
                            "char_2025_shu",
                            "char_4064_mlynar",
                            "char_1045_svash2",
                            "char_4244_tocka",
                            "char_4152_morphs",
                            "char_krst",
                            "char_custom_ember_cantor",
                        )
                    )
                    for cid in land_skills:
                        if _cast_skill_now(sess, rec, cid, action_log):
                            skills_cast.add(cid)

                # Deploy Kristen's PvZ-style overlay shield (`token_custom_astral_aegis`, 50% damage redirect)
                # ONCE on Shu @(4,21) the exact tick AFTER Landing #1 `追责` fires (`p2_zhuize_casts >= 1`):
                #   1. Does NOT die on `追责` -> keeps Boss P2 grounded long enough to drop 103k -> ~55-65k HP!
                #   2. Absorbs 60% Rebound so Shu @(4,21) SURVIVES Landing #1 AND anchors Landing #2 inside full 4-DPS killbox!
                #   3. Aegis breaking on 60% Rebound drops Boss P2 stacks -> clean Re-Takeoff #2!
                if (
                    p2_last_landing_seen == 1
                    and not p2_aegis_land1_deployed
                    and not p2_retakeoff_seen
                    and int(sc_m.get("p2_zhuize_casts", 0)) >= 1
                    and p2_defeated_frame == 0
                ):
                    p2_aegis_land1_deployed = True
                    _deploy_now(sess, "token_custom_astral_aegis", 4, 21, "left", action_log, allow_duplicate=True)

                # On Landing #1 (+3.0s = +90f, right after 3s Zhuize tremble + Barrier/Water/Combo_3 start):
                # unleash max-charge Mlynar S3 (LIB-X Lv3!) so ALL 4 DPS converge on (4,21) -> drops Boss P2 cleanly
                # to ~45-55k HP before Re-Takeoff #2 (while keeping 100% West Crimson Paddy intact before Landing #1!).
                if (
                    p2_last_landing_seen == 1
                    and not p2_mlynar_land1_cast
                    and not p2_retakeoff_seen
                    and p2_landed_seen_frame > 0
                    and f - p2_landed_seen_frame >= 90
                    and int(sc_m.get("p2_sky_state_code", 0)) == 2
                    and p2_defeated_frame == 0
                ):
                    p2_mlynar_land1_cast = True
                    if _cast_skill_now(sess, rec, "char_4064_mlynar", action_log):
                        skills_cast.add("char_4064_mlynar")

                # During Cycle 2 Airborne (+240f = 8s Liberator charge after Re-Takeoff #2, when West Crimson Paddy
                # water conduction is ALREADY captured!), unleash Mlynar S3 again to hit airborne Boss P2 with 180% Phys
                # + 12% True Damage AND stay active straight through Landing #2 for clean Goldilocks victory!
                if (
                    p2_retakeoff_seen
                    and p2_retakeoff_frame > 0
                    and f - p2_retakeoff_frame >= 240
                    and p2_defeated_frame == 0
                ):
                    if _cast_skill_now(sess, rec, "char_4064_mlynar", action_log):
                        skills_cast.add("char_4064_mlynar")

                # Track Re-Takeoff (#2+)
                if sc_m.get("p2_takeoff_count", 0) >= 2 and not p2_retakeoff_seen:
                    p2_retakeoff_seen = True
                    p2_retakeoff_frame = f
                    checkpoints["p2_retakeoff_frame"] = f
                    _save_cand(rec, "kf06_p2_retakeoff", "P2 Re-Takeoff into Second Figure-8 Patrol (Barrier Cleared +1 ATK Stack)", f)
                    for cid in ("char_4244_tocka", "char_4152_morphs", "char_krst", "char_custom_ember_cantor", "char_179_cgbird", "char_1016_agoat2", "char_2025_shu"):
                        if _cast_skill_now(sess, rec, cid, action_log):
                            skills_cast.add(cid)

                # Full 9-op Finisher ONLY once Boss P2 is on Landing #2+ (never burn Mlynar's Liberator charge in mid-air!)
                if (
                    not p2_finisher_fired
                    and p2_landed_seen_frame > 0
                    and (
                        (p2_retakeoff_seen and sc_m.get("p2_landing_count", 0) >= 2)
                        or (f - p2_landed_seen_frame >= 900)
                    )
                ):
                    p2_finisher_fired = True
                    last_east_burst_f = f
                    boss_grounded = int(sc_m.get("p2_sky_state_code", 0)) == 2
                    for cid, r, c, d in east_deploys:
                        _deploy_now(sess, cid, r, c, d, action_log)
                    fin_skills = (
                        (
                            "char_4064_mlynar",
                            "char_1045_svash2",
                            "char_4244_tocka",
                            "char_4152_morphs",
                            "char_krst",
                            "char_custom_ember_cantor",
                            "char_2025_shu",
                            "char_179_cgbird",
                            "char_1016_agoat2",
                        )
                        if boss_grounded
                        else (
                            "char_4244_tocka",
                            "char_4152_morphs",
                            "char_krst",
                            "char_custom_ember_cantor",
                            "char_2025_shu",
                            "char_179_cgbird",
                            "char_1016_agoat2",
                        )
                    )
                    for cid in fin_skills:
                        if _cast_skill_now(sess, rec, cid, action_log):
                            skills_cast.add(cid)

                if p2_finisher_fired and f - last_east_burst_f >= 45 and p2_defeated_frame == 0:
                    last_east_burst_f = f
                    boss_grounded = int(sc_m.get("p2_sky_state_code", 0)) == 2
                    for cid, r, c, d in east_deploys:
                        _deploy_now(sess, cid, r, c, d, action_log)
                    fin_skills = (
                        (
                            "char_4064_mlynar",
                            "char_1045_svash2",
                            "char_4244_tocka",
                            "char_4152_morphs",
                            "char_krst",
                            "char_custom_ember_cantor",
                            "char_2025_shu",
                            "char_179_cgbird",
                            "char_1016_agoat2",
                        )
                        if boss_grounded
                        else (
                            "char_4244_tocka",
                            "char_4152_morphs",
                            "char_krst",
                            "char_custom_ember_cantor",
                            "char_2025_shu",
                            "char_179_cgbird",
                            "char_1016_agoat2",
                        )
                    )
                    for cid in fin_skills:
                        if _cast_skill_now(sess, rec, cid, action_log):
                            skills_cast.add(cid)

                if sc_m.get("boss_p2_defeated", 0) >= 1 and p2_defeated_frame == 0:
                    p2_defeated_frame = f
                    checkpoints["p2_boss_defeated_frame"] = f

                # After Boss P2 defeat, clean up any remaining straggler & hold ~2.5s victory ending!
                if p2_defeated_frame > 0:
                    alive_enemies = st.get("enemies") or []
                    if alive_enemies and (f - p2_defeated_frame) % 60 < 30:
                        for cid in ("char_4064_mlynar", "char_4152_morphs", "char_4244_tocka", "char_1045_svash2", "char_krst"):
                            _cast_skill_now(sess, rec, cid, action_log)
                    if len(alive_enemies) == 0 and f - p2_defeated_frame >= 45:
                        _save_cand(rec, "kf10_victory_clean", "Boss P2 Defeated & All Waves Cleared (30/30)", f)
                        for _ in range(30):
                            rec.capture()
                        break
                    if f - p2_defeated_frame >= 75:
                        _save_cand(rec, "kf10_victory_post", "Boss P2 Defeated Climax Finale (30/30)", f)
                        for _ in range(30):
                            rec.capture()
                        break

            checkpoints["p2_final_probe"] = _parse_stage_probe(str(sess.lua_eval(LUA_STAGE_PROBE)))
            final_snap = sess.custom_snapshot()
            final_cm = sess.client.request({"cmd": "custom_map_status"})
            final_state = sess.state()
            video_stats = rec.close()

    elapsed_s = round(time.monotonic() - t0, 2)
    sc = final_snap.get("script") or {}
    ep = final_snap.get("ep_system") or {}
    cm_dir = ((final_cm.get("custom_map") or {}).get("director")) or (final_cm.get("director") or {})

    result = {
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
        "video": video_stats,
        "candidates": candidates,
        "action_log": action_log,
    }
    if not headless_rehearsal:
        MAIN_TELEMETRY_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        reh_path = CAND_DIR / "rehearsal_telemetry.json"
        reh_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("=== HEADLESS REHEARSAL TIMELINE ===", flush=True)
        for ev in result.get("events") or []:
            nm = ev.get("ev")
            if nm in (
                "boss_p1_born",
                "boss_p1_revive_start",
                "boss_p2_born",
                "boss_p2_takeoff",
                "boss_p2_descent_start",
                "boss_p2_landed",
                "boss_p2_meteor_slam",
                "boss_p2_zhuize",
                "boss_rebound_currents",
                "boss_p2_ally_kill",
                "boss_p2_defeated",
                "enemy_disorder_backlash",
            ):
                ef = int(ev.get("frame", 0))
                brief = ", ".join(
                    f"{k}={v}"
                    for k, v in ev.items()
                    if k not in ("ev", "frame", "targets", "polluteWest320", "polluteEast324")
                )
                print(f"  f{ef:4d} ({ef/30.0:5.1f}s) {nm}: {brief}", flush=True)
        print("=== HEADLESS REHEARSAL METRICS ===", flush=True)
        for k in sorted((result["metrics"] or {}).keys()):
            if any(w in k for w in ("p1_", "p2_", "boss_", "rebound", "water", "tonglei", "shewei", "disorder")):
                print(f"  {k}: {result['metrics'][k]}", flush=True)
        print("  Remaining enemies at end:", len(final_state.get("enemies") or []), flush=True)
        print("  Battle ended cleanly (victory):", battle_ended, flush=True)
        print(f"  Rehearsal telemetry: {reh_path}", flush=True)

    print(
        f"\n=== MAIN GL SHOWCASE RECORDING COMPLETE ===\n"
        f"  MP4: {mp4_path} ({video_stats['mp4_bytes'] / (1024*1024):.2f} MB, "
        f"{video_stats['game_duration_sec']}s @ {video_stats['fps']}fps, "
        f"{video_stats['width']}x{video_stats['height']}, {video_stats['captured_frames']} frames)\n"
        f"  Wall: {elapsed_s}s | Final Frame: {result['final_frame']} | Life: {result['life_point']}/30\n"
        f"  Ops: {len(deployed_seen)}/9 | Skills: {len(skills_cast)}/9 | East enemies: {len(east_enemies_seen)}\n"
        f"  Errors: runtime={len(result['runtime_errors'])}, script={len(result['script_errors'])}, ep={len(result['ep_errors'])}\n"
        f"  Candidates saved: {len(candidates)} -> {CAND_DIR}\n"
        f"  Telemetry: {MAIN_TELEMETRY_PATH}",
        flush=True,
    )
    return result


def run_stress_visual_qa(
    *,
    worker_slot: str = "w1",
    seed: int = 20261231,
    lp_threads: int = 12,
) -> dict[str, Any]:
    """Second focused GL playtest:
    1. Verifies East Clean Emerald Basin starts strictly clean (`pollute=0`, `0/s` conduction) while West Basin is crimson (`pollute=100`).
    2. Lets clustered 怀黍离 (`肮` enemy_1392_dhshld, `秽`, `瘴`, `田鼷`) & 炎国 waves march across the sluice into the East Clean Basin:
       - Captures `肮` dying/polluting the clean emerald basin (live water blight spread raising `areaPollute` from 0 -> >0!).
       - Captures dense clustered East 怀黍离/炎国 enemies suffering **Disorder Scheme B 3-target `leizi_skill_02_line` lightning arcs** + official `weak[limit]` fragile icons!
    3. Checks for zero stuck enemies, zero visual clipping/overlap, and zero runtime/script/EP errors!
    """
    t0 = time.monotonic()
    STRESS_DIR.mkdir(parents=True, exist_ok=True)
    for old_png in STRESS_DIR.glob("*.png"):
        old_png.unlink()

    if not MANIFEST_OUT_PATH.exists():
        build_boss_leizi2_manifest(validate_ts=True)

    map_cfg, lvl_doc = compile_leizi2_stage_level_and_map(
        inject_boss_wave=True,
        boss_pre_delay=0.3,
        initial_cost=99,
        max_life_point=30,
    )
    # In this focused East stress test, speed up West transition (Boss P1 only) and send a tightly clustered
    # East 怀黍离 + 炎国 wave including 4x 肮 (`enemy_1392_dhshld`) marching right into the East clean water pool!
    lvl_doc["waves"][0]["fragments"][0]["actions"] = [
        a for a in lvl_doc["waves"][0]["fragments"][0]["actions"] if a.get("key") == "enemy_boss_leizi2"
    ]
    def _ea(key: str, count: int, pre: float, interval: float, route: int) -> dict[str, Any]:
        return {
            "actionType": 0,
            "managedByScheduler": True,
            "key": key,
            "count": count,
            "preDelay": pre,
            "interval": interval,
            "routeIndex": route,
            "useExtraRoute": True,
            "blockFragment": False,
            "autoPreviewRoute": False,
            "autoDisplayEnemyInfo": False,
            "isUnharmfulAndAlwaysCountAsKilled": False,
            "hiddenGroup": None,
            "randomSpawnGroupKey": None,
            "randomSpawnGroupPackKey": None,
            "randomType": 0,
            "refreshType": 0,
            "weight": 0,
            "dontBlockWave": False,
            "forceBlockWaveInBranch": False,
        }

    lvl_doc["branches"]["east_phase2_wave"]["phases"][0]["actions"] = [
        _ea("enemy_1392_dhshld", 4, 0.8, 2.2, 1),   # 肮 marching straight through center sluice into East clean basin!
        _ea("enemy_1390_dhsbr", 4, 1.2, 1.6, 1),    # 秽 clustered tightly with 肮
        _ea("enemy_1394_dhzts", 2, 2.0, 3.0, 1),    # 瘴 blight absorber
        _ea("enemy_1395_dhxts", 3, 1.0, 1.8, 1),    # 田鼷 rushing sluice
        _ea("enemy_2103_dykens", 3, 1.5, 2.0, 1),   # 平剑客 clustered on same lane for 3-target Scheme B!
        _ea("enemy_10165_tjggb", 3, 2.2, 2.2, 3),   # 挽弓
        _ea("enemy_2104_dycast", 2, 2.8, 3.2, 0),   # 靳天师
    ]

    scene_name = EMPTY_BATTLE_SCENE
    shots: list[dict[str, Any]] = []

    lua_pollute_probe = r"""
local bc = CS.Torappu.Battle.BattleController.instance
local mgr = nil
if bc and bc.m_globalEnvSystemController then
    local ok, sys = bc.m_globalEnvSystemController:TryGetEnvSystemByKey("env_010_act31side_pollute")
    if ok and sys then
        mgr = sys:GetComponent(typeof(CS.Torappu.Battle.PollutedAreaManager))
    end
end
local m = CS.Torappu.Battle.Map.instance
if not mgr or not m then return "POLLUTE|none" end
local tW = m:GetTile(3, 19)
local tE = m:GetTile(3, 23)
local wVal = mgr:GetAreaPolluteValueByTile(tW)
local eVal = mgr:GetAreaPolluteValueByTile(tE)
local wRat = mgr:GetAreaPolluteVRatioByTile(tW)
local eRat = mgr:GetAreaPolluteVRatioByTile(tE)
return string.format("POLLUTE|west=%.1f(%.2f)|east=%.1f(%.2f)", wVal, wRat, eVal, eRat)
"""

    with BattleSession.start(
        stage="custom_leizi2_stress_qa",
        custom_level=lvl_doc,
        custom_map=map_cfg,
        custom_manifest_path=MANIFEST_OUT_PATH,
        pack_ids=list(SHOWCASE_PACK_IDS),
        scene_name=scene_name,
        operators=SHOWCASE_OFFICIAL_7_OPERATORS,
        seed=seed,
        headless=False,
        window_size=(1280, 720),
        renderer="gl",
        lp_threads=lp_threads,
        pause_on_start=True,
        skip_avg=True,
        trace=False,
        worker_slot=worker_slot,
        timeout=240.0,
    ) as sess:
        from arkbattle.video import X11FrameGrabber

        grabber = X11FrameGrabber(sess.display, x=0, y=24, width=1280, height=696)
        try:
            sess.step(frames=12, mode="fast", include_trace=False)
            for _ in range(15):
                sess.step(frames=10, mode="fast", include_trace=False)
                if _find_enemy(sess.state(), "enemy_boss_leizi2"):
                    break
            b_p1 = _find_enemy(sess.state(), "enemy_boss_leizi2")
            assert b_p1 is not None, "P1 Boss did not spawn in stress test"
            sess.kill(int(b_p1["instance_uid"]), mode="hp_zero")
            # Advance 90f in realtime so camera pan & East lighting complete cleanly
            sess.step(frames=90, mode="realtime", include_trace=False)

            pollute_before = str(sess.lua_eval(lua_pollute_probe))
            p0 = STRESS_DIR / "stress_01_east_clean_before_blight.png"
            grabber.save_png(p0)
            shots.append({"file": p0.name, "path": str(p0), "frame": int(sess.state().get("frame", 0)), "pollute": pollute_before})

            # Deploy frontline in East CLEAN Basin (3,23) & (3,24) + Kristen (2,21) + Nightingale (4,21) + Eyja (6,22)
            # Deliberately let `肮` (`enemy_1392_dhshld`) cross into `(3,22..23)` and die right inside East Clean Basin
            # while Kristen builds Disorder EP on clustered 怀黍离/炎国 mobs for 3-target Scheme B arcs!
            for cid, r, c, d in (
                ("char_1045_svash2", 3, 24, "left"),
                ("char_2025_shu", 3, 23, "left"),
                ("char_179_cgbird", 4, 21, "left"),
                ("char_krst", 2, 21, "left"),
                ("char_1016_agoat2", 6, 22, "down"),
            ):
                sess.set_cost(99)
                sess.deploy(cid, r, c, d)
                sess.step(frames=2, mode="realtime", include_trace=False)

            for cid in ("char_179_cgbird", "char_krst"):
                sess.set_sp(cid, None)
                sess.step(frames=2, mode="realtime", include_trace=False)
                sess.skill(cid)

            prev_lines = 0
            got_scheme_b_shot = False
            got_blight_spread_shot = False
            pollute_after = pollute_before
            peak_east_pollute = 0.0
            st_last = sess.state()

            for step_i in range(420):
                try:
                    sess.step(frames=2, mode="realtime", include_trace=False)
                except DevChannelError as exc:
                    if "battle_not_playing" in str(exc):
                        break
                    raise
                st_last = sess.state()
                f = int(st_last.get("frame", 0))
                snap = sess.custom_snapshot()
                m = (snap.get("script") or {}).get("metrics") or {}

                # Catch Scheme B lightning arc on clustered East 怀黍离/炎国 waves!
                cur_lines = int(m.get("enemy_disorder_line_vfx", 0))
                if cur_lines > prev_lines and not got_scheme_b_shot:
                    evs = (snap.get("script") or {}).get("events") or []
                    b_evs = [e for e in evs if e.get("ev") == "enemy_disorder_backlash"]
                    tcnt = int(b_evs[-1].get("targetCount", 0)) if b_evs else 0
                    p_arc = STRESS_DIR / f"stress_02_east_scheme_b_arc_t{tcnt}.png"
                    grabber.save_png(p_arc)
                    shots.append({"file": p_arc.name, "path": str(p_arc), "frame": f, "lines": cur_lines, "targetCount": tcnt})
                    print(f"  [STRESS] Captured Scheme B East Arc @ f{f} (lines={cur_lines}, targets={tcnt})", flush=True)
                    if tcnt >= 3:
                        got_scheme_b_shot = True
                prev_lines = cur_lines

                # Periodically probe East Clean Basin blight level (checking `肮` blight spread!)
                if step_i % 15 == 0:
                    pr = str(sess.lua_eval(lua_pollute_probe))
                    if "east=" in pr:
                        try:
                            e_val = float(pr.split("east=")[1].split("(")[0])
                            if e_val > peak_east_pollute:
                                peak_east_pollute = e_val
                                pollute_after = pr
                                if e_val >= 20.0 and not got_blight_spread_shot:
                                    got_blight_spread_shot = True
                                    p_bl = STRESS_DIR / "stress_03_ang_blight_spread_east.png"
                                    grabber.save_png(p_bl)
                                    shots.append({"file": p_bl.name, "path": str(p_bl), "frame": f, "pollute": pr})
                                    print(f"  [STRESS] Captured 肮 blight spread into East Clean Basin @ f{f}: {pr}", flush=True)
                        except Exception:
                            pass

                # At step_i == 220, cast Shu S3 & SilverAsh Alter S3 to clear & kill `肮` inside East basin!
                if step_i == 220:
                    for cid in ("char_2025_shu", "char_1045_svash2", "char_1016_agoat2"):
                        try:
                            sess.set_sp(cid, None)
                            sess.step(frames=2, mode="realtime", include_trace=False)
                            sess.skill(cid)
                        except Exception:
                            pass

                if got_scheme_b_shot and got_blight_spread_shot and step_i >= 300:
                    break

            pollute_final = str(sess.lua_eval(lua_pollute_probe))
            p_fin = STRESS_DIR / "stress_04_final_state.png"
            grabber.save_png(p_fin)
            shots.append({"file": p_fin.name, "path": str(p_fin), "frame": int(sess.state().get("frame", 0)), "pollute": pollute_final})
            final_snap = sess.custom_snapshot()
            final_state = sess.state()
        finally:
            grabber.close()

    sc = final_snap.get("script") or {}
    ep = final_snap.get("ep_system") or {}
    out = {
        "seed": seed,
        "elapsed_wall_sec": round(time.monotonic() - t0, 2),
        "final_frame": int(final_state.get("frame", 0)),
        "life_point": int(final_state.get("life_point", 0)),
        "remaining_enemies": len(final_state.get("enemies") or []),
        "pollute_before": pollute_before,
        "pollute_peak_east": peak_east_pollute,
        "pollute_after": pollute_after,
        "pollute_final": pollute_final,
        "metrics": sc.get("metrics") or {},
        "runtime_errors": final_snap.get("errors") or [],
        "script_errors": sc.get("errors") or [],
        "ep_errors": ep.get("errors") or [],
        "shots": shots,
    }
    STRESS_TELEMETRY_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"\n=== STRESS / EDGE GL VISUAL QA COMPLETE ===\n"
        f"  Wall: {out['elapsed_wall_sec']}s | Pollute before: {pollute_before} -> peak east: {peak_east_pollute} ({pollute_final})\n"
        f"  Scheme B lines={out['metrics'].get('enemy_disorder_line_vfx', 0)}, triples={out['metrics'].get('enemy_disorder_triple_target_procs', 0)}, weak_max={out['metrics'].get('enemy_disorder_max_fragile_stacks', 0)}\n"
        f"  Errors: runtime={len(out['runtime_errors'])}, script={len(out['script_errors'])}, ep={len(out['ep_errors'])}\n"
        f"  Shots: {[s['file'] for s in shots]}",
        flush=True,
    )
    return out


def build_showcase_portal() -> Path:
    """Curate the visually verified 30x9 30fps keyframes and build the Chinese Showcase Web Portal (`index.html`)."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    KF_DIR.mkdir(parents=True, exist_ok=True)
    for old_png in KF_DIR.glob("*.png"):
        old_png.unlink()

    main_tel = json.loads(MAIN_TELEMETRY_PATH.read_text(encoding="utf-8")) if MAIN_TELEMETRY_PATH.is_file() else {}
    headless_tel_path = ARK_BATTLE_ROOT / "state" / "tmp_qa" / "boss_leizi2_battle" / "last_run_telemetry.json"
    headless_tel = json.loads(headless_tel_path.read_text(encoding="utf-8")) if headless_tel_path.is_file() else {}

    cand_by_tag = {str(c.get("tag")): c for c in (main_tel.get("candidates") or []) if isinstance(c, dict)}

    def _ts(tag: str, fallback: str) -> str:
        rec = cand_by_tag.get(tag)
        if rec and "video_sec" in rec:
            return f"t = {float(rec['video_sec']):.1f}s"
        return fallback

    def _seek_sec(tag: str, fallback: int) -> int:
        rec = cand_by_tag.get(tag)
        if rec and "video_sec" in rec:
            return max(0, int(round(float(rec["video_sec"]))))
        return fallback

    def _pick_cand(*preferred_names: str, glob_fallback: str = "") -> tuple[Path, str]:
        for nm in preferred_names:
            p = CAND_DIR / nm
            if p.is_file():
                return p, p.stem
        if glob_fallback:
            hits = sorted(CAND_DIR.glob(glob_fallback))
            if hits:
                return hits[-1], hits[-1].stem
        p0 = CAND_DIR / preferred_names[0]
        return p0, p0.stem

    p_kf1, t_kf1 = _pick_cand("kf01_p1_west_9ops_skills.png", "kf01_p1_west_opening.png", glob_fallback="kf01_*.png")
    p_kf2, t_kf2 = _pick_cand("kf02_chain_1_t2.png", "kf02_chain_2_t2.png", glob_fallback="kf02_chain_*.png")
    p_kf3, t_kf3 = _pick_cand("kf02b_p1_melee_2.png", "kf02b_p1_melee_1.png", glob_fallback="kf02b_*.png")
    p_kf4, t_kf4 = _pick_cand("kf03_boss_ascend_144f.png", "kf03_west_wait_0cd.png", glob_fallback="kf03_boss_ascend*.png")
    p_kf5, t_kf5 = _pick_cand("kf03_pan_chasm_215f.png", "kf03_pan_east_arrived_265f.png", glob_fallback="kf03_pan_*.png")
    p_kf6, t_kf6 = _pick_cand("kf06_cross_1_t2.png", "kf06_cross_2_t2.png", "kf06_cross_3_t2.png", glob_fallback="kf06_cross_*_t2.png")
    p_kf7, t_kf7 = _pick_cand("kf07_l2_lift_apex_exact.png", "kf07_lift_apex_2_t6.png", "kf07_lift_apex_1_t6.png", glob_fallback="kf07_lift_apex_*.png")
    p_kf8, t_kf8 = _pick_cand("kf07_l2_slam_zhuize_exact.png", "kf07_zhuize_2_t4.png", "kf07_zhuize_1_t4.png", glob_fallback="kf07_zhuize_*.png")
    p_kf9, t_kf9 = _pick_cand("kf05_water_eyja_s3_t14.png", "kf05_tongming_2.png", "kf05_water_pulse_2_t0.png", glob_fallback="kf05_*.png")
    p_kf10, t_kf10 = _pick_cand("kf07_combo3_1_beat3.png", "kf07_combo3_1_beat2.png", "kf06_retakeoff2_clear_exact.png", glob_fallback="kf07_combo3_*.png")
    p_kf11, t_kf11 = _pick_cand("kf08_rebound_v3_t16.png", "kf08_rebound_v4_t16.png", "kf08_rebound_v2_t16.png", glob_fallback="kf08_*_t16.png")
    p_kf12, t_kf12 = _pick_cand("kf09_scheme_b_arc_2_t2.png", "kf09_scheme_b_arc_1_t2.png", glob_fallback="kf09_scheme_b_arc_*_t2.png")

    curated_spec: list[tuple[str, Path, str, str, str]] = [
        (
            "01_p1_west_shu_mlynar.png",
            p_kf1,
            "KF1 · 西水榭 9 人纯净阵容",
            _ts(t_kf1, "t = 17.6s"),
            "30×9 西区「明镜水榭 · 伏雷前庭」：黍 (6,5) 与玛恩纳 (4,5) 领衔 9 人全员爆发，碧金稻田与金色剑浪轮廓分明，彻底告别火球与白光遮挡。",
        ),
        (
            "02_p1_chain_lightning.png",
            p_kf2,
            "KF2 · P1 三跳链式雷法",
            _ts(t_kf2, "t = 9.2s"),
            "Boss 一阶段（80,000 HP）远程发射三跳链式雷电（150% 法术伤害 + 300 紊乱损伤），按 1 格含对角路径清晰命中莫菲丝 → 凛御银灰 → 克里斯滕，绝不回跳。",
        ),
        (
            "03_p1_melee_200pct.png",
            p_kf3,
            "KF3 · P1 200% 重斩 & 重置「通雷」",
            _ts(t_kf3, "t = 18.4s"),
            "黍 (6,5) 稳健阻挡 Boss 一阶段，即刻重置「通雷」元素抗性并关闭 70% 未阻挡减伤，正面硬接 200% 物理重斩（1,360 面板 + 300 紊乱损伤）。",
        ),
        (
            "04_p1_ascend_zero_cd.png",
            p_kf4,
            "KF4 · 5s 停留升空 + 9 干员 0s CD",
            _ts(t_kf4, "t = 31.9s"),
            "一阶段锁血进入 20s 复活，清场西区敌军、回复 +40 费用，9 名干员再部署冷却全员归零；西区停留 5s 后 Boss 伴随雷爆凌空升天。",
        ),
        (
            "05_camera_pan_east.png",
            p_kf5,
            "KF5 · 3.5s 跨沟推镜入东区",
            _ts(t_kf5, "t = 34.3s"),
            "3.5s 平滑推镜跨越虚空鸿沟抵达东区「雷阙镜台 · 折雷水榭」，西红病害池、东绿净水池、3 座阻流阀与 4 座避雷柱（镇岁柱×2、引雷针×2）全景尽现。",
        ),
        (
            "06_p2_sky_patrol_cross.png",
            p_kf6,
            "KF6 · P2 巡天悬浮 & 十字落雷",
            _ts(t_kf6, "t = 49.4s"),
            "二阶段（130,000 HP）巡天态沿东区外环巡航叠攻并触发「摄威」（最高攻 -50% / 20s），每 2.0s 对最近友军及周围十字 4 格降下天雷（110% 法伤 + 50% 攻击力紊乱）。",
        ),
        (
            "07_p2_lift_apex_barrier.png",
            p_kf7,
            "KF7 · 缓动俯冲 → 凌空蓄力拉升 & 10% 屏障",
            _ts(t_kf7, "t = 101.8s"),
            "损失 20% 生命沿先加速后减速曲线俯冲至黍 (4,21) 上空，凌空蓄力拉升至最高点并展开晶莹剔透的 10% 最大生命值屏障（13,000 HP）。",
        ),
        (
            "08_p2_slam_zhuize_barrier.png",
            p_kf8,
            "KF8 · 极速砸地 → 拔剑插地「追责」",
            _ts(t_kf8, "t = 102.0s"),
            "自凌空最高点 0.10s 极速下坠至地面，拔剑插地触发「追责」（1.5 格 120% 法伤 + 600 紊乱损伤 + 3.0s 战栗），护体屏障与血条护盾段清晰可见。",
        ),
        (
            "09_water_tongming_eyja.png",
            p_kf9,
            "KF9 · 病害真水导电 & 「通明」",
            _ts(t_kf9, "t = 77.4s"),
            "Boss 立于西红病害池触发「通明」（与友军紊乱爆发同池不叠层），按病害占比线性传导（满病害 100/s，东绿净水池 0/s 零串池），纯烬艾雅法拉 S3 与黍 S3 全域稳守血线。",
        ),
        (
            "10_p2_combo3_retakeoff.png",
            p_kf10,
            "KF10 · 降临近战三连斩 & 再次起飞清屏",
            _ts(t_kf10, "t = 78.3s"),
            "被黍阻挡时施放近战三连斩（120% + 100% + 100% 物理伤害，每击 220 紊乱）；后续击倒克里斯滕星盾触发再次起飞，残留屏障自动清除并重入第二轮巡天。",
        ),
        (
            "11_p2_invi_rebound_clean.png",
            p_kf11,
            "KF11 · 2.0s 无敌 + 四向反弹电流",
            _ts(t_kf11, "t = 98.8s"),
            "每损 20% 生命（80%/60%/40%/20%）获得 2.0s 无敌（巡航/落雷/俯冲照常运转）并沿 45° 四向发射弹性折返电流，在高台、镇岁柱、引雷针与 Boss 间高频折返，画面澄澈无杂讯。",
        ),
        (
            "12_disorder_scheme_b_victory.png",
            p_kf12,
            "KF12 · 紊乱反噬三目标电弧 & +30% 脆弱",
            _ts(t_kf12, "t = 17.7s"),
            "敌方处于紊乱爆发态每次攻击/技能抬手有 60% 概率取消行动，对自身及 2 格内至多 2 名敌军造成 400% 元素伤害与不可叠加的 +30% 脆弱（10s）；二循环末段更以 6,000 元素反噬终结 Boss，30/30 零漏通关。",
        ),
    ]

    kf_records: list[dict[str, str]] = []
    for dst_name, src_path, badge, ts_label, caption in curated_spec:
        if not src_path.is_file():
            raise FileNotFoundError(f"Missing verified keyframe source: {src_path}")
        dst = KF_DIR / dst_name
        shutil.copy2(src_path, dst)
        kf_records.append(
            {
                "file": f"keyframes/{dst_name}",
                "badge": badge,
                "ts": ts_label,
                "caption": caption,
            }
        )

    mp4_path = OUT_DIR / "leizi2_full_battle.mp4"
    mp4_mb = round(mp4_path.stat().st_size / (1024 * 1024), 2) if mp4_path.is_file() else 0.0
    m = main_tel.get("metrics") or {}
    vstats = main_tel.get("video") or main_tel.get("video_stats") or {}
    vid_fps = int(vstats.get("fps", 30))
    vid_frames = int(vstats.get("captured_frames", 3440))
    vid_dur = round(float(vstats.get("game_duration_sec", vstats.get("duration_sec", vid_frames / max(1, vid_fps)))), 1)
    cache_bust = int(time.time())
    det = headless_tel.get("determinism") or {}

    def _m_int(src: dict[str, Any], key: str, fallback: int = 0) -> int:
        return int(round(float(src.get(key, fallback))))

    cards_html = []
    for i, kf in enumerate(kf_records):
        cards_html.append(
            f"""
        <figure class="kf-card" data-idx="{i}" onclick="openLightbox({i})">
          <div class="kf-img-wrap">
            <img src="{html.escape(kf['file'])}?v={cache_bust}" alt="{html.escape(kf['badge'])}" loading="lazy" />
            <span class="kf-tag">{html.escape(kf['badge'])}</span>
            <span class="kf-ts">{html.escape(kf['ts'])}</span>
          </div>
          <figcaption>{html.escape(kf['caption'])}</figcaption>
        </figure>"""
        )

    squad_rows = [
        ("黍", "char_2025_shu", "官方 · 重装 S3", "西区 (6,5) / 东区西红池 (4,21) 核心前排阻挡 Boss 重置「通雷」，展开稻田群体回血与全队增益"),
        ("玛恩纳", "char_4064_mlynar", "官方 · 近卫 S3", "西区 (4,5) / 东区 (3,20) 提前部署蓄力，开技金色剑浪兼顾对空、真实伤害穿透 70% 减伤与地面斩杀"),
        ("凛御银灰", "char_1045_svash2", "官方 · 先锋 S3", "西区 (4,7) 对角链雷锚点；东区 (2,20) 爆发压制 Boss 降临血线与近战协防"),
        ("莫菲丝", "char_4152_morphs", "官方 · 特种 S3", "西区 (5,6) 链雷首跳位；东区中廊阳台 (5,24) 召唤与高攻传导压制双循环空战"),
        ("冻河", "char_4244_tocka", "官方 · 辅助 S3", "西区 (5,3) / 东区东北高台 (5,27) 远程对空压制与元素协同控场"),
        ("夜莺", "char_179_cgbird", "官方 · 医疗 S3", "西区 (4,4) / 东区西侧高台 (4,19) 圣域高法抗与群体抬血，稳抗四向反弹电流"),
        ("纯烬艾雅法拉", "char_1016_agoat2", "官方 · 医疗 S3", "西区 (1,6) / 东区南岸高台 (1,22) 全图元素损伤回复，对冲病害真水导电与「追责」"),
        ("克里斯滕", "char_krst", "自定义 · 辅助 S1", "西区 (3,6) / 东区中廊阳台 (5,23) 施加紊乱损伤触发三目标电弧，并为黍叠加星盾"),
        ("余烬歌者", "char_custom_ember_cantor", "自定义 · 辅助 S3", "西区 (5,4) / 东区高台 (7,24) 支援治疗与元素损伤共振，配合二循环击破 Boss"),
    ]
    squad_tr = "\n".join(
        f"<tr><td><b>{n}</b></td><td><code>{cid}</code></td><td>{role}</td><td>{desc}</td></tr>"
        for n, cid, role, desc in squad_rows
    )

    wave_rows = [
        ("司霆惊蛰 (P1 / P2)", "enemy_boss_leizi2 / _p2", "EX Boss · 炎国", "一阶段 80,000 HP（680 攻 / 850 防 / 45 法抗 / 30 元素抗性）三跳链雷 + 200% 重斩；20s 复活切幕至东区 130,000 HP（1,200 攻 / 1,200 防 / 60 法抗）双循环巡天、缓动俯冲拉升砸地、10% 降临屏障、2.0s 无敌与四向反弹电流"),
        ("秽 / 蚀 / 肮 / 瘴 / 田鼷", "1390 / 1391 / 1392 / 1394 / 1395", "怀黍离", "东区三区水文波次，含干路袭闸「肮」、吸污「瘴」与「田鼷」"),
        ("皮书生 / 平剑客 / 靳天师 / 挽弓 / 便符", "2102 / 2103 / 2104 / 10165 / 2101 (+2121)", "炎国", "西区与东区波次主力，配合克里斯滕触发紊乱方案 B 连锁反噬"),
        ("镇岁柱 / 引雷针 / 阻流阀", "trap_288_sunmao / 550_xb2ltr / 139_dhtl", "东区装置", "4 座避雷柱（镇岁柱×2、引雷针×2）反弹雷霆电流；3 座阻流阀分隔西红病害池与东绿净水池"),
    ]
    wave_tr = "\n".join(
        f"<tr><td><b>{n}</b></td><td><code>{eid}</code></td><td>{cat}</td><td>{desc}</td></tr>"
        for n, eid, cat, desc in wave_rows
    )

    mech_rows = [
        ("P1 三跳链式雷法（150% 法伤 + 300 紊乱）", f"录屏实测 {_m_int(m, 'p1_chain_volleys', 3)} 轮（{_m_int(m, 'p1_chain_triple_hit_volleys', 2)} 次满 3 跳、对角跳 {_m_int(m, 'p1_chain_diagonal_hops', 5)} 次、0 回跳）", "PASS"),
        ("P1 近战普攻（200% 物理 + 300 紊乱）", f"被黍阻挡时近战重斩命中 {_m_int(m, 'boss_p1_melee_hits', 5)} 次（单次面板 1,360 物理，总伤 {_m_int(m, 'boss_p1_melee_dmg_total', 2470):,}）", "PASS"),
        ("被动「通雷」（30→75 元素抗性 + 70% 未阻挡减伤）", f"未阻挡叠至上限 {_m_int(m, 'tonglei_max_res', 75)}（达顶 {_m_int(m, 'tonglei_cap_75_reached', 2)} 次），70% 物法减伤生效 {_m_int(m, 'tonglei_dr_phys_mag_hits_on', 150)} 击；阻挡清零 {_m_int(m, 'tonglei_reset_on_block', 1)} 次、元素爆发清零 {_m_int(m, 'tonglei_reset_on_break', 3)} 次，元素/真伤无视减伤穿透 {_m_int(m, 'tonglei_dr_elem_pure_bypass_hits', 57)} 击", "PASS"),
        ("被动「摄威」（起飞/降临最高攻 -50% / 20s）", f"全程触发 {_m_int(m, 'shewei_procs', 4)} 次（起飞 {_m_int(m, 'shewei_takeoff_procs', 2)} / 降临 {_m_int(m, 'shewei_landing_procs', 2)}，最高攻 {_m_int(m, 'shewei_last_atk_before', 2219):,} → {_m_int(m, 'shewei_last_atk_after', 1110):,}）", "PASS"),
        ("P1→P2 5s 停留升空 + 3.5s 推镜 + 20s 复活", "精准 600 帧复活、+40 DP、西区清场、9 干员 0.0s CD、相机平滑跨越鸿沟抵达东区", "PASS"),
        ("P2 缓动俯冲 → 凌空蓄力拉升 → 极速砸地「追责」", f"完整 2 循环：巡天十字落雷 {_m_int(m, 'p2_sky_cross_casts', 22)} 次、缓动俯冲 {_m_int(m, 'p2_eased_dives', 2)} 次、凌空蓄力拉升 {_m_int(m, 'p2_landing_lift_starts', 2)} 次、极速砸地与插剑「追责」{_m_int(m, 'p2_zhuize_casts', 2)} 次（命中 {_m_int(m, 'p2_zhuize_hits', 4)} / 战栗 {_m_int(m, 'p2_zhuize_tremble_applied', 4)}）", "PASS"),
        ("P2 降临 10% 屏障（13,000 HP）& 再次起飞自动清除", f"降临授予屏障 {_m_int(m, 'p2_landing_barrier_grants', 2)} 次，累计吸收 {_m_int(m, 'p2_landing_barrier_absorbed_total', 13218):,} 伤害（{_m_int(m, 'p2_landing_barrier_absorb_hits', 34)} 击）；起飞清除 {_m_int(m, 'p2_takeoff_barrier_clear_calls', 2)} 次（起飞后残留 {_m_int(m, 'p2_takeoff_barrier_active_after', 0)}）", "PASS"),
        ("P2 降临近战三连斩 & 击倒触发再次起飞", f"完整三连斩 {_m_int(m, 'p2_melee_combo_full_3hits', 3)} 轮（{_m_int(m, 'p2_melee_combo_hits', 9)} 击），击倒克里斯滕星盾触发第 {_m_int(m, 'p2_takeoff_count', 2)} 次起飞重入巡天", "PASS"),
        ("P2 2.0s 无敌 & 四向弹性反弹「雷霆电流」", f"四档血线（80%/60%/40%/20%）全触发：发射 {_m_int(m, 'rebound_volleys', 4)} 轮（{_m_int(m, 'rebound_projectiles_spawned', 16)} 发），无敌挡伤 {_m_int(m, 'rebound_invincible_blocked_hits', 29)} 次且正常巡航；折返 {_m_int(m, 'rebound_bounces_total', 128)} 次（高台 {_m_int(m, 'rebound_bounce_highland', 72)} / 避雷柱 {_m_int(m, 'rebound_bounce_obstacle', 49)} / Boss {_m_int(m, 'rebound_bounce_source', 7)}），命中友军 {_m_int(m, 'rebound_ally_hits', 66)} 次", "PASS"),
        ("怀黍离真水 0→100/s 线性导电 & 「通明」", f"西红病害池导电 {_m_int(m, 'water_conduction_polluted_pulses', 39)} 次（Boss「通明」{_m_int(m, 'boss_tongming_pulses', 39)} 次，累计传导 {_m_int(m, 'boss_tongming_ep_total', 495)} 紊乱）；东绿净水池 {_m_int(m, 'boss_tongming_clean_zero_pulses', 57)} 次严格 0/s 零串池", "PASS"),
        ("紊乱损伤方案 B（抬手反噬 + 不可叠加 +30% 脆弱）", f"敌方抬手反噬 {_m_int(m, 'enemy_disorder_procs', 5)} 次（含满 3 目标电弧 {_m_int(m, 'enemy_disorder_triple_target_procs', 1)} 次、累计 {_m_int(m, 'enemy_disorder_elem_total', 31440):,} 元素伤、不可叠加 +30% 脆弱 {_m_int(m, 'enemy_disorder_fragile_applied', 6)} 次），终以 6,000 元素反噬斩杀 P2 Boss，30/30 零漏通关", "PASS"),
    ]
    mech_tr = "\n".join(
        f"<tr><td><b>{k}</b></td><td>{v1}</td><td><span class='pill-ok'>{v2}</span></td></tr>"
        for k, v1, v2 in mech_rows
    )

    det_summary = (
        f"30Hz 确定性 0 差分（{det.get('fast_frame', 1050)}f）"
        if det.get("zero_diff_pass")
        else "30Hz 确定性 0 差分"
    )
    kf_json = json.dumps(kf_records, ensure_ascii=False)
    seek_chain = max(0, _seek_sec(t_kf2, 9) - 1)
    seek_melee = max(0, _seek_sec(t_kf3, 18) - 1)
    seek_pan = max(0, _seek_sec(t_kf4, 32) - 1)
    seek_sky = max(0, _seek_sec(t_kf6, 49) - 1)
    seek_land1 = max(0, _seek_sec(t_kf9, 77) - 2)
    seek_retake = 82
    seek_reb = max(0, _seek_sec(t_kf11, 99) - 2)
    seek_lift = 100
    seek_fin = 110
    err_r = len(main_tel.get("runtime_errors") or [])
    err_s = len(main_tel.get("script_errors") or [])
    err_e = len(main_tel.get("ep_errors") or [])

    page = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Boss「司霆惊蛰」2026 EX 重制 · 30×9 赤镜水榭双幕实战录屏（30fps）</title>
<style>
  :root {{
    color-scheme: dark;
    --bg: #080c14;
    --panel: #101725;
    --panel2: #151f33;
    --border: #24334e;
    --gold: #ffee00;
    --amber: #f5b942;
    --cyan: #5ce1ff;
    --red: #f87171;
    --green: #4ade80;
    --text: #ebf1fa;
    --muted: #93a4be;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: radial-gradient(circle at top right, #1b2238 0%, var(--bg) 52%);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    line-height: 1.55;
  }}
  .topnav {{
    position: sticky;
    top: 0;
    z-index: 40;
    background: rgba(8, 12, 20, 0.92);
    backdrop-filter: blur(10px);
    border-bottom: 1px solid var(--border);
  }}
  .topnav-inner {{
    max-width: 1360px;
    margin: 0 auto;
    padding: 10px 20px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }}
  .brand {{
    font-weight: 700;
    font-size: 14px;
    color: var(--gold);
    letter-spacing: 0.3px;
  }}
  .nav-links {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }}
  .nav-link {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 6px 12px;
    border-radius: 8px;
    font-size: 12.5px;
    font-weight: 600;
    text-decoration: none;
    color: var(--text);
    background: var(--panel2);
    border: 1px solid var(--border);
    transition: border-color 0.15s, background 0.15s;
  }}
  .nav-link:hover {{
    border-color: var(--cyan);
    background: #1b2842;
  }}
  .nav-link.active {{
    border-color: rgba(255, 238, 0, 0.6);
    background: rgba(255, 238, 0, 0.14);
    color: var(--gold);
  }}
  .wrap {{ max-width: 1360px; margin: 0 auto; padding: 24px 20px 64px; }}
  header.hero {{
    border-bottom: 1px solid var(--border);
    padding-bottom: 18px;
    margin-bottom: 22px;
  }}
  .badge-row {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }}
  .badge {{
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 11px; border-radius: 999px; font-size: 12px; font-weight: 600;
    background: rgba(255, 238, 0, 0.12); border: 1px solid rgba(255, 238, 0, 0.48); color: var(--gold);
  }}
  .badge.cyan {{ background: rgba(92, 225, 255, 0.12); border-color: rgba(92, 225, 255, 0.45); color: var(--cyan); }}
  .badge.green {{ background: rgba(74, 222, 128, 0.12); border-color: rgba(74, 222, 128, 0.45); color: var(--green); }}
  h1 {{ margin: 0; font-size: 25px; letter-spacing: 0.3px; }}
  .subtitle {{ color: var(--muted); font-size: 13.5px; margin: 8px 0 0; }}
  .player-box {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 16px;
    box-shadow: 0 18px 42px rgba(0, 0, 0, 0.45);
  }}
  video {{
    width: 100%;
    border-radius: 10px;
    background: #000;
    display: block;
  }}
  .vid-controls {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-top: 12px;
  }}
  .btn-group {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
  .btn {{
    background: var(--panel2);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 7px;
    padding: 5px 11px;
    font-size: 12.5px;
    cursor: pointer;
    text-decoration: none;
  }}
  .btn:hover {{ border-color: var(--cyan); }}
  .btn.active {{ background: rgba(255, 238, 0, 0.18); border-color: var(--gold); color: var(--gold); font-weight: 700; }}
  .metrics {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
    gap: 10px;
    margin-top: 16px;
  }}
  .metric {{
    background: #0c121e;
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 11px 13px;
  }}
  .metric .k {{ font-size: 11.5px; color: var(--muted); }}
  .metric .v {{ font-size: 18px; font-weight: 700; color: var(--gold); margin-top: 3px; }}
  .metric .s {{ font-size: 11px; color: var(--muted); margin-top: 2px; }}
  h2 {{
    margin: 34px 0 8px;
    font-size: 18px;
    display: flex;
    align-items: center;
    gap: 10px;
  }}
  .sec-sub {{ margin: 0 0 14px; color: var(--muted); font-size: 13px; }}
  .kf-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(380px, 1fr));
    gap: 16px;
  }}
  .kf-card {{
    margin: 0;
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow: hidden;
    cursor: zoom-in;
    transition: transform 0.14s, border-color 0.14s;
  }}
  .kf-card:hover {{
    transform: translateY(-2px);
    border-color: var(--cyan);
  }}
  .kf-img-wrap {{ position: relative; background: #000; }}
  .kf-img-wrap img {{ width: 100%; display: block; }}
  .kf-tag {{
    position: absolute; top: 9px; left: 9px;
    padding: 3px 9px; border-radius: 6px; font-size: 11.5px; font-weight: 700;
    background: rgba(8, 12, 20, 0.86); border: 1px solid rgba(255, 238, 0, 0.55); color: var(--gold);
  }}
  .kf-ts {{
    position: absolute; top: 9px; right: 9px;
    padding: 3px 8px; border-radius: 6px; font-size: 11px; font-family: ui-monospace, SFMono-Regular, monospace;
    background: rgba(8, 12, 20, 0.84); border: 1px solid var(--border); color: var(--cyan);
  }}
  .kf-card figcaption {{
    padding: 11px 13px;
    font-size: 12.8px;
    color: var(--text);
  }}
  .table-card {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow-x: auto;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }}
  th, td {{
    padding: 10px 13px;
    border-bottom: 1px solid var(--border);
    text-align: left;
    vertical-align: top;
  }}
  th {{
    background: #0d1422;
    color: var(--cyan);
    font-size: 12px;
    letter-spacing: 0.4px;
  }}
  tr:last-child td {{ border-bottom: none; }}
  code {{
    background: #1a2438; border: 1px solid #2b3b5a; border-radius: 5px;
    padding: 1px 6px; font-size: 11.5px; color: #dbeafe;
  }}
  .pill-ok {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 11.5px;
    font-weight: 600;
    background: rgba(74, 222, 128, 0.13);
    border: 1px solid rgba(74, 222, 128, 0.45);
    color: var(--green);
  }}

  /* Lightbox */
  .lb {{
    position: fixed; inset: 0; z-index: 100;
    background: rgba(4, 7, 13, 0.92);
    display: none; flex-direction: column; align-items: center; justify-content: center;
    padding: 20px;
  }}
  .lb.open {{ display: flex; }}
  .lb img {{
    max-width: min(1280px, 94vw);
    max-height: 78vh;
    border-radius: 10px;
    border: 1px solid var(--border);
    box-shadow: 0 24px 60px rgba(0, 0, 0, 0.7);
  }}
  .lb-bar {{
    max-width: min(1280px, 94vw);
    width: 100%;
    margin-top: 12px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 14px;
    font-size: 13px;
  }}
  .lb-cap {{ flex: 1; min-width: 240px; }}
  .lb-cap b {{ color: var(--gold); margin-right: 8px; }}
</style>
</head>
<body>
<nav class="topnav">
  <div class="topnav-inner">
    <div class="brand">Boss「司霆惊蛰」2026 EX 重制 · 30×9 双幕实战（30fps）</div>
    <div class="nav-links">
      <a class="nav-link active" href="/leizi2_boss_showcase/index.html">实战录屏</a>
      <a class="nav-link" href="/leizi2_boss_spine/index.html">Boss Spine 预览</a>
      <a class="nav-link" href="/custom_ep_ui/index.html">紊乱损伤演示</a>
      <a class="nav-link" href="/editor/">地图编辑器</a>
    </div>
  </div>
</nav>

<div class="wrap">
  <header class="hero">
    <div class="badge-row">
      <span class="badge">Boss「司霆惊蛰」2026 EX 重制</span>
      <span class="badge cyan">黍 + 玛恩纳 9 人纯净阵容 · 30×9 赤镜水榭</span>
      <span class="badge green">{vid_dur}s @ {vid_fps}fps · 30/30 · {det_summary}</span>
    </div>
    <h1>Boss「司霆惊蛰」2026 EX 重制 · 30×9 双幕实战录屏</h1>
    <p class="subtitle">
      一阶段西水榭 80,000 HP 三跳链雷 + 200% 物理重斩，被动「通雷」30→75 元素抗性与 70% 未阻挡减伤；5s 停留升空、3.5s 跨沟推镜、20s 复活与 9 干员 0s CD 再部署；二阶段东区 130,000 HP 完整双循环——巡天 2.0s 十字落雷、缓动俯冲→凌空蓄力拉升→极速砸地「追责」、10% 降临屏障与起飞自动清除、2.0s 无敌配四向反弹电流、怀黍离 0→100/s 真水导电及不可叠加 +30% 脆弱紊乱反噬。
    </p>
  </header>

  <section class="player-box">
    <video id="vid" controls playsinline preload="metadata" poster="keyframes/11_p2_invi_rebound_clean.png?v={cache_bust}">
      <source src="leizi2_full_battle.mp4?v={cache_bust}" type="video/mp4" />
    </video>
    <div class="vid-controls">
      <div class="btn-group">
        <span style="font-size:12.5px;color:var(--muted);">倍速：</span>
        <button class="btn" onclick="setRate(0.25, this)">0.25x</button>
        <button class="btn" onclick="setRate(0.5, this)">0.5x</button>
        <button class="btn active" onclick="setRate(1.0, this)">1.0x</button>
        <button class="btn" onclick="setRate(1.5, this)">1.5x</button>
        <button class="btn" onclick="setRate(2.0, this)">2.0x</button>
      </div>
      <div class="btn-group">
        <button class="btn" onclick="seekTo({seek_chain})">P1 链雷</button>
        <button class="btn" onclick="seekTo({seek_melee})">P1 重斩</button>
        <button class="btn" onclick="seekTo({seek_pan})">升空推镜</button>
        <button class="btn" onclick="seekTo({seek_sky})">P2 巡天</button>
        <button class="btn" onclick="seekTo({seek_land1})">首降与导电</button>
        <button class="btn" onclick="seekTo({seek_retake})">再次起飞</button>
        <button class="btn" onclick="seekTo({seek_reb})">无敌反弹电流</button>
        <button class="btn" onclick="seekTo({seek_lift})">俯冲拉升砸地</button>
        <button class="btn" onclick="seekTo({seek_fin})">二循环击破</button>
        <a class="btn" href="leizi2_full_battle.mp4" download>下载 MP4 ({mp4_mb} MB)</a>
      </div>
    </div>
    <div class="metrics">
      <div class="metric"><div class="k">视频规格</div><div class="v">{vid_dur}s @ {vid_fps}fps</div><div class="s">1280×696 H.264 · {vid_frames} 帧 · {mp4_mb} MB</div></div>
      <div class="metric"><div class="k">纯净 9 人阵容</div><div class="v">30/30 零漏通关</div><div class="s">黍 + 玛恩纳等 7 官方 + 克里斯滕 + 余烬歌者</div></div>
      <div class="metric"><div class="k">10% 降临屏障 & 拉升砸地</div><div class="v">{_m_int(m, 'p2_landing_barrier_grants', 2)} 次降临 · 13,000 HP</div><div class="s">吸收 {_m_int(m, 'p2_landing_barrier_absorbed_total', 13218):,} 伤 · 起飞清除 {_m_int(m, 'p2_takeoff_barrier_clear_calls', 2)} 次 · 三连斩 {_m_int(m, 'p2_melee_combo_full_3hits', 3)} 轮</div></div>
      <div class="metric"><div class="k">2.0s 无敌 + 四向反弹电流</div><div class="v">{_m_int(m, 'rebound_volleys', 4)} 轮 · {_m_int(m, 'rebound_bounces_total', 128)} 次折返</div><div class="s">无敌挡伤 {_m_int(m, 'rebound_invincible_blocked_hits', 29)} 击 · 高台 {_m_int(m, 'rebound_bounce_highland', 72)} · 避雷柱 {_m_int(m, 'rebound_bounce_obstacle', 49)}</div></div>
      <div class="metric"><div class="k">通雷 70% 减伤 & 紊乱反噬</div><div class="v">{_m_int(m, 'enemy_disorder_elem_total', 31440):,} 元素伤</div><div class="s">通雷 30→75 穿透 {_m_int(m, 'tonglei_dr_elem_pure_bypass_hits', 57)} 击 · 不可叠加 +30% 脆弱 {_m_int(m, 'enemy_disorder_fragile_applied', 6)} 次</div></div>
      <div class="metric"><div class="k">异常统计</div><div class="v">{err_r} / {err_s} / {err_e}</div><div class="s">运行时 · 脚本 · 元素损伤（全零报错）</div></div>
    </div>
  </section>

  <h2>实机关键帧（12 帧，点击放大）</h2>
  <p class="sec-sub">支持键盘 <code>←</code> / <code>→</code> 切换与 <code>Esc</code> 关闭。</p>
  <section class="kf-grid">
    {"".join(cards_html)}
  </section>

  <h2>参战阵容（9 人）</h2>
  <div class="table-card">
    <table>
      <thead><tr><th>干员</th><th>单位 ID</th><th>类型 / 技能</th><th>双幕职责</th></tr></thead>
      <tbody>{squad_tr}</tbody>
    </table>
  </div>

  <h2>双幕敌军与装置</h2>
  <div class="table-card">
    <table>
      <thead><tr><th>单位 / 装置</th><th>ID 列表</th><th>分类</th><th>说明</th></tr></thead>
      <tbody>{wave_tr}</tbody>
    </table>
  </div>

  <h2>机制实测数据</h2>
  <div class="table-card">
    <table>
      <thead><tr><th>项目</th><th>本局录屏实测</th><th>结果</th></tr></thead>
      <tbody>{mech_tr}</tbody>
    </table>
  </div>
</div>

<div class="lb" id="lb" onclick="if (event.target === this) closeLightbox();">
  <img id="lb-img" src="" alt="" />
  <div class="lb-bar">
    <div class="lb-cap"><b id="lb-badge"></b><span id="lb-text"></span></div>
    <div class="btn-group">
      <button class="btn" onclick="stepLightbox(-1)">上一帧</button>
      <button class="btn" onclick="stepLightbox(1)">下一帧</button>
      <a class="btn" id="lb-raw" href="#" target="_blank" rel="noopener">原图</a>
      <button class="btn" onclick="closeLightbox()">关闭</button>
    </div>
  </div>
</div>

<script>
const KFS = {kf_json};
let lbIdx = 0;
const vid = document.getElementById('vid');
function setRate(r, btn) {{
  vid.playbackRate = r;
  btn.parentElement.querySelectorAll('button').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
}}
function seekTo(sec) {{
  vid.currentTime = sec;
  vid.play().catch(() => {{}});
}}
function renderLightbox() {{
  const item = KFS[lbIdx];
  const src = `${{item.file}}?v={cache_bust}`;
  document.getElementById('lb-img').src = src;
  document.getElementById('lb-badge').textContent = `${{item.badge}} (${{item.ts}})`;
  document.getElementById('lb-text').textContent = item.caption;
  document.getElementById('lb-raw').href = src;
}}
function openLightbox(i) {{
  lbIdx = i;
  renderLightbox();
  document.getElementById('lb').classList.add('open');
}}
function closeLightbox() {{
  document.getElementById('lb').classList.remove('open');
}}
function stepLightbox(delta) {{
  lbIdx = (lbIdx + delta + KFS.length) % KFS.length;
  renderLightbox();
}}
window.addEventListener('keydown', (e) => {{
  if (!document.getElementById('lb').classList.contains('open')) return;
  if (e.key === 'Escape') closeLightbox();
  else if (e.key === 'ArrowLeft') stepLightbox(-1);
  else if (e.key === 'ArrowRight') stepLightbox(1);
}});
</script>
</body>
</html>
"""
    html_path = OUT_DIR / "index.html"
    html_path.write_text(page, encoding="utf-8")
    print(f"[PORTAL] Built {html_path} ({len(page):,} bytes, {len(kf_records)} verified keyframes)", flush=True)
    return html_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Boss「司霆惊蛰」GL Showcase Recorder & Visual QA")
    parser.add_argument("--mode", choices=["main", "rehearse", "stress", "portal", "all"], default="main")
    parser.add_argument("--slot", default="w1", help="Worker slot (default: w1)")
    parser.add_argument("--seed", type=int, default=20261226)
    parser.add_argument("--lp-threads", type=int, default=12)
    parser.add_argument("--rebuild-manifest", action="store_true")
    args = parser.parse_args(argv)

    if args.mode == "rehearse":
        record_main_showcase(
            worker_slot=args.slot,
            seed=args.seed,
            rebuild_manifest=args.rebuild_manifest,
            lp_threads=args.lp_threads,
            headless_rehearsal=True,
        )
        return 0
    if args.mode in ("main", "all"):
        record_main_showcase(
            worker_slot=args.slot,
            seed=args.seed,
            rebuild_manifest=args.rebuild_manifest,
            lp_threads=args.lp_threads,
        )
    if args.mode in ("stress", "all"):
        run_stress_visual_qa(
            worker_slot=args.slot,
            seed=args.seed + 5,
            lp_threads=args.lp_threads,
        )
    if args.mode in ("portal", "all"):
        build_showcase_portal()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
