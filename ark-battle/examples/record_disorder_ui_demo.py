"""Record a real-Unity 30Hz showcase video of native Custom Elemental Injury UI (`CustomEpSystem`).

Complete bidirectional showcase of **紊乱损伤 (`disorder`) — Scheme B** with bold bright-yellow (`#FFEE00`)
+ full-frame white ⚡ icon UI, 100% official ready-made lightning VFX (`leizi_skill_02_line`,
`leizi_skill_02_hit`, `leizi2_talent_02_hit_02`, `common_061_numb_hit_01`,
`common_061_palsy_overflow_numb_01`), and official `BuffDB["weak[limit]"]`:
  - **Enemy Disorder Break (Scheme B)** (clustered Big Hammers `enemy_1091_mdhmmr`, Ranged Snipers
    `enemy_1090_mdsnpr`, and Patriot `enemy_1506_patrt`):
      1. Kristen (`char_krst`) Talent 2 「星图」 + S1 Star-Planet-Moon orbits build bright-yellow `#FFEE00` rings.
      2. Instant **6,000 Element** burst damage on break (`10s` recovery).
      3. During `10s` break: **60% chance per enemy attack** (skip `AttackType.BUFF`) to cancel the original
         attack (`CancelReason.INTERRUPT`) and directly strike **up to 3 hostile enemies within 2.0 tiles**
         of the attacker (attacker itself + up to 2 nearest other enemies, NO chain-bouncing, deterministic
         `(dist, uid)` order!). On EACH struck enemy:
           - Deal **`400%` of attacker's ATK** as **Element damage** (`DamageType.ELEMENT`, `AttackType.BUFF`).
           - Apply official **`weak[limit]`** (`BuffKey="weak"`, `OverrideKey="weak[bonus]"`,
             `damage_scale = 1.2 → 1.4 → 1.6 → 1.8 → 2.0`, max 5 stacks = +100% fragile, `10.0s` duration,
             official `buff_weak[limit]` VFX & `ANY_ATTACK_EXCEPT_ELEMENT`).
           - Inflict **`250` 紊乱损伤** (`ark.dealCustomElementDamage(srcUid, tgtUid, "disorder", 250.0)`)
             which naturally accumulates on neighbors and triggers real secondary Disorder Breaks!
           - Render 100% official lightning arcs (`leizi_skill_02_line`) + lightning strike hits
             (`leizi_skill_02_hit`, `leizi2_talent_02_hit_02`, `common_061_numb_hit_01`).
  - **Ally Disorder Break** (unchanged — High-ASPD **能天使 S3 过载模式** + frontline **银灰**):
      1. Enemy attacks inflict Disorder EP → bold white ⚡ + `#FFEE00` ring builds and breaks (`10s`).
      2. During `10s` break: **40% chance per attack/heal** (`abilityCastStart`, `spellCnt == 0`) to abort
         the full burst cleanly with `AbilityFinishReason.PALSY` (0 bullets fired) + **500 True self-damage**!
"""
from __future__ import annotations

import argparse
import copy
import html
import json
from pathlib import Path
import shutil
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ark-battle" / "src"))

from arkbattle import BattleSession, BattleVideoRecorder  # noqa: E402
from arkbattle.session import to_wine_path  # noqa: E402

KRST_EXPORT_DIR = ROOT / "ark-battle" / "custom_units" / "exports" / "char_krst"
KRST_MANIFEST_PATH = KRST_EXPORT_DIR / "char_krst.manifest.json"
DISORDER_ICON_PATH = ROOT / "ark-battle" / "custom_units" / "assets" / "ep_icons" / "disorder_lightning.png"
BASE_LEVEL_PATH = ROOT / "ark-battle" / "examples" / "custom_patriot_sandbox.json"

OUT_DIR = ROOT / "ark-battle" / "exports" / "video_preview" / "custom_ep_ui"
KF_DIR = OUT_DIR / "keyframes"
TMP_DIR = ROOT / "ark-battle" / "state" / "tmp_qa" / "disorder_ui_demo"

