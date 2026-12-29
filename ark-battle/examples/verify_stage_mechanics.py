"""30Hz Empirical Verification Gate for `CustomStageSystem` (Framework) &
「因果回声锚点」(Causal Echo Anchors, Original Multi-Pair Example).

Strictly separates Framework vs. Example:
  - Suite A (`w1/fast`): Pure-C++20 `CustomStageSystem` generic primitives
      1. Declarative `zone_buffs` (ZERO JS): auto-attaches custom ATK buff on enter,
         auto-detaches on `stageSetZoneActive(false)`, re-attaches on reactivate.
      2. Declarative `tile_rewrite` (ZERO JS): rewrites `buildableType -> NONE (0)` on start,
         auto-restores `Tile.RestoreOptions` (`buildableType -> MELEE (1)`) on deactivate/remove.
      3. Declarative `StageMeter`: threshold crossing (`50`), `max_reached` (`100` -> 60f active window),
         and exact 60f `active_end` reset.
      4. Dynamic unit-bound `StageZone` (`hostUid`) + `StageLink` + `StageTimerQueue`:
         retreating host auto-removes zone, fires `stageLinkBroken`, and cancels in-flight
         scheduled events via `stageCancelScheduled(groupKey)`.

  - Suite B (concurrent `w1/fast` vs `w2/realtime`, bit-for-bit 0-diff determinism):
    Original Example 「因果回声锚点」(Causal Echo Anchors) — ZERO `ark.on("tick")` in the example script!
      1. Multiple concurrent fixed map anchor pairs (`stage_mechanics` declarative zones & links):
         - Pair 1 (`A1 -> B1`, directed, 120f / 4.0s, scale 0.8): Bottom Lane -> Patriot Middle Lane
         - Pair 2 (`A2 -> B2`, directed,  60f / 2.0s, scale 1.0): Top-Left Support -> Top-Mid Ally
         - Pair 3 (`C1 <-> C2`, bidirectional, 90f / 3.0s, scale 0.5): Patriot <-> Remote Bottom-Left
      2. Exact 30Hz frame-accurate delay (`replayFrame === originFrame + delayFrames`, +/-0 frames).
      3. Full 白铁 (`char_4072_ironmn`) S3 铁钳号 (`token_10027_ironmn_pile3`) matrix:
         - Exusiai & Stainless attacking `pile3` in `A1` -> cancelled (`UNHURTABLE`) -> 0 bogus echoes.
         - `pile3` self-repair (`depth=1`, +60 HP) & firing self-cost (`150` PURE on `pile3`) -> 0 bogus echoes.
         - `pile3` cannon shot (~1686 PHYSICAL on Slime in `A1`, despite `pile3.side == 2`) -> classified as
           `anti_enemy` and echoes onto Patriot in `B1` at exact `F + 120`!
         - Remote `pile3` #2 alone in `C2`: `anti_enemy` echo from `C1` falls back to `pile3` #2 (0 HP lost,
           SP interaction observed cleanly, never steals echoes when real enemies exist).
      4. Withdrawn-source survival: Eyja hits Slime in `A1`, withdraws 20f later -> MAGICAL echo still
         lands cleanly on Patriot in `B1` at `F + 120` with zero crash/errors.
      5. Overheal `m_value` relay (User 3.A): Honeyberry heals slightly-grazed Kroos in `A2`
         (`realDelta ~50`, `m_value ~350+`) -> injured SilverAsh in `B2` receives FULL `m_value` heal at `F + 60`!
      6. Double-edged enemy echo + Custom Element 100+ (`test_ep`): Enemy MAGICAL damage + custom `"test_ep"`
         damage hitting Kroos in `A2` echoes onto SilverAsh in `B2` at `F + 60` (and ignores untargetable/HEAL_FREE tokens).
      7. Bidirectional `C1 <-> C2` anti-infinite-loop guarantee: `ark.stageRunTagged("causal_echo", ...)`
         ensures ZERO second-generation ping-pong echoes (`ping_pong == 0`) AND blocks `A1 -> B1` echoes
         landing in `B1/C1` from chaining into `C2`.
      8. Windows pure-data rendering snapshot contract (`custom_snapshot.stage`: `schema_version==1`,
         `zones`, `links`, monotonic `inFlight[].progress`, `events`).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ark-battle" / "src"))

from arkbattle import BattleSession
from arkbattle.custom_ops.script_ast import (
    extract_script_ast,
    lint_quickjs_warnings,
    typecheck_script,
)

CUSTOM_LEVEL = ROOT / "ark-battle" / "examples" / "custom_patriot_sandbox.json"


def approx(a: float, b: float, eps: float = 2.0) -> bool:
    return abs(a - b) <= eps


# ============================================================================
# Suite A: Generic Pure-C++20 `CustomStageSystem` Declarative Primitives
# ============================================================================

SUITE_A_JS = r"""
/// <reference path="../native/ark-engine.d.ts" />

let svashUid = 0;
let kroosUid = 0;
let kroosZoneCreated = false;
let meterEvents = 0;
let cancelledCount = 0;

ark.on("characterBorn", (c) => {
  if (c.id === "char_172_svrash" && svashUid === 0) {
    svashUid = c.uid;
    ark.setMetric("svash_uid", svashUid);
    ark.setMetric("svash_born_atk", c.atk);
  }
  if (c.id === "char_124_kroos" && kroosUid === 0) {
    kroosUid = c.uid;
    ark.setMetric("kroos_uid", kroosUid);
    // Create a dynamic unit-bound zone linked to z_buff + schedule a cancellable task
    ark.stageCreateZone({
      id: "z_host_kroos",
      kind: "host_beacon",
      hostUid: kroosUid,
      radius: 1,
      style: "amber",
    });
    ark.stageLinkZones({
      id: "link_host_test",
      fromZone: "z_host_kroos",
      toZone: "z_buff",
      delayFrames: 90,
      kind: "test_link",
    });
    ark.stageSchedule(
      90,
      "host_cancel_test",
      { owner: kroosUid },
      { groupKey: "link_host_test", fromZone: "z_host_kroos", toZone: "z_buff", kind: "test_orb", side: "ALLY" }
    );
    kroosZoneCreated = true;
    ark.setMetric("host_zone_created", 1);
  }
});

ark.on("stageZoneEnter", (zoneId, u) => {
  if (zoneId === "z_buff" && u.uid === svashUid) {
    ark.incMetric("z_buff_enters", 1);
  }
});

ark.on("stageZoneExit", (zoneId, uid) => {
  if (zoneId === "z_buff" && uid === svashUid) {
    ark.incMetric("z_buff_exits", 1);
  }
});

ark.on("stageLinkBroken", (info) => {
  if (info.linkId === "link_host_test") {
    ark.incMetric("host_link_broken", 1);
    cancelledCount += ark.stageCancelScheduled(info.linkId);
    ark.setMetric("host_cancelled_tasks", cancelledCount);
  }
});

