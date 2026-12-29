#!/usr/bin/env python3
"""Build & export the complete Boss「司霆惊蛰」(`enemy_boss_leizi2`) + 9-Operator Dream Squad
+ 紊乱损伤 Scheme B + 怀黍离线性病害导电 `ark-custom-manifest-v2` bundle & dual-arena stage compiler.

Outputs:
  - `ark-battle/custom_units/exports/boss_leizi2/boss_leizi2.manifest.json`

Architecture (100% Native-First, ZERO `ark.on("tick", ...)` polling, 100% Official Assets):
  1. Verbatim Boss Spine loaded from `ark-battle/custom_units/exports/boss_leizi2/spine_config.json`
     (`straight_alpha: true`, `graphic_scale: 0.32`, `default_face: "LEFT"`, `phase_anim_maps`,
     30Hz deterministic `ark.animateHeight` easing curves).
  2. Merged custom operators `char_krst` (克里斯滕, Talent 2 patched to inflict `disorder` EP) and
     `char_custom_ember_cantor` (余烬歌者), each script isolated in an IIFE to prevent global collisions.
  3. Complete Boss「司霆惊蛰」state machine (`enemy_boss_leizi2` P1 West + `enemy_boss_leizi2_p2` P2 East):
     - 2026 EX-level stats: P1 (`80,000 HP / 680 ATK / 850 DEF / 45 MR / 30 EP_RES`),
       P2 (`130,000 HP / 1200 ATK / 1200 DEF / 60 MR / 30 EP_RES`).
     - P1 Ground + native 3-hop `projectile_leizi_s2` (1-tile incl. diagonals, non-backtracking) + 150% vs Disorder break
     - Passive「通雷」: base built-in `ep_resistance: 30.0` + native stackable `boss_leizi2_tonglei` (+15/EP hit up to 75 while unblocked) + official 2.8.01 BSON `template_key: "damage_scale[unblocked]"` `boss_leizi2_unblocked_dr` (70% Physical & Magical DR automatically bypassed via native `Nodes.CheckBlocked` when blocked, removed during ANY Element Break, excludes Elemental/True damage); resets `EP_RESISTANCE` to 30 when blocked or on ANY Element Break!
     - Passive「摄威」(左手骑士-faithful `boss_leizi2_shewei` `-50% ATK FINAL_SCALER` / 20s / `wind_buff_01` to highest-ATK ally on every takeoff & landing)
     - P1->P2 20s (`600`f) invincible revive + `+40` DP + `LevelDirector` dual-arena switch (`respawn_ratio=0.0`, camera pan, thundercloud lighting, BGM switch, East 怀黍离+炎国 wave)
     - P2 巡天态 (FLY, `+0.45` hover via `ark.animateHeight`, `DISARMED`, `boss_fly_loop` pursuit, native stackable `boss_leizi2_p2_atk_stack` 3s +5% ATK max 20, 2.0s 5-tile cross lightning, descends at 20 stacks OR 20% airborne HP loss, clears landing Barrier on takeoff!)
     - P2 降临态 (eased horizontal swoop `ease_in_out_cubic` 0.45-0.70s -> overhead anticipation lift `+0.45 -> +1.25` `0.22s ease_out_cubic` + `leizi2_skill_01_start_01` -> rapid meteor slam `+1.25 -> 0.0` `0.10s ease_in_cubic` synced to native `Skill_1_Begin` `OnAttack` 「追责」 + 10% Max HP `13,000` official 2.8.01 BSON `template_key: "shield_all"` Barrier `boss_leizi2_landing_barrier` (`common_shield_01`) + decluttered crisp VFX + 「摄威」 + Melee 3-Hit `Combo_3` + unblocked 3-hop chain + 4s -1 stack / kill -10 stacks / re-takeoff +1 stack)
     - P2 4-way rebounding「雷霆电流」(`projectile_char_leizi2_s3` × 4 on every 20% P2 HP threshold OR ally kill, unified 1.5s CD, grants native 2.0s Invincibility `boss_leizi2_rebound_invincible` without freezing Boss movement or stopping orbs!)
  4. 怀黍离真水线性病害导电 (`0 -> 100/s` via `ark.getTilePolluteInfo` + `elementBreak` + `stageSchedule(15)`).
  5. Global 紊乱损伤 (`disorder`) Scheme B: Enemy 60% cast-level `abilityCastStart` cancel (ONLY `ATTACK`/`COMBAT` casts — zero rebound/splash self-nuke!) -> attacker + up to 2 nearest hostile enemies within 2.0 tiles -> 400% ATK Element dmg + official non-stacking `+30%` Fragile (`weak[limit]` `damage_scale: 1.3`, 10.0s) + 250 Disorder EP; Ally 40% `abilityCastStart` Palsy cancel + 500 True self-dmg.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))
sys.path.insert(0, str(ARK_BATTLE_ROOT / "tools"))

from arkbattle.session import to_wine_path  # noqa: E402
from map_editor.session_bridge import EDITOR_PROJECTS_DIR, compile_project  # noqa: E402

BOSS_EXPORT_DIR = (ARK_BATTLE_ROOT / "custom_units" / "exports" / "boss_leizi2").resolve()
SPINE_CONFIG_PATH = BOSS_EXPORT_DIR / "spine_config.json"
MANIFEST_OUT_PATH = BOSS_EXPORT_DIR / "boss_leizi2.manifest.json"
KRST_EXPORT_DIR = (ARK_BATTLE_ROOT / "custom_units" / "exports" / "char_krst").resolve()
KRST_MANIFEST_PATH = KRST_EXPORT_DIR / "char_krst.manifest.json"
CANTOR_EXPORT_DIR = (ARK_BATTLE_ROOT / "custom_units" / "exports" / "char_custom_ember_cantor").resolve()
CANTOR_MANIFEST_PATH = CANTOR_EXPORT_DIR / "char_custom_ember_cantor.manifest.json"
DISORDER_ICON_PATH = (ARK_BATTLE_ROOT / "custom_units" / "assets" / "ep_icons" / "disorder_lightning.png").resolve()
EDITOR_PROJECT_PATH = EDITOR_PROJECTS_DIR / "leizi2_mirrorlake_arena.json"

# 9-Operator Visually Clean Dream Squad (7 Official passed to BattleSession + 2 Custom injected via manifest!)
OFFICIAL_7_OPERATORS: list[dict[str, Any]] = [
    {"id": "char_1045_svash2", "phase": 2, "level": 90, "skill_index": 2},            # 凛御银灰 S3
    {"id": "char_2025_shu", "phase": 2, "level": 90, "skill_index": 2},               # 黍 S3 (离离枯荣 — 怀黍离3阻挡奶盾)
    {"id": "char_4152_morphs", "phase": 2, "level": 90, "skill_index": 2},            # 莫菲丝 S3
    {"id": "char_4244_tocka", "phase": 2, "level": 90, "skill_index": 2},             # 冻河 S3
    {"id": "char_179_cgbird", "phase": 2, "level": 90, "skill_index": 2},             # 夜莺 S3
    {"id": "char_1016_agoat2", "phase": 2, "level": 90, "skill_index": 2},            # 纯烬艾雅法拉 S3
    {"id": "char_4064_mlynar", "phase": 2, "level": 90, "skill_index": 2},            # 玛恩纳 S3 (未照耀的荣光 — 干净金色剑气+真伤对空)
]
CUSTOM_2_OPERATOR_IDS: list[str] = [
    "char_krst",                   # 克里斯滕 S1 (Custom, Disorder T2)
    "char_custom_ember_cantor",    # 余烬歌者 S3 (Custom)
]
SQUAD_9_OPERATOR_IDS: list[str] = [op["id"] for op in OFFICIAL_7_OPERATORS] + CUSTOM_2_OPERATOR_IDS

BOSS_LEIZI2_STAGE_JS = r"""// @ts-check
/// <reference path="../../../native/ark-engine.d.ts" />