EXTRA_DISORDER_JS = r"""

// ============================================================================
// Complete Bidirectional Disorder Rules — Scheme B
//   - Enemy Break (10s, 6000 Element instant burst):
//       60% on attack (skip AttackType.BUFF) -> cancel original attack,
//       directly strike up to 3 hostile enemies within 2.0 tiles of attacker
//       (attacker + up to 2 nearest other enemies, deterministic (dist, uid) order, NO chain bounce):
//         1. 400% attacker ATK as Element damage (DamageType.ELEMENT, AttackType.BUFF)
//         2. Official BuffDB `weak[limit]` (+20% per stack, max 5 stacks = +100% fragile, 10.0s)
//         3. 250 Disorder EP (naturally triggers real secondary Disorder breaks on neighbors!)
//         4. 100% Official VFX: `leizi_skill_02_line` arcs + `leizi_skill_02_hit` /
//            `leizi2_talent_02_hit_02` / `common_061_numb_hit_01`
//   - Ally Break (10s, unchanged):
//       40% `abilityCastStart` (`spellCnt === 0`) Palsy abort + 500 True self-damage
// ============================================================================
const DISORDER_BACKLASH_RADIUS = 2.0;
const DISORDER_BACKLASH_MAX_TARGETS = 3;
const DISORDER_BACKLASH_ATK_SCALE = 4.0;
const DISORDER_BACKLASH_EP = 250.0;
const DISORDER_WEAK_DURATION = 10.0;
const DISORDER_WEAK_MAX_STACKS = 5;

const demoBuffedEnemies = new Set();
const enemyWeakStacks = new Map();
let maxWeakStacks = 0;
let exuUid = 0;
let svashUid = 0;
let exuInS3 = false;
let inDisorderBacklash = false;
let inBacklashEpInflict = false;

ark.on("characterBorn", (c) => {
  if (c.id === "char_103_angel" && !exuUid) {
    exuUid = c.uid;
    ark.addBuff(c.uid, "demo_exu_cushion", c.uid);
    ark.modifySp(c.uid, c.uid, 12);
    ark.setMetric("exu_uid", exuUid);
  } else if (c.id === "char_172_svrash" && !svashUid) {
    svashUid = c.uid;
    ark.addBuff(c.uid, "demo_svash_cushion", c.uid);
    ark.setMetric("svash_uid", svashUid);
  }
});

ark.on("skillStart", (owner) => {
  if (owner.uid === exuUid) {
    exuInS3 = true;
    ark.incMetric("exu_s3_activations", 1);
  }
});

ark.on("skillEnd", (owner) => {
  if (owner.uid === exuUid) {
    exuInS3 = false;
  }
});

ark.on("enemyBorn", (e) => {
  if (e.side !== ark.SideType.ENEMY || e.isAllyMover || escortUids.has(e.uid) || demoBuffedEnemies.has(e.uid)) return;
  demoBuffedEnemies.add(e.uid);
  if (e.id === "enemy_1506_patrt") {
    ark.addBuff(e.uid, "demo_patriot_balance", e.uid);
  } else if (e.id === "enemy_1090_mdsnpr") {
    ark.addBuff(e.uid, "demo_sniper_tank", e.uid);
  } else if (e.id === "enemy_1091_mdhmmr") {
    ark.addBuff(e.uid, "demo_hammer_tank", e.uid);
  }
});

ark.on("entityFinish", (ent) => {
  if (enemyWeakStacks.has(ent.uid)) {
    enemyWeakStacks.delete(ent.uid);
  }
});

// Clean up per-enemy weak stack tracking once official `weak[limit]` finishes naturally.
ark.on("buffFinish", (buffKey, ownerUid) => {
  if ((buffKey === "weak" || buffKey === "weak[limit]") && enemyWeakStacks.has(ownerUid)) {
    if (!ark.hasBuff(ownerUid, "weak")) {
      enemyWeakStacks.delete(ownerUid);
      ark.incMetric("enemy_disorder_fragile_clears", 1);
    }
  }
});

// Enemy Disorder Break — Scheme B:
// When a broken enemy attacks (depth === 0, skip AttackType.BUFF), 60% chance to cancel
// the original attack and directly discharge lightning onto up to 3 hostile enemies within
// 2.0 tiles (attacker + up to 2 nearest other enemies, NO chain-bouncing).
ark.on("beforeApplyModifier", (ctx) => {
  const mod = ctx.mod;
  if (inDisorderBacklash || ctx.depth !== 0 || mod.isCancelled || !mod.isDamage || mod.value <= 0) return;
  if (mod.attackType === ark.AttackType.BUFF) return;
  const srcUid = mod.sourceUid;
  const tgtUid = ctx.targetUid;
  if (!srcUid || srcUid === tgtUid || escortUids.has(srcUid)) return;
  if (!ark.hasBuff(srcUid, "ep_break_disorder_enemy")) return;

  const src = ark.getEntity(srcUid);
  const tgt = ark.getEntity(tgtUid);
  if (!src || !src.alive || src.side !== ark.SideType.ENEMY || src.isAllyMover) return;
  if (!tgt || tgt.side === ark.SideType.ENEMY) return;

  ark.incMetric("enemy_disorder_atk_rolls", 1);
  if (!ark.dice(0.6)) return;

  mod.cancel(ark.CancelReason.INTERRUPT);

  // Deterministically select attacker + up to 2 nearest other hostile enemies within 2.0 tiles.
  const neighbors = [];
  const allEnemies = ark.listEnemies();
  for (let i = 0; i < allEnemies.length; i++) {
    const e = allEnemies[i];
    if (!e || !e.alive || e.uid === srcUid) continue;
    if (e.side !== ark.SideType.ENEMY || e.isAllyMover || escortUids.has(e.uid)) continue;
    if (e.isTargetFree) continue;
    const d = ark.dist(src.x, src.y, e.x, e.y);
    if (d <= DISORDER_BACKLASH_RADIUS + 1e-6) {
      neighbors.push({ ent: e, dist: d });
    }
  }
  neighbors.sort((a, b) => (a.dist !== b.dist ? a.dist - b.dist : a.ent.uid - b.ent.uid));
  const chosenNeighbors = neighbors.slice(0, DISORDER_BACKLASH_MAX_TARGETS - 1);

  // Process neighbors first while `src` is guaranteed alive for line VFX + source attribution,
  // then strike `src` itself last so total struck targets = [src, ...up to 2 nearest neighbors].
  const strikeTargets = chosenNeighbors.map((n) => n.ent);
  strikeTargets.push(src);

  const strikeElemDmg = src.atk * DISORDER_BACKLASH_ATK_SCALE;
  const hasLineApi = typeof ark.spawnLineEffect === "function";

  let volleyDmgTotal = 0;
  let volleyEpTotal = 0;
  let volleyArcs = 0;
  let volleyMaxArcDist = 0;
  const struckSummary = [];

  inDisorderBacklash = true;
  try {
    for (let i = 0; i < strikeTargets.length; i++) {
      const targetEnt = strikeTargets[i];
      const liveTarget = ark.getEntity(targetEnt.uid);
      if (!liveTarget || !liveTarget.alive) continue;

      // 100% Official Lightning VFX
      if (liveTarget.uid !== srcUid) {
        const arcDist = ark.dist(src.x, src.y, liveTarget.x, liveTarget.y);
        if (arcDist > volleyMaxArcDist) volleyMaxArcDist = arcDist;
        if (hasLineApi) {
          if (ark.spawnLineEffect("leizi_skill_02_line", srcUid, liveTarget.uid, { source: srcUid, duration: 0.45 })) {
            volleyArcs += 1;
            ark.incMetric("enemy_disorder_line_vfx", 1);
          }
        }
        ark.spawnEffect("leizi_skill_02_hit", liveTarget.uid, { source: srcUid });
        ark.spawnEffect("common_061_numb_hit_01", liveTarget.uid, { source: srcUid });
      } else {
        ark.spawnEffect("leizi2_talent_02_hit_02", srcUid, { source: srcUid });
        ark.spawnEffect("leizi_skill_02_hit", srcUid, { source: srcUid });
      }

      // 1. 400% attacker ATK as Element damage (`DamageType.ELEMENT`, `AttackType.BUFF`)
      const dealt = ark.dealRawDamage(
        srcUid,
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

      let appliedStacks = 0;
      let epDealt = 0;
      const postDmg = ark.getEntity(liveTarget.uid);
      if (postDmg && postDmg.alive) {
        // 2. Official `weak[limit]` (+20% per stack, max 5 stacks = +100% fragile, 10s duration)
        const prevStacks = enemyWeakStacks.get(liveTarget.uid) || 0;
        appliedStacks = Math.min(DISORDER_WEAK_MAX_STACKS, prevStacks + 1);
        enemyWeakStacks.set(liveTarget.uid, appliedStacks);
        const weakScale = 1.0 + 0.2 * appliedStacks;
        ark.addBuff(liveTarget.uid, "weak[limit]", srcUid, {
          damage_scale: weakScale,
          "weak[limit]": DISORDER_WEAK_DURATION,
        });
        if (appliedStacks > maxWeakStacks) {
          maxWeakStacks = appliedStacks;
          ark.setMetric("enemy_disorder_max_fragile_stacks", maxWeakStacks);
        }

        // 3. Inflict 250 Disorder EP (naturally triggers real secondary breaks on neighbors!)
        inBacklashEpInflict = true;
        try {
          epDealt = ark.dealCustomElementDamage(srcUid, liveTarget.uid, "disorder", DISORDER_BACKLASH_EP);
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
        self: liveTarget.uid === srcUid,
        dealt: Number(dealt.toFixed(1)),
        weakStacks: appliedStacks,
        epDealt: Number(epDealt.toFixed(1)),
      });
    }
  } finally {
    inDisorderBacklash = false;
  }

  ark.incMetric("enemy_disorder_procs", 1);
  if (struckSummary.length >= 2) {
    ark.incMetric("enemy_disorder_multi_target_procs", 1);
  }
  if (struckSummary.length === 3) {
    ark.incMetric("enemy_disorder_triple_target_procs", 1);
  }
  ark.setMetric("enemy_disorder_last_target_count", struckSummary.length);
  ark.setMetric("enemy_disorder_last_max_arc_dist", volleyMaxArcDist);
  ark.pushEvent({
    ev: "enemy_disorder_backlash",
    attackerUid: srcUid,
    attackerId: src.id,
    attackerAtk: Number(src.atk.toFixed(1)),
    strikeElemDmg: Number(strikeElemDmg.toFixed(1)),
    targetCount: struckSummary.length,
    arcsSpawned: volleyArcs,
    volleyDmgTotal: Number(volleyDmgTotal.toFixed(1)),
    volleyEpTotal: Number(volleyEpTotal.toFixed(1)),
    targets: struckSummary,
    frame: ark.frame(),
  });
});

// Post-settlement: Kristen normal attacks trigger Talent 2 Disorder, and non-cancelled enemy attacks inflict Disorder on allies!
ark.on("afterApplyModifier", (ctx) => {
  if (!ctx.applied || ctx.mod.isCancelled || ctx.depth !== 0 || !ctx.mod.isDamage) return;
  const srcUid = ctx.mod.sourceUid;
  const tgt = ark.getEntity(ctx.targetUid);
  if (!tgt || !tgt.alive) return;

  // (a) Kristen normal attack -> apply astral_fragile if missing and trigger Talent 2 (Disorder!)
  if (heroUid && srcUid === heroUid && tgt.side === ark.SideType.ENEMY && !tgt.isAllyMover) {
    if (!ark.hasBuff(tgt.uid, "astral_fragile")) {
      ark.addBuff(tgt.uid, "astral_fragile", heroUid, null);
      triggerCausalCascade(tgt.uid);
    }
    return;
  }

  // (b) Non-cancelled enemy attack -> inflict Disorder elemental injury on ally operator!
  if (srcUid && !escortUids.has(srcUid) && tgt.side === ark.SideType.ALLY && !tgt.isToken) {
    const src = ark.getEntity(srcUid);
    if (src && src.side === ark.SideType.ENEMY && !src.isAllyMover) {
      const epVal = (tgt.uid === exuUid) ? 360.0 : 320.0;
      const dealt = ark.dealCustomElementDamage(srcUid, tgt.uid, "disorder", epVal);
      if (dealt > 0) {
        ark.incMetric("enemy_disorder_hits_on_ally", 1);
        ark.incMetric("enemy_disorder_ep_total", dealt);
        if (tgt.uid === exuUid) {
          ark.incMetric("exu_disorder_hits", 1);
        }
      }
    }
  }
});

ark.on("elementBreak", (ent, _elemId, elementName) => {
  if (elementName !== "disorder") return;
  const isHostileEnemy = !!(ent && ent.side === ark.SideType.ENEMY && !ent.isAllyMover);
  if (isHostileEnemy) {
    ark.incMetric("enemy_disorder_breaks", 1);
    if (inBacklashEpInflict) {
      ark.incMetric("enemy_disorder_secondary_breaks", 1);
    }
  } else if (ent && ent.side === ark.SideType.ALLY) {
    ark.incMetric("ally_disorder_breaks", 1);
    if (ent.uid === exuUid) {
      ark.incMetric("exu_disorder_breaks", 1);
    }
  }
  ark.pushEvent({
    ev: inBacklashEpInflict && isHostileEnemy ? "enemy_disorder_secondary_break" : "disorder_break",
    targetUid: ent ? ent.uid : 0,
    targetId: ent ? ent.id : "",
    isEnemy: isHostileEnemy,
    secondary: !!(inBacklashEpInflict && isHostileEnemy),
    frame: ark.frame(),
  });
});

// Authentic Ally Disorder Break Palsy interruption (unchanged: 40% cancel + 500 True self-damage)
ark.on("abilityCastStart", (ctx) => {
  if (ctx.isCancelled || ctx.spellCnt !== 0) return;
  if (ctx.ownerSide !== ark.SideType.ALLY || ctx.category !== ark.AbilityCategory.ACTIVE || ctx.ignorePalsyInterrupt) return;
  if (
    ctx.familyGroup !== ark.AbilityFamilyGroup.ATTACK &&
    ctx.familyGroup !== ark.AbilityFamilyGroup.COMBAT &&
    ctx.familyGroup !== ark.AbilityFamilyGroup.SKILL
  ) return;
  if (!ctx.isDamage && !ctx.isHeal && !ctx.isEpDamage && !ctx.isEpHeal) return;
  if (!ark.isInElementBreak(ctx.ownerUid, "disorder")) return;

  ark.incMetric("ally_disorder_palsy_rolls", 1);
  if (ctx.ownerUid === exuUid) {
    ark.incMetric("exu_palsy_rolls", 1);
    if (exuInS3) ark.incMetric("exu_s3_palsy_rolls", 1);
  }
  if (ark.dice(0.4)) {
    ctx.cancel(ark.AbilityFinishReason.PALSY, false);
    const dmg = ark.dealRawDamage(ctx.ownerUid, ctx.ownerUid, ark.DamageType.PURE, 500.0, ark.ApplyWay.NONE, ark.AttackType.BUFF, false);
    ark.spawnEffect("common_061_palsy_overflow_numb_01", ctx.ownerUid, { source: ctx.ownerUid });
    ark.incMetric("ally_disorder_palsy_cancels", 1);
    ark.incMetric("ally_disorder_self_dmg_total", dmg);
    if (ctx.ownerUid === exuUid) {
      ark.incMetric("exu_palsy_cancels", 1);
      ark.incMetric("exu_self_dmg_total", dmg);
      if (exuInS3) ark.incMetric("exu_s3_palsy_cancels", 1);
    }
  } else if (ctx.ownerUid === exuUid) {
    ark.incMetric("exu_palsy_landed", 1);
  }
});
"""


