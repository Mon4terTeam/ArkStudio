"""Static & Blueprint Verification Gate for Gold-Standard Best-Practice Custom Units.

Checks in ~2 seconds (no Wine launch required):
  1. All reference custom operators + multi-phase bosses compile with 0 errors and 0 warnings
     (including `tsc --strict` + TS AST extraction + zero `tick` polling lint).
  2. Every unit passes `apps/operator-blueprint/compiler/arkbp.py verify <id>` (100% DAG accounting).
  3. Negative lint check: confirms `ark.on("tick", ...)` emits the expected QuickJS-NG warnings.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ARK_BATTLE = ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE / "src"))

from arkbattle.custom_ops.compiler import validate_and_compile_unit
from arkbattle.custom_ops.enemy_compiler import validate_and_compile_enemy
from arkbattle.custom_ops.enemy_store import load_enemy_spec
from arkbattle.custom_ops.script_ast import (
    extract_script_ast,
    lint_custom_element_issues,
    lint_quickjs_warnings,
)
from arkbattle.custom_ops.store import load_unit_spec

GOLD_OPERATORS = [
    "char_custom_test1",              # Ground pure-native 2-skill Defender + QuickJS-NG showcase
    "char_custom_ember_cantor",       # High-ground pure-native 3-skill Ritualist: CastSkill AOEDamage S1 + ToggleSkill S2 + CastSkillWithSuspendable native auras S3
    "char_krst",                      # Complex zero-tick QuickJS-NG showcase: overlay/escort/orbit+rebound/cascade + trap/overrideAttr/prism
]
GOLD_ENEMIES = [
    "enemy_custom_cinder_crown",      # Native BuffData/ActionNodes + zero-tick QuickJS-NG 3-phase boss (rebirth, dual-zone calamity, native flight & summon)
    "enemy_custom_arsenal_arbiter",   # Native timers + official BuffDB stun + zero-tick QuickJS-NG 2-phase boss (projectile hijack/volley + P2 card call)
]
ARKBP = ROOT / "apps/operator-blueprint/compiler/arkbp.py"


def main() -> int:
    for uid in GOLD_OPERATORS:
        res = validate_and_compile_unit(load_unit_spec(uid))
        if not res["ok"] or res["errors"] or res["warnings"]:
            print(f"[FAIL] {uid}: errors={res['errors']} warnings={res['warnings']}")
            return 1
        ver = subprocess.run(["python3", str(ARKBP), "verify", uid], capture_output=True, text=True)
        if ver.returncode != 0:
            print(f"[FAIL] arkbp verify {uid}:\n{ver.stdout}\n{ver.stderr}")
            return 1
        print(f"[PASS] {uid} (0 errors, 0 warnings, arkbp verify OK)")

    for eid in GOLD_ENEMIES:
        res = validate_and_compile_enemy(load_enemy_spec(eid))
        if not res["ok"] or res["errors"] or res["warnings"]:
            print(f"[FAIL] {eid}: errors={res['errors']} warnings={res['warnings']}")
            return 1
        ver = subprocess.run(["python3", str(ARKBP), "verify", eid], capture_output=True, text=True)
        if ver.returncode != 0:
            print(f"[FAIL] arkbp verify {eid}:\n{ver.stdout}\n{ver.stderr}")
            return 1
        print(f"[PASS] {eid} (0 errors, 0 warnings, arkbp verify OK)")

    # Negative check 1: Generic QuickJS-NG framework linter (30Hz tick anti-patterns)
    bad_js = (
        'ark.on("tick", () => {\n'
        '  for (const e of ark.listEnemies()) ark.dealRawDamage(1, e.uid, ark.DamageType.PURE, 50);\n'
        '});\n'
    )
    w = lint_quickjs_warnings(extract_script_ast(bad_js), bad_js)
    if len(w) != 3:
        print(f"[FAIL] Expected 3 QuickJS tick lint warnings (tick + combat + polling), got {len(w)}: {w}")
        return 1
    print("[PASS] QuickJS-NG tick linter (3/3 warnings fired)")

    # Negative + Positive check 2: Pure Custom Element framework linter (ONLY elemental-system invariants)
    bad_el_js = (
        'ark.on("elementBreak", (t) => {\n'
        '  ark.addBuff(t.uid, "fragile_tmp", t.uid);\n'
        '});\n'
    )
    ce_errs, ce_warns = lint_custom_element_issues(
        [
            {"key": "FIRE", "char_break_duration": 10.0, "enemy_break_duration": 10.0},
            {"key": "my_el", "char_break_duration": 10.0, "enemy_break_duration": 10.0, "enemy_break_buffs": ["missing_buff"]},
        ],
        set(),
        extract_script_ast(bad_el_js),
        bad_el_js,
    )
    if len(ce_errs) != 1 or len(ce_warns) != 2:
        print(f"[FAIL] Custom element framework linter mismatch: errs={ce_errs} warns={ce_warns}")
        return 1

    good_el_js = (
        'ark.on("elementBreak", (t, _id, name) => {\n'
        '  if (name === "disorder") ark.addBuff(t.uid, "ep_break_disorder_fragile", t.uid);\n'
        '});\n'
        'ark.on("elementBreakEnd", (t, _id, name) => {\n'
        '  if (name === "disorder") ark.removeBuff(t.uid, "ep_break_disorder_fragile");\n'
        '});\n'
    )
    good_errs, good_warns = lint_custom_element_issues(
        [{
            "key": "disorder",
            "char_break_duration": 10.0,
            "enemy_break_duration": 10.0,
            "char_break_damage": 0.0,
            "enemy_break_damage": 6000.0,
            "char_break_buffs": ["ep_break_disorder_char"],
            "enemy_break_buffs": ["ep_break_disorder_enemy"],
        }],
        {"ep_break_disorder_char", "ep_break_disorder_enemy", "ep_break_disorder_fragile"},
        extract_script_ast(good_el_js),
        good_el_js,
    )
    if good_errs or good_warns:
        print(f"[FAIL] Clean custom element triggered false positives: errs={good_errs} warns={good_warns}")
        return 1
    print(f"[PASS] Custom element framework linter ({len(ce_errs)} error + {len(ce_warns)} warnings caught, 0 false positives)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