(() => {
  // ==========================================================================
  // Boss「司霆惊蛰」(`enemy_boss_leizi2` P1 + `enemy_boss_leizi2_p2` P2)
  // + 怀黍离真水线性病害导电 (0 -> 100/s)
  // + 紊乱损伤 (`disorder`) Scheme B (Global)
  // STRICTLY ZERO `ark.on("tick", ...)` POLLING — 100% DISCRETE EVENT-DRIVEN!
  // ==========================================================================

  const BOSS_P1_ID = "enemy_boss_leizi2";
  const BOSS_P2_ID = "enemy_boss_leizi2_p2";
  const EAST_COL_MIN = 17;
  const WEST_COL_MAX = 12;

  const PILLAR_IDS = new Set([
    "trap_550_xb2ltr",
    "trap_288_sunmao",
  ]);

  const ANIM_P1_GROUND = {
    Idle: "Idle_Ground",
    Move: "Move_Ground",
    Attack: "Skill_3_Loop", // Blocked melee uses official single-slash Skill_3_Loop; ranged chain plays Skill_2_Loop!
    Die: "Die_Ground",
  };
  const ANIM_P2_SKY = {
    Idle: "Idle_Air",
    Move: "Move_Fly",
    Attack: "Skill_2_Loop",
    Die: "Die_Air",
  };
  const ANIM_P2_DESCENT = {
    Idle: "Skill_3_Idle",
    Move: "Move_P2",
    Attack: "Combo_3",
    Die: "Die_Ground",
  };

  // East Arena asymmetric Figure-8 sky patrol loop (`boss_fly_loop`) sweeping all 4 quadrants!
  const P2_FLY_LOOP = [
    { row: 6, col: 20 }, // NW Dry Veranda
    { row: 4, col: 23 }, // Central Sluice Hub
    { row: 2, col: 26 }, // SE Shelter Baffle / East Clean
    { row: 5, col: 26 }, // NE Flank Sluice
    { row: 3, col: 20 }, // West Crimson Core
    { row: 2, col: 22 }, // South Dam Pier
  ];

  // 45-degree diagonal directions for maximum multi-bounce zig-zag across East Arena
  const REBOUND_DIRS = [
    [0.70710678, 0.70710678],
    [0.70710678, -0.70710678],
    [-0.70710678, 0.70710678],
    [-0.70710678, -0.70710678],
  ];

  const REVIVE_FRAMES = 600; // 20.0s @ 30Hz
  const REVIVE_WAIT_PULSE_FRAMES = 75;  // 2.5s mid-wait thunder pulse in West Arena
  const REVIVE_ASCEND_FRAMES = 135;     // 4.5s Boss P1 sky ascension out of frame right before 5.0s camera pan!
  const REVIVE_DP_REFILL = 40;
  const P1_CHAIN_EP = 300.0;
  const P1_MELEE_EP = 300.0;
  const TONGLEI_BASE_RES = 30;
  const TONGLEI_STEP = 15;
  const TONGLEI_MAX_STACKS = 3; // Base 30 + 3*15 = 75
  const TONGLEI_CAP = 75;
  const SHEWEI_DURATION = 20.0;
  const P2_ATK_STACK_MAX = 20;
  const P2_SKY_STACK_INTERVAL_FRAMES = 90;  // 3.0s
  const P2_SKY_CROSS_INTERVAL_FRAMES = 60;  // 2.0s
  const P2_GROUND_DECAY_INTERVAL_FRAMES = 120; // 4.0s
  const P2_LANDING_BARRIER_RATIO = 0.10; // 10% Max HP native Barrier (13,000 HP), cleared on takeoff!
  const P2_HOVER_HEIGHT = 0.45;
  const P2_LIFT_HEIGHT = 1.30;
  const P2_LIFT_SEC = 0.20; // 6 frames ease_out_cubic overhead anticipation lift
  const P2_LIFT_FRAMES = 6;
  const P2_APEX_HEIGHT = 1.42;
  const P2_APEX_HOLD_SEC = 0.1333; // 4 frames synced to Skill_1_Begin 0.000s..0.1333s sword-raise
  const P2_SLAM_SEC = 0.1667; // 5 frames ease_in_cubic rapid meteor slam (4f + 5f = 9f = exact OnAttack @ 0.300s!)
  const P2_ZHUIZE_RADIUS = 1.5;
  const P2_ZHUIZE_ATK_SCALE = 1.2; // 120% ATK Magical
  const P2_ZHUIZE_EP = 600.0;
  const P2_ZHUIZE_TREMBLE_SEC = 3.0;
  const P2_MELEE_COMBO_EP = 220.0;
  const REBOUND_SPEED = 3.8;
  const REBOUND_LIFETIME = 10.0;
  const REBOUND_MAX_BOUNCES = 8;
  const REBOUND_EP = 260.0;
  const REBOUND_INVINCIBLE_SEC = 2.0; // Native 2.0s Invincible on 4-way rebound volley!
  const REBOUND_UNIFIED_COOLDOWN_FRAMES = 45; // Unified 1.5s cooldown across ALL 20% HP & operator-kill triggers!
  const REBOUND_TOKEN_KILL_COOLDOWN_FRAMES = 300; // Prevent infinite invincibility/whiteout loop from respawning summon tokens (e.g. Kalton ghosts)!
  const WATER_PULSE_FRAMES = 15; // 0.5s
  const WATER_BREAK_DURATION_FRAMES = 300; // 10.0s
  const WATER_MAX_RATE_PER_SEC = 100.0;

  // Scheme B Disorder constants (official non-stacking +30% Fragile `weak[limit]`)
  const DISORDER_BACKLASH_RADIUS = 2.0;
  const DISORDER_BACKLASH_MAX_TARGETS = 3;
  const DISORDER_BACKLASH_ATK_SCALE = 4.0;
  const DISORDER_BACKLASH_EP = 250.0;
  const DISORDER_WEAK_SCALE = 1.3;
  const DISORDER_WEAK_DURATION = 10.0;

  // Boss runtime state
  /** @type {number} */
  let p1BossUid = 0;
  /** @type {number} */
  let p2BossUid = 0;
  /** @type {number} */
  let activeBossUid = 0;
  /** @type {number} */
  let bossPhase = 0; // 0=none, 1=P1 West, 2=P2 East
  /** @type {boolean} */
  let p1Reviving = false;
  /** @type {boolean} */
  let p1HandedOff = false;
  /** @type {number} */
  let p1ReviveStartFrame = 0;

  // Passive 「通雷」(native base ep_resistance=30 + stackable `boss_leizi2_tonglei` + official `damage_scale[unblocked]`)
  /** @type {number} */
  let tongleiStacks = 0;
  /** @type {number} */
  let tongleiMaxRes = TONGLEI_BASE_RES;
  /** @type {number} */
  let tongleiDrOnSamplesLogged = 0;
  /** @type {number} */
  let tongleiDrOffSamplesLogged = 0;
  /** @type {number} */
  let tongleiDrBypassSamplesLogged = 0;
  /** @type {Map<number, boolean>} */
  const bossHitDrByDepth = new Map();
  /** @type {number} */
  let reboundBounceEventsLogged = 0;

  // P1 & P2 Chain Lightning tracking (per-projectile hop audit via native C# `projectileHit`!)
  /** @type {Set<number>} */
  const p1ChainProjUids = new Set();
  /** @type {Set<number>} */
  const p2ChainProjUids = new Set();
  /** @type {Map<number, Array<{ uid: number; id: string; row: number; col: number; dmg: number; ep: number }>>} */
  const p1ChainHopsByProj = new Map();
  /** @type {Map<number, Array<{ uid: number; id: string; row: number; col: number; dmg: number; ep: number }>>} */
  const p2ChainHopsByProj = new Map();

  // P2 Sky / Descent / Rebound state
  /** @type {"NONE" | "FLY" | "DESCENDING" | "LANDING" | "GROUND"} */
  let p2SkyState = "NONE";
  /** @type {number} */
  let p2MaxHp = 0;
  /** @type {number} */
  let p2AirborneStartHp = 0;
  /** @type {number} */
  let p2AtkStacks = 0;
  /** @type {number} */
  let p2MaxAtkStacks = 0;
  /** @type {number} */
  let p2ReboundThresholdsCrossed = 0;
  /** @type {number} */
  let p2FlyLoopIdx = 0;
  /** @type {Set<number>} */
  const reboundProjUids = new Set();
  /** @type {Set<number>} */
  const eastPillarUids = new Set();
  /** @type {number} */
  let p2LandedFrame = 0;
  /** @type {string} */
  let p2LandingReason = "";
  /** @type {number} */
  let p2LandingTargetUid = 0;
  /** @type {string} */
  let pendingLandingReboundReason = "";
  /** @type {number} */
  let lastReboundFrame = -9999;
  /** @type {number} */
  let lastTokenReboundFrame = -9999;
  /** @type {boolean} */
  let inBossScriptedDamage = false;

  // Unified non-stacking water conduction state (Ally Disorder Break + Boss 「通明」)
  /** @type {Map<number, number>} */
  const activeAllyWaterBreakers = new Map();
  /** @type {boolean} */
  let waterConductLoopScheduled = false;

  // Disorder Scheme B reentrancy guards
  /** @type {boolean} */
  let inDisorderBacklash = false;
  /** @type {boolean} */
  let inBacklashEpInflict = false;

  // --------------------------------------------------------------------------
  // Helpers
  // --------------------------------------------------------------------------

  /**
   * Deterministic list of live ally operators (excluding tokens, traps, ally movers).
   * @param {(op: ArkEntitySnapshot) => boolean} [pred]
   * @returns {ArkEntitySnapshot[]}
   */
  function getLiveAllies(pred) {
    const ops = ark.listOperators();
    /** @type {ArkEntitySnapshot[]} */
    const out = [];
    for (let i = 0; i < ops.length; i++) {
      const op = ops[i];
      if (!op || !op.alive || op.side !== ark.SideType.ALLY) continue;
      if (op.isToken || op.isTrap || op.isAllyMover) continue;
      if (pred && !pred(op)) continue;
      out.push(op);
    }
    out.sort((a, b) => a.uid - b.uid);
    return out;
  }

  /**
   * Collect all live East Arena 「避雷柱」 UIDs for explicit rebound bounce.
   * @returns {number[]}
   */
  function collectEastPillarUids() {
    /** @type {number[]} */
    const uids = [];
    const seen = new Set();
    for (const puid of eastPillarUids) {
      const ent = ark.getEntity(puid);
      if (ent && ent.alive && ent.col >= EAST_COL_MIN && !seen.has(ent.uid)) {
        seen.add(ent.uid);
        uids.push(ent.uid);
      }
    }
    const traps = ark.listTraps();
    for (let i = 0; i < traps.length; i++) {
      const t = traps[i];
      if (!t || !t.alive || t.col < EAST_COL_MIN) continue;
      if (PILLAR_IDS.has(t.id) && !seen.has(t.uid)) {
        seen.add(t.uid);
        uids.push(t.uid);
      }
    }
    const chars = ark.listAllChars();
    for (let i = 0; i < chars.length; i++) {
      const c = chars[i];
      if (!c || !c.alive || c.col < EAST_COL_MIN) continue;
      if (PILLAR_IDS.has(c.id) && !seen.has(c.uid)) {
        seen.add(c.uid);
        uids.push(c.uid);
      }
    }
    uids.sort((a, b) => a - b);
    return uids;
  }

  /**
   * Keep P2 Boss's native stackable `boss_leizi2_p2_atk_stack` buff (+5% ATK × up to 20)
   * strictly synchronized with `p2AtkStacks` (ZERO `watchAttributes` overhead!).
   * @param {number} nextCount
   */
  function setP2AtkStacks(nextCount) {
    const clamped = Math.max(0, Math.min(P2_ATK_STACK_MAX, Math.round(nextCount)));
    const prev = p2AtkStacks;
    p2AtkStacks = clamped;
    if (p2BossUid) {
      if (clamped === 0) {
        if (prev > 0 || ark.hasBuff(p2BossUid, "boss_leizi2_p2_atk_stack")) {
          ark.removeBuff(p2BossUid, "boss_leizi2_p2_atk_stack", false);
        }
      } else if (clamped > prev) {
        const delta = clamped - prev;
        for (let i = 0; i < delta; i++) {
          ark.addBuff(p2BossUid, "boss_leizi2_p2_atk_stack", p2BossUid, null);
        }
      } else if (clamped < prev) {
        ark.removeBuff(p2BossUid, "boss_leizi2_p2_atk_stack", true, prev - clamped);
      }
    }
    ark.setMetric("p2_cur_atk_stacks", p2AtkStacks);
    if (p2AtkStacks > p2MaxAtkStacks) {
      p2MaxAtkStacks = p2AtkStacks;
      ark.setMetric("p2_max_atk_stacks", p2MaxAtkStacks);
    }
  }

  /**
   * Reset 「通雷」 bonus EP_RESISTANCE stacks cleanly back to base `30` (NOT 0!) via native `removeBuff`.
   * @param {string} reason
   * @param {number} [extraUid]
   */
  function resetTonglei(reason, extraUid) {
    const prevBoss = activeBossUid ? ark.getEntity(activeBossUid) : null;
    const prevRes = prevBoss ? prevBoss.epRes : (TONGLEI_BASE_RES + tongleiStacks * TONGLEI_STEP);
    const hadBonusStacks = tongleiStacks > 0;
    tongleiStacks = 0;
    if (activeBossUid && ark.hasBuff(activeBossUid, "boss_leizi2_tonglei")) {
      ark.removeBuff(activeBossUid, "boss_leizi2_tonglei", false);
    }
    const postBoss = activeBossUid ? ark.getEntity(activeBossUid) : null;
    const afterRes = postBoss ? postBoss.epRes : TONGLEI_BASE_RES;
    ark.setMetric("tonglei_cur_res", Number(afterRes.toFixed(1)));
    ark.setMetric("tonglei_last_reset_after_res", Number(afterRes.toFixed(1)));

    if (reason === "blocked") {
      if (hadBonusStacks) {
        ark.incMetric("tonglei_reset_on_block", 1);
        ark.pushEvent({
          ev: "tonglei_reset",
          reason,
          prevRes: Number(prevRes.toFixed(1)),
          afterRes: Number(afterRes.toFixed(1)),
          blockerUid: extraUid || 0,
          bossUid: activeBossUid,
          frame: ark.frame(),
        });
      }
    } else if (reason === "element_break") {
      ark.incMetric("tonglei_reset_on_break", 1);
      if (hadBonusStacks) {
        ark.incMetric("tonglei_reset_on_break_nonzero", 1);
      }
      ark.pushEvent({
        ev: "tonglei_reset",
        reason,
        prevRes: Number(prevRes.toFixed(1)),
        afterRes: Number(afterRes.toFixed(1)),
        bossUid: activeBossUid,
        frame: ark.frame(),
      });
    }
  }

  /**
   * Discrete Passive「通雷」synchronizer (ZERO `tick` polling!):
   * - Native C# `damage_scale[unblocked]` (`Nodes.CheckBlocked`) AUTOMATICALLY disables 70% Phys/Mag DR
   *   when Boss is blocked and re-enables it when unblocked!
   * - This helper ONLY handles: (1) resetting `boss_leizi2_tonglei` EP_RES stacks back to 30 when blocked,
   *   and (2) removing `boss_leizi2_unblocked_dr` during ANY Element Break & restoring it once break ends!
   * @param {string} triggerReason
   */
  function syncTongleiState(triggerReason) {
    if (!activeBossUid) return;
    if (bossPhase === 1 && p1Reviving) return;
    const boss = ark.getEntity(activeBossUid);
    if (!boss || !boss.alive) return;

    const blocker = ark.getBlocker(activeBossUid);
    const inBreak = ark.isInElementBreak(activeBossUid);

    if (blocker && tongleiStacks > 0) {
      resetTonglei("blocked", blocker.uid);
    }

    const hasDrBuff = ark.hasBuff(activeBossUid, "boss_leizi2_unblocked_dr");
    if (inBreak && hasDrBuff) {
      ark.removeBuff(activeBossUid, "boss_leizi2_unblocked_dr", false);
      ark.incMetric("tonglei_dr_disabled_count", 1);
      ark.incMetric("tonglei_dr_off_break", 1);
      ark.setMetric("tonglei_dr_active", 0);
      ark.pushEvent({
        ev: "tonglei_dr_change",
        active: false,
        reason: "element_break",
        bossUid: activeBossUid,
        epRes: Number(boss.epRes.toFixed(1)),
        frame: ark.frame(),
      });
    } else if (!inBreak && !hasDrBuff) {
      ark.addBuff(activeBossUid, "boss_leizi2_unblocked_dr", activeBossUid, null);
      ark.incMetric("tonglei_dr_enabled_count", 1);
      ark.setMetric("tonglei_dr_active", blocker ? 0 : 1);
      ark.pushEvent({
        ev: "tonglei_dr_change",
        active: true,
        reason: triggerReason,
        bossUid: activeBossUid,
        epRes: Number(boss.epRes.toFixed(1)),
        frame: ark.frame(),
      });
    } else {
      ark.setMetric("tonglei_dr_active", (!inBreak && !blocker && hasDrBuff) ? 1 : 0);
    }
  }

  /**
   * Passive「摄威」: apply official 左手骑士-faithful `boss_leizi2_shewei`
   * (-50% ATK FINAL_SCALER, 20.0s, `wind_buff_01`) to the live ally operator with highest current ATK!
   * @param {"takeoff" | "landing"} triggerKind
   */
  function triggerShewei(triggerKind) {
    if (!p2BossUid) return;
    const allies = getLiveAllies((op) => !op.isTargetFree);
    // Prefer East Arena allies first; fallback to any live ally if none deployed in East yet
    const eastAllies = allies.filter((op) => op.col >= EAST_COL_MIN);
    const pool = eastAllies.length > 0 ? eastAllies : allies;
    if (pool.length === 0) return;

    pool.sort((a, b) => (b.atk !== a.atk ? b.atk - a.atk : a.uid - b.uid));
    const target = pool[0];
    const alreadyHas = ark.hasBuff(target.uid, "boss_leizi2_shewei");
    const atkBefore = target.atk;
    const ok = ark.addBuff(target.uid, "boss_leizi2_shewei", p2BossUid, {
      shewei_dur: SHEWEI_DURATION,
    });
    const afterEnt = ark.getEntity(target.uid);
    const atkAfter = afterEnt ? afterEnt.atk : atkBefore;

    ark.incMetric("shewei_procs", 1);
    if (triggerKind === "takeoff") {
      ark.incMetric("shewei_takeoff_procs", 1);
    } else {
      ark.incMetric("shewei_landing_procs", 1);
    }
    if (!alreadyHas) {
      ark.incMetric("shewei_fresh_procs", 1);
      ark.setMetric("shewei_last_atk_before", Number(atkBefore.toFixed(1)));
      ark.setMetric("shewei_last_atk_after", Number(atkAfter.toFixed(1)));
    }
    ark.pushEvent({
      ev: "boss_shewei",
      trigger: triggerKind,
      applied: ok,
      targetUid: target.uid,
      targetId: target.id,
      atkBefore: Number(atkBefore.toFixed(1)),
      atkAfter: Number(atkAfter.toFixed(1)),
      duration: SHEWEI_DURATION,
      frame: ark.frame(),
    });
  }

  /**
   * Spawn 4 official `projectile_char_leizi2_s3` rebounding currents in East Arena
   * (with unified 1.5s cooldown across both 20% HP thresholds & ally kills!).
   * @param {string} reason
   */
  function spawnReboundCurrents(reason) {
    if (!p2BossUid) return;
    const nowF = ark.frame();
    if (nowF - lastReboundFrame < REBOUND_UNIFIED_COOLDOWN_FRAMES) {
      ark.incMetric("rebound_cooldown_skipped", 1);
      return;
    }
    const boss = ark.getEntity(p2BossUid);
    if (!boss || !boss.alive) return;
    lastReboundFrame = nowF;

    const pillarUids = collectEastPillarUids();
    let spawned = 0;
    // Grant native 2.0s Invincibility (`[5, 2]`, EXTEND refreshes duration cleanly without freezing movement/orbs!)
    // NOTE: Inside `ON_TARGET_KILLED`, `BuffContainer.m_buffs.isInLoop` defers new buffs to `m_pendingAdd` until callback exit,
    // so we verify live `isInvincible` + 0 HP loss + continuous movement 15f later via `rebound_invi_verify`!
    ark.addBuff(boss.uid, "boss_leizi2_rebound_invincible", boss.uid, {
      invi_dur: REBOUND_INVINCIBLE_SEC,
    });
    ark.incMetric("rebound_invincible_procs", 1);
    ark.stageSchedule(
      15,
      "rebound_invi_verify",
      {
        bossUid: boss.uid,
        startHp: boss.hp,
        startX: boss.x,
        startY: boss.y,
      },
      { groupKey: "boss_rebound_invi" }
    );
    ark.spawnEffect("leizi2_skill_03_start", boss.uid, { source: boss.uid });

    for (let i = 0; i < REBOUND_DIRS.length; i++) {
      const dir = REBOUND_DIRS[i];
      const proj = ark.spawnStaticProjectile(
        "projectile_char_leizi2_s3",
        boss.uid,
        boss.row,
        boss.col,
        { lifeTime: REBOUND_LIFETIME, scale: 1.15 }
      );
      if (!proj) continue;
      reboundProjUids.add(proj.uid);
      ark.setProjectileTrajectory(proj.uid, {
        kind: "rebound",
        vx: dir[0] * REBOUND_SPEED,
        vy: dir[1] * REBOUND_SPEED,
        maxBounces: REBOUND_MAX_BOUNCES,
        bounceOnHighland: true,
        bounceOnBounds: true,
        bounceOnSource: true,
        bounceOnObstacle: true,
        bounceOnUids: pillarUids,
        bounceRadius: 0.45,
        wallRadius: 0.20,
        stopOnMaxBounces: true,
        targetSide: ark.SideType.ALLY,
        hitRadius: 0.55,
        hitCooldown: 0.5,
        dealDamage: false,
        sourceUid: boss.uid,
      });
      spawned += 1;
    }

    ark.incMetric("rebound_volleys", 1);
    ark.incMetric("rebound_projectiles_spawned", spawned);
    ark.setMetric("rebound_pillar_uid_count", pillarUids.length);
    ark.pushEvent({
      ev: "boss_rebound_currents",
      reason,
      spawned,
      invincibleApplied: true,
      invincibleSec: REBOUND_INVINCIBLE_SEC,
      pillarCount: pillarUids.length,
      bossRow: boss.row,
      bossCol: boss.col,
      hp: Number(boss.hp.toFixed(1)),
      maxHp: Number(boss.maxHp.toFixed(1)),
      frame: ark.frame(),
    });
  }

  /**
   * Advance P2 Boss smoothly along East `boss_fly_loop` waypoints via steady C++ aerial cruise
   * (reserving dramatic `ease_in_out_cubic` swoop for Sky Dive `startP2Descent`!).
   */
  function stepP2SkyPatrolWaypoint() {
    if (!p2BossUid || p2SkyState !== "FLY") return;
    const boss = ark.getEntity(p2BossUid);
    if (!boss || !boss.alive) return;

    const wp = P2_FLY_LOOP[p2FlyLoopIdx % P2_FLY_LOOP.length];
    p2FlyLoopIdx = (p2FlyLoopIdx + 1) % P2_FLY_LOOP.length;

    const d = ark.dist(boss.x, boss.y, wp.col, wp.row);
    const speedScale = 2.4; // ~0.66 tiles/s steady aerial cruise
    const travelFrames = Math.max(45, Math.min(240, Math.round((d / 0.66) * 30.0) + 4));

    ark.setUnitPursuit(p2BossUid, {
      mode: "point",
      x: wp.col,
      y: wp.row,
      speedScale,
      stopDist: 0.15,
      respectPassable: false,
    });
    ark.stageSchedule(travelFrames, "p2_sky_patrol_next", null, { groupKey: "boss_p2_sky" });
  }

  /**
   * Enter P2「巡天态（FLY）」: clear official `shield_all` landing Barrier, hover +0.45 (`ark.animateHeight`),
   * `DISARMED`, East loop patrol, 3s ATK stacks, 2.0s cross lightning, 「摄威」!
   * @param {string} reason
   */
  function enterP2SkyPatrol(reason) {
    if (!p2BossUid) return;
    const boss = ark.getEntity(p2BossUid);
    if (!boss || !boss.alive) return;

    ark.stageCancelScheduled("boss_p2_ground");
    ark.stageCancelScheduled("boss_p2_sky");

    p2SkyState = "FLY";
    p2AirborneStartHp = boss.hp;
    pendingLandingReboundReason = "";

    // Immediately remove any remaining slam timer or official `shield_all` landing Barrier on Takeoff!
    ark.removeBuff(p2BossUid, "boss_leizi2_slam_drop_timer", false);
    const hadBarrierBefore = ark.hasBuff(p2BossUid, "boss_leizi2_landing_barrier");
    ark.removeBuff(p2BossUid, "boss_leizi2_landing_barrier", false);
    const hasBarrierAfter = ark.hasBuff(p2BossUid, "boss_leizi2_landing_barrier");
    ark.incMetric("p2_takeoff_barrier_clear_calls", 1);
    ark.setMetric("p2_takeoff_barrier_active_after", hasBarrierAfter ? 1 : 0);
    if (hadBarrierBefore && !hasBarrierAfter) {
      ark.incMetric("p2_takeoff_barrier_cleared_nonzero", 1);
    }

    // On re-takeoff after stacks drop to 0, clear old buff and immediately grant 1 initial ATK stack!
    if (reason === "stacks_decayed_to_zero" || reason === "kill_stacks_depleted") {
      setP2AtkStacks(1);
      ark.incMetric("p2_retakeoff_init_stack", 1);
    }

    ark.setMotionMode(p2BossUid, ark.MotionMode.FLY);
    ark.removeBuff(p2BossUid, "boss_leizi2_s3_aura");
    ark.addBuff(p2BossUid, "boss_leizi2_sky_disarmed", p2BossUid, null);
    ark.addBuff(p2BossUid, "boss_leizi2_hover_aura", p2BossUid, null);
    ark.animateHeight(p2BossUid, P2_HOVER_HEIGHT, 0.35, "ease_out_cubic");
    ark.replaceAnim(p2BossUid, ANIM_P2_SKY, true);
    ark.playAnim(p2BossUid, "Skill_2_End", { forceFromStart: true, speed: 1.0 });
    ark.spawnEffect("leizi2_skill_03_start", p2BossUid, { source: p2BossUid });

    syncTongleiState("p2_takeoff");

    ark.incMetric("p2_takeoff_count", 1);
    ark.setMetric("p2_sky_state_code", 1); // 1=FLY, 2=GROUND
    ark.pushEvent({
      ev: "boss_p2_takeoff",
      reason,
      bossUid: p2BossUid,
      hp: Number(boss.hp.toFixed(1)),
      barrierBefore: hadBarrierBefore,
      barrierAfter: hasBarrierAfter,
      atkStacks: p2AtkStacks,
      frame: ark.frame(),
    });

    // Passive「摄威」on EVERY takeoff!
    triggerShewei("takeoff");

    // Start East aerial patrol, 3s ATK stacking, and 2.0s 5-tile cross lightning
    stepP2SkyPatrolWaypoint();
    ark.stageSchedule(P2_SKY_STACK_INTERVAL_FRAMES, "p2_sky_atk_stack", null, { groupKey: "boss_p2_sky" });
    ark.stageSchedule(P2_SKY_CROSS_INTERVAL_FRAMES, "p2_sky_cross_lightning", null, { groupKey: "boss_p2_sky" });
  }

  /**
   * Check whether `(row, col)` is a walkable East lowland tile with no live trap/sluice/pillar occupying it.
   * @param {number} row
   * @param {number} col
   * @returns {boolean}
   */
  function isWalkableSafeEastGroundTile(row, col) {
    if (col < EAST_COL_MIN) return false;
    const ti = ark.getTileInfo(row, col);
    if (!ti || ti.heightType !== ark.HeightType.LOWLAND || (ti.passableMask & 1) === 0) return false;
    const traps = ark.listTraps();
    for (let i = 0; i < traps.length; i++) {
      const t = traps[i];
      if (t && t.alive && t.row === row && t.col === col) return false;
    }
    return true;
  }

  /**
   * Strict P2 landing target selection:
   *   1. Nearest live targetable East ground operator with `blockCnt > 0` (`!isToken && !isTrap && !isAllyMover`);
   *   2. Else nearest live targetable East ground summon/token with `blockCnt > 0` (`isToken && !isTrap`);
   *   3. Else `null` -> caller MUST skip/abort landing (never land on highground, traps, or `blockCnt == 0` units!).
   * @param {ArkEntitySnapshot} boss
   * @returns {{ target: ArkEntitySnapshot; tier: "operator" | "summon" } | null}
   */
  function pickP2LandingTarget(boss) {
    const groundOps = getLiveAllies(
      (op) => !op.isTargetFree && op.blockCnt > 0 && isWalkableSafeEastGroundTile(op.row, op.col)
    );
    if (groundOps.length > 0) {
      groundOps.sort((a, b) => {
        const da = ark.dist(boss.x, boss.y, a.x, a.y);
        const db = ark.dist(boss.x, boss.y, b.x, b.y);
        return da !== db ? da - db : a.uid - b.uid;
      });
      return { target: groundOps[0], tier: "operator" };
    }

    const toks = ark.listTokens();
    /** @type {ArkEntitySnapshot[]} */
    const groundTokens = [];
    for (let i = 0; i < toks.length; i++) {
      const tk = toks[i];
      if (!tk || !tk.alive || tk.side !== ark.SideType.ALLY) continue;
      if (!tk.isToken || tk.isTrap || tk.isTargetFree || tk.blockCnt <= 0) continue;
      if (!isWalkableSafeEastGroundTile(tk.row, tk.col)) continue;
      groundTokens.push(tk);
    }
    if (groundTokens.length > 0) {
      groundTokens.sort((a, b) => {
        const da = ark.dist(boss.x, boss.y, a.x, a.y);
        const db = ark.dist(boss.x, boss.y, b.x, b.y);
        return da !== db ? da - db : a.uid - b.uid;
      });
      return { target: groundTokens[0], tier: "summon" };
    }
    return null;
  }

  /**
   * Begin diving from P2 巡天态 to nearest ground operator > nearest ground summon;
   * if neither exists, SKIP this landing cleanly and remain in 巡天态!
   * @param {string} reason
   */
  function startP2Descent(reason) {
    if (!p2BossUid || p2SkyState !== "FLY") return;
    const boss = ark.getEntity(p2BossUid);
    if (!boss || !boss.alive) return;

    const pick = pickP2LandingTarget(boss);
    if (!pick) {
      // No ground operator or ground summon in East Arena -> skip landing cleanly!
      p2AirborneStartHp = boss.hp;
      ark.incMetric("p2_landing_skipped_no_ground_target", 1);
      ark.pushEvent({
        ev: "boss_p2_landing_skipped",
        reason,
        hp: Number(boss.hp.toFixed(1)),
        atkStacks: p2AtkStacks,
        frame: ark.frame(),
      });
      if (reason === "stacks_20") {
        ark.stageSchedule(P2_SKY_STACK_INTERVAL_FRAMES, "p2_sky_atk_stack", null, { groupKey: "boss_p2_sky" });
      }
      return;
    }

    ark.stageCancelScheduled("boss_p2_sky");
    p2SkyState = "DESCENDING";

    const chosen = pick.target;
    const targetUid = chosen.uid;
    const landX = chosen.x;
    const landY = chosen.y;

    const dist = ark.dist(boss.x, boss.y, landX, landY);
    // Clean eased horizontal swoop (`ease_in_out_cubic`, 0.45-0.70s) visibly accelerating & braking overhead!
    const diveDurationSec = Math.max(0.45, Math.min(0.70, 0.38 + dist * 0.065));
    const diveFrames = Math.max(14, Math.round(diveDurationSec * 30.0));

    ark.setUnitPursuit(p2BossUid, {
      mode: "point",
      x: landX,
      y: landY,
      durationSec: diveDurationSec,
      easing: "ease_in_out_cubic",
      stopDist: 0.08,
      respectPassable: false,
    });

    ark.incMetric("p2_eased_dives", 1);
    ark.pushEvent({
      ev: "boss_p2_descent_start",
      reason,
      targetUid,
      targetId: chosen.id,
      targetTier: pick.tier,
      startX: Number(boss.x.toFixed(2)),
      startY: Number(boss.y.toFixed(2)),
      landX: Number(landX.toFixed(2)),
      landY: Number(landY.toFixed(2)),
      diveDurationSec: Number(diveDurationSec.toFixed(3)),
      diveEasing: "ease_in_out_cubic",
      diveFrames,
      atkStacks: p2AtkStacks,
      frame: ark.frame(),
    });

    ark.stageSchedule(
      diveFrames,
      "p2_land_complete",
      { reason, targetUid, landX, landY, retries: 0 },
      { groupKey: "boss_p2_ground" }
    );
  }

  /**
   * Resume FLY patrol cleanly without resetting stacks/shewei if target vanished mid-dive.
   * @param {string} reason
   */
  function abortP2DescentToSkyPatrol(reason) {
    if (!p2BossUid) return;
    const boss = ark.getEntity(p2BossUid);
    if (!boss || !boss.alive) return;
    ark.stageCancelScheduled("boss_p2_ground");
    ark.stageCancelScheduled("boss_p2_sky");
    ark.removeBuff(p2BossUid, "boss_leizi2_slam_drop_timer", false);
    pendingLandingReboundReason = "";
    p2SkyState = "FLY";
    p2AirborneStartHp = boss.hp;
    ark.incMetric("p2_landing_aborted_target_lost", 1);
    ark.pushEvent({
      ev: "boss_p2_descent_aborted",
      reason,
      atkStacks: p2AtkStacks,
      frame: ark.frame(),
    });
    stepP2SkyPatrolWaypoint();
    ark.stageSchedule(P2_SKY_STACK_INTERVAL_FRAMES, "p2_sky_atk_stack", null, { groupKey: "boss_p2_sky" });
    ark.stageSchedule(P2_SKY_CROSS_INTERVAL_FRAMES, "p2_sky_cross_lightning", null, { groupKey: "boss_p2_sky" });
  }

  /**
   * Verify Boss reached her ground target before starting overhead anticipation lift + meteor slam.
   * If target died/retreated mid-dive, re-select (ground op > ground summon); if none, abort dive!
   * @param {any} payload
   */
  function checkAndCompleteP2Landing(payload) {
    if (!p2BossUid || p2SkyState !== "DESCENDING") return;
    const boss = ark.getEntity(p2BossUid);
    if (!boss || !boss.alive) return;

    const reason = payload && payload.reason ? String(payload.reason) : "descent";
    let targetUid = payload && payload.targetUid ? Number(payload.targetUid) : 0;
    const retries = payload && payload.retries ? Number(payload.retries) : 0;

    let tgt = targetUid ? ark.getEntity(targetUid) : null;
    if (!tgt || !tgt.alive || tgt.isTargetFree || tgt.blockCnt <= 0 || !isWalkableSafeEastGroundTile(tgt.row, tgt.col)) {
      const repick = pickP2LandingTarget(boss);
      if (!repick) {
        abortP2DescentToSkyPatrol("target_lost_mid_dive");
        return;
      }
      tgt = repick.target;
      targetUid = tgt.uid;
    }

    const tx = tgt.x;
    const ty = tgt.y;
    const onSafeGround = isWalkableSafeEastGroundTile(boss.row, boss.col);
    const distToTarget = ark.dist(boss.x, boss.y, tx, ty);

    // Dive tightly onto the target's actual tile (`<= 0.38`, never landing early on an adjacent sluice/trap!)
    if ((!onSafeGround || distToTarget > 0.38) && retries < 25) {
      ark.setUnitPursuit(p2BossUid, {
        mode: "point",
        x: tx,
        y: ty,
        durationSec: 0.25,
        easing: "ease_out_cubic",
        stopDist: 0.08,
        respectPassable: false,
      });
      ark.stageSchedule(
        8,
        "p2_land_complete",
        { reason, targetUid, landX: tx, landY: ty, retries: retries + 1 },
        { groupKey: "boss_p2_ground" }
      );
      return;
    }

    startP2LandingSkill(reason, targetUid);
  }

  /**
   * Stage 2 of P2 Landing: Clean Overhead Anticipation Lift (`+0.45 -> +1.30`, `0.20s = 6f ease_out_cubic`)
   * with ZERO premature 4-way wave & ZERO premature ground barrier!
   * Upon reaching `+1.30`, triggers native `p2_landing_zhuize` (`EmptyAnimatedAbility`, `Skill_1_Begin`),
   * whose native `AbilityStandard.Event` chain drives the entire rest of the sequence with ZERO frame drift:
   *   - `ON_CAST_START (2)` @ 0.000s -> peak sword-raise crest (`+1.30 -> +1.42`) + native `0.1333s` `boss_leizi2_slam_drop_timer`;
   *   - `ON_BUFF_FINISH (1)` @ 0.1333s -> rapid `0.1667s ease_in_cubic` Meteor Slam hitting exact `0.0` @ `0.300s`;
   *   - `ON_SPELL_ON (4)` @ 0.300s (`OnAttack`) -> Ground Slam + Sky Thunderbolt (`leizi2_talent_02_hit_02`) +
   *     Sword Plunge (`leizi2_skill_01_hit`) + 10% `shield_all` Barrier +「追责」+「摄威」;
   *   - `ON_CAST_END (3)` @ 0.500s (+0.20s post-slam) -> 4-Way Shockwave (`leizi2_skill_01_start_01`) +
   *     deferred 4-way「雷霆电流」+ switch to `GROUND` `Combo_3`!
   * @param {string} reason
   * @param {number} targetUid
   */
  function startP2LandingSkill(reason, targetUid) {
    if (!p2BossUid) return;
    const boss = ark.getEntity(p2BossUid);
    if (!boss || !boss.alive) return;

    p2SkyState = "LANDING";
    p2LandingReason = reason;
    p2LandingTargetUid = targetUid;
    // Edge case: if forced down at 0 stacks by rapid 20% HP burst within <3s, grant min 1 stack
    if (p2AtkStacks < 1) {
      setP2AtkStacks(1);
    }

    ark.clearUnitPursuit(p2BossUid);
    ark.removeBuff(p2BossUid, "boss_leizi2_slam_drop_timer", false);
    ark.removeBuff(p2BossUid, "boss_leizi2_hover_aura");
    ark.removeBuff(p2BossUid, "boss_leizi2_sky_disarmed");
    ark.addBuff(p2BossUid, "boss_leizi2_s3_aura", p2BossUid, null);
    ark.replaceAnim(p2BossUid, ANIM_P2_DESCENT, true);

    // Clean overhead anticipation lift (`+0.45 -> +1.30`, `0.20s ease_out_cubic`) — NO premature 4-way wave or barrier!
    ark.animateHeight(p2BossUid, P2_LIFT_HEIGHT, P2_LIFT_SEC, "ease_out_cubic");
    ark.incMetric("p2_landing_lift_starts", 1);
    ark.setMetric("p2_sky_state_code", 2); // 2=GROUND/LANDING
    ark.pushEvent({
      ev: "boss_p2_lift_start",
      reason,
      bossUid: p2BossUid,
      targetUid,
      row: boss.row,
      col: boss.col,
      atkStacks: p2AtkStacks,
      frame: ark.frame(),
    });

    // At apex (`+6f`), launch native `p2_landing_zhuize` (`EmptyAnimatedAbility`, `Skill_1_Begin`)!
    ark.stageSchedule(P2_LIFT_FRAMES, "p2_landing_begin_skill", null, { groupKey: "boss_p2_ground" });
  }

  /**
   * Native `ON_CAST_START (event = 2)` callback of `p2_landing_zhuize` (exact `t=0.000s` of `Skill_1_Begin`):
   * smooth peak anticipation crest (`+1.30 -> +1.42`, `0.1333s`) matching the upward sword-raise frames;
   * `boss_leizi2_slam_drop_timer` (attached declaratively on the same `ON_CAST_START` node!) fires `startP2MeteorSlamDrop()`
   * at exact `0.1333s` (`+4f` = Spine `OnStart`) so the `0.1667s` (`5f`) slam hits `0.000` on exact `ON_SPELL_ON` (`0.300s`)!
   */
  function onP2LandingCastStart() {
    if (!p2BossUid || p2SkyState !== "LANDING") return;
    const boss = ark.getEntity(p2BossUid);
    if (!boss || !boss.alive) return;
    ark.animateHeight(p2BossUid, P2_APEX_HEIGHT, P2_APEX_HOLD_SEC, "ease_out_quad");
    ark.removeBuff(p2BossUid, "boss_leizi2_slam_drop_timer", false);
    ark.addBuff(p2BossUid, "boss_leizi2_slam_drop_timer", p2BossUid, {
      slam_windup_dur: P2_APEX_HOLD_SEC,
    });
    ark.incMetric("p2_landing_cast_starts", 1);
    ark.pushEvent({
      ev: "boss_p2_landing_cast_start",
      bossUid: p2BossUid,
      heightAtStart: Number(ark.getHeightOffset(p2BossUid).toFixed(3)),
      frame: ark.frame(),
    });
  }

  /**
   * Native `ON_BUFF_FINISH (event = 1)` callback of `boss_leizi2_slam_drop_timer` (exact `t=0.1333s` of `Skill_1_Begin`):
   * launches the rapid `0.1667s` (`5f`) `ease_in_cubic` Meteor Slam directly into Spine `OnAttack` (`t=0.300s`)!
   */
  function startP2MeteorSlamDrop() {
    if (!p2BossUid || p2SkyState !== "LANDING") return;
    const boss = ark.getEntity(p2BossUid);
    if (!boss || !boss.alive) return;
    const apexH = ark.getHeightOffset(p2BossUid);
    ark.incMetric("p2_landing_slam_starts", 1);
    ark.setMetric("p2_landing_last_apex_height", Number(apexH.toFixed(3)));
    ark.animateHeight(p2BossUid, 0.0, P2_SLAM_SEC, "ease_in_cubic");
    ark.pushEvent({
      ev: "boss_p2_meteor_slam",
      bossUid: p2BossUid,
      apexHeight: Number(apexH.toFixed(3)),
      slamDurationSec: P2_SLAM_SEC,
      slamEasing: "ease_in_cubic",
      frame: ark.frame(),
    });
  }

  /**
   * Native `ON_CAST_END (event = 3)` callback of `p2_landing_zhuize` (`Skill_1_Begin` finished at exact `0.500s`,
   * `+6f / 0.20s` AFTER ground slam + sky thunderbolt!):
   *   1. Native `Nodes.CreateEffect("leizi2_skill_01_start_01")` fires 4-way electric shockwave cleanly AFTER slam;
   *   2. Flush any deferred 20%-HP-threshold 4-way「雷霆电流」volley (`pendingLandingReboundReason`) cleanly AFTER slam;
   *   3. Switch `MotionMode` back to `GROUND`, sync「通雷」, resume melee `Combo_3` pursuit & 4s stack decay!
   */
  function finishP2LandingToGround() {
    if (!p2BossUid || p2SkyState !== "LANDING") return;
    const boss = ark.getEntity(p2BossUid);
    if (!boss || !boss.alive) return;

    p2SkyState = "GROUND";
    ark.resetMotionMode(p2BossUid);
    ark.incMetric("p2_landing_skill_finishes", 1);
    ark.incMetric("p2_post_slam_fourway_vfx", 1);
    ark.pushEvent({
      ev: "boss_p2_post_slam_fourway",
      bossUid: p2BossUid,
      slamFrame: p2LandedFrame,
      fourwayFrame: ark.frame(),
      deltaFrames: ark.frame() - p2LandedFrame,
      hasDeferredRebound: Boolean(pendingLandingReboundReason),
      frame: ark.frame(),
    });

    // Flush any 20% HP 4-way「雷霆电流」that triggered while Boss was diving/landing -> erupts cleanly AFTER slam!
    if (pendingLandingReboundReason) {
      const deferReason = pendingLandingReboundReason;
      pendingLandingReboundReason = "";
      spawnReboundCurrents(deferReason + "_post_slam");
    }

    // If a kill during landing depleted stacks to 0, immediately take off cleanly now that Skill_1_Begin finished!
    if (p2AtkStacks <= 0) {
      enterP2SkyPatrol("kill_stacks_depleted");
      return;
    }

    syncTongleiState("p2_grounded");
    ark.stageSchedule(1, "tonglei_sync", { reason: "p2_grounded_post_block" }, { groupKey: "boss_tonglei" });

    // Pursue nearest ground East ally so melee operators block her cleanly
    ark.setUnitPursuit(p2BossUid, {
      mode: "nearest_ally",
      speedScale: 1.1,
      stopDist: 0.15,
      respectPassable: true,
      onTargetLost: "route",
    });

    // Schedule 4s (-1 stack) ground decay loop & unified 0.5s water conduction loop (Boss「通明」)
    ark.stageSchedule(P2_GROUND_DECAY_INTERVAL_FRAMES, "p2_ground_stack_decay", null, { groupKey: "boss_p2_ground" });
    ensureWaterConductLoop();
  }

  /**
   * Only East Arena's flooded paddy basins (`rows 1..4, cols 18..28`, excluding Dry Jade Veranda `row 6`!)
   * visually & mechanically conduct electricity (`水池联动「通明」` + 怀黍离真水导电).
   * @param {number} row
   * @param {number} col
   * @returns {boolean}
   */
  function isEastPaddyWaterTile(row, col) {
    return row >= 1 && row <= 4 && col >= 18 && col <= 28;
  }

  /**
   * Ensure the single unified discrete 0.5s water-pool conduction loop is scheduled (ZERO `tick` polling!).
   */
  function ensureWaterConductLoop() {
    if (waterConductLoopScheduled) return;
    waterConductLoopScheduled = true;
    ark.stageSchedule(WATER_PULSE_FRAMES, "water_pool_conduct_tick", null, { groupKey: "water_cond_global" });
  }

  /**
   * Execute unified 0.5s linear water conduction for BOTH Ally Disorder Break AND Boss「通明」.
   * Strictly non-stacking: each ally in an energized water pool receives AT MOST ONE linear pulse
   * (`50 * areaRatio` per 0.5s = `0/s` clean -> `100/s` full blight) regardless of how many sources are active!
   */
  function executeUnifiedWaterConductionTick() {
    waterConductLoopScheduled = false;
    const nowF = ark.frame();

    // 1. Prune expired / dead / recovered ally Disorder breakers and map active breaker pools
    /** @type {Map<number, Set<number>>} */
    const poolBreakers = new Map();
    for (const [bUid, expF] of Array.from(activeAllyWaterBreakers.entries())) {
      if (nowF > expF) {
        activeAllyWaterBreakers.delete(bUid);
        continue;
      }
      const bEnt = ark.getEntity(bUid);
      if (!bEnt || !bEnt.alive || !ark.isInElementBreak(bUid, "disorder")) {
        activeAllyWaterBreakers.delete(bUid);
        continue;
      }
      if (!isEastPaddyWaterTile(bEnt.row, bEnt.col)) continue;
      const bInfo = ark.getTilePolluteInfo(bEnt.row, bEnt.col);
      if (bInfo && bInfo.isWater && bInfo.areaIndex >= 0) {
        let s = poolBreakers.get(bInfo.areaIndex);
        if (!s) {
          s = new Set();
          poolBreakers.set(bInfo.areaIndex, s);
        }
        s.add(bUid);
      }
    }

    // 2. Check Boss「通明」: when Boss P2 is grounded in a flooded 怀黍离 paddy water tile, energize her pool!
    //    Standing on the Dry Jade Veranda (`row 6`) disables Boss「通明」 cleanly!
    let bossPool = -1;
    let bossGroundedAlive = false;
    if (p2BossUid && p2SkyState === "GROUND") {
      const boss = ark.getEntity(p2BossUid);
      if (boss && boss.alive) {
        bossGroundedAlive = true;
        if (isEastPaddyWaterTile(boss.row, boss.col)) {
          const bi = ark.getTilePolluteInfo(boss.row, boss.col);
          if (bi && bi.isWater && bi.areaIndex >= 0) {
            bossPool = bi.areaIndex;
          }
        }
      }
    }

    // 3. Collect all energized pool indices for cross-pool isolation metrics
    /** @type {Set<number>} */
    const activePools = new Set();
    if (bossPool >= 0) activePools.add(bossPool);
    for (const pIdx of poolBreakers.keys()) activePools.add(pIdx);

    if (activePools.size > 0) {
      const allies = getLiveAllies();
      for (let i = 0; i < allies.length; i++) {
        const ally = allies[i];
        if (!isEastPaddyWaterTile(ally.row, ally.col)) continue;
        const aInfo = ark.getTilePolluteInfo(ally.row, ally.col);
        if (!aInfo || !aInfo.isWater || aInfo.areaIndex < 0) continue;

        const fromBoss = bossPool >= 0 && aInfo.areaIndex === bossPool;
        const breakersInPool = poolBreakers.get(aInfo.areaIndex);
        const fromOtherAlly = !!(
          breakersInPool &&
          (breakersInPool.size > 1 || (breakersInPool.size === 1 && !breakersInPool.has(ally.uid)))
        );

        if (!fromBoss && !fromOtherAlly) {
          if (!activePools.has(aInfo.areaIndex)) {
            ark.incMetric("water_conduction_cross_pool_skipped", 1);
          }
          continue;
        }

        if (fromBoss && fromOtherAlly) {
          // Non-stacking guarantee: Boss 「通明」 & Ally Disorder Break NEVER double-stack!
          ark.incMetric("water_conduction_nonstack_dedup", 1);
        }

        const ratePerSec = WATER_MAX_RATE_PER_SEC * Math.max(0.0, Math.min(1.0, aInfo.areaRatio));
        if (ratePerSec <= 1e-6) {
          ark.incMetric("water_conduction_clean_zero_pulses", 1);
          if (fromBoss) ark.incMetric("boss_tongming_clean_zero_pulses", 1);
        } else {
          const epPerPulse = ratePerSec * 0.5;
          const epDealt = ark.dealCustomElementDamage(
            activeBossUid || ally.uid,
            ally.uid,
            "disorder",
            epPerPulse
          );
          ark.spawnEffect("common_061_numb_hit_01", ally.uid, { source: activeBossUid || ally.uid });
          ark.incMetric("water_conduction_polluted_pulses", 1);
          ark.incMetric("water_conduction_ally_hits", 1);
          ark.incMetric("water_conduction_ep_total", epDealt);
          if (fromBoss) {
            ark.incMetric("boss_tongming_pulses", 1);
            ark.incMetric("boss_tongming_ally_hits", 1);
            ark.incMetric("boss_tongming_ep_total", epDealt);
          }
        }
      }
    }

    // 4. Keep discrete 0.5s loop alive only while Boss P2 is grounded OR any ally water-breaker is active!
    if (bossGroundedAlive || activeAllyWaterBreakers.size > 0) {
      ensureWaterConductLoop();
    }
  }

  /**
   * Execute「追责」AoE impact within 1.5-tile radius (ground + nearby highground!) +
   * grant official 2.8.01 BSON `shield_all` 10% Max HP Barrier (`13,000` HP, `common_shield_01`) + Passive「摄威」
   * RIGHT ON GROUND IMPACT!
   * Fired natively from `p2_landing_zhuize` EnemySkill's `ON_SPELL_ON` (`Skill_1_Begin` `OnAttack` @ `0.300s`),
   * alongside declarative `Nodes.CreateEffect("leizi2_talent_02_hit_02")` (vertical sky thunderbolt) &
   * `Nodes.CreateEffect("leizi2_skill_01_hit")` (sword plunge burst)!
   */
  function executeP2Zhuize() {
    if (!p2BossUid || (p2SkyState !== "LANDING" && p2SkyState !== "GROUND")) return;
    const boss = ark.getEntity(p2BossUid);
    if (!boss || !boss.alive) return;

    p2LandedFrame = ark.frame();
    ark.removeBuff(p2BossUid, "boss_leizi2_slam_drop_timer", false);
    const impactHeight = ark.getHeightOffset(p2BossUid);
    ark.setMetric("p2_zhuize_last_impact_height", Number(impactHeight.toFixed(3)));

    // Grant official 2.8.01 BSON `shield_all` 10% Max HP Barrier (`13,000` HP, `common_shield_01` VFX) RIGHT ON SLAM!
    const barrierAmt = Math.round(boss.maxHp * P2_LANDING_BARRIER_RATIO);
    ark.removeBuff(p2BossUid, "boss_leizi2_landing_barrier", false);
    ark.addBuff(p2BossUid, "boss_leizi2_landing_barrier", p2BossUid, { dynamic: barrierAmt });
    const barrierActive = ark.hasBuff(p2BossUid, "boss_leizi2_landing_barrier");
    ark.incMetric("p2_landing_barrier_grants", barrierActive ? 1 : 0);
    ark.setMetric("p2_landing_barrier_last_granted", barrierActive ? barrierAmt : 0);
    ark.incMetric("p2_landing_count", 1);

    ark.pushEvent({
      ev: "boss_p2_landed",
      reason: p2LandingReason || "descent",
      bossUid: p2BossUid,
      targetUid: p2LandingTargetUid,
      row: boss.row,
      col: boss.col,
      impactHeight: Number(impactHeight.toFixed(3)),
      barrierActive,
      barrierAmt,
      atkStacks: p2AtkStacks,
      frame: ark.frame(),
    });

    // Passive「摄威」on EVERY landing impact!
    triggerShewei("landing");

    // Hit all targetable allies (both operators and summons) within 1.5 tiles
    const allChars = ark.listAllChars();
    /** @type {ArkEntitySnapshot[]} */
    const allies = [];
    for (let i = 0; i < allChars.length; i++) {
      const c = allChars[i];
      if (!c || !c.alive || c.side !== ark.SideType.ALLY || c.isTrap || c.isAllyMover || c.isTargetFree) continue;
      allies.push(c);
    }
    allies.sort((a, b) => a.uid - b.uid);
    let hits = 0;
    let trembles = 0;
    /** @type {Array<{ uid: number; id: string; dist: number; dmg: number; ep: number; tremble: boolean }>} */
    const hitList = [];

    inBossScriptedDamage = true;
    try {
      for (let i = 0; i < allies.length; i++) {
        const ally = allies[i];
        const d = ark.dist(boss.x, boss.y, ally.x, ally.y);
        if (d > P2_ZHUIZE_RADIUS + 1e-6) continue;

        ark.spawnEffect("leizi2_talent_02_hit", ally.uid, { source: boss.uid });
        const dmg = ark.dealRawDamage(
          boss.uid,
          ally.uid,
          ark.DamageType.MAGICAL,
          boss.atk * P2_ZHUIZE_ATK_SCALE,
          ark.ApplyWay.NONE,
          ark.AttackType.SPLASH,
          false
        );

        let epDealt = 0;
        let trembleOk = false;
        const post = ark.getEntity(ally.uid);
        if (post && post.alive) {
          epDealt = ark.dealCustomElementDamage(boss.uid, ally.uid, "disorder", P2_ZHUIZE_EP);
          trembleOk = ark.addBuff(ally.uid, "disarmed_combat", boss.uid, {
            not_combat: P2_ZHUIZE_TREMBLE_SEC,
          });
          if (trembleOk) {
            trembles += 1;
            ark.incMetric("p2_zhuize_tremble_applied", 1);
          }
        }
        hits += 1;
        ark.incMetric("p2_zhuize_hits", 1);
        hitList.push({
          uid: ally.uid,
          id: ally.id,
          dist: Number(d.toFixed(2)),
          dmg: Number(dmg.toFixed(1)),
          ep: Number(epDealt.toFixed(1)),
          tremble: trembleOk,
        });
      }
    } finally {
      inBossScriptedDamage = false;
    }

    ark.incMetric("p2_zhuize_casts", 1);
    ark.pushEvent({
      ev: "boss_p2_zhuize",
      bossRow: boss.row,
      bossCol: boss.col,
      impactHeight: Number(impactHeight.toFixed(3)),
      hits,
      trembles,
      targets: hitList,
      frame: ark.frame(),
    });
  }

  /**
   * Execute P2 Sky Patrol 10s 5-Tile Cross Lightning (`leizi2_talent_02_hit_02`) on nearest East ally + 4 orthogonal tiles!
   */
  function executeP2SkyCrossLightning() {
    if (!p2BossUid || p2SkyState !== "FLY") return;
    const boss = ark.getEntity(p2BossUid);
    if (!boss || !boss.alive) return;

    const eastAllies = getLiveAllies((op) => op.col >= EAST_COL_MIN && !op.isTargetFree);
    if (eastAllies.length === 0) return;

    eastAllies.sort((a, b) => {
      const da = ark.dist(boss.x, boss.y, a.x, a.y);
      const db = ark.dist(boss.x, boss.y, b.x, b.y);
      return da !== db ? da - db : a.uid - b.uid;
    });
    const centerOp = eastAllies[0];
    const cr = centerOp.row;
    const cc = centerOp.col;
    const sz = ark.getMapSize();

    const crossTiles = [
      [cr, cc],
      [cr + 1, cc],
      [cr - 1, cc],
      [cr, cc + 1],
      [cr, cc - 1],
    ];
    const crossSet = new Set();
    let vfxCount = 0;
    for (let i = 0; i < crossTiles.length; i++) {
      const tr = crossTiles[i][0];
      const tc = crossTiles[i][1];
      if (tr < 0 || tr >= sz.height || tc < 0 || tc >= sz.width) continue;
      crossSet.add(tr + "," + tc);
      ark.spawnEffect("leizi2_talent_02_hit_02", { x: tc, y: tr, z: 0 }, { source: boss.uid });
      vfxCount += 1;
    }

    let hitCount = 0;
    inBossScriptedDamage = true;
    try {
      for (let i = 0; i < eastAllies.length; i++) {
        const ally = eastAllies[i];
        if (!crossSet.has(ally.row + "," + ally.col)) continue;
        ark.dealRawDamage(
          boss.uid,
          ally.uid,
          ark.DamageType.MAGICAL,
          boss.atk * 0.55,
          ark.ApplyWay.NONE,
          ark.AttackType.SPLASH,
          false
        );
        const post = ark.getEntity(ally.uid);
        if (post && post.alive) {
          ark.dealCustomElementDamage(boss.uid, ally.uid, "disorder", boss.atk * 0.20);
        }
        hitCount += 1;
        ark.incMetric("p2_sky_cross_hits", 1);
      }
    } finally {
      inBossScriptedDamage = false;
    }

    ark.incMetric("p2_sky_cross_casts", 1);
    ark.pushEvent({
      ev: "boss_p2_sky_cross",
      centerRow: cr,
      centerCol: cc,
      centerTargetId: centerOp.id,
      tilesStruck: vfxCount,
      alliesHit: hitCount,
      bossAtk: Number(boss.atk.toFixed(1)),
      atkStacks: p2AtkStacks,
      frame: ark.frame(),
    });
  }

  // --------------------------------------------------------------------------
  // Entity Lifecycle Hooks
  // --------------------------------------------------------------------------

  ark.on("characterBorn", (ent) => {
    if (!ent.isToken && !ent.isTrap) {
      ark.incMetric("all_operators_born", 1);
      if (activeBossUid) {
        syncTongleiState("char_born");
        ark.stageSchedule(1, "tonglei_sync", { reason: "char_born_post_block" }, { groupKey: "boss_tonglei" });
      }
      return;
    }
    if (ent.isToken && !ent.isTrap && ent.blockCnt > 0 && activeBossUid) {
      syncTongleiState("token_born");
      ark.stageSchedule(1, "tonglei_sync", { reason: "token_born_post_block" }, { groupKey: "boss_tonglei" });
    }
    // Keep official permanent East Arena 「避雷柱」 invincible & untargetable so mobs never break them!
    if (PILLAR_IDS.has(ent.id) && ent.col >= EAST_COL_MIN) {
      eastPillarUids.add(ent.uid);
      ark.addBuff(ent.uid, "boss_leizi2_pillar_invincible", ent.uid, null);
      ark.incMetric("east_pillars_protected", 1);
    }
  });

  ark.on("enemyBorn", (e) => {
    if (e.id === BOSS_P1_ID) {
      p1BossUid = e.uid;
      activeBossUid = e.uid;
      bossPhase = 1;
      p1Reviving = false;
      p1HandedOff = false;
      tongleiStacks = 0;
      ark.replaceAnim(e.uid, ANIM_P1_GROUND, true);
      ark.setMetric("boss_p1_uid", e.uid);
      ark.setMetric("boss_phase", 1);
      ark.setMetric("tonglei_cur_res", Number(e.epRes.toFixed(1)));
      syncTongleiState("boss_p1_born");
      ark.pushEvent({
        ev: "boss_p1_born",
        uid: e.uid,
        maxHp: e.maxHp,
        epRes: Number(e.epRes.toFixed(1)),
        frame: ark.frame(),
      });
      return;
    }

    if (e.id === BOSS_P2_ID) {
      // Safely retire off-screen P1 shell ONLY now that P2 Boss is alive (guarantees enemy count never hits 0!)
      p1HandedOff = true;
      if (p1BossUid) {
        const p1Ent = ark.getEntity(p1BossUid);
        if (p1Ent && p1Ent.alive) {
          ark.finishEntity(p1BossUid, 6);
        }
      }
      p2BossUid = e.uid;
      activeBossUid = e.uid;
      bossPhase = 2;
      p2MaxHp = e.maxHp;
      p2AtkStacks = 0;
      p2ReboundThresholdsCrossed = 0;
      p2FlyLoopIdx = 0;
      tongleiStacks = 0;
      ark.setMetric("boss_p2_uid", e.uid);
      ark.setMetric("boss_phase", 2);
      ark.setMetric("tonglei_cur_res", Number(e.epRes.toFixed(1)));
      const pWest = ark.getTilePolluteInfo(3, 20);
      const pEast = ark.getTilePolluteInfo(3, 24);
      ark.pushEvent({
        ev: "boss_p2_born",
        uid: e.uid,
        maxHp: e.maxHp,
        epRes: Number(e.epRes.toFixed(1)),
        row: e.row,
        col: e.col,
        polluteWest320: pWest,
        polluteEast324: pEast,
        frame: ark.frame(),
      });
      // Immediately take off into P2 巡天态 (triggering 「摄威」 & enabling 70% unblocked DR)!
      enterP2SkyPatrol("phase2_entry");
    }
  });

  ark.on("entityFinish", (ent, reason) => {
    activeAllyWaterBreakers.delete(ent.uid);

    if (ent.uid === p2BossUid) {
      ark.stageCancelScheduled("boss_p2_sky");
      ark.stageCancelScheduled("boss_p2_ground");
      ark.stageCancelScheduled("boss_tonglei");
      ark.clearUnitPursuit(p2BossUid);
      pendingLandingReboundReason = "";
      p2SkyState = "NONE";
      if (activeBossUid === p2BossUid) activeBossUid = 0;
      ark.setMetric("boss_p2_defeated", 1);
      ark.pushEvent({ ev: "boss_p2_defeated", uid: ent.uid, reason, frame: ark.frame() });
      return;
    }

    // If an ally (potential blocker) dies/retreats, re-check Boss unblocked 70% DR cleanly!
    if (activeBossUid && ent.side === ark.SideType.ALLY && !ent.isTrap) {
      syncTongleiState("ally_finish");
      ark.stageSchedule(1, "tonglei_sync", { reason: "ally_finish_post" }, { groupKey: "boss_tonglei" });
    }
  });

  // --------------------------------------------------------------------------
  // Native ActionNode Callbacks (`Nodes.LuaNode`):
  //   1. `ark.js.boss_p2_landing_cast_start` <- `p2_landing_zhuize` `ON_CAST_START (2)` (exact t=0.000s of Skill_1_Begin)
  //   2. `ark.js.boss_p2_slam_drop`          <- `boss_leizi2_slam_drop_timer` `ON_BUFF_FINISH (1)` (exact t=0.1333s)
  //   3. `ark.js.boss_p2_zhuize`             <- `p2_landing_zhuize` `ON_SPELL_ON (4)` (exact OnAttack @ 0.300s)
  //   4. `ark.js.boss_p2_landing_finish`     <- `p2_landing_zhuize` `ON_CAST_END (3)` (exact end @ 0.500s, +0.20s post-slam!)
  //   5. `ark.js.boss_p2_on_target_killed`   <- `boss_leizi2_p2_on_kill` Buff `ON_TARGET_KILLED (9)` (native kill!)
  // --------------------------------------------------------------------------

  ark.on("actionNode", (actionName, snap) => {
    if (actionName === "ark.js.boss_p2_landing_cast_start") {
      onP2LandingCastStart();
      return true;
    }
    if (actionName === "ark.js.boss_p2_slam_drop") {
      startP2MeteorSlamDrop();
      return true;
    }
    if (actionName === "ark.js.boss_p2_zhuize") {
      executeP2Zhuize();
      return true;
    }
    if (actionName === "ark.js.boss_p2_landing_finish") {
      finishP2LandingToGround();
      return true;
    }
    if (actionName === "ark.js.boss_p2_on_target_killed") {
      if (bossPhase !== 2 || !p2BossUid) return true;
      const killerUid = snap.buffOwnerUid || snap.sourceUid;
      if (killerUid !== p2BossUid) return true;
      const victimUid = snap.targetUid;
      if (!victimUid || victimUid === p2BossUid) return true;
      const victim = ark.getEntity(victimUid);
      if (!victim || victim.side !== ark.SideType.ALLY || victim.isTrap || victim.isTargetFree) {
        return true;
      }

      ark.incMetric("boss_p2_ally_kills", 1);
      const prevStacks = p2AtkStacks;
      // Per spec: -10 ATK stacks on kill applies strictly in 降临态 (`LANDING` / `GROUND`),
      // while 4-way 「雷霆」 rebound currents trigger on ANY P2 ally kill (shared 1.5s CD)!
      if (p2SkyState === "LANDING" || p2SkyState === "GROUND") {
        setP2AtkStacks(Math.max(0, p2AtkStacks - 10));
        ark.incMetric("p2_kill_stack_drops", 1);
      }
      ark.pushEvent({
        ev: "boss_p2_ally_kill",
        victimUid: victim.uid,
        victimId: victim.id,
        prevStacks,
        nextStacks: p2AtkStacks,
        skyState: p2SkyState,
        frame: ark.frame(),
      });
      // Trigger 4-way rebounding「雷霆」on ally kill (1.5s unified CD for real operators; 10s CD for respawning summon tokens!)
      if (!victim.isToken) {
        spawnReboundCurrents("ally_kill");
      } else {
        const nowF = ark.frame();
        if (nowF - lastTokenReboundFrame >= REBOUND_TOKEN_KILL_COOLDOWN_FRAMES) {
          lastTokenReboundFrame = nowF;
          spawnReboundCurrents("token_kill");
        } else {
          ark.incMetric("rebound_token_kill_throttled", 1);
        }
      }
      // If grounded & stacks hit 0 -> immediately take off back into 巡天态!
      // (If currently in `LANDING`, `finishP2LandingToGround()` will cleanly take off right as `Skill_1_Begin` ends!)
      if (p2SkyState === "GROUND" && p2AtkStacks <= 0) {
        enterP2SkyPatrol("kill_stacks_depleted");
      }
      return true;
    }
    return true;
  });

  // --------------------------------------------------------------------------
  // P1 -> P2 20s (600f) Invincible Revive Intercept (`beforeSetHp`)
  // --------------------------------------------------------------------------

  ark.on("beforeSetHp", (ctx) => {
    if (ctx.uid !== p1BossUid || bossPhase !== 1) return undefined;
    if (p1HandedOff) return undefined;
    if (ctx.value > 0) return undefined;

    if (!p1Reviving) {
      p1Reviving = true;
      p1ReviveStartFrame = ark.frame();
      ark.addBuff(p1BossUid, "boss_leizi2_revive", p1BossUid, { revive_dur: 21.0 });
      ark.playAnim(p1BossUid, "Skill_2_Begin", { forceFromStart: true, speed: 1.0 });
      ark.spawnEffect("leizi2_skill_03_start", p1BossUid, { source: p1BossUid });
      // Refill +40 DP alongside LevelDirector's 100% redeploy CD reset (`respawn_ratio=0.0`)!
      ark.modifyCost(REVIVE_DP_REFILL, p1BossUid);
      ark.setMetric("boss_p1_revive_started", 1);
      ark.setMetric("boss_p1_revive_start_frame", p1ReviveStartFrame);
      ark.pushEvent({
        ev: "boss_p1_revive_start",
        uid: p1BossUid,
        dpRefill: REVIVE_DP_REFILL,
        reviveFrames: REVIVE_FRAMES,
        frame: p1ReviveStartFrame,
      });
      ark.stageSchedule(REVIVE_WAIT_PULSE_FRAMES, "boss_p1_wait_pulse", { p1Uid: p1BossUid });
      ark.stageSchedule(REVIVE_ASCEND_FRAMES, "boss_p1_ascend", { p1Uid: p1BossUid });
      ark.stageSchedule(REVIVE_FRAMES, "boss_p2_revive_complete", { p1Uid: p1BossUid });
    }
    return 1;
  });

  // --------------------------------------------------------------------------
  // Discrete 30Hz Stage Timers (`stageTimer`) — ZERO `tick` polling!
  // --------------------------------------------------------------------------

  ark.on("stageTimer", (ev) => {
    const tag = ev && typeof ev.tag === "string" ? ev.tag : "";
    const payload = ev ? ev.payload : null;
    if (!tag) return;

    // 0. 奎隆-style 5.0s P1 West Wait演出 -> 4.5s Sky Ascension -> 5.6s Clean Off-Screen Retire!
    if (tag === "boss_p1_wait_pulse") {
      if (p1BossUid && !p1HandedOff) {
        const b = ark.getEntity(p1BossUid);
        if (b && b.alive) {
          ark.spawnEffect("leizi2_skill_03_start", p1BossUid, { source: p1BossUid });
          ark.spawnEffect("leizi2_talent_02_hit_02", p1BossUid, { source: p1BossUid });
        }
      }
      return;
    }

    if (tag === "tonglei_sync") {
      syncTongleiState(payload && payload.reason ? String(payload.reason) : "scheduled_sync");
      return;
    }

    if (tag === "rebound_invi_verify" && payload) {
      const bUid = Number(payload.bossUid || 0);
      const b = bUid ? ark.getEntity(bUid) : null;
      if (b && b.alive) {
        const hasBuff = ark.hasBuff(b.uid, "boss_leizi2_rebound_invincible");
        const moved = ark.dist(Number(payload.startX || 0), Number(payload.startY || 0), b.x, b.y);
        const hpLoss = Math.max(0, Number(payload.startHp || 0) - b.hp);
        if (hasBuff && b.isInvincible) {
          ark.incMetric("rebound_invincible_verified_active", 1);
        }
        if (hpLoss < 0.5) {
          ark.incMetric("rebound_invincible_zero_hp_loss_checks", 1);
        }
        if (moved > 0.05) {
          ark.incMetric("rebound_invincible_moved_while_invi", 1);
        }
      }
      return;
    }

    if (tag === "boss_p1_ascend") {
      if (p1BossUid && !p1HandedOff) {
        const b = ark.getEntity(p1BossUid);
        if (b && b.alive) {
          ark.playAnim(p1BossUid, "Skill_2_End", { forceFromStart: true, speed: 1.0 });
          ark.animateHeight(p1BossUid, 6.5, 0.90, "ease_in_cubic");
          ark.spawnEffect("leizi2_skill_03_start", p1BossUid, { source: p1BossUid });
          ark.setMetric("boss_p1_ascended", 1);
        }
      }
      return;
    }

    // 1. P1 -> P2 20s Revive Complete (P1 shell stays off-screen until P2 spawns so enemy count never drops to 0!)
    if (tag === "boss_p2_revive_complete") {
      const elapsed = ark.frame() - p1ReviveStartFrame;
      ark.setMetric("boss_p1_revive_elapsed_frames", elapsed);
      if (p2BossUid > 0 && p1BossUid && !p1HandedOff) {
        p1HandedOff = true;
        const p1Ent = ark.getEntity(p1BossUid);
        if (p1Ent && p1Ent.alive) {
          ark.finishEntity(p1BossUid, 6);
        }
      }
      // Safety fallback only if stage didn't include P2 Boss in `east_phase2_wave` (checked +30f later)
      ark.stageSchedule(30, "boss_p2_spawn_fallback", null);
      return;
    }

    if (tag === "boss_p2_spawn_fallback") {
      if (p2BossUid === 0) {
        const eastBossWaypoints = [
          { row: 6, col: 18 },
          { row: 6, col: 20 },
          { row: 4, col: 23 },
          { row: 2, col: 26 },
          { row: 5, col: 26 },
          { row: 3, col: 20 },
          { row: 2, col: 22 },
          { row: 3, col: 28 },
        ];
        ark.spawnEnemy(BOSS_P2_ID, eastBossWaypoints, {
          side: ark.SideType.ENEMY,
          motionMode: ark.MotionMode.FLY,
          countInTotal: true,
          harmful: true,
          logInStats: true,
          canNotExit: false,
        });
      } else if (p1BossUid && !p1HandedOff) {
        p1HandedOff = true;
        const p1Ent = ark.getEntity(p1BossUid);
        if (p1Ent && p1Ent.alive) {
          ark.finishEntity(p1BossUid, 6);
        }
      }
      return;
    }

    // 3. P2 Sky Patrol Waypoint Advance
    if (tag === "p2_sky_patrol_next") {
      stepP2SkyPatrolWaypoint();
      return;
    }

    // 4. P2 Sky Patrol 3s ATK Stack (+1 up to 20 -> triggers Descent!)
    if (tag === "p2_sky_atk_stack") {
      if (!p2BossUid || p2SkyState !== "FLY") return;
      const boss = ark.getEntity(p2BossUid);
      if (!boss || !boss.alive) return;

      setP2AtkStacks(Math.min(P2_ATK_STACK_MAX, p2AtkStacks + 1));
      ark.incMetric("p2_sky_atk_stack_gains", 1);
      if (p2AtkStacks >= P2_ATK_STACK_MAX) {
        startP2Descent("stacks_20");
      } else {
        ark.stageSchedule(P2_SKY_STACK_INTERVAL_FRAMES, "p2_sky_atk_stack", null, { groupKey: "boss_p2_sky" });
      }
      return;
    }

    // 5. P2 Sky Patrol 2.0s 5-Tile Cross Lightning
    if (tag === "p2_sky_cross_lightning") {
      if (!p2BossUid || p2SkyState !== "FLY") return;
      executeP2SkyCrossLightning();
      ark.stageSchedule(P2_SKY_CROSS_INTERVAL_FRAMES, "p2_sky_cross_lightning", null, { groupKey: "boss_p2_sky" });
      return;
    }

    // 6. P2 Dive Landing Complete (verifies ground target arrival before anticipation lift + meteor slam!)
    if (tag === "p2_land_complete") {
      checkAndCompleteP2Landing(payload);
      return;
    }

    // 6b. Overhead anticipation lift reached apex (+1.30): start native `p2_landing_zhuize` (`Skill_1_Begin`),
    //     whose native `ON_CAST_START (2) -> boss_leizi2_slam_drop_timer ON_BUFF_FINISH (1) -> ON_SPELL_ON (4) -> ON_CAST_END (3)`
    //     drives the entire Slam + Thunderbolt + Barrier -> Post-Slam 4-Way Attack sequence with ZERO frame drift!
    if (tag === "p2_landing_begin_skill") {
      if (!p2BossUid || p2SkyState !== "LANDING") return;
      const boss = ark.getEntity(p2BossUid);
      if (!boss || !boss.alive) return;
      const casted = ark.triggerEnemySkill(p2BossUid, "p2_landing_zhuize", {
        target: boss.uid,
        interruptCurrent: true,
        assignCombatAbility: true,
      });
      if (casted) {
        ark.incMetric("p2_landing_skill_casts", 1);
      } else {
        ark.incMetric("p2_landing_skill_fallback", 1);
        ark.animateHeight(p2BossUid, 0.0, P2_SLAM_SEC, "ease_in_cubic");
        ark.spawnEffect("leizi2_talent_02_hit_02", boss.uid, { source: boss.uid });
        ark.spawnEffect("leizi2_skill_01_hit", boss.uid, { source: boss.uid });
        executeP2Zhuize();
        ark.spawnEffect("leizi2_skill_01_start_01", boss.uid, { source: boss.uid });
        finishP2LandingToGround();
      }
      return;
    }

    // 7. P2 Descent Melee 3-Hit Combo Follow-Ups (synced to `Combo_3` Slash #2 @ 0.80s / +24f, Slash #3 @ 1.40s / +42f!)
    if (tag === "p2_melee_combo_hit" && payload) {
      if (!p2BossUid || p2SkyState !== "GROUND") return;
      const boss = ark.getEntity(p2BossUid);
      if (!boss || !boss.alive) return;
      const hitNo = Number(payload.hitNo || 2);

      // Prefer current blocker; fallback to original target if still in melee reach (<= 1.3 tiles)
      let tgt = ark.getBlocker(p2BossUid);
      if (!tgt && payload.targetUid) {
        const cand = ark.getEntity(Number(payload.targetUid));
        if (cand && cand.alive && ark.dist(boss.x, boss.y, cand.x, cand.y) <= 1.35) {
          tgt = cand;
        }
      }
      if (!tgt || !tgt.alive) return;

      const vfx = hitNo === 2 ? "leizi2_skill_01_hit" : "leizi2_skill_03_hit";
      ark.spawnEffect(vfx, tgt.uid, { source: boss.uid });
      inBossScriptedDamage = true;
      try {
        ark.dealDamage(
          boss.uid,
          tgt.uid,
          ark.DamageType.PHYSICAL,
          1.0,
          ark.ApplyWay.MELEE,
          ark.AttackType.NORMAL
        );
        const post = ark.getEntity(tgt.uid);
        if (post && post.alive) {
          ark.dealCustomElementDamage(boss.uid, tgt.uid, "disorder", P2_MELEE_COMBO_EP);
        }
      } finally {
        inBossScriptedDamage = false;
      }
      ark.incMetric("p2_melee_combo_hits", 1);
      if (hitNo === 3) {
        ark.incMetric("p2_melee_combo_full_3hits", 1);
      }
      return;
    }

    // 8. P2 Ground 4s Stack Decay -> Re-Takeoff at 0!
    if (tag === "p2_ground_stack_decay") {
      if (!p2BossUid || p2SkyState !== "GROUND") return;
      const boss = ark.getEntity(p2BossUid);
      if (!boss || !boss.alive) return;

      setP2AtkStacks(Math.max(0, p2AtkStacks - 1));
      ark.incMetric("p2_ground_stack_decays", 1);
      if (p2AtkStacks <= 0) {
        enterP2SkyPatrol("stacks_decayed_to_zero");
      } else {
        ark.stageSchedule(P2_GROUND_DECAY_INTERVAL_FRAMES, "p2_ground_stack_decay", null, { groupKey: "boss_p2_ground" });
      }
      return;
    }

    // 10. Unified 怀黍离真水线性病害导电 (Ally Disorder Break + Boss 「通明」, strictly non-stacking!)
    if (tag === "water_pool_conduct_tick") {
      executeUnifiedWaterConductionTick();
      return;
    }
  });

  // --------------------------------------------------------------------------
  // Cast-Level Hooks (`abilityCastStart`):
  //   0. Global Enemy Disorder Break — Scheme B (60% cancel ONLY on actual ATTACK/COMBAT casts!)
  //      NEVER triggered by rebound orbs, AoE splash ticks, or multi-target repeats!
  //   1. Boss P1 native 3-hop `projectile_leizi_s2` & Combat MeleeAttack
  //   2. Boss P2 Ground Melee 3-Hit Combo follow-ups on Combat attack
  //   3. Global Ally Disorder Break 40% Palsy Cancel + 500 True Self-Damage
  // --------------------------------------------------------------------------

  ark.on("abilityCastStart", (ctx) => {
    if (ctx.isCancelled || ctx.spellCnt !== 0) return;

    // (0) Global Enemy Disorder Break — Scheme B (cast-level ONLY on actual ATTACK / COMBAT casts!)
    if (
      !inDisorderBacklash &&
      ctx.depth === 0 &&
      ctx.ownerSide === ark.SideType.ENEMY &&
      ctx.ownerIsEnemy &&
      ctx.category === ark.AbilityCategory.ACTIVE &&
      !ctx.ignorePalsyInterrupt &&
      (ctx.familyGroup === ark.AbilityFamilyGroup.ATTACK || ctx.familyGroup === ark.AbilityFamilyGroup.COMBAT) &&
      (ctx.isDamage || ctx.isEpDamage) &&
      ark.hasBuff(ctx.ownerUid, "ep_break_disorder_enemy")
    ) {
      const src = ark.getEntity(ctx.ownerUid);
      if (src && src.alive && src.side === ark.SideType.ENEMY && !src.isAllyMover) {
        ark.incMetric("enemy_disorder_atk_rolls", 1);
        if (ark.dice(0.6)) {
          ctx.cancel(ark.AbilityFinishReason.PALSY, false);

          // Deterministically pick attacker + up to 2 nearest other hostile enemies within 2.0 tiles
          /** @type {Array<{ ent: ArkEntitySnapshot; dist: number }>} */
          const neighbors = [];
          const allEnemies = ark.listEnemies();
          for (let i = 0; i < allEnemies.length; i++) {
            const e = allEnemies[i];
            if (!e || !e.alive || e.uid === ctx.ownerUid) continue;
            if (e.side !== ark.SideType.ENEMY || e.isAllyMover || e.isTargetFree) continue;
            const d = ark.dist(src.x, src.y, e.x, e.y);
            if (d <= DISORDER_BACKLASH_RADIUS + 1e-6) {
              neighbors.push({ ent: e, dist: d });
            }
          }
          neighbors.sort((a, b) => (a.dist !== b.dist ? a.dist - b.dist : a.ent.uid - b.ent.uid));
          const chosenNeighbors = neighbors.slice(0, DISORDER_BACKLASH_MAX_TARGETS - 1);

          // Strike neighbors first while `src` is alive for line VFX + source attribution, then `src` itself
          const strikeTargets = chosenNeighbors.map((n) => n.ent);
          strikeTargets.push(src);

          const strikeElemDmg = src.atk * DISORDER_BACKLASH_ATK_SCALE;
          let volleyDmgTotal = 0;
          let volleyEpTotal = 0;
          let volleyArcs = 0;
          /** @type {Array<{ uid: number; id: string; self: boolean; dealt: number; weakScale: number; epDealt: number }>} */
          const struckSummary = [];

          inDisorderBacklash = true;
          try {
            for (let i = 0; i < strikeTargets.length; i++) {
              const liveTarget = ark.getEntity(strikeTargets[i].uid);
              if (!liveTarget || !liveTarget.alive) continue;

              if (liveTarget.uid !== ctx.ownerUid) {
                if (ark.spawnLineEffect("leizi_skill_02_line", ctx.ownerUid, liveTarget.uid, { source: ctx.ownerUid, duration: 0.45 })) {
                  volleyArcs += 1;
                  ark.incMetric("enemy_disorder_line_vfx", 1);
                }
                ark.spawnEffect("leizi_skill_02_hit", liveTarget.uid, { source: ctx.ownerUid });
                ark.spawnEffect("common_061_numb_hit_01", liveTarget.uid, { source: ctx.ownerUid });
              } else {
                ark.spawnEffect("leizi2_talent_02_hit_02", ctx.ownerUid, { source: ctx.ownerUid });
                ark.spawnEffect("leizi_skill_02_hit", ctx.ownerUid, { source: ctx.ownerUid });
              }

              const dealt = ark.dealRawDamage(
                ctx.ownerUid,
                liveTarget.uid,
                ark.DamageType.ELEMENT,
                strikeElemDmg,
                ark.ApplyWay.NONE,
                ark.AttackType.BUFF,
                false
              );
              volleyDmgTotal += dealt;
              ark.incMetric("enemy_disorder_strike_hits", 1);
              ark.incMetric("enemy_disorder_elem_total", dealt);

              let epDealt = 0;
              const postDmg = ark.getEntity(liveTarget.uid);
              if (postDmg && postDmg.alive) {
                // Clean official non-stacking +30% Fragile (`weak[limit]`, refreshes 10.0s duration)
                ark.addBuff(liveTarget.uid, "weak[limit]", ctx.ownerUid, {
                  damage_scale: DISORDER_WEAK_SCALE,
                  "weak[limit]": DISORDER_WEAK_DURATION,
                });
                ark.incMetric("enemy_disorder_fragile_applied", 1);

                inBacklashEpInflict = true;
                try {
                  epDealt = ark.dealCustomElementDamage(ctx.ownerUid, liveTarget.uid, "disorder", DISORDER_BACKLASH_EP);
                } finally {
                  inBacklashEpInflict = false;
                }
                if (epDealt > 0) {
                  volleyEpTotal += epDealt;
                  ark.incMetric("enemy_disorder_backlash_ep_hits", 1);
                  ark.incMetric("enemy_disorder_backlash_ep_total", epDealt);
                }
              }

              struckSummary.push({
                uid: liveTarget.uid,
                id: liveTarget.id,
                self: liveTarget.uid === ctx.ownerUid,
                dealt: Number(dealt.toFixed(1)),
                weakScale: DISORDER_WEAK_SCALE,
                epDealt: Number(epDealt.toFixed(1)),
              });
            }
          } finally {
            inDisorderBacklash = false;
          }

          ark.incMetric("enemy_disorder_procs", 1);
          if (struckSummary.length >= 2) ark.incMetric("enemy_disorder_multi_target_procs", 1);
          if (struckSummary.length >= 3) ark.incMetric("enemy_disorder_triple_target_procs", 1);
          ark.pushEvent({
            ev: "enemy_disorder_backlash",
            attackerUid: ctx.ownerUid,
            attackerId: src.id,
            familyGroup: ctx.familyGroup,
            applyWay: ctx.applyWay,
            targetCount: struckSummary.length,
            arcsSpawned: volleyArcs,
            volleyDmgTotal: Number(volleyDmgTotal.toFixed(1)),
            volleyEpTotal: Number(volleyEpTotal.toFixed(1)),
            targets: struckSummary,
            frame: ark.frame(),
          });
          return;
        }
      }
    }

    if (ctx.isCancelled) return;

    // (1) Boss P1 native RangedAttack (`projectile_leizi_s2`, 150% Magical, `Skill_2_Loop`) &
    //     native Combat MeleeAttack (200% Physical, `Skill_3_Loop`): let engine execute 100% natively!
    if (ctx.ownerUid === p1BossUid && bossPhase === 1 && !p1Reviving) {
      syncTongleiState("boss_p1_cast");
      if (ctx.applyWay === ark.ApplyWay.RANGED && ctx.familyGroup === ark.AbilityFamilyGroup.ATTACK) {
        ark.incMetric("p1_chain_casts", 1);
      }
      return;
    }

    // (2) Boss P2 Ground Phase: blocked -> native Melee 3-Hit Combo (`Combo_3`); unblocked -> native 3-hop Chain (`Skill_2_Loop`)!
    if (ctx.ownerUid === p2BossUid && bossPhase === 2 && p2SkyState === "GROUND") {
      syncTongleiState("boss_p2_cast");
      if (ctx.applyWay === ark.ApplyWay.RANGED && ctx.familyGroup === ark.AbilityFamilyGroup.ATTACK) {
        ark.incMetric("p2_chain_casts", 1);
        return;
      }
      if (
        ctx.applyWay === ark.ApplyWay.MELEE &&
        (ctx.familyGroup === ark.AbilityFamilyGroup.COMBAT || ctx.familyGroup === ark.AbilityFamilyGroup.ATTACK)
      ) {
        const blocker = ark.getBlocker(p2BossUid);
        const tgtUid = blocker ? blocker.uid : 0;
        ark.incMetric("p2_melee_combo_starts", 1);
        ark.incMetric("p2_melee_combo_hits", 1); // Hit #1 executes natively on Combo_3 OnAttack @ 0.34s (+10f)
        ark.stageSchedule(24, "p2_melee_combo_hit", { hitNo: 2, targetUid: tgtUid }, { groupKey: "boss_p2_ground" });
        ark.stageSchedule(42, "p2_melee_combo_hit", { hitNo: 3, targetUid: tgtUid }, { groupKey: "boss_p2_ground" });
      }
      return;
    }

    // (3) Global Ally Disorder Break: 40% Palsy cancel + 500 True self-damage
    if (ctx.ownerSide !== ark.SideType.ALLY || ctx.category !== ark.AbilityCategory.ACTIVE || ctx.ignorePalsyInterrupt) {
      return;
    }
    if (
      ctx.familyGroup !== ark.AbilityFamilyGroup.ATTACK &&
      ctx.familyGroup !== ark.AbilityFamilyGroup.COMBAT &&
      ctx.familyGroup !== ark.AbilityFamilyGroup.SKILL
    ) {
      return;
    }
    if (!ctx.isDamage && !ctx.isHeal && !ctx.isEpDamage && !ctx.isEpHeal) return;
    if (!ark.isInElementBreak(ctx.ownerUid, "disorder")) return;

    ark.incMetric("ally_disorder_palsy_rolls", 1);
    if (ark.dice(0.4)) {
      ctx.cancel(ark.AbilityFinishReason.PALSY, false);
      const dmg = ark.dealRawDamage(
        ctx.ownerUid,
        ctx.ownerUid,
        ark.DamageType.PURE,
        500.0,
        ark.ApplyWay.NONE,
        ark.AttackType.BUFF,
        false
      );
      ark.spawnEffect("common_061_palsy_overflow_numb_01", ctx.ownerUid, { source: ctx.ownerUid });
      ark.incMetric("ally_disorder_palsy_cancels", 1);
      ark.incMetric("ally_disorder_self_dmg_total", dmg);
    }
  });

  // --------------------------------------------------------------------------
  // Pre-Settlement Hook (`beforeApplyModifier`):
  //   1. Discrete 「通雷」 70% DR & block sync BEFORE `Entity.OnTakeDamage` runs!
  //   2. Passive「正霆」: Boss deals 150% damage to operators currently in Disorder Break!
  // --------------------------------------------------------------------------

  ark.on("beforeApplyModifier", (ctx) => {
    const mod = ctx.mod;
    if (mod.isCancelled) return;

    const srcUid = mod.sourceUid;
    const tgtUid = ctx.targetUid;

    // Discrete block/break sync for 「通雷」 BEFORE `DoApplyModifier` (`ON_TAKE_DAMAGE` 70% DR!)
    if (activeBossUid && (srcUid === activeBossUid || tgtUid === activeBossUid)) {
      syncTongleiState("before_modifier");
    }

    if (!mod.isDamage || mod.value <= 0) return;

    // Capture exact pre-settlement effective DR state per recursion `depth` BEFORE `DoApplyModifier`
    // (immune to nested `depth + 1` callbacks like Kristen's Disorder Break + Pure damage cascade!).
    if (activeBossUid && tgtUid === activeBossUid) {
      bossHitDrByDepth.set(
        ctx.depth,
        ark.hasBuff(activeBossUid, "boss_leizi2_unblocked_dr") && !ark.getBlocker(activeBossUid)
      );
    }

    // Passive「正霆」: Boss deals 150% damage vs Disorder-broken ally operators!
    if (!mod.isCancelled && srcUid && (srcUid === p1BossUid || srcUid === p2BossUid) && tgtUid !== srcUid) {
      const tgt = ark.getEntity(tgtUid);
      if (tgt && tgt.side === ark.SideType.ALLY && ark.isInElementBreak(tgtUid, "disorder")) {
        const before = mod.value;
        mod.value = before * 1.5;
        ark.incMetric("boss_disorder_150pct_procs", 1);
        ark.pushEvent({
          ev: "boss_disorder_150pct_bonus",
          bossUid: srcUid,
          targetUid: tgtUid,
          targetId: tgt.id,
          dmgBefore: Number(before.toFixed(1)),
          dmgAfter: Number(mod.value.toFixed(1)),
          frame: ark.frame(),
        });
      }
    }
  });

  // --------------------------------------------------------------------------
  // Post-Settlement Hook (`afterApplyModifier`):
  //   0. Track rebound 2.0s Invincibility blocked hits & landing Barrier absorption
  //   1. Passive「通雷」: Boss takes EP damage while unblocked -> +15 EP_RES (30 -> 45 -> 60 -> 75)
  //      + numerical telemetry proving 70% unblocked Phys/Mag DR vs OFF vs Pure/Elem bypass!
  //   2. P1 Boss attacks (chain & melee) inflict Disorder EP + volley geometry tracking
  //   3. P2 Boss Hit #1 melee & unblocked chain inflict Disorder EP
  //   4. P2 Boss HP loss triggers:
  //      - Every 20% P2 Max HP crossed (80/60/40/20%) -> 4-way rebounding currents + 2.0s Invincible!
  //      - 20% P2 Max HP lost while airborne -> immediately descend into 降临态!
  // --------------------------------------------------------------------------

  ark.on("afterApplyModifier", (ctx) => {
    const mod = ctx.mod;
    const srcUid = mod.sourceUid;
    const tgtUid = ctx.targetUid;

    // (0a) Track cancelled damage hits:
    //      - Official `shield_all` (`Nodes.BlockDamage`, `CancelReason.BLOCKED = 3`) landing Barrier absorption!
    //      - 2.0s Rebound Invincibility (`CancelReason.UNHURTABLE = 1`)!
    //      NOTE: `Modifier.Cancel()` sets `deltaType = CANCELLED (0)`, so `mod.isDamage` is false once cancelled;
    //      check `mod.targetType === 0` (HP) and `mod.damageType !== NONE` instead!
    if (p2BossUid && tgtUid === p2BossUid && mod.isCancelled && mod.targetType === 0 && mod.damageType !== ark.DamageType.NONE) {
      if (mod.cancelReason === ark.CancelReason.BLOCKED) {
        ark.incMetric("p2_landing_barrier_absorb_hits", 1);
        ark.incMetric("p2_landing_barrier_absorbed_total", mod.originValue);
      } else if (ark.hasBuff(p2BossUid, "boss_leizi2_rebound_invincible")) {
        ark.incMetric("rebound_invincible_blocked_hits", 1);
      }
      return;
    }

    if (!ctx.applied || mod.isCancelled) return;

    // (1) Passive「通雷」: Boss takes Elemental Injury (Disorder or any EP buildup)
    if (activeBossUid && tgtUid === activeBossUid && mod.isElementDamage && mod.value > 0) {
      const blocker = ark.getBlocker(activeBossUid);
      const inBreak = ark.isInElementBreak(activeBossUid);
      if (blocker) {
        resetTonglei("blocked", blocker.uid);
        syncTongleiState("blocked_ep_hit");
      } else if (inBreak) {
        // Already in Element Break (or this hit just triggered break!) -> never re-stack while broken!
        syncTongleiState("break_ep_hit");
      } else {
        const preBoss = ark.getEntity(activeBossUid);
        const epResUsed = preBoss ? preBoss.epRes : (TONGLEI_BASE_RES + tongleiStacks * TONGLEI_STEP);
        if (tongleiStacks < TONGLEI_MAX_STACKS) {
          ark.addBuff(activeBossUid, "boss_leizi2_tonglei", activeBossUid, null);
          tongleiStacks += 1;
        }
        const postBoss = ark.getEntity(activeBossUid);
        const newRes = postBoss ? postBoss.epRes : (TONGLEI_BASE_RES + tongleiStacks * TONGLEI_STEP);
        ark.incMetric("tonglei_gain_procs", 1);
        ark.setMetric("tonglei_cur_res", Number(newRes.toFixed(1)));
        if (newRes > tongleiMaxRes) {
          tongleiMaxRes = newRes;
          ark.setMetric("tonglei_max_res", Number(tongleiMaxRes.toFixed(1)));
        }
        if (newRes >= TONGLEI_CAP - 0.1 && epResUsed < TONGLEI_CAP - 0.1) {
          ark.incMetric("tonglei_cap_75_reached", 1);
        }
        ark.pushEvent({
          ev: "tonglei_gain",
          bossUid: activeBossUid,
          epResUsed: Number(epResUsed.toFixed(1)),
          newRes: Number(newRes.toFixed(1)),
          epVal: Number(mod.value.toFixed(1)),
          sourceId: mod.sourceId,
          elementType: mod.elementType,
          frame: ark.frame(),
        });
      }
      return;
    }

    if (!mod.isDamage || mod.value <= 0) return;

    // (1b) Numerical verification telemetry for official `damage_scale[unblocked]` 70% Phys/Mag DR
    //      (effective DR is ON iff `boss_leizi2_unblocked_dr` is present AND Boss is unblocked!).
    //      Sample only clean 1.0x un-amplified attacks (excluding skills with ON_OUTPUT_DAMAGE multipliers like
    //      Morphs S3 2.3x / Tocka S3 2.2x / Mlynar trait+S3) so every ratio cleanly proves 0.30 (ON) vs 1.00 (OFF / Bypass)!
    if (activeBossUid && tgtUid === activeBossUid && mod.originValue > 10.0) {
      const isBlocked = !!ark.getBlocker(activeBossUid);
      const effectiveDrOn = bossHitDrByDepth.has(ctx.depth)
        ? Boolean(bossHitDrByDepth.get(ctx.depth))
        : (ark.hasBuff(activeBossUid, "boss_leizi2_unblocked_dr") && !isBlocked);
      bossHitDrByDepth.delete(ctx.depth);
      const hasBarrier = activeBossUid === p2BossUid && ark.hasBuff(p2BossUid, "boss_leizi2_landing_barrier");
      const hasWeak = ark.hasBuff(activeBossUid, "weak");
      const isCleanUnscaledHitter =
        mod.sourceId === "char_krst" ||
        mod.sourceId === "char_2025_shu" ||
        mod.sourceId === "token_10073_morphs_ghost" ||
        (mod.sourceId === "char_1045_svash2" && mod.attackType === ark.AttackType.NORMAL);
      const cleanSample = !hasWeak && !hasBarrier && isCleanUnscaledHitter;
      const ratio = mod.value / mod.originValue;
      const isPhysOrMag = mod.damageType === ark.DamageType.PHYSICAL || mod.damageType === ark.DamageType.MAGICAL;
      const isElemOrPure = mod.damageType === ark.DamageType.ELEMENT || mod.damageType === ark.DamageType.PURE;
      if (isPhysOrMag) {
        if (effectiveDrOn) {
          ark.incMetric("tonglei_dr_phys_mag_hits_on", 1);
          if (cleanSample && tongleiDrOnSamplesLogged < 12) {
            tongleiDrOnSamplesLogged += 1;
            ark.setMetric("tonglei_dr_last_on_ratio", Number(ratio.toFixed(4)));
            ark.pushEvent({
              ev: "tonglei_dr_sample",
              kind: "phys_mag_on",
              dmgType: mod.damageType,
              originVal: Number(mod.originValue.toFixed(1)),
              finalVal: Number(mod.value.toFixed(1)),
              ratio: Number(ratio.toFixed(4)),
              sourceId: mod.sourceId,
              frame: ark.frame(),
            });
          }
        } else {
          ark.incMetric("tonglei_dr_phys_mag_hits_off", 1);
          if (isBlocked) ark.incMetric("tonglei_dr_off_blocked", 1);
          if (cleanSample && tongleiDrOffSamplesLogged < 12) {
            tongleiDrOffSamplesLogged += 1;
            ark.setMetric("tonglei_dr_last_off_ratio", Number(ratio.toFixed(4)));
            ark.pushEvent({
              ev: "tonglei_dr_sample",
              kind: "phys_mag_off",
              dmgType: mod.damageType,
              originVal: Number(mod.originValue.toFixed(1)),
              finalVal: Number(mod.value.toFixed(1)),
              ratio: Number(ratio.toFixed(4)),
              sourceId: mod.sourceId,
              frame: ark.frame(),
            });
          }
        }
      } else if (isElemOrPure && effectiveDrOn) {
        ark.incMetric("tonglei_dr_elem_pure_bypass_hits", 1);
        if (!hasWeak && !hasBarrier && tongleiDrBypassSamplesLogged < 8) {
          tongleiDrBypassSamplesLogged += 1;
          ark.setMetric("tonglei_dr_last_bypass_ratio", Number(ratio.toFixed(4)));
          ark.pushEvent({
            ev: "tonglei_dr_sample",
            kind: "elem_pure_bypass_while_on",
            dmgType: mod.damageType,
            originVal: Number(mod.originValue.toFixed(1)),
            finalVal: Number(mod.value.toFixed(1)),
            ratio: Number(ratio.toFixed(4)),
            sourceId: mod.sourceId,
            frame: ark.frame(),
          });
        }
      }
    }

    // (2) P1 Boss native attacks -> inflict 300 Disorder EP & record exact native damage!
    //     - Blocked Melee (`Combat` `Skill_3_Loop`): 100% native 200% ATK Physical
    //     - Ranged Chain (`Attack` `Skill_2_Loop` + `projectile_leizi_s2`): 100% native 150% ATK Magical
    if (srcUid === p1BossUid && bossPhase === 1 && !inBossScriptedDamage) {
      const tgt = ark.getEntity(tgtUid);
      if (tgt && tgt.alive && tgt.side === ark.SideType.ALLY) {
        if (mod.applyWay === ark.ApplyWay.MELEE) {
          ark.spawnEffect("leizi2_skill_03_hit", tgt.uid, { source: p1BossUid });
          ark.incMetric("boss_p1_melee_hits", 1);
          ark.incMetric("boss_p1_melee_dmg_total", mod.value);
          ark.pushEvent({
            ev: "boss_p1_melee_hit",
            targetUid: tgt.uid,
            targetId: tgt.id,
            dmg: Number(mod.value.toFixed(1)),
            originVal: Number(mod.originValue.toFixed(1)),
            originAtk: Number(mod.originAtk.toFixed(1)),
            dmgType: mod.damageType,
            applyWay: mod.applyWay,
            frame: ark.frame(),
          });
          const dealtEp = ark.dealCustomElementDamage(p1BossUid, tgt.uid, "disorder", P1_MELEE_EP);
          if (dealtEp > 0) {
            ark.incMetric("boss_p1_disorder_ep_hits", 1);
            ark.incMetric("boss_p1_disorder_ep_total", dealtEp);
          }
        } else if (mod.applyWay === ark.ApplyWay.RANGED) {
          ark.incMetric("boss_p1_chain_dmg_total", mod.value);
          const dealtEp = ark.dealCustomElementDamage(p1BossUid, tgt.uid, "disorder", P1_CHAIN_EP);
          if (dealtEp > 0) {
            ark.incMetric("boss_p1_disorder_ep_hits", 1);
            ark.incMetric("boss_p1_disorder_ep_total", dealtEp);
          }
        }
      }
      return;
    }

    // (3) P2 Boss deals native ground attacks -> inflict Disorder EP (kill attribution is 100% native ON_TARGET_KILLED!)
    //     - Blocked Melee (`Combat` `Combo_3` Hit #1): 220 Disorder EP
    //     - Unblocked Ranged Chain (`Attack` `Skill_2_Loop` + `projectile_leizi_s2`): 300 Disorder EP (same as P1!)
    if (srcUid === p2BossUid && bossPhase === 2) {
      const tgt = ark.getEntity(tgtUid);
      if (tgt && tgt.side === ark.SideType.ALLY && !inBossScriptedDamage && tgt.alive) {
        if (mod.applyWay === ark.ApplyWay.RANGED) {
          ark.incMetric("boss_p2_chain_dmg_total", mod.value);
          const dealtEp = ark.dealCustomElementDamage(p2BossUid, tgt.uid, "disorder", P1_CHAIN_EP);
          if (dealtEp > 0) {
            ark.incMetric("boss_p2_chain_ep_hits", 1);
            ark.incMetric("boss_p2_chain_ep_total", dealtEp);
          }
        } else {
          ark.spawnEffect("leizi2_skill_02_hit_attack", tgt.uid, { source: p2BossUid });
          ark.dealCustomElementDamage(p2BossUid, tgt.uid, "disorder", P2_MELEE_COMBO_EP);
        }
      }
      return;
    }

    // (4) P2 Boss takes HP damage -> check airborne 20% HP descent FIRST, then 20% HP Rebound thresholds!
    //     If Boss is diving/landing into a slam (`DESCENDING` / `LANDING`), defer the 4-way「雷霆电流」until
    //     `ON_CAST_END` right AFTER the ground slam + sky thunderbolt (never firing 4-way orbs mid-air before slamming!).
    if (tgtUid === p2BossUid && bossPhase === 2 && p2MaxHp > 0) {
      const boss = ark.getEntity(p2BossUid);
      if (!boss || !boss.alive) return;

      // 4a. Airborne 20% P2 Max HP lost -> begin eased sky dive into 降临态!
      if (p2SkyState === "FLY" && p2AirborneStartHp - boss.hp >= 0.2 * p2MaxHp) {
        startP2Descent("airborne_hp_loss_20pct");
      }

      // 4b. 4-way rebounding currents on every 20% P2 Max HP lost (80%, 60%, 40%, 20%)
      while (
        p2ReboundThresholdsCrossed < 4 &&
        boss.hp <= p2MaxHp * (1.0 - 0.2 * (p2ReboundThresholdsCrossed + 1)) + 1e-3
      ) {
        p2ReboundThresholdsCrossed += 1;
        const pct = 100 - 20 * p2ReboundThresholdsCrossed;
        const reasonTag = "hp_threshold_" + pct + "pct";
        if (p2SkyState === "DESCENDING" || p2SkyState === "LANDING") {
          pendingLandingReboundReason = reasonTag;
          ark.incMetric("rebound_deferred_until_post_slam", 1);
        } else {
          spawnReboundCurrents(reasonTag);
        }
      }
    }
  });

  // --------------------------------------------------------------------------
  // Projectile Hooks:
  //   1. P1 Native 3-Hop `projectile_leizi_s2` Chain Hits (1-tile + diagonals, 0 backtrack!)
  //   2. P2 4-Way Rebound Bounces + Ally Penetration
  // --------------------------------------------------------------------------

  ark.on("projectileHit", (proj, target) => {
    if (proj.key !== "projectile_leizi_s2") return;
    if (!target || !target.alive || target.side !== ark.SideType.ALLY) return;

    if (p1BossUid && proj.sourceUid === p1BossUid) {
      p1ChainProjUids.add(proj.uid);
      let hops = p1ChainHopsByProj.get(proj.uid);
      if (!hops) {
        hops = [];
        p1ChainHopsByProj.set(proj.uid, hops);
      }
      hops.push({
        uid: target.uid,
        id: target.id,
        row: target.row,
        col: target.col,
        dmg: 0,
        ep: P1_CHAIN_EP,
      });
      return;
    }
    if (p2BossUid && proj.sourceUid === p2BossUid) {
      p2ChainProjUids.add(proj.uid);
      let hops = p2ChainHopsByProj.get(proj.uid);
      if (!hops) {
        hops = [];
        p2ChainHopsByProj.set(proj.uid, hops);
      }
      hops.push({
        uid: target.uid,
        id: target.id,
        row: target.row,
        col: target.col,
        dmg: 0,
        ep: P1_CHAIN_EP,
      });
    }
  });

  ark.on("projectileStop", (proj) => {
    if (p2ChainProjUids.has(proj.uid)) {
      p2ChainProjUids.delete(proj.uid);
      const hits = p2ChainHopsByProj.get(proj.uid);
      p2ChainHopsByProj.delete(proj.uid);
      if (hits && hits.length > 0) {
        ark.incMetric("p2_chain_volleys", 1);
        ark.incMetric("p2_chain_total_hits", hits.length);
        ark.pushEvent({
          ev: "boss_p2_chain_volley",
          projUid: proj.uid,
          frame: ark.frame(),
          hitCount: hits.length,
          targets: hits,
        });
      }
    }
    if (p1ChainProjUids.has(proj.uid)) {
      p1ChainProjUids.delete(proj.uid);
      const hits = p1ChainHopsByProj.get(proj.uid);
      p1ChainHopsByProj.delete(proj.uid);
      if (hits && hits.length > 0) {
        const seen = new Set();
        let backtracks = 0;
        let diagHops = 0;
        let validCheb = true;
        for (let i = 0; i < hits.length; i++) {
          if (seen.has(hits[i].uid)) backtracks += 1;
          seen.add(hits[i].uid);
          if (i > 0) {
            const dr = Math.abs(hits[i].row - hits[i - 1].row);
            const dc = Math.abs(hits[i].col - hits[i - 1].col);
            if (Math.max(dr, dc) > 1) validCheb = false;
            if (dr === 1 && dc === 1) diagHops += 1;
          }
        }
        ark.incMetric("p1_chain_volleys", 1);
        ark.incMetric("p1_chain_total_hits", hits.length);
        if (hits.length >= 2) ark.incMetric("p1_chain_multi_hit_volleys", 1);
        if (hits.length >= 3) ark.incMetric("p1_chain_triple_hit_volleys", 1);
        if (diagHops > 0) ark.incMetric("p1_chain_diagonal_hops", diagHops);
        if (backtracks > 0) ark.incMetric("p1_chain_backtracks", backtracks);
        ark.pushEvent({
          ev: "boss_p1_chain_volley",
          projUid: proj.uid,
          frame: ark.frame(),
          hitCount: hits.length,
          diagHops,
          validCheb,
          backtracks,
          targets: hits,
        });
      }
    }
    reboundProjUids.delete(proj.uid);
  });

  ark.on("projectileBounce", (proj, info) => {
    if (!reboundProjUids.has(proj.uid)) return;
    ark.incMetric("rebound_bounces_total", 1);
    if (info.reason === "highland") ark.incMetric("rebound_bounce_highland", 1);
    else if (info.reason === "bounds") ark.incMetric("rebound_bounce_bounds", 1);
    else if (info.reason === "source") ark.incMetric("rebound_bounce_source", 1);
    else if (info.reason === "obstacle") ark.incMetric("rebound_bounce_obstacle", 1);
    else ark.incMetric("rebound_bounce_other", 1);

    ark.spawnEffect("leizi_skill_02_hit", { x: info.x, y: info.y, z: 0 }, { source: p2BossUid || null });
    if (reboundBounceEventsLogged < 8) {
      reboundBounceEventsLogged += 1;
      ark.pushEvent({
        ev: "rebound_bounce",
        projUid: proj.uid,
        reason: info.reason,
        bounceCount: info.bounceCount,
        entityUid: info.entityUid || 0,
        x: Number(info.x.toFixed(2)),
        y: Number(info.y.toFixed(2)),
        frame: ark.frame(),
      });
    }
  });

  ark.on("projectileCustomHit", (proj, target) => {
    if (!reboundProjUids.has(proj.uid)) return;
    if (!p2BossUid || !target || !target.alive || target.side !== ark.SideType.ALLY || target.isTrap || target.isTargetFree) return;
    const boss = ark.getEntity(p2BossUid);
    if (!boss || !boss.alive) return;

    ark.spawnEffect("leizi2_skill_03_hit", target.uid, { source: boss.uid });
    inBossScriptedDamage = true;
    try {
      const dmg = ark.dealRawDamage(
        boss.uid,
        target.uid,
        ark.DamageType.MAGICAL,
        boss.atk * 0.75,
        ark.ApplyWay.RANGED,
        ark.AttackType.SPLASH,
        false
      );
      let epDealt = 0;
      const post = ark.getEntity(target.uid);
      if (post && post.alive) {
        epDealt = ark.dealCustomElementDamage(boss.uid, target.uid, "disorder", REBOUND_EP);
      }
      ark.incMetric("rebound_ally_hits", 1);
      ark.incMetric("rebound_ally_dmg_total", dmg);
      ark.incMetric("rebound_ally_ep_total", epDealt);
    } finally {
      inBossScriptedDamage = false;
    }
  });

  // --------------------------------------------------------------------------
  // Element Break Hooks:
  //   1. Boss ANY Elemental Break -> reset 「通雷」 to base 30 & turn OFF 70% DR!
  //   2. Ally Disorder Break on Cropland Water -> start 0.5s discrete conduction pulses!
  //   3. Track Disorder primary & secondary breaks
  // --------------------------------------------------------------------------

  ark.on("elementBreak", (ent, elemId, elementName) => {
    if (!ent) return;

    // (1) Boss takes ANY Elemental Break (vanilla 1..5 or custom 100+) -> reset 「通雷」 to 30 & turn DR OFF!
    if (activeBossUid && ent.uid === activeBossUid) {
      resetTonglei("element_break");
      syncTongleiState("element_break");
      // Vanilla elements (1..5) don't fire `elementBreakEnd`, so schedule a discrete re-sync after break ends!
      if (elemId > 0 && elemId < 100) {
        ark.stageSchedule(305, "tonglei_sync", { reason: "vanilla_break_end_check" }, { groupKey: "boss_tonglei" });
      }
    }

    if (elementName !== "disorder") return;

    const isHostileEnemy = ent.side === ark.SideType.ENEMY && !ent.isAllyMover;
    if (isHostileEnemy) {
      ark.incMetric("enemy_disorder_breaks", 1);
      if (inBacklashEpInflict) {
        ark.incMetric("enemy_disorder_secondary_breaks", 1);
      }
    } else if (ent.side === ark.SideType.ALLY) {
      ark.incMetric("ally_disorder_breaks", 1);
      // (2) 怀黍离真水 + 线性病害导电 (only in flooded East paddy tiles rows 1..4, NOT Dry Jade Veranda!)
      if (!ent.isToken && !ent.isTrap && isEastPaddyWaterTile(ent.row, ent.col)) {
        const info = ark.getTilePolluteInfo(ent.row, ent.col);
        if (info && info.isWater && info.areaIndex >= 0) {
          activeAllyWaterBreakers.set(ent.uid, ark.frame() + WATER_BREAK_DURATION_FRAMES);
          ark.incMetric("water_conduction_sessions_started", 1);
          ark.pushEvent({
            ev: "water_conduction_start",
            sourceUid: ent.uid,
            sourceId: ent.id,
            row: ent.row,
            col: ent.col,
            areaIndex: info.areaIndex,
            areaRatio: Number(info.areaRatio.toFixed(3)),
            frame: ark.frame(),
          });
          ensureWaterConductLoop();
        }
      }
    }

    ark.pushEvent({
      ev: inBacklashEpInflict && isHostileEnemy ? "enemy_disorder_secondary_break" : "disorder_break",
      targetUid: ent.uid,
      targetId: ent.id,
      isEnemy: isHostileEnemy,
      secondary: !!(inBacklashEpInflict && isHostileEnemy),
      frame: ark.frame(),
    });
  });

  ark.on("elementBreakEnd", (ent, _elemId, elementName) => {
    if (!ent) return;
    if (activeBossUid && ent.uid === activeBossUid) {
      syncTongleiState("element_break_end");
    }
    if (elementName === "disorder") {
      activeAllyWaterBreakers.delete(ent.uid);
    }
  });

  ark.on("buffFinish", (buffKey, ownerUid) => {
    if (p2BossUid && ownerUid === p2BossUid && buffKey === "boss_leizi2_landing_barrier") {
      ark.incMetric("p2_landing_barrier_finishes", 1);
    }
  });
})();
"""


def _rel_from_boss_dir(src_base: Path, rel_or_abs: str) -> str:
    s = str(rel_or_abs or "").strip()
    if not s:
        return s
    p = Path(s)
    if not p.is_absolute():
        p = (src_base / p).resolve()
    return os.path.relpath(p, BOSS_EXPORT_DIR).replace("\\", "/")


def _rewrite_unit_paths(unit: dict[str, Any], src_base: Path) -> dict[str, Any]:
    u = copy.deepcopy(unit)
    for uf in ("avatar_file", "portrait_file", "icon_file"):
        if u.get(uf):
            u[uf] = _rel_from_boss_dir(src_base, u[uf])
    for sk in u.get("skills") or []:
        if isinstance(sk, dict) and sk.get("icon_file"):
            sk["icon_file"] = _rel_from_boss_dir(src_base, sk["icon_file"])
    if isinstance(u.get("skill"), dict) and u["skill"].get("icon_file"):
        u["skill"]["icon_file"] = _rel_from_boss_dir(src_base, u["skill"]["icon_file"])
    es = u.get("external_spine")
    if isinstance(es, dict):
        if es.get("skeleton_file"):
            es["skeleton_file"] = _rel_from_boss_dir(src_base, es["skeleton_file"])
        if es.get("atlas_file"):
            es["atlas_file"] = _rel_from_boss_dir(src_base, es["atlas_file"])
        if isinstance(es.get("textures"), list):
            es["textures"] = [_rel_from_boss_dir(src_base, t) for t in es["textures"]]
    return u


def _wrap_iife(source: str) -> str:
    body = source.strip()
    return f"(() => {{\n{body}\n}})();\n"


def _build_krst_script(raw_src: str) -> str:
    old_call = "ark.dealElementDamage(heroUid, targetUid, ark.ElementType.SANITY, 120.0);"
    new_call = 'ark.dealCustomElementDamage(heroUid, targetUid, "disorder", 300.0);'
    if old_call not in raw_src:
        raise RuntimeError("Expected Kristen Talent 2 SANITY call in char_krst.manifest.json")
    patched = raw_src.replace(old_call, new_call, 1)
    # Also ensure Kristen's normal attacks apply `astral_fragile` & trigger Talent 2 Disorder even outside S1!
    extra = r"""