def _abs_krst_wine(rel: str) -> str:
    s = str(rel or "").strip()
    if not s:
        return s
    if len(s) >= 2 and s[1] == ":":
        return s
    p = Path(s)
    if not p.is_absolute():
        p = (KRST_EXPORT_DIR / p).resolve()
    return to_wine_path(p)


def build_demo_manifest() -> dict[str, Any]:
    mf = json.loads(KRST_MANIFEST_PATH.read_text(encoding="utf-8"))

    for sec in ("operators", "tokens", "traps", "enemies"):
        for unit in mf.get(sec) or []:
            if not isinstance(unit, dict):
                continue
            for uf in ("avatar_file", "portrait_file", "icon_file"):
                if unit.get(uf):
                    unit[uf] = _abs_krst_wine(unit[uf])
            for sk in unit.get("skills") or []:
                if isinstance(sk, dict) and sk.get("icon_file"):
                    sk["icon_file"] = _abs_krst_wine(sk["icon_file"])
            es = unit.get("external_spine")
            if isinstance(es, dict):
                if es.get("skeleton_file"):
                    es["skeleton_file"] = _abs_krst_wine(es["skeleton_file"])
                if es.get("atlas_file"):
                    es["atlas_file"] = _abs_krst_wine(es["atlas_file"])
                if isinstance(es.get("textures"), list):
                    es["textures"] = [_abs_krst_wine(t) for t in es["textures"]]

    preload = mf.setdefault("preload", {})
    en_pre = preload.setdefault("enemies", [])
    for eid in ("enemy_1090_mdsnpr", "enemy_1091_mdhmmr"):
        if eid not in en_pre:
            en_pre.append(eid)
    # 100% official ready-made lightning & fragile VFX bundles
    # (`leizi.3cf876.ab`, `leizi2.e45dae.ab`, `common.5176c4.ab`, `buff.39e05f.ab`)
    ef_pre = preload.setdefault("effects", [])
    for ef_k in (
        "leizi_skill_02_line",
        "leizi_attack_02_line",
        "leizi_skill_02_hit",
        "leizi2_talent_02_hit_02",
        "common_061_numb_hit_01",
        "common_061_palsy_overflow_numb_01",
        "buff_weak[limit]",
    ):
        if ef_k not in ef_pre:
            ef_pre.append(ef_k)

    # 1. Declarative custom element `disorder` with bright-yellow `#FFEE00` + bold white ⚡ icon + break buffs
    mf["custom_elements"] = [
        {
            "key": "disorder",
            "char_break_duration": 10.0,
            "enemy_break_duration": 10.0,
            "char_break_buffs": ["ep_break_disorder_char"],
            "enemy_break_buffs": ["ep_break_disorder_enemy"],
            "char_break_damage": 0.0,
            "enemy_break_damage": 6000.0,
            "break_damage_type": 5,
            "healable": True,
            "natural_recovery": True,
            "respect_ep_resistance": True,
            "ui_color": "#FFEE00",
            "ui_break_color": "#FFF666",
            "ui_icon_path": to_wine_path(DISORDER_ICON_PATH.resolve()),
        }
    ]

    # 2. Native break marker buffs + demo balance buffs (脆弱 uses official built-in BuffDB `weak[limit]` directly!)
    mf.setdefault("buffs", []).extend([
        {
            "buff_key": "ep_break_disorder_char",
            "life_time_type": 1,
            "life_time": 10.0,
            "override_type": 2,
        },
        {
            "buff_key": "ep_break_disorder_enemy",
            "life_time_type": 1,
            "life_time": 10.0,
            "override_type": 2,
        },
        {
            "buff_key": "demo_exu_cushion",
            "life_time_type": 2,
            "life_time": 0.0,
            "override_type": 2,
            "attr_modifiers": [
                {"attribute_type": 0, "formula_item": 0, "value": 2400.0},
            ],
        },
        {
            "buff_key": "demo_svash_cushion",
            "life_time_type": 2,
            "life_time": 0.0,
            "override_type": 2,
            "attr_modifiers": [
                {"attribute_type": 0, "formula_item": 0, "value": 4500.0},
            ],
        },
        {
            "buff_key": "demo_hammer_tank",
            "life_time_type": 2,
            "life_time": 0.0,
            "override_type": 2,
            "attr_modifiers": [
                {"attribute_type": 0, "formula_item": 0, "value": 55000.0},
                {"attribute_type": 1, "formula_item": 3, "value": -0.20},
                {"attribute_type": 7, "formula_item": 0, "value": 45.0},
            ],
        },
        {
            "buff_key": "demo_sniper_tank",
            "life_time_type": 2,
            "life_time": 0.0,
            "override_type": 2,
            "attr_modifiers": [
                {"attribute_type": 0, "formula_item": 0, "value": 28000.0},
                {"attribute_type": 1, "formula_item": 3, "value": -0.55},
                {"attribute_type": 7, "formula_item": 0, "value": 35.0},
            ],
        },
        {
            "buff_key": "demo_patriot_balance",
            "life_time_type": 2,
            "life_time": 0.0,
            "override_type": 2,
            "attr_modifiers": [
                {"attribute_type": 0, "formula_item": 0, "value": 55000.0},
                {"attribute_type": 1, "formula_item": 3, "value": -0.50},
                {"attribute_type": 7, "formula_item": 0, "value": 35.0},
            ],
        },
    ])

    # 3. Patch Kristen's Talent 2 in demo copy to inflict Disorder (`disorder`, 300 EP) instead of SANITY
    #    (300 EP x 3 = 900 leaves neighbors primed so Scheme B's 250 Disorder backlash reliably triggers secondary breaks!)
    src = str(mf["scripts"][0]["source"])
    old_call = "ark.dealElementDamage(heroUid, targetUid, ark.ElementType.SANITY, 120.0);"
    new_call = 'ark.dealCustomElementDamage(heroUid, targetUid, "disorder", 300.0);'
    assert old_call in src, "Expected Talent 2 SANITY call in char_krst.js"
    src = src.replace(old_call, new_call, 1) + EXTRA_DISORDER_JS
    mf["scripts"][0]["source"] = src

    return mf