ark.on("stageMeterChange", (info) => {
  if (info.meterId === "meter_auto") {
    if (info.reason === "max_reached") {
      // Must observe actual reached max (100.0) BEFORE auto_reset_on_max resets meter_auto to 0.0!
      ark.setMetric("meter_auto_cb_val", info.newValue);
    }
    return;
  }
  if (info.meterId !== "meter_res") return;
  meterEvents += 1;
  ark.setMetric("meter_events", meterEvents);
  ark.incMetric("meter_reason_" + info.reason, 1);
  if (info.reason === "threshold") {
    ark.incMetric("meter_th_" + info.direction, 1);
  }
  if (info.reason === "active_end") {
    ark.setMetric("meter_active_end_frame", ark.frame());
    ark.setMetric("meter_active_end_val", info.newValue);
    // Drive downward across threshold 50 (100 -> 40) to verify downward threshold crossing!
    ark.stageAddMeter("meter_res", -60);
  }
});

ark.on("stageTimer", (ev) => {
  if (ev.tag === "host_cancel_test") {
    ark.incMetric("host_cancel_leaked_fires", 1);
  } else if (ev.tag === "phase_check") {
    const step = ev.payload && ev.payload.step ? String(ev.payload.step) : "";
    if (step === "check_buff_on") {
      const sv = ark.getEntity(svashUid);
      ark.setMetric("svash_buffed_atk", sv ? sv.atk : 0);
      ark.setMetric("svash_has_zone_buff_on", sv && ark.hasBuff(svashUid, "stage_zone_atk_boost") ? 1 : 0);
      const t = ark.getTileInfo(1, 5);
      ark.setMetric("rewrite_tile_buildable_on", t ? t.buildableType : -1);
      // Add overlapping 2nd buff zone & 2nd tile_rewrite zone, then deactivate ONLY the 1st ones!
      ark.stageCreateZone({
        id: "z_buff_overlap",
        tiles: [[5, 6]],
        zoneBuffs: [{ buffKeys: ["stage_zone_atk_boost"], targetSide: 1, targetMotion: 3 }],
      });
      ark.stageCreateZone({
        id: "z_rewrite_overlap",
        tiles: [[1, 5]],
        tileRewrite: { enabled: true, buildableType: 0, updateRoutes: true },
      });
      ark.stageSchedule(2, "phase_check", { step: "check_overlap_partial_off" });
    } else if (step === "check_overlap_partial_off") {
      // Deactivate ONLY z_buff & z_rewrite; overlapping zones must keep buff & tile rewrite alive!
      ark.stageSetZoneActive("z_buff", false);
      ark.stageSetZoneActive("z_rewrite", false);
      ark.stageSchedule(2, "phase_check", { step: "check_overlap_survived" });
    } else if (step === "check_overlap_survived") {
      const sv = ark.getEntity(svashUid);
      ark.setMetric("svash_has_zone_buff_overlap_survived", sv && ark.hasBuff(svashUid, "stage_zone_atk_boost") ? 1 : 0);
      const t = ark.getTileInfo(1, 5);
      ark.setMetric("rewrite_tile_buildable_overlap_survived", t ? t.buildableType : -1);
      // Now remove the overlapping zones too -> buff & tile rewrite should cleanly detach/restore!
      ark.stageRemoveZone("z_buff_overlap");
      ark.stageRemoveZone("z_rewrite_overlap");
      ark.stageSchedule(2, "phase_check", { step: "check_buff_off" });
    } else if (step === "check_buff_off") {
      const sv = ark.getEntity(svashUid);
      ark.setMetric("svash_unbuffed_atk", sv ? sv.atk : 0);
      ark.setMetric("svash_has_zone_buff_off", sv && ark.hasBuff(svashUid, "stage_zone_atk_boost") ? 1 : 0);
      const t = ark.getTileInfo(1, 5);
      ark.setMetric("rewrite_tile_buildable_off", t ? t.buildableType : -1);
      // Reactivate z_buff and drive meter_res across threshold 50 -> max 100, and test meter_auto!
      ark.stageSetZoneActive("z_buff", true);
      ark.stageAddMeter("meter_res", 60);
      ark.stageAddMeter("meter_res", 45);
      ark.setMetric("meter_max_frame", ark.frame());
      ark.stageCreateMeter({ id: "meter_auto", value: 0, min: 0, max: 100, autoResetOnMax: true });
      const afterAuto = ark.stageAddMeter("meter_auto", 100);
      ark.setMetric("meter_auto_post_val", afterAuto === null ? -1 : afterAuto);
      ark.stageSchedule(2, "phase_check", { step: "check_rebuffed" });
    } else if (step === "check_rebuffed") {
      const sv = ark.getEntity(svashUid);
      ark.setMetric("svash_rebuffed_atk", sv ? sv.atk : 0);
      ark.setMetric("svash_has_zone_buff_re", sv && ark.hasBuff(svashUid, "stage_zone_atk_boost") ? 1 : 0);
      // Retreat Kroos to verify host_uid zone auto-removal + stageLinkBroken + group cancellation!
      if (kroosZoneCreated && kroosUid) {
        ark.finishEntity(kroosUid, 4);
      }
    }
  }
});