ark.on("afterApplyModifier", (ctx) => {
  if (!heroUid || !ctx.applied || ctx.mod.isCancelled || ctx.depth !== 0 || !ctx.mod.isDamage) return;
  if (ctx.mod.sourceUid !== heroUid) return;
  const tgt = ark.getEntity(ctx.targetUid);
  if (!tgt || !tgt.alive || tgt.side !== ark.SideType.ENEMY || tgt.isAllyMover) return;
  if (!ark.hasBuff(tgt.uid, "astral_fragile")) {
    ark.addBuff(tgt.uid, "astral_fragile", heroUid, null);
    triggerCausalCascade(tgt.uid);
  }
});
"""
    return _wrap_iife(patched + "\n" + extra)


def _merge_unique_str(dst: list[str], items: list[str]) -> list[str]:
    seen = set(dst)
    for item in items:
        if item and item not in seen:
            seen.add(item)
            dst.append(item)
    return dst


def _merge_unique_by_key(dst: list[dict[str, Any]], items: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    seen = {str(x.get(key)) for x in dst if isinstance(x, dict) and x.get(key)}
    for item in items:
        k = str(item.get(key) or "")
        if k and k not in seen:
            seen.add(k)
            dst.append(copy.deepcopy(item))
    return dst


def build_boss_leizi2_manifest(validate_ts: bool = True) -> dict[str, Any]:
    spine_cfg = json.loads(SPINE_CONFIG_PATH.read_text(encoding="utf-8"))
    krst_mf = json.loads(KRST_MANIFEST_PATH.read_text(encoding="utf-8"))
    cantor_mf = json.loads(CANTOR_MANIFEST_PATH.read_text(encoding="utf-8"))

    # Verbatim Boss Spine config from `spine_config.json` (100% official `char_1043_leizi2` art!)
    es_cfg = copy.deepcopy(spine_cfg["external_spine"])
    boss_spine_manifest: dict[str, Any] = {
        "skeleton_file": "boss_leizi2.json",
        "atlas_file": "boss_leizi2.atlas.txt",
        "textures": ["boss_leizi2.png"],
        "scale": es_cfg["scale"],
        "graphic_scale": es_cfg["graphic_scale"],
        "graphic_offset": es_cfg["graphic_offset"],
        "default_face": es_cfg["default_face_enum"],
        "muzzle_pos": es_cfg["muzzle_pos"],
        "hit_pos": es_cfg["hit_pos"],
        "head_pos": es_cfg["head_pos"],
        "straight_alpha": es_cfg["straight_alpha"],
        "animations": es_cfg["animations"],
    }

    # Boss P1 (`enemy_boss_leizi2`, West Arena Ground + Ranged Chain `projectile_leizi_s2` + Melee `Skill_3_Loop`)
    boss_p1_enemy: dict[str, Any] = {
        "id": "enemy_boss_leizi2",
        "name": "司霆惊蛰",
        "appellation": "LEIZI2_BOSS",
        "icon_file": "avatar.png",
        "description": "炎国天师府司霆惊蛰。第一阶段于西水榭地面行军，远程施放 150% 法术链式雷法与紊乱损伤、近战以 200% 物理重斩迎敌；具备被动「通雷」「摄威」「正霆」。",
        "base_enemy": "",
        "enemy_tags": ["boss", "yan"],
        "apply_way": 2,   # RANGED (native Combat melee 200% Physical `Skill_3_Loop` + RangedAttack 150% Magical chain `Skill_2_Loop`)
        "motion": 0,      # WALK (ground only in P1!)
        "level_type": 2,  # BOSS
        "range_radius": -1.0,  # Keep EnemyData.rangeRadius = -1 (like official enemy_2157_shadvr/enemy_9037_aceel) so Attack uses its own 3.0 CircleRange while projectile_leizi_s2 preserves its official 1.7-tile 1-hop Chebyshev+diagonal CircleRange!
        "view_radius": -1.0,
        "life_point_reduce": 2,
        "side_type_index": 1,  # ENEMY
        "specific_block_mask": 0,
        "can_not_exit": False,
        "not_count_in_total": False,
        "mark_unharmful": False,
        "dont_log_in_stats": False,
        "talent_blackboard": [
            {"key": "attack@max_target", "value": 3.0},
        ],
        "stats": {
            "max_hp": 80000,
            "atk": 680,
            "def": 850,
            "magic_resistance": 45.0,
            "move_speed": 0.45,
            "attack_speed": 100.0,
            "base_attack_time": 2.5,
            "block_cnt": 0,
            "mass_level": 6,
            "hp_recovery_per_sec": 0.0,
            "ep_damage_resistance": 0.0,
            "ep_resistance": 30.0,
            "stun_immune": True,
            "silence_immune": True,
            "sleep_immune": True,
            "frozen_immune": False,
            "levitate_immune": True,
        },
        "on_born_buff_keys": ["boss_leizi2_unblocked_dr"],
        "external_spine": copy.deepcopy(boss_spine_manifest),
        "base_attack": {
            "enabled": True,
            "ability_class": "RangedAttack",
            "range_id": "",
            "range_radius": 3.0,
            "max_targets": 1,
            "max_targets_by_block": False,
            "target_motion": 3,
            "target_side": 2,
            "target_priority": 4,
            "damage_type": 2,  # MAGICAL (100% native 150% ATK Magical 3-hop chain via projectile_leizi_s2!)
            "atk_scale": 1.5,
            "atk_scale_key": "",
            "projectile_key": "projectile_leizi_s2",
            "anim_key": "Skill_2_Loop",
            "reset_attack_cd": False,
            "disable_combat_attack": False,
            "combat_attack": {
                "enabled": True,
                "ability_class": "MeleeAttack",
                "damage_type": 1,  # PHYSICAL (100% native 200% ATK Physical blocked melee!)
                "atk_scale": 2.0,
                "atk_scale_key": "",
                "anim_key": "Skill_3_Loop",
            },
        },
    }

    # Boss P2 (`enemy_boss_leizi2_p2`, East Arena Sky Patrol <-> Descent: blocked Melee 3-Hit `Combo_3` + unblocked Ranged 3-Hop Chain `projectile_leizi_s2` + 4-Way Rebound + 「通明」)
    boss_p2_enemy: dict[str, Any] = {
        "id": "enemy_boss_leizi2_p2",
        "name": "司霆惊蛰",
        "appellation": "LEIZI2_BOSS_P2",
        "icon_file": "avatar.png",
        "description": "司霆惊蛰第二阶段，踏入东镜台「巡天态」与「降临态」轮转；落地未阻挡时施放远程链式雷法，被阻挡时展开物理近战三连斩，并触发「摄威」「追责」、四向反弹「雷霆」与水池联动「通明」。",
        "base_enemy": "",
        "enemy_tags": ["boss", "yan"],
        "apply_way": 2,   # RANGED + MELEE (unblocked = 150% Magical 3-hop chain `Skill_2_Loop`; blocked = `Combo_3` 3-hit Physical!)
        "motion": 0,      # WALK base (lifted to FLY via setMotionMode on takeoff, resetMotionMode on landing!)
        "level_type": 2,  # BOSS
        "range_radius": -1.0,  # Preserve projectile_leizi_s2's official 1.7-tile 1-hop CircleRange while Attack uses 3.0!
        "view_radius": -1.0,
        "life_point_reduce": 2,
        "side_type_index": 1,  # ENEMY
        "specific_block_mask": 0,
        "can_not_exit": False,
        "not_count_in_total": False,
        "mark_unharmful": False,
        "dont_log_in_stats": False,
        "talent_blackboard": [
            {"key": "attack@max_target", "value": 3.0},
        ],
        "stats": {
            "max_hp": 130000,
            "atk": 1200,
            "def": 1200,
            "magic_resistance": 60.0,
            "move_speed": 0.55,
            "attack_speed": 100.0,
            "base_attack_time": 2.5,
            "block_cnt": 0,
            "mass_level": 6,
            "hp_recovery_per_sec": 0.0,
            "ep_damage_resistance": 0.0,
            "ep_resistance": 30.0,
            "stun_immune": True,
            "silence_immune": True,
            "sleep_immune": True,
            "frozen_immune": False,
            "levitate_immune": True,
        },
        "on_born_buff_keys": ["boss_leizi2_p2_on_kill", "boss_leizi2_unblocked_dr"],
        "skills": [
            {
                "key": "p2_landing_zhuize",
                "priority": 10,
                "cooldown": 0.0,
                "init_cooldown": 0.0,
                "sp_cost": 0,
                "family_mask": 3,
                "trigger_mode": "never",
                "max_trigger_time": -1,
                "check_parent_active": False,
                "reset_main_ability_cd_when_cast_end": True,
                "reset_cd_wait_first_period": True,
                "ignore_silence": True,
                "immune_stun_when_affecting": True,
                "ability_class": "EmptyAnimatedAbility",
                "time_mode": 1,
                "anim_key": "Skill_1_Begin",
                "end_anim_key": "Idle",
                "wait_for_attack_event": True,
                "allow_no_target": True,
                "always_include_target": True,
                "select_target_source": 1,
                "select_target_timing": 0,
                "face_to_target": True,
                "ignore_palsy_interrupt": True,
                "affected_by_slow_down": True,
                "event_actions": [
                    {
                        "event": 2,  # AbilityStandard.Event.ON_CAST_START (exact t=0.000s of Skill_1_Begin!)
                        "only_run_once": True,
                        "actions": [
                            {
                                "node_type": "LuaNode",
                                "fields": [
                                    {"name": "_luaActionName", "kind": "string", "s": "ark.js.boss_p2_landing_cast_start"},
                                ],
                            },
                        ],
                    },
                    {
                        "event": 4,  # AbilityStandard.Event.ON_SPELL_ON (exact Spine OnAttack @ 0.300s — 砸地伴随落雷!)
                        "only_run_once": True,
                        "actions": [
                            {
                                "node_type": "CreateEffect",
                                "fields": [
                                    {"name": "_targetType", "kind": "int", "i": 10},  # ABILITY_OWNER
                                    {"name": "_sourceType", "kind": "int", "i": 10},  # ABILITY_OWNER
                                    {"name": "_effectKey", "kind": "string", "s": "leizi2_talent_02_hit_02"},
                                ],
                            },
                            {
                                "node_type": "CreateEffect",
                                "fields": [
                                    {"name": "_targetType", "kind": "int", "i": 10},  # ABILITY_OWNER
                                    {"name": "_sourceType", "kind": "int", "i": 10},  # ABILITY_OWNER
                                    {"name": "_effectKey", "kind": "string", "s": "leizi2_skill_01_hit"},
                                ],
                            },
                            {
                                "node_type": "LuaNode",
                                "fields": [
                                    {"name": "_luaActionName", "kind": "string", "s": "ark.js.boss_p2_zhuize"},
                                ],
                            },
                        ],
                    },
                    {
                        "event": 3,  # AbilityStandard.Event.ON_CAST_END (exact end @ 0.500s, +0.20s AFTER slam — 四向攻击特效!)
                        "only_run_once": False,
                        "actions": [
                            {
                                "node_type": "CreateEffect",
                                "fields": [
                                    {"name": "_targetType", "kind": "int", "i": 10},  # ABILITY_OWNER
                                    {"name": "_sourceType", "kind": "int", "i": 10},  # ABILITY_OWNER
                                    {"name": "_effectKey", "kind": "string", "s": "leizi2_skill_01_start_01"},
                                ],
                            },
                            {
                                "node_type": "LuaNode",
                                "fields": [
                                    {"name": "_luaActionName", "kind": "string", "s": "ark.js.boss_p2_landing_finish"},
                                ],
                            },
                        ],
                    },
                ],
            }
        ],
        "external_spine": copy.deepcopy(boss_spine_manifest),
        "base_attack": {
            "enabled": True,
            "ability_class": "RangedAttack",
            "range_id": "",
            "range_radius": 3.0,
            "max_targets": 1,
            "max_targets_by_block": False,
            "target_motion": 3,
            "target_side": 2,
            "target_priority": 4,
            "damage_type": 2,  # MAGICAL (unblocked 100% native 150% ATK Magical 3-hop chain via projectile_leizi_s2!)
            "atk_scale": 1.5,
            "atk_scale_key": "",
            "projectile_key": "projectile_leizi_s2",
            "anim_key": "Skill_2_Loop",
            "reset_attack_cd": False,
            "disable_combat_attack": False,
            "combat_attack": {
                "enabled": True,
                "ability_class": "MeleeAttack",
                "damage_type": 1,  # PHYSICAL (blocked 100% native Combo_3 Hit #1 = 120% Physical; Hit #2/#3 = 100% each!)
                "atk_scale": 1.2,
                "atk_scale_key": "",
                "anim_key": "Combo_3",
            },
        },
    }

    # Native Buffs (official height tween + 左手骑士-faithful 摄威 + revive + sky/descent auras + Disorder markers)
    boss_buffs: list[dict[str, Any]] = [
        *copy.deepcopy(spine_cfg["height_control"]["buff_specs_manifest_v2"]),
        {
            "buff_key": "ep_break_disorder_char",
            "life_time_type": 1,
            "life_time": 10.0,
            "override_type": 2,
            "max_stack_cnt": 1,
            "status_resistable": 0,
        },
        {
            "buff_key": "ep_break_disorder_enemy",
            "life_time_type": 1,
            "life_time": 10.0,
            "override_type": 2,
            "max_stack_cnt": 1,
            "status_resistable": 0,
        },
        {
            # Passive「通雷」stackable EP_RESISTANCE (+15 × max 3 stacks over base 30 -> 30 -> 45 -> 60 -> 75!)
            "buff_key": "boss_leizi2_tonglei",
            "load_from_db": False,
            "life_time_type": 2,  # INFINITY
            "life_time": 0.0,
            "override_key": "boss_leizi2_tonglei",
            "override_type": 1,   # STACK
            "max_stack_cnt": 3,
            "status_resistable": 0,
            "attr_modifiers": [
                {
                    "attribute_type": 32,  # EP_RESISTANCE
                    "formula_item": 0,     # ADDITION (+15 per stack)
                    "value": 15.0,
                    "load_from_blackboard": False,
                    "fetch_base_value_from_source_entity": False,
                }
            ],
        },
        {
            # Passive「通雷」unblocked 70% Physical & Magical DR — official 2.8.01 BSON `damage_scale[unblocked]`
            # (`Nodes.CheckBlocked` natively turns OFF when blocked, excludes Elemental/Pure damage!)
            "buff_key": "boss_leizi2_unblocked_dr",
            "load_from_db": False,
            "template_key": "damage_scale[unblocked]",
            "life_time_type": 2,  # INFINITY
            "life_time": 0.0,
            "override_key": "boss_leizi2_unblocked_dr",
            "override_type": 2,   # UNIQUE
            "max_stack_cnt": 1,
            "status_resistable": 0,
            "blackboard": [
                {"key": "physical", "value": 1.0, "value_str": None},
                {"key": "magical", "value": 1.0, "value_str": None},
                {"key": "damage_resistance", "value": 0.7, "value_str": None},
            ],
        },
        {
            # Boss P2 Landing 10% Max HP Barrier (`13,000` HP) — official 2.8.01 BSON `shield_all`
            # (`Nodes.BlockDamage` `_useDynamicVar=true, _showShieldUI=true`, `IsBlackboardZero -> FinishBuff`, `common_shield_01`)
            "buff_key": "boss_leizi2_landing_barrier",
            "load_from_db": False,
            "template_key": "shield_all",
            "life_time_type": 2,  # INFINITY (auto-finishes when `dynamic` hits 0 or removed on Takeoff!)
            "life_time": 0.0,
            "override_key": "boss_leizi2_landing_barrier",
            "override_type": 2,   # UNIQUE
            "max_stack_cnt": 1,
            "status_resistable": 0,
            "override_effect_key": "common_shield_01",
            "blackboard": [{"key": "dynamic", "value": 13000.0, "value_str": None}],
        },
        {
            # Boss P2 Sky Patrol native stackable ATK buff (+5% ATK × max 20 stacks = +100% ATK)
            "buff_key": "boss_leizi2_p2_atk_stack",
            "load_from_db": False,
            "life_time_type": 2,  # INFINITY
            "life_time": 0.0,
            "override_key": "boss_leizi2_p2_atk_stack",
            "override_type": 1,   # STACK
            "max_stack_cnt": 20,
            "status_resistable": 0,
            "attr_modifiers": [
                {
                    "attribute_type": 1,  # ATK
                    "formula_item": 1,    # MULTIPLIER (+5% per stack)
                    "value": 0.05,
                    "load_from_blackboard": False,
                    "fetch_base_value_from_source_entity": False,
                }
            ],
        },
        {
            # 4-Way「雷霆电流」2.0s Invincibility (`INVINCIBLE=5`, does NOT freeze movement, block, or orbs!)
            "buff_key": "boss_leizi2_rebound_invincible",
            "load_from_db": False,
            "life_time_type": 1,  # LIMITED
            "life_time": 2.0,
            "duration_key": "invi_dur",
            "override_key": "boss_leizi2_rebound_invincible",
            "override_type": 3,   # EXTEND (refreshes remaining time to 2.0s cleanly!)
            "max_stack_cnt": 1,
            "status_resistable": 0,
            "override_effect_key": "leizi2_talent_01_buff",
            "abnormal_flags": [5],
            "blackboard": [{"key": "invi_dur", "value": 2.0, "value_str": None}],
        },
        {
            # Passive「摄威」— exact official 左手骑士 `lfkght_s[weaken]` semantics!
            "buff_key": "boss_leizi2_shewei",
            "load_from_db": False,
            "life_time_type": 1,  # LIMITED
            "life_time": 20.0,
            "duration_key": "shewei_dur",
            "override_key": "boss_leizi2_shewei",
            "override_type": 3,   # EXTEND (refreshes 20.0s cleanly without stacking -50% twice!)
            "max_stack_cnt": 1,
            "status_resistable": 0,
            "override_effect_key": "wind_buff_01",
            "attr_modifiers": [
                {
                    "attribute_type": 1,  # ATK
                    "formula_item": 3,    # FINAL_SCALER (-50% final ATK!)
                    "value": -0.5,
                    "load_from_blackboard": False,
                    "fetch_base_value_from_source_entity": False,
                }
            ],
            "blackboard": [{"key": "shewei_dur", "value": 20.0, "value_str": None}],
        },
        {
            # P1 -> P2 20s invincible revive (`INVINCIBLE=5, TARGET_FREE=2, FORCE_DISARMED=18, UNMOVABLE=13`)
            "buff_key": "boss_leizi2_revive",
            "load_from_db": False,
            "life_time_type": 1,  # LIMITED
            "life_time": 21.0,
            "duration_key": "revive_dur",
            "override_type": 2,
            "max_stack_cnt": 1,
            "status_resistable": 0,
            "override_effect_key": "leizi2_talent_01_buff",
            "abnormal_flags": [5, 2, 18, 13],
            "blackboard": [{"key": "revive_dur", "value": 21.0, "value_str": None}],
        },
        {
            # P2 Sky Patrol FORCE_DISARMED (18 — NOT suppressed by INVINCIBLE=5 during 2.0s rebound invincibility!)
            "buff_key": "boss_leizi2_sky_disarmed",
            "load_from_db": False,
            "life_time_type": 2,  # INFINITY
            "life_time": 0.0,
            "override_type": 2,
            "max_stack_cnt": 1,
            "status_resistable": 0,
            "abnormal_flags": [18],  # FORCE_DISARMED
        },
        {
            "buff_key": "boss_leizi2_hover_aura",
            "load_from_db": False,
            "life_time_type": 2,  # INFINITY
            "life_time": 0.0,
            "override_type": 2,
            "max_stack_cnt": 1,
            "override_effect_key": "leizi2_talent_01_buff",
        },
        {
            # Native 0.1333s (4f) sword-raise anticipation timer attached declaratively on `p2_landing_zhuize` `ON_CAST_START`:
            # fires `ON_BUFF_FINISH (1)` at exact Spine `OnStart` (`0.1333s`) to launch the 0.1667s (5f) Meteor Slam!
            "buff_key": "boss_leizi2_slam_drop_timer",
            "load_from_db": False,
            "life_time_type": 1,  # LIMITED
            "life_time": 0.1333,
            "duration_key": "slam_windup_dur",
            "override_key": "boss_leizi2_slam_drop_timer",
            "override_type": 2,   # UNIQUE
            "max_stack_cnt": 1,
            "status_resistable": 0,
            "blackboard": [{"key": "slam_windup_dur", "value": 0.1333, "value_str": None}],
            "events": {
                "1": [
                    {
                        "node_type": "LuaNode",
                        "fields": [
                            {"name": "_luaActionName", "kind": "string", "s": "ark.js.boss_p2_slam_drop"},
                        ],
                    }
                ]
            },
        },
        {
            "buff_key": "boss_leizi2_s3_aura",
            "load_from_db": False,
            "life_time_type": 2,  # INFINITY
            "life_time": 0.0,
            "override_type": 2,
            "max_stack_cnt": 1,
            "override_effect_key": "leizi2_skill_03_buff",
        },
        {
            # Native 2.8.01 kill listener (`Buff.Event.ON_TARGET_KILLED = 9`) on Boss P2 — zero timestamp hacks!
            "buff_key": "boss_leizi2_p2_on_kill",
            "load_from_db": False,
            "life_time_type": 2,  # INFINITY
            "life_time": 0.0,
            "override_type": 2,   # UNIQUE
            "max_stack_cnt": 1,
            "status_resistable": 0,
            "is_durable_buff": True,
            "events": {
                "9": [
                    {
                        "node_type": "LuaNode",
                        "fields": [
                            {"name": "_luaActionName", "kind": "string", "s": "ark.js.boss_p2_on_target_killed"},
                        ],
                    }
                ]
            },
        },
        {
            # Permanent East 「避雷柱」 protection (`INVINCIBLE=5, TARGET_FREE=2`) so mobs never destroy pillars!
            "buff_key": "boss_leizi2_pillar_invincible",
            "load_from_db": False,
            "life_time_type": 2,  # INFINITY
            "life_time": 0.0,
            "override_type": 2,
            "max_stack_cnt": 1,
            "status_resistable": 0,
            "abnormal_flags": [5, 2],
        },
    ]

    # Merge preload lists cleanly
    preload_effects: list[str] = []
    _merge_unique_str(preload_effects, list((krst_mf.get("preload") or {}).get("effects") or []))
    _merge_unique_str(preload_effects, list((cantor_mf.get("preload") or {}).get("effects") or []))
    _merge_unique_str(
        preload_effects,
        [
            "leizi2_talent_01_buff",
            "leizi2_talent_02_hit",
            "leizi2_talent_02_hit_02",
            "leizi2_skill_01_start_01",
            "leizi2_skill_01_hit",
            "leizi2_skill_02_hit_attack",
            "leizi2_skill_03_start",
            "leizi2_skill_03_hit",
            "leizi2_skill_03_buff",
            "leizi_skill_02_line",
            "leizi_skill_02_hit",
            "wind_buff_01",
            "common_shield_01",
            "common_buff_thrill",
            "common_061_numb_hit_01",
            "common_061_palsy_overflow_numb_01",
            "buff_weak[limit]",
        ],
    )

    preload_projectiles: list[str] = []
    _merge_unique_str(preload_projectiles, list((krst_mf.get("preload") or {}).get("projectiles") or []))
    _merge_unique_str(preload_projectiles, list((cantor_mf.get("preload") or {}).get("projectiles") or []))
    _merge_unique_str(preload_projectiles, ["projectile_leizi_s2", "projectile_char_leizi2_s3"])

    preload_enemies: list[str] = []
    _merge_unique_str(preload_enemies, list((krst_mf.get("preload") or {}).get("enemies") or []))
    _merge_unique_str(preload_enemies, list((cantor_mf.get("preload") or {}).get("enemies") or []))
    _merge_unique_str(
        preload_enemies,
        [
            "enemy_1390_dhsbr",
            "enemy_1391_dhbow",
            "enemy_1392_dhshld",
            "enemy_1394_dhzts",
            "enemy_1395_dhxts",
            "enemy_2102_dytmbr",
            "enemy_2103_dykens",
            "enemy_2104_dycast",
            "enemy_10165_tjggb",
            "enemy_2101_dyspll",
            "enemy_2121_dyspl2",
        ],
    )

    preload_skins: list[str] = []
    _merge_unique_str(preload_skins, list((krst_mf.get("preload") or {}).get("skins") or []))
    _merge_unique_str(preload_skins, list((cantor_mf.get("preload") or {}).get("skins") or []))

    # Merge ranges, custom_effects, buffs, operators, tokens, traps, enemies
    ranges: list[dict[str, Any]] = []
    _merge_unique_by_key(ranges, list(krst_mf.get("ranges") or []), "id")
    _merge_unique_by_key(ranges, list(cantor_mf.get("ranges") or []), "id")

    custom_effects: list[dict[str, Any]] = []
    _merge_unique_by_key(custom_effects, list(krst_mf.get("custom_effects") or []), "effect_key")
    _merge_unique_by_key(custom_effects, list(cantor_mf.get("custom_effects") or []), "effect_key")

    buffs: list[dict[str, Any]] = []
    _merge_unique_by_key(buffs, list(krst_mf.get("buffs") or []), "buff_key")
    _merge_unique_by_key(buffs, list(cantor_mf.get("buffs") or []), "buff_key")
    _merge_unique_by_key(buffs, boss_buffs, "buff_key")

    operators: list[dict[str, Any]] = []
    for u in krst_mf.get("operators") or []:
        ru = _rewrite_unit_paths(u, KRST_EXPORT_DIR)
        ru["selected_skill_slot"] = 1  # S1 Star-Planet-Moon
        operators.append(ru)
    for u in cantor_mf.get("operators") or []:
        ru = _rewrite_unit_paths(u, CANTOR_EXPORT_DIR)
        ru["selected_skill_slot"] = 3  # S3 悼亡
        operators.append(ru)

    tokens: list[dict[str, Any]] = []
    for u in krst_mf.get("tokens") or []:
        tokens.append(_rewrite_unit_paths(u, KRST_EXPORT_DIR))
    for u in cantor_mf.get("tokens") or []:
        tokens.append(_rewrite_unit_paths(u, CANTOR_EXPORT_DIR))

    traps: list[dict[str, Any]] = []
    for u in krst_mf.get("traps") or []:
        traps.append(_rewrite_unit_paths(u, KRST_EXPORT_DIR))
    for u in cantor_mf.get("traps") or []:
        traps.append(_rewrite_unit_paths(u, CANTOR_EXPORT_DIR))

    enemies: list[dict[str, Any]] = []
    for u in krst_mf.get("enemies") or []:
        enemies.append(_rewrite_unit_paths(u, KRST_EXPORT_DIR))
    for u in cantor_mf.get("enemies") or []:
        enemies.append(_rewrite_unit_paths(u, CANTOR_EXPORT_DIR))
    enemies.append(boss_p1_enemy)
    enemies.append(boss_p2_enemy)

    # Global Disorder Custom Element (Scheme B)
    custom_elements: list[dict[str, Any]] = [
        {
            "key": "disorder",
            "char_break_duration": 10.0,
            "enemy_break_duration": 10.0,
            "char_break_buffs": ["ep_break_disorder_char"],
            "enemy_break_buffs": ["ep_break_disorder_enemy"],
            "char_break_damage": 0.0,
            "enemy_break_damage": 6000.0,
            "break_damage_type": 5,  # ELEMENT
            "healable": True,
            "natural_recovery": True,
            "respect_ep_resistance": True,
            "ui_color": "#FFEE00",
            "ui_break_color": "#FFF666",
            "ui_icon_path": _rel_from_boss_dir(DISORDER_ICON_PATH.parent, DISORDER_ICON_PATH.name),
        }
    ]

    krst_script_src = _build_krst_script(str((krst_mf.get("scripts") or [{}])[0].get("source") or ""))
    cantor_script_src = _wrap_iife(str((cantor_mf.get("scripts") or [{}])[0].get("source") or ""))

    scripts: list[dict[str, str]] = [
        {"id": "char_krst", "source": krst_script_src},
        {"id": "char_custom_ember_cantor", "source": cantor_script_src},
        {"id": "boss_leizi2_stage", "source": BOSS_LEIZI2_STAGE_JS},
    ]

    # Strict static anti-tick gate (strip JS comments before checking executable calls!)
    import re
    for sc in scripts:
        code_only = re.sub(r"/\*.*?\*/", "", sc["source"], flags=re.S)
        code_only = re.sub(r"//[^\n]*", "", code_only)
        if re.search(r'\bark\.on\s*\(\s*["\']tick["\']', code_only):
            raise AssertionError(f"Forbidden ark.on('tick') detected in script {sc['id']}!")

    if validate_ts:
        _typecheck_boss_js(BOSS_LEIZI2_STAGE_JS)

    manifest: dict[str, Any] = {
        "schema": "ark-custom-manifest-v2",
        "preload": {
            "effects": preload_effects,
            "projectiles": preload_projectiles,
            "enemies": preload_enemies,
            "skins": preload_skins,
        },
        "external_assets": {},
        "ranges": ranges,
        "custom_elements": custom_elements,
        "custom_effects": custom_effects,
        "buffs": buffs,
        "operators": operators,
        "tokens": tokens,
        "traps": traps,
        "enemies": enemies,
        "scripts": scripts,
    }

    BOSS_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_OUT_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return manifest


def _typecheck_boss_js(js_source: str) -> None:
    tsc_bin = shutil.which("tsc")
    if not tsc_bin:
        return
    tmp_dir = ARK_BATTLE_ROOT / "state" / "tmp_qa" / "ts_check"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_js = tmp_dir / "boss_leizi2_stage.js"
    # Rewrite reference path so tsc resolves ark-engine.d.ts cleanly from state/tmp_qa/ts_check/
    rel_dts = os.path.relpath(ARK_BATTLE_ROOT / "native" / "ark-engine.d.ts", tmp_dir).replace("\\", "/")
    src = js_source.replace('/// <reference path="../../../native/ark-engine.d.ts" />', f'/// <reference path="{rel_dts}" />')
    tmp_js.write_text(src, encoding="utf-8")
    proc = subprocess.run(
        [
            tsc_bin,
            "--noEmit",
            "--allowJs",
            "--checkJs",
            "--strict",
            "--target",
            "ES2022",
            str(ARK_BATTLE_ROOT / "native" / "ark-engine.d.ts"),
            str(tmp_js),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"TypeScript --strict check failed for boss_leizi2_stage:\n{proc.stdout}\n{proc.stderr}")


def load_manifest_for_session(manifest_path: Path = MANIFEST_OUT_PATH) -> dict[str, Any]:
    """Load `boss_leizi2.manifest.json` and resolve every asset path relative to its directory into Wine paths."""
    mpath = manifest_path.resolve()
    base_dir = mpath.parent
    mf = json.loads(mpath.read_text(encoding="utf-8"))

    def _to_wine(raw: str) -> str:
        s = str(raw or "").strip()
        if not s:
            return s
        if len(s) >= 2 and s[1] == ":":
            return s
        p = Path(s)
        if not p.is_absolute():
            p = (base_dir / p).resolve()
        if not p.exists():
            raise FileNotFoundError(f"Manifest asset missing: {s} -> {p}")
        return to_wine_path(p)

    for sec in ("operators", "tokens", "traps", "enemies"):
        for unit in mf.get(sec) or []:
            if not isinstance(unit, dict):
                continue
            for uf in ("avatar_file", "portrait_file", "icon_file"):
                if unit.get(uf):
                    unit[uf] = _to_wine(unit[uf])
            for sk in unit.get("skills") or []:
                if isinstance(sk, dict) and sk.get("icon_file"):
                    sk["icon_file"] = _to_wine(sk["icon_file"])
            if isinstance(unit.get("skill"), dict) and unit["skill"].get("icon_file"):
                unit["skill"]["icon_file"] = _to_wine(unit["skill"]["icon_file"])
            es = unit.get("external_spine")
            if isinstance(es, dict):
                if es.get("skeleton_file"):
                    es["skeleton_file"] = _to_wine(es["skeleton_file"])
                if es.get("atlas_file"):
                    es["atlas_file"] = _to_wine(es["atlas_file"])
                if isinstance(es.get("textures"), list):
                    es["textures"] = [_to_wine(t) for t in es["textures"]]
    for ce in mf.get("custom_elements") or []:
        if isinstance(ce, dict) and ce.get("ui_icon_path"):
            ce["ui_icon_path"] = _to_wine(ce["ui_icon_path"])
    return mf


def compile_leizi2_stage_level_and_map(
    *,
    inject_boss_wave: bool = True,
    boss_pre_delay: float = 1.5,
    initial_cost: int = 60,
    max_life_point: int = 20,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compile `leizi2_mirrorlake_arena.json` into `(map_cfg, level_doc)` with Boss P1/P2 wired."""
    proj = json.loads(EDITOR_PROJECT_PATH.read_text(encoding="utf-8"))
    _builder, _lvl, map_cfg, lvl_doc, warnings = compile_project(proj)
    if warnings:
        raise RuntimeError(f"leizi2_mirrorlake_arena.json compiled with warnings: {warnings}")

    # Disable global `Skeleton-AlphaSplit-Water` Spine shader replacement on custom RGBA `external_spine`
    # stages: `Skeleton-AlphaSplit-Water (Z-Distorted)` samples `_AlphaTex` without `_USEALPHATEX_OFF`,
    # which renders alpha=0 region quad pixels on Boss「司霆惊蛰」's horns & sword as solid black boxes!
    # Keeping `attach_water_effect=True` preserves 100% of Cropland reflections, ripples & blight glow.
    for wl in map_cfg.get("water_layers") or []:
        if isinstance(wl, dict) and wl.get("spine_intersect"):
            wl["spine_intersect"] = False

    opts = lvl_doc.setdefault("options", {})
    opts["initialCost"] = int(initial_cost)
    opts["maxCost"] = 99
    opts["maxLifePoint"] = int(max_life_point)
    opts["characterLimit"] = 9

    # Register Boss P1 & P2 in enemyDbRefs so Wave 1 & `ark.spawnEnemy` resolve cleanly
    refs = lvl_doc.setdefault("enemyDbRefs", [])
    existing_ids = {str(r.get("id")) for r in refs if isinstance(r, dict)}
    for eid in ("enemy_boss_leizi2", "enemy_boss_leizi2_p2"):
        if eid not in existing_ids:
            refs.append({"useDb": True, "id": eid, "level": 0, "overwrittenData": None})

    waves = lvl_doc.get("waves") or []
    branches = lvl_doc.get("branches") or {}
    east_br = branches.get("east_phase2_wave") or {}
    east_phases = east_br.get("phases") or []

    if inject_boss_wave:
        if waves and waves[0].get("fragments"):
            actions = waves[0]["fragments"][0].setdefault("actions", [])
            boss_p1_actions = [a for a in actions if a.get("key") == "enemy_boss_leizi2"]
            if boss_p1_actions:
                # Deduplicate if already authored in leizi2_mirrorlake_arena.json & sync boss_pre_delay
                kept_p1 = boss_p1_actions[0]
                kept_p1["preDelay"] = float(boss_pre_delay)
                seen_p1 = False
                deduped: list[dict[str, Any]] = []
                for a in actions:
                    if a.get("key") == "enemy_boss_leizi2":
                        if seen_p1:
                            continue
                        seen_p1 = True
                        deduped.append(kept_p1)
                    else:
                        deduped.append(a)
                waves[0]["fragments"][0]["actions"] = deduped
            else:
                actions.insert(
                    0,
                    {
                        "actionType": 0,
                        "managedByScheduler": True,
                        "key": "enemy_boss_leizi2",
                        "count": 1,
                        "preDelay": float(boss_pre_delay),
                        "interval": 1.0,
                        "routeIndex": 0,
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
                    },
                )

        # Also ensure Boss P2 (`enemy_boss_leizi2_p2`) exists once in `branches["east_phase2_wave"]` at exact
        # `preDelay=14.5s` (`5.5s` director delay after 5.0s West wait + `14.5s` = exact `20.0s / 600f` revive!) on
        # `extra_routes[2]` (`boss_fly_loop`) so `BattleController.totalEnemyCnt` natively tracks Boss P2!
        if east_phases:
            e_actions = east_phases[0].setdefault("actions", [])
            boss_p2_actions = [a for a in e_actions if a.get("key") == "enemy_boss_leizi2_p2"]
            if boss_p2_actions:
                seen_p2 = False
                deduped_p2: list[dict[str, Any]] = []
                for a in e_actions:
                    if a.get("key") == "enemy_boss_leizi2_p2":
                        if seen_p2:
                            continue
                        seen_p2 = True
                    deduped_p2.append(a)
                east_phases[0]["actions"] = deduped_p2
            else:
                e_actions.append(
                    {
                        "actionType": 0,
                        "managedByScheduler": True,
                        "key": "enemy_boss_leizi2_p2",
                        "count": 1,
                        "preDelay": 14.5,
                        "interval": 1.0,
                        "routeIndex": 2,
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
                )
    else:
        if waves and waves[0].get("fragments"):
            waves[0]["fragments"][0]["actions"] = [
                a for a in (waves[0]["fragments"][0].get("actions") or [])
                if a.get("key") != "enemy_boss_leizi2"
            ]
        if east_phases:
            east_phases[0]["actions"] = [
                a for a in (east_phases[0].get("actions") or [])
                if a.get("key") != "enemy_boss_leizi2_p2"
            ]

    return map_cfg, lvl_doc


def main() -> int:
    mf = build_boss_leizi2_manifest(validate_ts=True)
    # Smoke-verify all relative paths resolve cleanly to existing files
    resolved = load_manifest_for_session(MANIFEST_OUT_PATH)
    map_cfg, lvl_doc = compile_leizi2_stage_level_and_map(inject_boss_wave=True)
    print(
        f"Built {MANIFEST_OUT_PATH}:\n"
        f"  operators={[o['id'] for o in mf['operators']]}\n"
        f"  enemies={[e['id'] for e in mf['enemies']]}\n"
        f"  custom_elements={[c['key'] for c in mf['custom_elements']]}\n"
        f"  buffs={len(mf['buffs'])}, scripts={[s['id'] for s in mf['scripts']]}\n"
        f"  preload: effects={len(mf['preload']['effects'])}, projectiles={len(mf['preload']['projectiles'])}, enemies={len(mf['preload']['enemies'])}\n"
        f"  stage: enemyDbRefs={len(lvl_doc['enemyDbRefs'])}, director={len(map_cfg.get('director') or [])}, all_assets_exist=True"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