def build_demo_level() -> dict[str, Any]:
    lvl = copy.deepcopy(json.loads(BASE_LEVEL_PATH.read_text(encoding="utf-8")))

    refs = lvl.setdefault("enemyDbRefs", [])
    for eid in ("enemy_1090_mdsnpr", "enemy_1091_mdhmmr"):
        if not any(r.get("id") == eid for r in refs):
            refs.append({
                "useDb": True,
                "id": eid,
                "level": 0,
                "overwrittenData": None,
            })

    def _spawn(key: str, count: int, pre: float, interval: float, route: int) -> dict[str, Any]:
        return {
            "actionType": 0,
            "managedByScheduler": True,
            "key": key,
            "count": count,
            "preDelay": pre,
            "interval": interval,
            "routeIndex": route,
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

    lvl["waves"] = [
        {
            "preDelay": 0.0,
            "postDelay": 0.0,
            "maxTimeWaitingForNextWave": -1.0,
            "fragments": [
                {
                    "preDelay": 0.0,
                    "actions": [
                        # 3 Big Hammer Colossi (`enemy_1091_mdhmmr`) clustered along middle lane within 2 tiles!
                        _spawn("enemy_1091_mdhmmr", 3, 0.4, 1.8, 3),
                        # 2 Ranged Snipers (`enemy_1090_mdsnpr`) on top lane -> trigger Exusiai S3 Ally Break!
                        _spawn("enemy_1090_mdsnpr", 2, 0.6, 2.2, 1),
                        # Patriot (`enemy_1506_patrt`) marching right behind the Hammers into the 2-tile cluster!
                        _spawn("enemy_1506_patrt", 1, 3.8, 1.0, 3),
                    ],
                }
            ],
            "advancedWaveTag": None,
        }
    ]
    return lvl


def _save_kf(rec: BattleVideoRecorder, name: str, caption: str) -> dict[str, Any]:
    path = KF_DIR / f"{name}.png"
    idx = rec.capture(save_png=path, caption=caption)
    return {
        "file": f"keyframes/{path.name}",
        "caption": caption,
        "time_sec": round(idx / rec.fps, 1),
    }


def _find_unit_ep(snap: dict[str, Any], entity_id: str) -> list[dict[str, Any]]:
    ents = (snap.get("ep_system") or {}).get("entities") or {}
    out: list[dict[str, Any]] = []
    for uid, st in ents.items():
        if st.get("id") == entity_id:
            bar = (st.get("custom_bars") or {}).get("disorder")
            if bar:
                out.append({"uid": uid, **bar})
    return out


def _write_showcase_html(keyframes: list[dict[str, Any]], stats: dict[str, Any]) -> None:
    cards = []
    for kf in keyframes:
        cards.append(
            f"""
            <figure class="kf-card">
              <a href="{html.escape(kf['file'])}" target="_blank" rel="noopener">
                <img src="{html.escape(kf['file'])}" alt="{html.escape(kf['caption'])}" loading="lazy" />
              </a>
              <figcaption>
                <span class="ts">t = {kf['time_sec']}s</span>
                <span>{html.escape(kf['caption'])}</span>
              </figcaption>
            </figure>
            """
        )

    cmp_blocks = []
    if (OUT_DIR / "compare_6_elements_buildup.png").is_file():
        cmp_blocks.append("""
    <figure class="kf-card">
      <a href="compare_6_elements_buildup.png" target="_blank" rel="noopener">
        <img src="compare_6_elements_buildup.png" alt="我方6元素同屏累积态对比" />
      </a>
      <figcaption><span class="ts">我方累积</span><span>原版 5 元素 vs 紊乱 ⚡（粗体纯白闪电 + #FFEE00 亮黄受击脉冲光环）</span></figcaption>
    </figure>
    <figure class="kf-card">
      <a href="compare_6_elements_break.png" target="_blank" rel="noopener">
        <img src="compare_6_elements_break.png" alt="我方6元素同屏爆发态对比" />
      </a>
      <figcaption><span class="ts">我方爆发</span><span>我方爆发后回充圆环与居中 ⚡ 图标对比原版 5 元素</span></figcaption>
    </figure>""")
    if (OUT_DIR / "compare_6_enemy_buildup.png").is_file():
        cmp_blocks.append("""
    <figure class="kf-card">
      <a href="compare_6_enemy_buildup.png" target="_blank" rel="noopener">
        <img src="compare_6_enemy_buildup.png" alt="敌方6元素同屏累积态对比" />
      </a>
      <figcaption><span class="ts">敌方累积</span><span>6 名敌人同排对照：左→右 神经/侵蚀/灼燃/凋亡/元素5 vs 紊乱亮黄圆环（像素级一致）</span></figcaption>
    </figure>
    <figure class="kf-card">
      <a href="compare_6_enemy_break.png" target="_blank" rel="noopener">
        <img src="compare_6_enemy_break.png" alt="敌方6元素同屏爆发态对比" />
      </a>
      <figcaption><span class="ts">敌方爆发</span><span>敌方爆发态圆环 + 扩散环对比原版 5 元素</span></figcaption>
    </figure>""")

    cmp_section = ""
    if cmp_blocks:
        cmp_section = f"""
  <h2>敌我双侧同屏实机对比：原版 5 种元素损伤 vs 紊乱损伤 ⚡（#FFEE00）</h2>
  <section class="cmp-grid">
    {''.join(cmp_blocks)}
  </section>
"""

    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>紊乱损伤 ⚡ 方案 B 完整双向实测（周围2格3目标400%元素雷击+250二次紊乱+脆弱）</title>
<style>
  :root {{
    color-scheme: dark;
    --bg: #0b0f17;
    --panel: #121926;
    --border: #243047;
    --accent: #ffee00;
    --accent-soft: rgba(255, 238, 0, 0.14);
    --text: #e8eef7;
    --muted: #93a3b8;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: radial-gradient(circle at top right, #1b1f2e 0%, var(--bg) 55%);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    line-height: 1.55;
  }}
  .wrap {{ max-width: 1240px; margin: 0 auto; padding: 28px 20px 56px; }}
  header {{
    border-bottom: 1px solid var(--border);
    padding-bottom: 18px;
    margin-bottom: 24px;
  }}
  h1 {{ margin: 8px 0 0; font-size: 25px; letter-spacing: 0.3px; }}
  .badge {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 5px 12px;
    border-radius: 999px;
    background: var(--accent-soft);
    border: 1px solid rgba(255, 238, 0, 0.5);
    color: var(--accent);
    font-size: 13px;
    font-weight: 600;
  }}
  .subtitle {{ color: var(--muted); margin: 8px 0 0; font-size: 14px; }}
  .player-box {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 16px;
    box-shadow: 0 18px 40px rgba(0, 0, 0, 0.42);
  }}
  video {{
    width: 100%;
    border-radius: 10px;
    background: #000;
    display: block;
  }}
  .metrics {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
    gap: 12px;
    margin-top: 18px;
  }}
  .metric {{
    background: #0e1420;
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px 14px;
  }}
  .metric .k {{ font-size: 12px; color: var(--muted); }}
  .metric .v {{ font-size: 19px; font-weight: 700; color: var(--accent); margin-top: 3px; }}
  h2 {{ margin: 32px 0 12px; font-size: 18px; }}
  .cmp-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(460px, 1fr));
    gap: 16px;
  }}
  .kf-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(350px, 1fr));
    gap: 16px;
  }}
  .kf-card {{
    margin: 0;
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow: hidden;
  }}
  .kf-card img {{
    width: 100%;
    display: block;
    object-fit: cover;
  }}
  .kf-card figcaption {{
    padding: 10px 12px;
    font-size: 13px;
    color: var(--text);
    display: flex;
    align-items: center;
    gap: 10px;
  }}
  .ts {{
    flex: none;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 12px;
    padding: 2px 7px;
    border-radius: 6px;
    background: var(--accent-soft);
    color: var(--accent);
  }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="badge">⚡ CustomEpSystem 方案 B 完整双向实测 · 官方雷电电弧 VFX × 3重锤/2狙击/爱国者 × 能天使S3/银灰/克里斯滕</div>
    <h1>紊乱损伤 ⚡ 方案 B：敌方 2 格 3 目标 400% 元素雷击反噬 + 250 二次紊乱与官方脆弱</h1>
    <p class="subtitle">
      敌方方案 B：爆发瞬间 <b>6000 元素伤害</b>（10s 爆发期），攻击时 <b>60% 概率取消本次攻击</b>，直接对自身周围 <b>2.0 格内至多 3 名敌方单位（含自身，无弹跳）</b>降下官方雷电电弧（<code>leizi_skill_02_line</code> + <code>leizi_skill_02_hit</code> / <code>leizi2_talent_02_hit_02</code>）：各造成 <b>攻击者 400% 攻击力的元素伤害</b>、叠加官方 <code>weak[limit]</code> <b>+20% 脆弱（上限 5 层 = +100%，10s）</b>并施加 <b>250 点紊乱损伤</b>（可自然触发邻近敌人二次爆发！）。<br/>
      我方效果保持不变：高攻速「能天使 · S3 过载模式」+ 前排「银灰」爆发后 10s 内每次出手 <b>40% 概率整轮麻痹打断 + 500 真实自伤</b>。
    </p>
  </header>

  <section class="player-box">
    <video controls playsinline preload="metadata" poster="{html.escape(keyframes[0]['file']) if keyframes else ''}">
      <source src="disorder_ui_demo.mp4" type="video/mp4" />
    </video>
    <div class="metrics">
      <div class="metric"><div class="k">敌方 60% 雷击反噬触发</div><div class="v">{stats['enemy_disorder_procs']} / {stats['enemy_disorder_atk_rolls']} 次</div></div>
      <div class="metric"><div class="k">多目标 / 满3目标雷击</div><div class="v">{stats['enemy_disorder_multi_target_procs']} 次（满3目标 {stats['enemy_disorder_triple_target_procs']} 次）</div></div>
      <div class="metric"><div class="k">400% ATK 元素雷击总伤</div><div class="v">-{stats['enemy_disorder_elem_total']:,} HP</div></div>
      <div class="metric"><div class="k">官方 weak[limit] 最高脆弱</div><div class="v">+{stats['enemy_disorder_max_fragile_stacks'] * 20}% ({stats['enemy_disorder_max_fragile_stacks']}层)</div></div>
      <div class="metric"><div class="k">反噬施加紊乱 / 二次爆发</div><div class="v">{stats['enemy_disorder_backlash_ep_total']:,} EP / {stats['enemy_disorder_secondary_breaks']} 次二次爆发</div></div>
      <div class="metric"><div class="k">官方雷电电弧 VFX 生成</div><div class="v">{stats['enemy_disorder_line_vfx']} 道电弧</div></div>
      <div class="metric"><div class="k">敌方总紊乱爆发 (6000爆伤)</div><div class="v">{stats['enemy_disorder_breaks']} 次</div></div>
      <div class="metric"><div class="k">能天使过载麻痹打断</div><div class="v">{stats['exu_palsy_cancels']} / {stats['exu_palsy_rolls']} 轮</div></div>
    </div>
  </section>
  {cmp_section}
  <h2>实机关键帧（官方雷电电弧 3 目标 400% 雷击 / 二次爆发连锁 / 能天使过载打断，点击放大）</h2>
  <section class="kf-grid">
    {''.join(cards)}
  </section>
</div>
</body>
</html>
"""
    (OUT_DIR / "index.html").write_text(doc, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Record Scheme B Disorder showcase video or run headless smoke test.")
    parser.add_argument("--smoke", action="store_true", help="Run fast headless smoke verification without recording MP4/HTML.")
    parser.add_argument("--worker-slot", default="w1", help="Worker slot name (default: w1).")
    args = parser.parse_args()

    assert KRST_MANIFEST_PATH.is_file(), f"Missing {KRST_MANIFEST_PATH}"
    assert DISORDER_ICON_PATH.is_file(), f"Missing {DISORDER_ICON_PATH}"
    assert BASE_LEVEL_PATH.is_file(), f"Missing {BASE_LEVEL_PATH}"

    if not args.smoke:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        if KF_DIR.exists():
            shutil.rmtree(KF_DIR)
        KF_DIR.mkdir(parents=True, exist_ok=True)
    if TMP_DIR.exists():
        shutil.rmtree(TMP_DIR)
    TMP_DIR.mkdir(parents=True, exist_ok=True)

    manifest_path = TMP_DIR / "char_krst_disorder.manifest.json"
    level_path = TMP_DIR / "disorder_demo_level.json"
    manifest_path.write_text(json.dumps(build_demo_manifest(), ensure_ascii=False, indent=2), encoding="utf-8")
    level_path.write_text(json.dumps(build_demo_level(), ensure_ascii=False, indent=2), encoding="utf-8")

    mp4_path = OUT_DIR / "disorder_ui_demo.mp4"
    keyframes: list[dict[str, Any]] = []

    try:
        if args.smoke:
            with BattleSession.start(
                stage="disorder_ui_demo_smoke",
                custom_level=level_path,
                custom_manifest_path=manifest_path,
                operators=["银灰", "闪灵", "能天使"],
                seed=20261229,
                headless=True,
                pause_on_start=True,
                skip_avg=True,
                trace=False,
                worker_slot=args.worker_slot,
                timeout=180.0,
            ) as s:
                s.step_to(10, mode="fast", include_trace=False)
                s.set_cost(99)
                s.deploy("银灰", 3, 6, "right", commit=True)
                s.step_to(20, mode="fast", include_trace=False)
                s.set_cost(99)
                s.deploy("闪灵", 2, 6, "up", commit=True)
                s.step_to(30, mode="fast", include_trace=False)
                s.set_cost(99)
                s.deploy("char_krst", 4, 5, "right", commit=True)
                s.step_to(40, mode="fast", include_trace=False)
                s.set_cost(99)
                s.deploy("trap_custom_astral_beacon", 3, 8, "right", commit=True)
                s.step_to(50, mode="fast", include_trace=False)
                s.set_cost(99)
                s.deploy("能天使", 4, 6, "right", commit=True)
                s.step_to(280, mode="fast", include_trace=False)
                try:
                    s.skill("char_krst", commit=True)
                except Exception:
                    pass
                s.step_to(900, mode="fast", include_trace=False)
                final_snap = s.custom_snapshot()
                final_m = (final_snap.get("script") or {}).get("metrics") or {}
                final_ep = final_snap.get("ep_system") or {}
                final_ev = (final_snap.get("script") or {}).get("events") or []
                backlash_evs = [e for e in final_ev if e.get("ev") in ("enemy_disorder_backlash", "enemy_disorder_secondary_break")]
                print(json.dumps({
                    "errors": final_snap.get("errors"),
                    "ep_errors": final_ep.get("errors"),
                    "script_errors": (final_snap.get("script") or {}).get("errors"),
                    "load_report": final_snap.get("load_report"),
                    "metrics": final_m,
                    "sample_backlash_events": backlash_evs[:8],
                }, ensure_ascii=False, indent=2), flush=True)
                assert final_snap.get("errors") == [], f"Runtime errors: {final_snap.get('errors')}"
                assert final_ep.get("errors") == [], f"EP errors: {final_ep.get('errors')}"
                assert (final_snap.get("script") or {}).get("errors") == [], f"Script errors: {final_snap['script']['errors']}"
                assert int(final_m.get("exu_disorder_breaks", 0)) >= 1, "Expected Exusiai Disorder break"
                assert int(final_m.get("exu_palsy_cancels", 0)) >= 1, "Expected >= 1 Exusiai Palsy cancel"
                assert int(final_m.get("enemy_disorder_breaks", 0)) >= 1, "Expected >= 1 enemy Disorder break"
                assert int(final_m.get("enemy_disorder_procs", 0)) >= 1, "Expected >= 1 enemy Scheme B backlash proc"
                assert int(final_m.get("enemy_disorder_multi_target_procs", 0)) >= 1, "Expected >= 1 multi-target backlash proc"
                assert float(final_m.get("enemy_disorder_elem_total", 0)) > 0.0, "Expected > 0 400% ATK Element dmg"
                assert float(final_m.get("enemy_disorder_backlash_ep_total", 0)) > 0.0, "Expected > 0 250 Disorder EP backlash"
                assert int(final_m.get("enemy_disorder_line_vfx", 0)) >= 1, "Expected >= 1 official leizi_skill_02_line arc VFX"
                return 0

        with BattleSession.start(
            stage="disorder_ui_demo",
            custom_level=level_path,
            custom_manifest_path=manifest_path,
            operators=["银灰", "闪灵", "能天使"],
            seed=20261229,
            headless=False,
            renderer="gl",
            lp_threads=12,
            pause_on_start=True,
            skip_avg=True,
            trace=False,
            worker_slot=args.worker_slot,
            timeout=180.0,
        ) as s:
            with BattleVideoRecorder(s, mp4_path, fps=15, step_sz=2, step_mode="realtime") as rec:
                rec.step(10)
                # Deploy SilverAsh frontline blocker, Shining healer, Kristen S1, Beacon at (3,8), and Exusiai S3 LAST!
                s.set_cost(99)
                s.deploy("银灰", 3, 6, "right", commit=True)
                rec.step(10)
                s.set_cost(99)
                s.deploy("闪灵", 2, 6, "up", commit=True)
                rec.step(10)
                s.set_cost(99)
                s.deploy("char_krst", 4, 5, "right", commit=True)
                rec.step(10)
                s.set_cost(99)
                s.deploy("trap_custom_astral_beacon", 3, 8, "right", commit=True)
                rec.step(10)
                s.set_cost(99)
                s.deploy("能天使", 4, 6, "right", commit=True)
                rec.step(14)

                got_exu_buildup = False
                got_exu_break = False
                got_enemy_break = False
                got_enemy_backlash = False
                got_secondary_or_patriot = False
                s1_cast = False
                prev_procs = 0
                prev_multi_procs = 0
                prev_line_vfx = 0
                prev_sec_breaks = 0

                chunk = 0
                while rec.captured_frames < 560:
                    chunk += 1
                    # Fine 2-frame (0.067s) stepping while catching lightning arc & secondary break peak frames!
                    if got_enemy_break and (not got_enemy_backlash or not got_secondary_or_patriot):
                        step_frames = 2
                    else:
                        step_frames = 14
                    rec.step(step_frames)
                    snap = s.custom_snapshot()
                    ep_sys = snap.get("ep_system") or {}
                    ents = ep_sys.get("entities") or {}
                    m = (snap.get("script") or {}).get("metrics") or {}

                    if not s1_cast and rec.captured_frames >= 130:
                        try:
                            s.skill("char_krst", commit=True)
                            s1_cast = True
                            print(f"[demo] Activated Kristen S1 at chunk={chunk}, rec_frames={rec.captured_frames}", flush=True)
                        except Exception:
                            pass

                    exu_bars = _find_unit_ep(snap, "char_103_angel")
                    enemy_bars = [
                        (st.get("id"), (st.get("custom_bars") or {}).get("disorder"))
                        for st in ents.values()
                        if str(st.get("id", "")).startswith("enemy_")
                        and st.get("id") != "enemy_custom_astral_mecha"
                        and (st.get("custom_bars") or {}).get("disorder")
                    ]

                    if not got_exu_buildup and exu_bars:
                        eb = exu_bars[0]
                        if not eb["in_recovery"] and 0.10 * eb["max_ep"] <= eb["remaining"] <= 0.78 * eb["max_ep"]:
                            rec.step(4)
                            keyframes.append(_save_kf(rec, "01_exu_buildup", "远程狙击手压制能天使：S3 过载期间亮黄 ⚡ 紊乱圆环累积中"))
                            got_exu_buildup = True

                    if not got_exu_break and exu_bars:
                        eb = exu_bars[0]
                        if eb["in_recovery"] and eb["elapsed"] <= 2.5:
                            rec.step(4)
                            keyframes.append(_save_kf(rec, "02_exu_s3_break", "能天使过载模式紊乱爆发（40% 五连射麻痹整轮打断 + 500 真实自伤 + 电流特效）"))
                            got_exu_break = True

                    if not got_enemy_break:
                        for eid, bar in enemy_bars:
                            if bar["in_recovery"] and bar["elapsed"] <= 2.5:
                                rec.step(2)
                                keyframes.append(_save_kf(rec, "03_enemy_hammer_break", f"克里斯滕天赋触发敌方 ({eid}) 紊乱爆发（6000 元素伤害 + 亮黄圆环）"))
                                got_enemy_break = True
                                break

                    cur_procs = int(m.get("enemy_disorder_procs", 0))
                    cur_multi = int(m.get("enemy_disorder_multi_target_procs", 0))
                    cur_lines = int(m.get("enemy_disorder_line_vfx", 0))
                    cur_sec = int(m.get("enemy_disorder_secondary_breaks", 0))
                    cur_arc_dist = float(m.get("enemy_disorder_last_max_arc_dist", 0.0))
                    if got_enemy_break and not got_enemy_backlash and cur_multi > prev_multi_procs and cur_lines > prev_line_vfx:
                        if cur_arc_dist >= 0.65 or rec.captured_frames >= 370:
                            stacks = int(m.get("enemy_disorder_max_fragile_stacks", 0))
                            tcnt = int(m.get("enemy_disorder_last_target_count", 1))
                            # Advance 1 video frame (+0.067s) into the peak luminosity of leizi_skill_02_line / leizi_skill_02_hit!
                            rec.step(2)
                            keyframes.append(_save_kf(
                                rec,
                                "04_enemy_lightning_backlash",
                                f"方案 B 60% 雷击反噬：官方电弧与天雷直击周围 2 格 {tcnt} 名敌方（400% ATK 元素伤 + 250 紊乱 + 脆弱 +{stacks*20}%）",
                            ))
                            got_enemy_backlash = True
                    elif got_enemy_backlash and not got_secondary_or_patriot:
                        if cur_sec > prev_sec_breaks:
                            stacks = int(m.get("enemy_disorder_max_fragile_stacks", 0))
                            tcnt = int(m.get("enemy_disorder_last_target_count", 1))
                            rec.step(2)
                            keyframes.append(_save_kf(
                                rec,
                                "05_secondary_break_combo",
                                f"250 紊乱反噬引爆邻近敌人二次爆发（6000 元素爆伤 + 官方雷电电弧直击 {tcnt} 目标 + 脆弱 +{stacks*20}%）",
                            ))
                            got_secondary_or_patriot = True
                        elif cur_multi > prev_multi_procs and cur_lines > prev_line_vfx and (cur_arc_dist >= 0.85 or rec.captured_frames >= 430):
                            stacks = int(m.get("enemy_disorder_max_fragile_stacks", 0))
                            tcnt = int(m.get("enemy_disorder_last_target_count", 1))
                            rec.step(2)
                            keyframes.append(_save_kf(
                                rec,
                                "05_secondary_break_combo",
                                f"跨线官方雷电电弧爆发（直击 {tcnt} 目标 400% 元素伤 + 脆弱 +{stacks*20}% + 双星环绕同屏）",
                            ))
                            got_secondary_or_patriot = True
                    prev_procs = cur_procs
                    prev_multi_procs = cur_multi
                    prev_line_vfx = cur_lines
                    prev_sec_breaks = cur_sec

                    if got_exu_buildup and got_exu_break and got_enemy_break and got_enemy_backlash and got_secondary_or_patriot and rec.captured_frames >= 400:
                        rec.step(50)
                        keyframes.append(_save_kf(rec, "06_recovery_tail", "10s 紊乱爆发尾段：多目标脆弱叠加与亮黄 ⚡ 圆环持续结算"))
                        break

                final_snap = s.custom_snapshot()
                final_m = (final_snap.get("script") or {}).get("metrics") or {}
                final_ep = final_snap.get("ep_system") or {}
                video_frames = rec.captured_frames
                duration_sec = round(video_frames / rec.fps, 1)

                print(json.dumps({
                    "errors": final_snap.get("errors"),
                    "ep_errors": final_ep.get("errors"),
                    "script_errors": (final_snap.get("script") or {}).get("errors"),
                    "total_custom_breaks": final_ep.get("total_custom_breaks"),
                    "metrics": final_m,
                    "keyframes": keyframes,
                    "video_frames": video_frames,
                    "duration_sec": duration_sec,
                }, ensure_ascii=False, indent=2), flush=True)

                assert final_snap.get("errors") == [], f"Runtime errors: {final_snap.get('errors')}"
                assert final_ep.get("errors") == [], f"EP errors: {final_ep.get('errors')}"
                assert (final_snap.get("script") or {}).get("errors") == [], f"Script errors: {final_snap['script']['errors']}"
                assert int(final_m.get("exu_disorder_breaks", 0)) >= 1, "Expected Exusiai Disorder break"
                assert int(final_m.get("exu_palsy_cancels", 0)) >= 1, "Expected >= 1 Exusiai Palsy cancel"
                assert int(final_m.get("enemy_disorder_breaks", 0)) >= 1, "Expected >= 1 enemy Disorder break"
                assert int(final_m.get("enemy_disorder_procs", 0)) >= 1, "Expected >= 1 enemy Scheme B backlash proc"
                assert int(final_m.get("enemy_disorder_multi_target_procs", 0)) >= 1, "Expected >= 1 multi-target backlash proc"
                assert float(final_m.get("enemy_disorder_elem_total", 0)) > 0.0, "Expected > 0 400% ATK Element dmg"
                assert float(final_m.get("enemy_disorder_backlash_ep_total", 0)) > 0.0, "Expected > 0 250 Disorder EP backlash"
                assert int(final_m.get("enemy_disorder_line_vfx", 0)) >= 1, "Expected >= 1 official leizi_skill_02_line arc VFX"

                stats = {
                    "enemy_disorder_procs": int(final_m.get("enemy_disorder_procs", 0)),
                    "enemy_disorder_atk_rolls": int(final_m.get("enemy_disorder_atk_rolls", 0)),
                    "enemy_disorder_multi_target_procs": int(final_m.get("enemy_disorder_multi_target_procs", 0)),
                    "enemy_disorder_triple_target_procs": int(final_m.get("enemy_disorder_triple_target_procs", 0)),
                    "enemy_disorder_elem_total": int(round(float(final_m.get("enemy_disorder_elem_total", 0)))),
                    "enemy_disorder_max_fragile_stacks": int(final_m.get("enemy_disorder_max_fragile_stacks", 0)),
                    "enemy_disorder_backlash_ep_total": int(round(float(final_m.get("enemy_disorder_backlash_ep_total", 0)))),
                    "enemy_disorder_secondary_breaks": int(final_m.get("enemy_disorder_secondary_breaks", 0)),
                    "enemy_disorder_line_vfx": int(final_m.get("enemy_disorder_line_vfx", 0)),
                    "exu_palsy_cancels": int(final_m.get("exu_palsy_cancels", 0)),
                    "exu_palsy_rolls": int(final_m.get("exu_palsy_rolls", 0)),
                    "ally_disorder_breaks": int(final_m.get("ally_disorder_breaks", 0)),
                    "enemy_disorder_breaks": int(final_m.get("enemy_disorder_breaks", 0)),
                    "duration_sec": duration_sec,
                    "video_frames": video_frames,
                }
                _write_showcase_html(keyframes, stats)
    finally:
        if TMP_DIR.exists():
            shutil.rmtree(TMP_DIR, ignore_errors=True)

    print(f"\n[DONE] Video saved to {mp4_path} ({mp4_path.stat().st_size:,} bytes)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