// Pure one-shot schedule at frame 1 (no per-frame polling!)
ark.stageSchedule(2, "bootstrap_cost", {});
ark.on("stageTimer", (ev) => {
  if (ev.tag === "bootstrap_cost") {
    ark.modifyCost(99);
    ark.stageSchedule(30, "phase_check", { step: "check_buff_on" });
  }
});
"""


def run_suite_a() -> None:
    print("[Suite A] Testing generic pure-C++20 CustomStageSystem declarative primitives...")
    manifest = {
        "schema": "ark-custom-manifest-v2",
        "buffs": [
            {
                "buff_key": "stage_zone_atk_boost",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "attr_modifiers": [{"attribute_type": 1, "formula_item": 0, "value": 300.0}],
            }
        ],
        "stage_mechanics": {
            "zones": [
                {
                    "id": "z_buff",
                    "kind": "buff_field",
                    "style": "emerald",
                    "tiles": [[5, 6]],
                    "zone_buffs": [
                        {
                            "buff_keys": ["stage_zone_atk_boost"],
                            "target_side": 1,
                            "target_motion": 3,
                            "include_tokens": False,
                            "include_traps": False,
                        }
                    ],
                },
                {
                    "id": "z_rewrite",
                    "kind": "sealed_tile",
                    "style": "crimson",
                    "tiles": [[1, 5]],
                    "tile_rewrite": {
                        "enabled": True,
                        "buildable_type": 0,
                        "update_routes": True,
                    },
                },
            ],
            "meters": [
                {
                    "id": "meter_res",
                    "value": 0.0,
                    "min_value": 0.0,
                    "max_value": 100.0,
                    "active_duration_sec": 2.0,
                    "auto_reset_on_max": False,
                    "thresholds": [50.0],
                    "style": "gold",
                }
            ],
        },
        "scripts": [{"id": "suite_a_stage.js", "source": SUITE_A_JS}],
    }

    with BattleSession.start(
        stage="verify_stage_suite_a",
        custom_level=CUSTOM_LEVEL,
        custom_manifest=manifest,
        operators=["银灰", "克洛丝"],
        seed=20261221,
        headless=True,
        pause_on_start=True,
        skip_avg=True,
        trace=False,
        worker_slot="w1",
        timeout=120.0,
    ) as s:
        s.step_to(10, mode="fast", include_trace=False)
        s.deploy("银灰", 5, 6, "right", commit=True)
        s.deploy("克洛丝", 4, 6, "right", commit=True)
        s.step_to(180, mode="fast", include_trace=False)
        snap = s.custom_snapshot()

    assert snap["errors"] == [], f"Suite A C++/JS errors: {snap['errors']}"
    m = snap["script"]["metrics"]
    st = snap["stage"]
    assert st["schema_version"] == 1, f"Bad stage snapshot schema: {st}"
    assert snap["load_report"]["stage_zones"] == 2
    assert snap["load_report"]["stage_meters"] == 1

    # 1. Declarative zone_buffs attach / overlap survival / detach / re-attach
    assert m.get("svash_has_zone_buff_on") == 1.0, f"Zone buff failed to attach: {m}"
    assert m.get("svash_has_zone_buff_overlap_survived") == 1.0, f"Overlapping zone buff was clobbered: {m}"
    assert m.get("svash_has_zone_buff_off") == 0.0, f"Zone buff failed to detach on deactivate: {m}"
    assert m.get("svash_has_zone_buff_re") == 1.0, f"Zone buff failed to re-attach: {m}"
    # SilverAsh E2 Talent grants +10% ATK multiplier, so +300 ADDITION (formula_item=0) yields exact +330.0!
    assert approx(m["svash_buffed_atk"] - m["svash_unbuffed_atk"], 330.0, 2.0), f"ATK delta mismatch: {m}"
    assert approx(m["svash_rebuffed_atk"] - m["svash_unbuffed_atk"], 330.0, 2.0), f"Re-ATK delta mismatch: {m}"
    assert m.get("z_buff_enters", 0) >= 2.0 and m.get("z_buff_exits", 0) >= 1.0, f"Enter/Exit events missing: {m}"

    # 2. Declarative tile_rewrite apply / overlap replay / auto-restore
    assert m.get("rewrite_tile_buildable_on") == 0.0, f"Tile rewrite failed: {m}"
    assert m.get("rewrite_tile_buildable_overlap_survived") == 0.0, f"Overlapping tile_rewrite was clobbered: {m}"
    assert m.get("rewrite_tile_buildable_off") == 1.0, f"Tile restore failed: {m}"

    # 3. Declarative StageMeter: up+down thresholds, reset_on_active_end=False keeps 100.0, max_reached fires BEFORE auto_reset_on_max!
    assert m.get("meter_reason_threshold") == 2.0, f"Expected 2 threshold events (up + down): {m}"
    assert m.get("meter_th_up") == 1.0 and m.get("meter_th_down") == 1.0, f"Up/down threshold mismatch: {m}"
    assert m.get("meter_reason_max_reached") == 1.0, f"Max-reached event missing: {m}"
    assert m.get("meter_reason_active_end") == 1.0, f"Active-end event missing: {m}"
    assert approx(m.get("meter_active_end_val", -1.0), 100.0, 1e-6), f"reset_on_active_end=False should preserve 100.0: {m}"
    assert approx(m.get("meter_auto_cb_val", -1.0), 100.0, 1e-6), f"max_reached callback should observe 100.0 BEFORE reset: {m}"
    assert approx(m.get("meter_auto_post_val", -1.0), 0.0, 1e-6), f"auto_reset_on_max should reset to 0.0 AFTER callback: {m}"
    meter_dur = int(m["meter_active_end_frame"] - m["meter_max_frame"])
    assert meter_dur == 60, f"Expected exact 60f active duration, got {meter_dur} ({m})"

    # 4. Host-bound zone auto-removal + link break + group cancellation
    assert m.get("host_zone_created") == 1.0
    assert m.get("host_link_broken") == 1.0, f"Host link did not break on withdraw: {m}"
    assert m.get("host_cancelled_tasks") == 1.0, f"Scheduled task was not cancelled by groupKey: {m}"
    assert m.get("host_cancel_leaked_fires", 0.0) == 0.0, f"Cancelled task leaked execution: {m}"
    assert not any(z["id"] == "z_host_kroos" for z in st["zones"]), f"Removed host zone still in snapshot: {st['zones']}"
    print("  [PASS] Suite A: zone_buffs (+300 ATK), tile_rewrite (1->0->1), StageMeter (60f exact), host-zone cleanup + group cancel.")


# ============================================================================
# Suite B: Original Example 「因果回声锚点」(Causal Echo Anchors)
#   - Strictly ZERO `ark.on("tick")`
#   - Strictly ZERO unit-ID hardcoding (Stainless pile1/2/3 & L-44 handled via
#     general Arknights Entity/Side/Category/AbnormalFlag combat semantics!)
#   - Validated by BOTH `tsc --strict` AND `lint_quickjs_warnings()` (0 warnings!)
# ============================================================================

CAUSAL_ECHO_ANCHORS_JS = r"""
/// <reference path="../native/ark-engine.d.ts" />

// ============================================================================
// Example Stage Mechanic: 「因果回声锚点」 (Causal Echo Anchors)
// Pure event-driven (ZERO `ark.on("tick")`), built cleanly on `CustomStageSystem`.
// Supports multiple concurrent directed (`A -> B`) and bidirectional (`C1 <-> C2`)
// anchor pairs, HP damage / HP heal (full `m_value` incl. overheal) / Elemental
// injury (vanilla 1..5 & custom 100+), and general Arknights allegiance rules
// (including ally-owned `side === ENEMY` tokens such as Stainless S3 Ironclamp).
// ============================================================================

const ECHO_TAG = "causal_echo";
const ECHO_LINK_KIND = "causal_echo";
const ECHO_TIMER_TAG = "causal_echo_replay";
const MIN_RECORD_VALUE = 1.0;
const MAX_EVENTS_PER_LINK_FRAME = 8;

const frameBucketCounts = /** @type {Record<string, number>} */ ({});
const replayRoundRobin = /** @type {Record<string, number>} */ ({});

/** @param {Record<string, number>} map @param {string} key */
function nextBucketCount(map, key) {
  const n = (map[key] || 0) + 1;
  map[key] = n;
  return n;
}

/** @param {ArkEntitySnapshot} u */
function isRealHostileEnemy(u) {
  return u.alive && u.isEnemy && u.side === ark.SideType.ENEMY;
}

/** @param {ArkEntitySnapshot} u */
function isRealAllyCombatant(u) {
  return (
    u.alive &&
    u.side === ark.SideType.ALLY &&
    u.category === ark.EntityCategory.DEFAULT &&
    !u.isTrap
  );
}

/** @param {ArkEntitySnapshot} u */
function isAllyAttackableToken(u) {
  // General Arknights rule for units like Stainless S3 Ironclamp (`token_10027_ironmn_pile3`):
  // non-Enemy Token registered on `SideType.ENEMY` that allies can attack (`!isTargetFree`).
  return (
    u.alive &&
    !u.isEnemy &&
    u.isToken &&
    !u.isTrap &&
    u.side === ark.SideType.ENEMY &&
    !u.isTargetFree
  );
}

/**
 * @param {string} toZone
 * @param {string} channel
 * @param {number} dueFrame
 * @param {boolean} allowAllyAttackableToken
 * @returns {{ target: ArkEntitySnapshot | null; viaFallbackToken: boolean }}
 */
