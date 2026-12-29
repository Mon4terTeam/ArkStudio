"""Python wrapper for TypeScript Compiler API AST extraction & strict type-checking of QuickJS-NG scripts."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any

THIS_DIR = Path(__file__).resolve().parent
ARK_BATTLE_ROOT = THIS_DIR.parents[2]
REPO_ROOT = ARK_BATTLE_ROOT.parent
EXTRACTOR_MJS = THIS_DIR / "ts_ast_extract.mjs"
ARK_ENGINE_DTS = ARK_BATTLE_ROOT / "native" / "ark-engine.d.ts"
TS_CHECK_DIR = ARK_BATTLE_ROOT / ".state" / "ts_check"
TSC_CANDIDATES = [
    REPO_ROOT / "apps" / "operator-blueprint" / "node_modules" / ".bin" / "tsc",
    REPO_ROOT / "node_modules" / ".bin" / "tsc",
]

_REF_DTS_RE = re.compile(r'^\s*///\s*<reference\s+path=["\'][^"\']*ark-engine\.d\.ts["\']\s*/>\s*$', re.MULTILINE)
_TSC_DIAG_RE = re.compile(r"^(?P<file>.+?)\((?P<line>\d+),(?P<col>\d+)\):\s+(?P<severity>error|warning)\s+(?P<code>TS\d+):\s+(?P<message>.+)$")
_ARK_CALL_RE = re.compile(r"\bark\.([A-Za-z_][A-Za-z0-9_]*)\s*\(")

_TICK_COMBAT_LIFECYCLE_APIS = frozenset({
    "dealDamage",
    "dealRawDamage",
    "dealElementDamage",
    "dealCustomElementDamage",
    "dealElementHeal",
    "reduceEpBreakCooldown",
    "heal",
    "finishEntity",
    "setHp",
    "setEs",
    "hideCard",
    "setCardHidden",
})

_VANILLA_ELEMENT_NAMES = frozenset({"NONE", "SANITY", "WATER", "FIRE", "DARK", "ANGER"})

_TICK_POLLING_APIS = frozenset({
    "listTraps",
    "listEnemies",
    "listOperators",
    "listTokens",
    "listProjectiles",
    "listAllChars",
    "listAllyMovers",
})


def resolve_script_source(
    script: str | None,
    script_file: str | None,
    base_dir: Path,
) -> tuple[str, Path | None, str | None]:
    """Resolve QuickJS-NG source from `script_file` (SSOT) or inline `script`.

    Returns `(source_text, resolved_path, error_message)`.
    """
    sf = (script_file or "").strip()
    inline = script or ""
    if sf:
        raw_p = Path(sf)
        candidates = (
            [raw_p]
            if raw_p.is_absolute()
            else [base_dir / raw_p, ARK_BATTLE_ROOT / raw_p, REPO_ROOT / raw_p]
        )
        found: Path | None = None
        for c in candidates:
            if c.is_file():
                found = c.resolve()
                break
        if found is None:
            return "", None, f"script_file '{sf}' not found (searched relative to {base_dir})"
        file_text = found.read_text(encoding="utf-8")
        if inline.strip() and inline != file_text:
            return (
                "",
                found,
                f"both inline 'script' and 'script_file' ('{sf}') are set with different content; "
                "remove inline 'script' so the .js file stays the single source of truth",
            )
        return file_text, found, None
    return inline, None, None


def lint_quickjs_warnings(script_ast: dict[str, Any], script_source: str = "") -> list[str]:
    """Emit static framework warnings for per-frame 30Hz `tick` listeners (and combat/lifecycle or polling anti-patterns)."""
    if not script_ast or not script_ast.get("ok"):
        return []

    warnings: list[str] = []
    src_lines = script_source.splitlines() if script_source else []

    def _snippet(h: dict[str, Any]) -> str:
        sline = int(h.get("startLine") or 0)
        eline = int(h.get("endLine") or sline)
        if src_lines and sline > 0:
            return "\n".join(src_lines[max(0, sline - 1):min(len(src_lines), max(sline, eline))])
        return ""

    for h in script_ast.get("handlers") or []:
        ev = str(h.get("event") or "")
        if ev != "tick":
            continue
        start_line = int(h.get("startLine") or 0)
        loc = f"L{start_line}" if start_line > 0 else ev
        snip = _snippet(h)

        warnings.append(
            f"QuickJS-NG WARNING ({loc}): registered per-frame 30Hz 'tick' listener — any per-frame JS operation "
            "must be used with extreme caution (performance overhead & risk of bypassing native Arknights combat "
            "rules such as stun/freeze/silence/ASPD). Prefer native Buff trigger_interval / TargetTrigger / "
            "AuraAbility, or pure-C++ hot-path APIs (setProjectileTrajectory, setUnitPursuit, watchAttributes, "
            "watchBlock) and discrete event hooks."
        )

        found_apis: set[str] = set()
        for node in h.get("nodes") or []:
            api = node.get("apiName")
            if isinstance(api, str) and api:
                found_apis.add(api)
            expr = node.get("expr")
            if isinstance(expr, str) and expr:
                for m in _ARK_CALL_RE.finditer(expr):
                    found_apis.add(m.group(1))
        for m in _ARK_CALL_RE.finditer(snip):
            found_apis.add(m.group(1))

        combat_hits = sorted(found_apis & _TICK_COMBAT_LIFECYCLE_APIS)
        if combat_hits:
            warnings.append(
                f"QuickJS-NG ANTI-PATTERN WARNING ({loc}): 'tick' listener invokes combat/lifecycle API(s) "
                f"({', '.join(combat_hits)}) — DO NOT rewrite native Arknights combat pipelines (normal attacks, "
                "trap detonation, buff/barrier timers, card respawn cooldowns) inside per-frame JS; use native "
                "BuffTemplate / AuraAbility / TargetTrigger / ActionNode instead."
            )

        poll_hits = sorted(found_apis & _TICK_POLLING_APIS)
        if poll_hits:
            warnings.append(
                f"QuickJS-NG POLLING WARNING ({loc}): 'tick' listener polls entity lists every frame "
                f"({', '.join(poll_hits)}) — O(N*30Hz) JS scanning degrades performance and bypasses native engine "
                "triggers; use discrete events (characterBorn, enemyBorn, projectileHit, buffStart, beforeApplyModifier) "
                "or native TargetTrigger / pure-C++ hot-path APIs instead."
            )

    return warnings


def lint_custom_element_issues(
    custom_elements: list[dict[str, Any]] | None,
    declared_buff_keys: set[str],
    script_ast: dict[str, Any] | None,
    script_source: str = "",
) -> tuple[list[str], list[str]]:
    """Anti-omission static linter scoped strictly to the Custom Elemental Injury framework (#6+, element_id >= 100).

    Checks ONLY elemental-system invariants:
      1. Invalid/duplicate keys colliding with vanilla elements (SANITY..ANGER)
      2. Unregistered break buff keys missing from `custom_buffs[]`
      3. Asymmetric side omission (ally char break vs enemy break silently left unconfigured)
      4. `ark.registerElement(...)` omitting explicit ally/enemy break durations
      5. Dynamic buffs added on custom element break without an `elementBreakEnd` cleanup listener
    """
    errors: list[str] = []
    warnings: list[str] = []
    src = script_source or ""
    src_lines = src.splitlines()
    handlers = (script_ast.get("handlers") or []) if (script_ast and script_ast.get("ok")) else []
    handler_events = {str(h.get("event") or "") for h in handlers}

    def _handler_snippet(h: dict[str, Any]) -> str:
        sline = int(h.get("startLine") or 0)
        eline = int(h.get("endLine") or sline)
        if src_lines and sline > 0:
            return "\n".join(src_lines[max(0, sline - 1):min(len(src_lines), max(sline, eline))])
        return ""

    # 1. Validate declarative `custom_elements[]`
    seen_keys: set[str] = set()
    has_script_break_logic = bool(handler_events & {"elementBreak", "abilityCastStart", "beforeApplyModifier"})
    for idx, ce in enumerate(custom_elements or []):
        key = str(ce.get("key") or "").strip()
        if not key:
            errors.append(f"custom_elements[{idx}]: empty key")
            continue
        if key.upper() in _VANILLA_ELEMENT_NAMES:
            errors.append(f"custom_elements[{idx}]: key '{key}' collides with vanilla ElementType")
            continue
        if key in seen_keys:
            errors.append(f"custom_elements[{idx}]: duplicate custom element key '{key}'")
            continue
        seen_keys.add(key)

        cbuffs = list(ce.get("char_break_buffs") or [])
        ebuffs = list(ce.get("enemy_break_buffs") or [])
        fallback_dmg = float(ce.get("break_damage") or 0.0)
        cdmg = float(ce["char_break_damage"]) if ce.get("char_break_damage") is not None else fallback_dmg
        edmg = float(ce["enemy_break_damage"]) if ce.get("enemy_break_damage") is not None else fallback_dmg

        from arkbattle.custom_ops.chassis_catalog import load_official_buff_keys
        official_buffs = load_official_buff_keys()
        for side_lbl, blist in (("char_break_buffs", cbuffs), ("enemy_break_buffs", ebuffs)):
            for bk in blist:
                bks = str(bk)
                if bks not in declared_buff_keys and bks not in official_buffs:
                    warnings.append(
                        f"CUSTOM ELEMENT CHECK ({key}.{side_lbl}): buff '{bks}' is not declared in custom_buffs[] "
                        "(ensure it is declared in custom_buffs[] or exists in official BuffDB)"
                    )

        if not cbuffs and cdmg <= 0.0 and not has_script_break_logic:
            warnings.append(
                f"CUSTOM ELEMENT CHECK ({key}): ally-side (char) break has no char_break_buffs, no char_break_damage, "
                "and no script break handler — confirm whether operators should have a break effect"
            )
        if not ebuffs and edmg <= 0.0 and not has_script_break_logic:
            warnings.append(
                f"CUSTOM ELEMENT CHECK ({key}): enemy-side break has no enemy_break_buffs, no enemy_break_damage, "
                "and no script break handler — confirm whether enemies should have a break effect"
            )

    if not src.strip():
        return errors, warnings

    # 2. Check script-side `ark.registerElement(...)` omissions
    if "ark.registerElement(" in src:
        if "charBreakDuration" not in src or "enemyBreakDuration" not in src:
            warnings.append(
                "CUSTOM ELEMENT CHECK: ark.registerElement() omits explicit charBreakDuration or enemyBreakDuration — "
                "explicitly declare BOTH ally & enemy break durations (or move definition to declarative custom_elements[])"
            )

    # 3. Dynamic buff cleanup check: adding buffs tied to custom element break without `elementBreakEnd`
    uses_custom_ep = bool(seen_keys) or ("ark.registerElement(" in src) or ("ark.isInElementBreak(" in src)
    if uses_custom_ep and "elementBreakEnd" not in handler_events:
        for h in handlers:
            ev = str(h.get("event") or "")
            if ev in ("elementBreak", "beforeApplyModifier", "abilityCastStart"):
                snip = _handler_snippet(h)
                if "ark.addBuff(" in snip and ("isInElementBreak(" in snip or ev == "elementBreak"):
                    loc = f"L{int(h.get('startLine') or 0)}"
                    warnings.append(
                        f"CUSTOM ELEMENT CHECK ({loc} {ev}): applies dynamic buff via ark.addBuff() during element break "
                        "without an 'elementBreakEnd' listener — ensure the buff is cleaned up on 'elementBreakEnd' "
                        "(or uses finite/derived lifetime) so ReduceEpBreakCooldownDuration cannot leave leaked buffs"
                    )
                    break

    return errors, warnings


def _find_node() -> str | None:
    return shutil.which("node")


def _find_tsc() -> str | None:
    for cand in TSC_CANDIDATES:
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return shutil.which("tsc")


def extract_script_ast(script_source: str) -> dict[str, Any]:
    """Deterministically parse a QuickJS-NG JS/TS script via TypeScript Compiler API and return structured execution graphs."""
    if not script_source or not script_source.strip():
        return {
            "ok": True,
            "helpers": [],
            "handlers": [],
            "xrefs": {"buffKeys": [], "buffRefs": [], "tokenKeys": [], "projectileKeys": []},
            "nonDeterministicCalls": [],
            "summary": {
                "handlerCount": 0,
                "helperCount": 0,
                "totalNodes": 0,
                "totalEdges": 0,
                "telemetrySkipped": 0,
                "eventNames": [],
            },
        }

    node_bin = _find_node()
    if not node_bin:
        return {
            "ok": False,
            "error": "node binary not found on PATH; cannot run ts_ast_extract.mjs",
            "helpers": [],
            "handlers": [],
            "xrefs": {"buffKeys": [], "buffRefs": [], "tokenKeys": [], "projectileKeys": []},
            "nonDeterministicCalls": [],
            "summary": {"handlerCount": 0, "helperCount": 0, "totalNodes": 0, "totalEdges": 0, "telemetrySkipped": 0, "eventNames": []},
        }

    proc = subprocess.run(
        [node_bin, str(EXTRACTOR_MJS)],
        input=script_source,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        err_detail = (proc.stderr or proc.stdout or "").strip()
        return {
            "ok": False,
            "error": f"ts_ast_extract.mjs exited {proc.returncode}: {err_detail[:400]}",
            "helpers": [],
            "handlers": [],
            "xrefs": {"buffKeys": [], "buffRefs": [], "tokenKeys": [], "projectileKeys": []},
            "nonDeterministicCalls": [],
            "summary": {"handlerCount": 0, "helperCount": 0, "totalNodes": 0, "totalEdges": 0, "telemetrySkipped": 0, "eventNames": []},
        }

    return json.loads(proc.stdout)


def typecheck_script(script_source: str) -> dict[str, Any]:
    """Run `tsc --noEmit --strict --allowJs --checkJs --target ES2022` against `native/ark-engine.d.ts`.

    Writes temporary script solely under `ark-battle/.state/ts_check/` (NEVER `/tmp`).
    Returns `{ok, available, diagnostics}`.
    """
    if not script_source or not script_source.strip():
        return {"ok": True, "available": True, "diagnostics": []}

    tsc_bin = _find_tsc()
    if not tsc_bin:
        return {
            "ok": True,
            "available": False,
            "diagnostics": [{"severity": "warning", "code": "NO_TSC", "message": "tsc binary not found; skipped static TypeScript typecheck"}],
        }
    if not ARK_ENGINE_DTS.is_file():
        return {
            "ok": True,
            "available": False,
            "diagnostics": [{"severity": "warning", "code": "NO_DTS", "message": f"Missing {ARK_ENGINE_DTS}; skipped TypeScript typecheck"}],
        }

    TS_CHECK_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(script_source.encode("utf-8")).hexdigest()[:12]
    tmp_path = TS_CHECK_DIR / f"check_{os.getpid()}_{digest}.js"

    # Strip relative ark-engine.d.ts reference directives (we pass ARK_ENGINE_DTS explicitly)
    # Preserve line numbers by replacing matched reference lines with blank comments!
    cleaned = _REF_DTS_RE.sub("// [ark-engine.d.ts injected by typecheck_script]", script_source)
    try:
        tmp_path.write_text(cleaned, encoding="utf-8")
        proc = subprocess.run(
            [
                tsc_bin,
                "--noEmit",
                "--strict",
                "--allowJs",
                "--checkJs",
                "--target",
                "ES2022",
                str(ARK_ENGINE_DTS),
                str(tmp_path),
            ],
            capture_output=True,
            text=True,
            timeout=45,
        )
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass

    diagnostics: list[dict[str, Any]] = []
    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    for line in combined.splitlines():
        line_s = line.strip()
        if not line_s:
            continue
        m = _TSC_DIAG_RE.match(line_s)
        if m:
            diagnostics.append({
                "file": Path(m.group("file")).name,
                "line": int(m.group("line")),
                "col": int(m.group("col")),
                "severity": m.group("severity"),
                "code": m.group("code"),
                "message": m.group("message"),
                "raw": line_s,
            })
        elif proc.returncode != 0:
            diagnostics.append({
                "file": tmp_path.name,
                "line": 0,
                "col": 0,
                "severity": "error",
                "code": "TSC",
                "message": line_s,
                "raw": line_s,
            })

    return {
        "ok": proc.returncode == 0,
        "available": True,
        "diagnostics": diagnostics,
    }