function selectEchoTarget(toZone, channel, dueFrame, allowAllyAttackableToken) {
  const units = ark.stageUnitsInZone(toZone, ark.SideType.ALL, ark.MotionMask.ALL);
  if (units.length === 0) return { target: null, viaFallbackToken: false };

  const rrKey = toZone + "|" + channel + "|" + String(dueFrame);
  const rrIdx = (replayRoundRobin[rrKey] || 0);
  replayRoundRobin[rrKey] = rrIdx + 1;

  if (channel === "anti_enemy") {
    // Primary: real hostile enemies (never let ally-owned side=ENEMY tokens steal echoes from real enemies!)
    const enemies = units.filter((u) => isRealHostileEnemy(u) && !u.isTargetFree && !u.isInvincible);
    if (enemies.length > 0) {
      enemies.sort((a, b) => a.uid - b.uid);
      return { target: enemies[rrIdx % enemies.length], viaFallbackToken: false };
    }
    // Secondary fallback when NO real enemies occupy destination zone: ally-attackable Token (e.g., Ironclamp)
    if (allowAllyAttackableToken) {
      const tokens = units.filter((u) => isAllyAttackableToken(u));
      if (tokens.length > 0) {
        tokens.sort((a, b) => a.uid - b.uid);
        return { target: tokens[rrIdx % tokens.length], viaFallbackToken: true };
      }
    }
    return { target: null, viaFallbackToken: false };
  }

  if (channel === "anti_ally") {
    const allies = units.filter((u) => isRealAllyCombatant(u) && !u.isTargetFree && !u.isInvincible);
    if (allies.length === 0) return { target: null, viaFallbackToken: false };
    // Highest UID first (latest deployed hatred intuition), spread via round-robin on multi-hit
    allies.sort((a, b) => b.uid - a.uid);
    return { target: allies[rrIdx % allies.length], viaFallbackToken: false };
  }

  if (channel === "heal_ally") {
    const allies = units.filter((u) => isRealAllyCombatant(u) && !u.isHealFree && !u.isTargetFree);
    if (allies.length === 0) return { target: null, viaFallbackToken: false };
    allies.sort((a, b) => {
      const ra = a.maxHp > 0 ? a.hp / a.maxHp : 1.0;
      const rb = b.maxHp > 0 ? b.hp / b.maxHp : 1.0;
      if (Math.abs(ra - rb) > 1e-6) return ra - rb;
      return a.uid - b.uid;
    });
    return { target: allies[0], viaFallbackToken: false };
  }

  if (channel === "heal_enemy") {
    const enemies = units.filter((u) => isRealHostileEnemy(u) && !u.isHealFree && !u.isTargetFree);
    if (enemies.length === 0) return { target: null, viaFallbackToken: false };
    enemies.sort((a, b) => {
      const ra = a.maxHp > 0 ? a.hp / a.maxHp : 1.0;
      const rb = b.maxHp > 0 ? b.hp / b.maxHp : 1.0;
      if (Math.abs(ra - rb) > 1e-6) return ra - rb;
      return a.uid - b.uid;
    });
    return { target: enemies[0], viaFallbackToken: false };
  }

  return { target: null, viaFallbackToken: false };
}

ark.on("afterApplyModifier", (ev) => {
  const m = ev.mod;

  // 1. Anti-loop & anti-cascade guard (blocks bidirectional ping-pong & cross-pair chaining!)
  if (ev.tags.includes(ECHO_TAG)) {
    ark.incMetric("echo_tag_guarded", 1);
    return;
  }
  if (ev.depth !== 0) return;

  // 2. Ignore cancelled/dodged/UNHURTABLE hits (prevents dummy-farming on ally-attackable tokens!)
  if (!ev.applied || m.isCancelled) {
    if (m.isDamage || m.cancelReason === ark.CancelReason.UNHURTABLE) {
      ark.incMetric("echo_cancelled_ignored", 1);
    }
    return;
  }

  // 3. Classify supported V1 combat event kinds: HP Damage, HP Heal (full `m_value`), Elemental Injury (1..5 & 100+)
  let eventKind = "";
  let recordValue = 0.0;
  let elementType = 0;

  if (m.isDamage) {
    eventKind = "damage";
    recordValue = m.value;
  } else if (m.isHeal) {
    eventKind = "heal";
    // Full `m_value` including overheal (relays full healing even when target in A is near/at max HP)
    recordValue = m.value;
  } else if (m.isElementDamage) {
    eventKind = "ep_damage";
    recordValue = Math.abs(m.realDelta) > 0 ? Math.abs(m.realDelta) : m.value;
    elementType = m.elementType;
  } else {
    return;
  }

  if (recordValue < MIN_RECORD_VALUE) return;

  const tgt = ark.getEntity(ev.targetUid);
  if (!tgt) return;

  // Ignore Token/Trap self-cost or non-enemy `side === ENEMY` victims (e.g., Ironclamp firing self-HP-loss)
  if (!isRealHostileEnemy(tgt) && !isRealAllyCombatant(tgt)) {
    ark.incMetric("echo_noncombat_victim_ignored", 1);
    return;
  }

  // 4. Lookup all active zones covering victim tile & outgoing causal_echo links (supports multiple pairs & fan-out!)
  const zones = ark.stageGetZonesAt(tgt.row, tgt.col, true);
  if (zones.length === 0) return;

  let channel = "";
  let visualSide = "";
  if (eventKind === "damage" || eventKind === "ep_damage") {
    if (isRealHostileEnemy(tgt)) {
      channel = "anti_enemy";
      visualSide = "ALLY";
    } else {
      channel = "anti_ally";
      visualSide = "ENEMY";
    }
  } else {
    if (isRealAllyCombatant(tgt)) {
      channel = "heal_ally";
      visualSide = "ALLY";
    } else {
      channel = "heal_enemy";
      visualSide = "ENEMY";
    }
  }

  const curFrame = ark.frame();
  for (let zi = 0; zi < zones.length; zi++) {
    const fromZone = zones[zi];
    const links = ark.stageGetLinks(fromZone, true);
    for (let li = 0; li < links.length; li++) {
      const lk = links[li];
      if (lk.kind !== ECHO_LINK_KIND) continue;
      const delayFrames = lk.delayFrames > 0 ? lk.delayFrames : 120;
      const echoScale =
        lk.params && typeof lk.params["echoScale"] === "number"
          ? Number(lk.params["echoScale"])
          : 1.0;
      const allowFallbackToken =
        lk.params && typeof lk.params["allowAllyAttackableToken"] === "boolean"
          ? Boolean(lk.params["allowAllyAttackableToken"])
          : true;

      const bucketKey = lk.id + "|" + fromZone + "|" + String(curFrame);
      if (nextBucketCount(frameBucketCounts, bucketKey) > MAX_EVENTS_PER_LINK_FRAME) {
        ark.incMetric("echo_bucket_capped", 1);
        continue;
      }

      const scaledValue = recordValue * echoScale;
      if (scaledValue < MIN_RECORD_VALUE) continue;

      const payload = {
        linkId: lk.id,
        fromZone: fromZone,
        toZone: lk.toZone,
        reversed: Boolean(lk.reversed),
        channel: channel,
        eventKind: eventKind,
        value: scaledValue,
        damageType: m.damageType,
        elementType: elementType,
        applyWay: m.applyWay,
        attackType: m.attackType,
        sourceUid: m.sourceUid,
        sourceId: m.sourceId,
        victimId: tgt.id,
        originFrame: curFrame,
        delayFrames: delayFrames,
        allowFallbackToken: allowFallbackToken,
      };

      ark.stageSchedule(delayFrames, ECHO_TIMER_TAG, payload, {
        groupKey: lk.id,
        fromZone: fromZone,
        toZone: lk.toZone,
        kind: "echo_" + eventKind,
        side: visualSide,
        meta: {
          channel: channel,
          value: Math.round(scaledValue),
          damageType: m.damageType,
          elementType: elementType,
        },
      });
      ark.incMetric("echo_recorded_total", 1);
      ark.incMetric("echo_recorded_" + lk.id + "_" + channel, 1);
    }
  }
});

ark.on("stageTimer", (ev) => {
  if (ev.tag !== ECHO_TIMER_TAG || !ev.payload) return;
  const p = ev.payload;
  const curFrame = ark.frame();
  const expectedFrame = Number(p.originFrame) + Number(p.delayFrames);
  if (curFrame !== expectedFrame) {
    ark.incMetric("echo_frame_drift_violations", 1);
  }

  const pick = selectEchoTarget(
    String(p.toZone),
    String(p.channel),
    curFrame,
    Boolean(p.allowFallbackToken) && String(p.eventKind) === "damage"
  );
  if (!pick.target) {
    ark.incMetric("echo_fizzled_total", 1);
    ark.stageEmitEvent({
      type: "echo_fizzle",
      linkId: p.linkId,
      fromZone: p.fromZone,
      toZone: p.toZone,
      channel: p.channel,
      value: p.value,
    });
    return;
  }

  const target = pick.target;
  const liveSrc = p.sourceUid ? ark.getEntity(Number(p.sourceUid)) : null;
  const srcRef = liveSrc && liveSrc.alive ? liveSrc.uid : 0;
  if (srcRef === 0 && p.sourceUid) {
    ark.incMetric("echo_dead_source_replays", 1);
  }

  const spBefore = target.sp;
  const hpBefore = target.hp;

  ark.stageRunTagged(ECHO_TAG, () => {
    if (p.eventKind === "damage") {
      // Pass null source gracefully when original source died/withdrew; preserve damageType & applyWay
      const atkType = pick.viaFallbackToken ? ark.AttackType.NORMAL : Number(p.attackType || ark.AttackType.ADDITION);
      ark.dealRawDamage(
        srcRef,
        target.uid,
        Number(p.damageType),
        Number(p.value),
        Number(p.applyWay || ark.ApplyWay.ALL),
        atkType,
        false
      );
    } else if (p.eventKind === "heal") {
      ark.heal(srcRef, target.uid, Number(p.value));
    } else if (p.eventKind === "ep_damage") {
      ark.dealCustomElementDamage(
        srcRef,
        target.uid,
        Number(p.elementType),
        Number(p.value),
        false
      );
    }
  });

  const after = ark.getEntity(target.uid);
  const spAfter = after ? after.sp : spBefore;
  const hpAfter = after ? after.hp : hpBefore;

  ark.incMetric("echo_replayed_total", 1);
  ark.incMetric("echo_replayed_" + String(p.linkId) + "_" + String(p.channel), 1);
  if (p.reversed) {
    ark.incMetric("echo_replayed_reversed_" + String(p.linkId), 1);
  }
  if (pick.viaFallbackToken) {
    ark.incMetric("echo_fallback_token_hits", 1);
    if (spAfter > spBefore) {
      ark.incMetric("echo_fallback_token_sp_gains", 1);
    }
    if (Math.abs(hpAfter - hpBefore) > 0.5) {
      ark.incMetric("echo_fallback_token_hp_changed", 1);
    }
  }

  ark.stageEmitEvent({
    type: "echo_replay",
    linkId: p.linkId,
    fromZone: p.fromZone,
    toZone: p.toZone,
    channel: p.channel,
    eventKind: p.eventKind,
    sourceId: p.sourceId,
    targetUid: target.uid,
    targetId: target.id,
    value: Math.round(Number(p.value)),
    damageType: p.damageType,
    elementType: p.elementType,
    originFrame: p.originFrame,
    dueFrame: curFrame,
    viaFallbackToken: pick.viaFallbackToken,
  });
});
"""

# Separate test harness script (drives deterministic enemy pinning & controlled stimulus
# without polluting the pure zero-`tick` Causal Echo Anchors example script above!)
SUITE_B_HARNESS_JS = r"""
/// <reference path="../native/ark-engine.d.ts" />

let patriotUid = 0;
let slimeUid = 0;
let eyjaUid = 0;
let kroosUid = 0;
let svashUid = 0;
let medicUid = 0;
let pile3AUid = 0;
let pile3CUid = 0;
let pile1BUid = 0;
let baseFrame = -1;
let patriotPinned = false;
let slimePinned = false;
let stimuliScheduled = false;

ark.on("characterBorn", (c) => {
  if (c.id === "char_180_amgoat" && eyjaUid === 0) eyjaUid = c.uid;
  else if (c.id === "char_124_kroos" && kroosUid === 0) kroosUid = c.uid;
  else if (c.id === "char_172_svrash" && svashUid === 0) {
    svashUid = c.uid;
    ark.addBuff(c.uid, "har_ally_tank", c.uid);
  } else if (c.id === "char_449_glider" && medicUid === 0) {
    medicUid = c.uid;
    ark.addBuff(c.uid, "har_medic_haste", c.uid);
  } else if (c.id === "token_10027_ironmn_pile3") {
    if (c.col >= 7 && pile3AUid === 0) {
      pile3AUid = c.uid;
      ark.setMetric("har_pile3_a_uid", c.uid);
    } else if (c.col <= 5 && pile3CUid === 0) {
      pile3CUid = c.uid;
      ark.setMetric("har_pile3_c_uid", c.uid);
    }
  } else if (c.id === "token_10027_ironmn_pile1" && pile1BUid === 0) {
    pile1BUid = c.uid;
    ark.setMetric("har_pile1_b_uid", c.uid);
  }
});

ark.on("enemyBorn", (e) => {
  ark.addBuff(e.uid, "har_enemy_tank", e.uid);
  if (e.id === "enemy_1506_patrt" && patriotUid === 0) {
    patriotUid = e.uid;
    ark.setMetric("har_patriot_uid", e.uid);
  } else if (e.id === "enemy_1007_slime_2" && slimeUid === 0) {
    slimeUid = e.uid;
    ark.setMetric("har_slime_uid", e.uid);
  }
});

// Observe Patriot & SilverAsh & pile3_C incoming echoes independently for telemetry cross-checks
ark.on("afterApplyModifier", (ev) => {
  const m = ev.mod;
  if (!ev.applied || m.isCancelled) return;
  if (ev.targetUid === patriotUid && ev.tags.includes("causal_echo") && m.isDamage) {
    if (m.sourceId === "token_10027_ironmn_pile3" && m.damageType === ark.DamageType.PHYSICAL) {
      ark.incMetric("har_patriot_pile3_phys_echo_hits", 1);
      ark.incMetric("har_patriot_pile3_phys_echo_dmg", m.value);
    }
    if (m.damageType === ark.DamageType.MAGICAL) {
      ark.incMetric("har_patriot_eyja_mag_echo_hits", 1);
      ark.incMetric("har_patriot_eyja_mag_echo_dmg", m.value);
    }
  }
  if (ev.targetUid === svashUid && ev.tags.includes("causal_echo")) {
    if (m.isHeal) {
      ark.incMetric("har_svash_heal_echo_count", 1);
      ark.setMetric("har_svash_last_heal_echo_val", m.value);
      ark.incMetric("har_svash_heal_echo_real", m.realDelta);
    } else if (m.isDamage && m.damageType === ark.DamageType.MAGICAL) {
      ark.incMetric("har_svash_enemy_mag_echo_count", 1);
      ark.incMetric("har_svash_enemy_mag_echo_dmg", m.value);
    } else if (m.isElementDamage) {
      ark.incMetric("har_svash_ep_echo_count", 1);
      ark.incMetric("har_svash_ep_echo_val", Math.abs(m.realDelta) > 0 ? Math.abs(m.realDelta) : m.value);
    }
  }
});

ark.stageSchedule(1, "har_boot", {});

ark.on("stageTimer", (ev) => {
  if (ev.tag === "har_boot") {
    ark.modifyCost(99);
    ark.stageSchedule(600, "har_refill_dp", {});
    ark.stageSchedule(10, "har_poll_pin", {});
    return;
  }
  if (ev.tag === "har_refill_dp") {
    ark.modifyCost(99);
    return;
  }
  if (ev.tag === "har_poll_pin") {
    if (patriotUid && !patriotPinned) {
      const p = ark.getEntity(patriotUid);
      if (p && p.alive && p.col === 8 && p.row === 3) {
        ark.addBuff(patriotUid, "har_freeze_pos", patriotUid);
        patriotPinned = true;
      }
    }
    if (slimeUid && !slimePinned) {
      const sl = ark.getEntity(slimeUid);
      if (sl && sl.alive && sl.col === 8 && sl.row === 5) {
        ark.addBuff(slimeUid, "har_freeze_pos", slimeUid);
        slimePinned = true;
      }
    }
    if (patriotPinned && slimePinned && eyjaUid && kroosUid && svashUid && medicUid && pile3AUid && pile3CUid && !stimuliScheduled) {
      stimuliScheduled = true;
      baseFrame = ark.frame();
      ark.setMetric("har_base_frame", baseFrame);
      // 1. Injure SilverAsh (in B2) heavily so full overheal echo from A2 is observable in realDelta!
      ark.setHp(svashUid, 2000);
      // 2. Graze Kroos (in A2) by ONLY 50 HP so Honeyberry heals her with ~50 realDelta & ~350+ m_value!
      const kr = ark.getEntity(kroosUid);
      if (kr) ark.setHp(kroosUid, Math.max(100, kr.maxHp - 50));
      // 3. Retreat Eyja 55 frames later (after her first ~28f fireball lands on Slime, yet 65+ frames BEFORE her 120f echo replays!)
      ark.stageSchedule(55, "har_retreat_eyja", {});
      // 4. At baseFrame + 40, trigger controlled enemy MAGICAL (300) + custom "test_ep" (400) hit on Kroos in A2
      ark.stageSchedule(40, "har_enemy_strike_a2", {});
      // 5. At baseFrame + 50, trigger direct untagged ally strike on Patriot in C1 to test C1 -> C2 (pile3 #2)
      //    and verify 0 reverse ping-pong back to C1 at +180!
      ark.stageSchedule(50, "har_direct_strike_c1", {});
      return;
    }
    if (!stimuliScheduled) {
      ark.stageSchedule(5, "har_poll_pin", {});
    }
    return;
  }
  if (ev.tag === "har_retreat_eyja") {
    if (eyjaUid) ark.finishEntity(eyjaUid, 4);
    return;
  }
  if (ev.tag === "har_enemy_strike_a2") {
    if (patriotUid && kroosUid) {
      ark.dealRawDamage(patriotUid, kroosUid, ark.DamageType.MAGICAL, 300, ark.ApplyWay.RANGED, ark.AttackType.NORMAL, false);
      ark.dealCustomElementDamage(patriotUid, kroosUid, "test_ep", 400, false);
      ark.setMetric("har_a2_enemy_strike_frame", ark.frame());
    }
    return;
  }
  if (ev.tag === "har_direct_strike_c1") {
    if (svashUid && patriotUid) {
      ark.dealRawDamage(svashUid, patriotUid, ark.DamageType.PHYSICAL, 500, ark.ApplyWay.RANGED, ark.AttackType.NORMAL, false);
      ark.setMetric("har_c1_direct_strike_frame", ark.frame());
    }
  }
});
"""


def build_suite_b_manifest() -> dict[str, Any]:
    return {
        "schema": "ark-custom-manifest-v2",
        "custom_elements": [
            {
                "key": "test_ep",
                "char_break_duration": 10.0,
                "enemy_break_duration": 10.0,
                "char_break_damage": 0.0,
                "enemy_break_damage": 0.0,
            }
        ],
        "buffs": [
            {
                "buff_key": "har_enemy_tank",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "attr_modifiers": [
                    {"attribute_type": 0, "formula_item": 0, "value": 500000.0},
                    {"attribute_type": 1, "formula_item": 3, "value": -0.99},
                ],
            },
            {
                "buff_key": "har_freeze_pos",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "attr_modifiers": [{"attribute_type": 6, "formula_item": 3, "value": -1.0}],
            },
            {
                "buff_key": "har_ally_tank",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "attr_modifiers": [{"attribute_type": 0, "formula_item": 0, "value": 50000.0}],
            },
            {
                "buff_key": "har_medic_haste",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "attr_modifiers": [{"attribute_type": 7, "formula_item": 0, "value": 80.0}],
            },
        ],
        "stage_mechanics": {
            "zones": [
                # Pair 1: A1 (Bottom Lane: Slime + pile3 #1) -> B1 (Middle Lane: Patriot)
                {
                    "id": "anchor_a1",
                    "kind": "echo_record",
                    "style": "cyan_record",
                    "tiles": [[5, 6], [5, 7], [5, 8]],
                },
                {
                    "id": "anchor_b1",
                    "kind": "echo_replay",
                    "style": "violet_replay",
                    "tiles": [[3, 7], [3, 8]],
                },
                # Pair 2: A2 (Top-Left: Kroos healed by Honeyberry + enemy hit) -> B2 (Top-Mid: injured SilverAsh)
                {
                    "id": "anchor_a2",
                    "kind": "echo_record",
                    "style": "emerald_record",
                    "tiles": [[1, 2]],
                },
                {
                    "id": "anchor_b2",
                    "kind": "echo_replay",
                    "style": "emerald_replay",
                    "tiles": [[1, 4], [1, 5]],
                },
                # Pair 3 (Bidirectional C1 <-> C2): Patriot at (3,8) <-> Remote pile3 #2 alone at (5,5)
                {
                    "id": "anchor_c1",
                    "kind": "echo_bidirectional",
                    "style": "gold_bi",
                    "tiles": [[3, 8]],
                },
                {
                    "id": "anchor_c2",
                    "kind": "echo_bidirectional",
                    "style": "gold_bi",
                    "tiles": [[5, 4], [5, 5]],
                },
            ],
            "links": [
                {
                    "id": "pair_1_dps",
                    "from_zone": "anchor_a1",
                    "to_zone": "anchor_b1",
                    "bidirectional": False,
                    "kind": "causal_echo",
                    "style": "cyan_beam",
                    "delay_frames": 120,
                    "params": {"echoScale": 0.8},
                },
                {
                    "id": "pair_2_support",
                    "from_zone": "anchor_a2",
                    "to_zone": "anchor_b2",
                    "bidirectional": False,
                    "kind": "causal_echo",
                    "style": "emerald_beam",
                    "delay_frames": 60,
                    "params": {"echoScale": 1.0},
                },
                {
                    "id": "pair_3_bi",
                    "from_zone": "anchor_c1",
                    "to_zone": "anchor_c2",
                    "bidirectional": True,
                    "kind": "causal_echo",
                    "style": "gold_beam",
                    "delay_frames": 90,
                    "params": {"echoScale": 0.5, "allowAllyAttackableToken": True},
                },
            ],
        },
        "scripts": [
            {"id": "causal_echo_anchors.js", "source": CAUSAL_ECHO_ANCHORS_JS},
            {"id": "suite_b_harness.js", "source": SUITE_B_HARNESS_JS},
        ],
    }


def _run_suite_b_worker(slot: str, mode: str) -> dict[str, Any]:
    with BattleSession.start(
        stage=f"verify_stage_suite_b_{slot}",
        custom_level=CUSTOM_LEVEL,
        custom_manifest=build_suite_b_manifest(),
        operators=[
            {"id": "char_4072_ironmn", "skill_index": 2},  # 白铁 S3 (铁钳号 x3, max 2 deployed)
            {"id": "char_103_angel", "skill_index": 0},    # 能天使 (attacks pile3 in A1 -> cancelled)
            {"id": "char_180_amgoat", "skill_index": 0},   # 艾雅法拉 (MAGICAL hits on Slime, retreats mid-flight)
            {"id": "char_449_glider", "skill_index": 0},   # 蜜莓 (heals Kroos in A2 -> overheal m_value echo)
            {"id": "char_124_kroos", "skill_index": 0},    # 克洛丝 (target in A2)
            {"id": "char_172_svrash", "skill_index": 0},   # 银灰 (injured ally target in B2)
        ],
        seed=20261221,
        headless=True,
        pause_on_start=True,
        skip_avg=True,
        trace=True,
        worker_slot=slot,
        timeout=180.0,
    ) as s:
        s.step_to(10, mode=mode, include_trace=False)
        # Deploy initial squad within standard 99 DP cap (Stainless 18 + Exu 14 + Honeyberry 15 + Kroos 11 + SilverAsh 20 = 78 DP)
        s.deploy("char_4072_ironmn", 5, 6, "right", commit=True)
        s.deploy("char_103_angel", 4, 6, "right", commit=True)
        s.deploy("char_449_glider", 1, 1, "right", commit=True)
        s.deploy("char_124_kroos", 1, 2, "left", commit=True)
        s.deploy("char_172_svrash", 1, 4, "left", commit=True)
        s.step_to(20, mode=mode, include_trace=False)
        s.deploy("token_10027_ironmn_pile3", 5, 7, "right", commit=True)  # pile3 #1 inside A1 (10 DP)

        # Wait for pile3's real vanilla 20s (600f) respawn cooldown (DP naturally refills to 99!), then deploy pile3 #2 & Eyja
        s.step_to(635, mode=mode, include_trace=False)
        s.deploy("token_10027_ironmn_pile3", 5, 5, "right", commit=True)  # pile3 #2 alone inside C2 (10 DP)
        s.deploy("char_180_amgoat", 4, 8, "up", commit=True)              # Eyja facing row 5 (up in Arknights grid coords!) -> hits Slime in A1
        s.trace_clear()

        bf = -1
        for tf in (655, 690, 750, 820):
            s.step_to(tf, mode=mode, include_trace=False)
            m = s.custom_snapshot()["script"]["metrics"]
            if "har_base_frame" in m:
                bf = int(m["har_base_frame"])
                break
        assert bf > 0, f"[{slot}/{mode}] Failed to lock base_frame"

        # Sample mid-flight Windows rendering snapshot at bf + 70 (echoes from A1/A2/C1 in flight!)
        s.step_to(bf + 70, mode=mode, include_trace=False)
        mid_stage_1 = s.custom_snapshot()["stage"]

        s.step_to(bf + 95, mode=mode, include_trace=False)
        mid_stage_2 = s.custom_snapshot()["stage"]

        # Advance past all 120f + 180f windows (verify 0 ping-pong at +180/+240!)
        r_end = s.step_to(bf + 340, mode=mode, include_trace=True, trace_limit=5000)
        end_snap = s.custom_snapshot()
        end_state = s.state()

        # Find SilverAsh's live custom EP state via ep_system telemetry
        sv_ep = None
        for uid_k, est in end_snap["ep_system"].get("entities", {}).items():
            if est.get("id") == "char_172_svrash":
                sv_ep = est
                break

        return {
            "base_frame": bf,
            "mid_stage_1": mid_stage_1,
            "mid_stage_2": mid_stage_2,
            "snap": end_snap,
            "sv_ep": sv_ep,
            "trace_count": len(r_end["trace_delta"]),
            "final_chars": sorted(
                [(c["id"], round(c["hp"], 1), round(c.get("sp", 0.0), 1)) for c in end_state.get("characters", [])]
            ),
        }


def check_static_quality() -> None:
    print("[Static] Checking CAUSAL_ECHO_ANCHORS_JS with QuickJS AST linter & tsc --strict...")
    # 1. QuickJS AST linter MUST report 0 warnings (proves zero `tick`, zero hacks!)
    ast_info = extract_script_ast(CAUSAL_ECHO_ANCHORS_JS)
    assert ast_info.get("ok"), f"extract_script_ast failed: {ast_info}"
    warnings = lint_quickjs_warnings(ast_info, CAUSAL_ECHO_ANCHORS_JS)
    assert warnings == [], f"CAUSAL_ECHO_ANCHORS_JS triggered linter warnings: {warnings}"

    # 2. Strict TypeScript check (`typecheck_script` uses `ark-engine.d.ts` + `--strict --checkJs`)
    tc = typecheck_script(CAUSAL_ECHO_ANCHORS_JS)
    assert tc.get("ok"), f"typecheck_script failed: {tc}"
    print("  [PASS] Static: 0 QuickJS linter warnings, 0 tsc --strict errors.")


def run_suite_b() -> None:
    print("[Suite B] Running 「因果回声锚点」 concurrently on w1 (fast) & w2 (realtime)...")
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_fast = pool.submit(_run_suite_b_worker, "w1", "fast")
        f_rt = pool.submit(_run_suite_b_worker, "w2", "realtime")
        res_fast = f_fast.result()
        res_rt = f_rt.result()

    snap = res_fast["snap"]
    assert snap["errors"] == [], f"Suite B C++/JS errors: {snap['errors']}"
    m = snap["script"]["metrics"]
    st = snap["stage"]

    print(
        f"  [Telemetry] base_frame={res_fast['base_frame']} recorded={int(m.get('echo_recorded_total', 0))} "
        f"replayed={int(m.get('echo_replayed_total', 0))} tag_guarded={int(m.get('echo_tag_guarded', 0))} "
        f"cancelled_ignored={int(m.get('echo_cancelled_ignored', 0))} noncombat_ignored={int(m.get('echo_noncombat_victim_ignored', 0))}"
    )

    # 1. Multi-pair declarative load & exact 0-drift 30Hz timing
    assert snap["load_report"]["stage_zones"] == 6
    assert snap["load_report"]["stage_links"] == 3
    assert m.get("echo_frame_drift_violations", 0.0) == 0.0, f"Frame drift detected: {m}"

    # 2. Stainless pile3 matrix:
    #    - Cancelled ally attacks on pile3 in A1 were ignored (no dummy farming!)
    assert m.get("echo_cancelled_ignored", 0.0) >= 3.0, f"Expected cancelled pile3 hits ignored: {m}"
    #    - pile3 self-HP-loss (150 PURE) was ignored (non-combat token victim)
    assert m.get("echo_noncombat_victim_ignored", 0.0) >= 1.0, f"Expected pile3 self-damage ignored: {m}"
    #    - pile3 cannon shot (side=2 -> Enemy Slime in A1) correctly echoed PHYSICAL onto Patriot in B1!
    assert m.get("har_patriot_pile3_phys_echo_hits", 0.0) >= 1.0, f"pile3 cannon did not echo onto Patriot: {m}"
    assert m.get("har_patriot_pile3_phys_echo_dmg", 0.0) >= 800.0, f"pile3 echo dmg too low: {m}"

    # 3. Withdrawn source (Eyja) MAGICAL echo still landed cleanly on Patriot in B1
    assert m.get("har_patriot_eyja_mag_echo_hits", 0.0) >= 1.0, f"Eyja MAGICAL echo missing: {m}"
    assert m.get("echo_dead_source_replays", 0.0) >= 1.0, f"Expected dead/withdrawn source replay: {m}"

    # 4. Pair 2 Overheal `m_value` relay (User 3.A): Kroos only lost 50 HP, yet SilverAsh received full m_value (>200) heal!
    assert m.get("har_svash_heal_echo_count", 0.0) >= 1.0, f"Heal echo missing on SilverAsh: {m}"
    assert m.get("har_svash_last_heal_echo_val", 0.0) >= 200.0, (
        f"Expected full m_value overheal (>=200), got {m.get('har_svash_last_heal_echo_val')}"
    )
    assert m.get("har_svash_heal_echo_real", 0.0) >= 200.0, (
        f"SilverAsh real HP restored too small: {m.get('har_svash_heal_echo_real')}"
    )

    # 5. Double-edged Enemy MAGICAL damage + Custom Element 100+ ("test_ep") echoed onto SilverAsh in B2!
    assert m.get("har_svash_enemy_mag_echo_count", 0.0) >= 1.0, f"Enemy MAGICAL echo missing on SilverAsh: {m}"
    assert approx(m.get("har_svash_enemy_mag_echo_dmg", 0.0), 300.0, 5.0), f"Enemy MAGICAL echo dmg mismatch: {m}"
    assert m.get("har_svash_ep_echo_count", 0.0) >= 1.0, f"Custom EP echo missing on SilverAsh: {m}"
    assert approx(m.get("har_svash_ep_echo_val", 0.0), 400.0, 5.0), f"Custom EP echo value mismatch: {m}"
    assert res_fast["sv_ep"] is not None, "SilverAsh missing from ep_system telemetry!"
    sv_test_ep = res_fast["sv_ep"]["custom_bars"].get("test_ep")
    assert sv_test_ep is not None and sv_test_ep["total_damage_taken"] >= 399.0, f"SilverAsh custom EP bar not damaged: {sv_test_ep}"

    # 6. Bidirectional Pair 3 (`C1 <-> C2`):
    #    - Direct strike on Patriot in C1 echoed to remote pile3 #2 in C2 via fallback token rule
    assert m.get("echo_replayed_pair_3_bi_anti_enemy", 0.0) >= 1.0, f"C1->C2 echo did not replay: {m}"
    assert m.get("echo_fallback_token_hits", 0.0) >= 1.0, f"Remote pile3 #2 fallback target did not trigger: {m}"
    assert m.get("echo_fallback_token_sp_gains", 0.0) >= 1.0, f"Remote pile3 #2 did not gain SP via echo: {m}"
    assert m.get("echo_fallback_token_hp_changed", 0.0) == 0.0, f"pile3 #2 should take 0 HP damage (UNHURTABLE): {m}"
    #    - ZERO reverse ping-pong echoes back to C1 & ZERO tag-leakage!
    assert m.get("echo_tag_guarded", 0.0) >= 3.0, f"Expected causal_echo context tag to guard replays: {m}"
    assert m.get("echo_replayed_reversed_pair_3_bi", 0.0) == 0.0, f"Bidirectional ping-pong leaked!: {m}"
    assert m.get("echo_fizzled_total", 0.0) >= 1.0, f"Expected early empty-zone echoes to fizzle cleanly: {m}"

    # 7. Windows pure-data rendering snapshot contract (`inFlight[]` monotonic progress & `events[]`)
    m1_inf = {e["seq"]: e["progress"] for e in res_fast["mid_stage_1"]["inFlight"]}
    m2_inf = {e["seq"]: e["progress"] for e in res_fast["mid_stage_2"]["inFlight"]}
    assert len(m1_inf) >= 1, f"Expected live inFlight echoes at bf+70: {res_fast['mid_stage_1']}"
    shared_seqs = set(m1_inf) & set(m2_inf)
    for seq in shared_seqs:
        assert m2_inf[seq] > m1_inf[seq], f"inFlight progress not monotonically increasing for seq={seq}"
    replay_events = [e for e in st["events"] if e.get("type") == "echo_replay"]
    assert len(replay_events) >= 4, f"Expected >=4 stage echo_replay visual events, got {len(replay_events)}"
    for re_ev in replay_events:
        assert re_ev["dueFrame"] > re_ev["originFrame"]

    # 8. Bit-for-Bit 30Hz Determinism: w1 (fast) == w2 (realtime), 0 diffs!
    assert res_fast["base_frame"] == res_rt["base_frame"], (
        f"Determinism mismatch base_frame: fast={res_fast['base_frame']} vs rt={res_rt['base_frame']}"
    )
    assert res_fast["snap"]["script"]["metrics"] == res_rt["snap"]["script"]["metrics"], (
        f"Determinism mismatch metrics:\nfast={res_fast['snap']['script']['metrics']}\nrt={res_rt['snap']['script']['metrics']}"
    )
    assert res_fast["snap"]["stage"] == res_rt["snap"]["stage"], (
        "Determinism mismatch in custom_snapshot.stage!"
    )
    assert res_fast["final_chars"] == res_rt["final_chars"], (
        f"Determinism mismatch final_chars: fast={res_fast['final_chars']} vs rt={res_rt['final_chars']}"
    )
    print(
        f"  [PASS] Suite B: ALL assertions green! "
        f"(pile3 cannon echo={m['har_patriot_pile3_phys_echo_dmg']:.0f}, "
        f"Eyja dead-src echo={m['har_patriot_eyja_mag_echo_dmg']:.0f}, "
        f"overheal m_value={m['har_svash_last_heal_echo_val']:.0f}, "
        f"custom EP echo={m['har_svash_ep_echo_val']:.0f}, "
        f"pile3_C2 SP gains={int(m.get('echo_fallback_token_sp_gains', 0))}, "
        f"w1 fast == w2 realtime 0 diffs!)"
    )


def main() -> None:
    check_static_quality()
    run_suite_a()
    run_suite_b()
    print("\nALL STAGE MECHANICS & CAUSAL ECHO ANCHORS VERIFICATION GATES PASSED 100%!")


if __name__ == "__main__":
    main()
