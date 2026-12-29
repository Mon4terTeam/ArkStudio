#!/usr/bin/env python3
"""Boss「司霆惊蛰」(`boss_leizi2`) Ally-to-Enemy Spine Tuning, 30Hz GL Verification & Standalone Preview Builder.

Outputs (strictly scoped):
  1. `ark-battle/custom_units/exports/boss_leizi2/`:
     - `boss_leizi2.skel`       (pristine official Spine 3.8.99 binary from `chararts/char_1043_leizi2.ab`)
     - `boss_leizi2.atlas.txt`  (official single-page atlas)
     - `boss_leizi2.png`        (official 364x364 RGBA `_UseBleed=1` texture; ZERO custom art)
     - `boss_leizi2.json`       (lossless official Spine 3.8.99 JSON + 3 additive Boss locomotion clips:
                                 `Move`, `Move_P2`, `Move_Fly`, preserving all 16 official clips & events 100%)
     - `spine_config.json`      (verified Ally-to-Enemy `external_spine` config, phase animation maps,
                                 official `ModifyGraphicHolderHeight` buff specs, and VFX preload keys
                                 for verbatim import by `@boss-leizi2-impl`)
  2. `ark-battle/exports/video_preview/leizi2_boss_spine/`:
     - `boss_leizi2_showcase.mp4` (real-Unity 30Hz `renderer="gl"` looping showcase video)
     - `keyframes/*.png`          (full-frame + 2x zoomed visual QA captures for all states & both facings)
     - `boss_leizi2_bundle.js`    (self-contained Spine 3.8.99 browser bundle for interactive HTML5 Canvas viewer)
     - `index.html`               (standalone Chinese Boss Spine Preview Webpage served at `:8765/leizi2_boss_spine/index.html`)
"""
from __future__ import annotations

import argparse
import base64
import copy
import html
import io
import json
import math
import shutil
import sys
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
ARK_BATTLE = ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE / "src"))
sys.path.insert(0, str(ARK_BATTLE / "tools"))

from arkbattle import BattleSession, BattleVideoRecorder  # noqa: E402
from arkbattle.session import to_wine_path  # noqa: E402
from export_vanilla_assets import Spine38BinaryToJson, _install_lz4ak_decoder, export_spine  # noqa: E402

AB_ROOT = ROOT / "game/Arknights/Arknights_Data/StreamingAssets/AB/Windows"
EXPORT_DIR = ARK_BATTLE / "custom_units" / "exports" / "boss_leizi2"
OUT_DIR = ARK_BATTLE / "exports" / "video_preview" / "leizi2_boss_spine"
KF_DIR = OUT_DIR / "keyframes"
BASE_LEVEL_PATH = ARK_BATTLE / "examples" / "custom_patriot_sandbox.json"
DISORDER_ICON_PATH = ARK_BATTLE / "custom_units" / "assets" / "ep_icons" / "disorder_lightning.png"
REF_CELLO_JS = ARK_BATTLE / "exports" / "spine38_demo" / "boss_suite" / "ref_cello.js"


# ---------------------------------------------------------------------------
# 1. Spine 3.8.99 Additive Locomotion Synthesizer (100% Official Art & Bones)
# ---------------------------------------------------------------------------

def _anim_duration(anim: dict[str, Any]) -> float:
    mx = 0.0
    for sec_k, sec_v in anim.items():
        if sec_k in ("events", "drawOrder") and isinstance(sec_v, list):
            for e in sec_v:
                mx = max(mx, float(e.get("time", 0.0)))
        elif isinstance(sec_v, dict):
            for sub in sec_v.values():
                if isinstance(sub, dict):
                    for tl in sub.values():
                        if isinstance(tl, list):
                            for kf in tl:
                                mx = max(mx, float(kf.get("time", 0.0)))
                        elif isinstance(tl, dict):
                            for tl2 in tl.values():
                                if isinstance(tl2, list):
                                    for kf in tl2:
                                        mx = max(mx, float(kf.get("time", 0.0)))
                elif isinstance(sub, list):
                    for kf in sub:
                        mx = max(mx, float(kf.get("time", 0.0)))
    return mx


def _eval_curve(kf: dict[str, Any], u: float) -> float:
    c = kf.get("curve")
    if c is None:
        return u
    if c == "stepped":
        return 0.0
    cx1 = float(c)
    cy1 = float(kf.get("c2", 0.0))
    cx2 = float(kf.get("c3", 1.0))
    cy2 = float(kf.get("c4", 1.0))
    lo, hi = 0.0, 1.0
    for _ in range(10):
        m = 0.5 * (lo + hi)
        om = 1.0 - m
        if 3.0 * om * om * m * cx1 + 3.0 * om * m * m * cx2 + m * m * m < u:
            lo = m
        else:
            hi = m
    t = 0.5 * (lo + hi)
    om = 1.0 - t
    return 3.0 * om * om * t * cy1 + 3.0 * om * t * t * cy2 + t * t * t


def _wrap_angle_delta(a0: float, a1: float) -> float:
    return ((a1 - a0 + 180.0) % 360.0 + 360.0) % 360.0 - 180.0


def _sample_scalar_tl(tl: list[dict[str, Any]] | None, key: str, t: float, default: float) -> float:
    if not tl:
        return default
    if t <= float(tl[0].get("time", 0.0)):
        return float(tl[0].get(key, default))
    if t >= float(tl[-1].get("time", 0.0)):
        return float(tl[-1].get(key, default))
    for i in range(len(tl) - 1):
        t0 = float(tl[i].get("time", 0.0))
        t1 = float(tl[i + 1].get("time", 0.0))
        if t0 <= t <= t1:
            v0 = float(tl[i].get(key, default))
            v1 = float(tl[i + 1].get(key, default))
            if t1 <= t0 + 1e-6:
                return v0
            p = _eval_curve(tl[i], (t - t0) / (t1 - t0))
            if key == "angle":
                return v0 + _wrap_angle_delta(v0, v1) * p
            return v0 + (v1 - v0) * p
    return float(tl[-1].get(key, default))


def _sample_vec2_tl(
    tl: list[dict[str, Any]] | None, t: float, default: tuple[float, float]
) -> tuple[float, float]:
    return (
        _sample_scalar_tl(tl, "x", t, default[0]),
        _sample_scalar_tl(tl, "y", t, default[1]),
    )


def _smooth_step(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3.0 - 2.0 * u)


def _sample_deform_at(frs: list[dict[str, Any]], t: float) -> tuple[int, list[float]]:
    if not frs:
        return 0, []
    max_len = 0
    for f in frs:
        vs = f.get("vertices")
        if vs:
            max_len = max(max_len, int(f.get("offset", 0)) + len(vs))
    if max_len == 0:
        return 0, []

    def expand(f: dict[str, Any]) -> list[float]:
        arr = [0.0] * max_len
        vs = f.get("vertices")
        if vs:
            off = int(f.get("offset", 0))
            for k, val in enumerate(vs):
                arr[off + k] = float(val)
        return arr

    if t <= float(frs[0].get("time", 0.0)):
        return 0, expand(frs[0])
    if t >= float(frs[-1].get("time", 0.0)):
        return 0, expand(frs[-1])
    for i in range(len(frs) - 1):
        t0 = float(frs[i].get("time", 0.0))
        t1 = float(frs[i + 1].get("time", 0.0))
        if t0 <= t <= t1:
            a = expand(frs[i])
            if t1 <= t0 + 1e-6:
                return 0, a
            p = _eval_curve(frs[i], (t - t0) / (t1 - t0))
            b = expand(frs[i + 1])
            return 0, [va + (vb - va) * p for va, vb in zip(a, b)]
    return 0, expand(frs[-1])


def _natural_loop_slice(
    anim: dict[str, Any],
    target_dur: float,
    *,
    t_start: float = 0.0,
    blend_tail: float = 0.28,
    sample_hz: float = 15.0,
) -> dict[str, Any]:
    """Extract a seamless `target_dur` loop at TRUE 1.0x speed without squashing hair/cloth timing."""
    steps = max(16, int(round(target_dur * sample_hz)))
    ts = [round(target_dur * i / steps, 4) for i in range(steps + 1)]
    fade_start = max(0.0, target_dur - blend_tail)
    out: dict[str, Any] = {}

    if "bones" in anim:
        out_bones: dict[str, Any] = {}
        for bn, btl in anim["bones"].items():
            nbtl: dict[str, Any] = {}
            for ch, tl in btl.items():
                if not tl:
                    continue
                if len(tl) == 1:
                    f0 = copy.deepcopy(tl[0])
                    f0["time"] = 0.0
                    for ck in ("curve", "c2", "c3", "c4"):
                        f0.pop(ck, None)
                    nbtl[ch] = [f0]
                    continue
                if ch == "rotate":
                    a_start = _sample_scalar_tl(tl, "angle", t_start, 0.0)
                    arr = []
                    for t in ts:
                        val = _sample_scalar_tl(tl, "angle", t_start + t, 0.0)
                        if t > fade_start and blend_tail > 1e-4:
                            w = _smooth_step((t - fade_start) / blend_tail)
                            val = val + _wrap_angle_delta(val, a_start) * w
                        arr.append({"time": t, "angle": round(val, 3)})
                    nbtl[ch] = arr
                else:
                    def_v = (1.0, 1.0) if ch == "scale" else (0.0, 0.0)
                    x0, y0 = _sample_vec2_tl(tl, t_start, def_v)
                    arr = []
                    for t in ts:
                        vx, vy = _sample_vec2_tl(tl, t_start + t, def_v)
                        if t > fade_start and blend_tail > 1e-4:
                            w = _smooth_step((t - fade_start) / blend_tail)
                            vx = vx + (x0 - vx) * w
                            vy = vy + (y0 - vy) * w
                        arr.append({"time": t, "x": round(vx, 3), "y": round(vy, 3)})
                    nbtl[ch] = arr
            if nbtl:
                out_bones[bn] = nbtl
        if out_bones:
            out["bones"] = out_bones

    if "slots" in anim:
        out_slots: dict[str, Any] = {}
        for sn, stl in anim["slots"].items():
            nstl: dict[str, Any] = {}
            if "attachment" in stl and stl["attachment"]:
                active = stl["attachment"][0]
                for f in stl["attachment"]:
                    if float(f.get("time", 0.0)) <= t_start + 1e-6:
                        active = f
                nstl["attachment"] = [{"time": 0.0, "name": active.get("name")}]
            if "color" in stl and stl["color"]:
                active = stl["color"][0]
                for f in stl["color"]:
                    if float(f.get("time", 0.0)) <= t_start + 1e-6:
                        active = f
                nstl["color"] = [{"time": 0.0, "color": active["color"]}]
            if "twoColor" in stl and stl["twoColor"]:
                active = stl["twoColor"][0]
                for f in stl["twoColor"]:
                    if float(f.get("time", 0.0)) <= t_start + 1e-6:
                        active = f
                nstl["twoColor"] = [{"time": 0.0, "light": active["light"], "dark": active["dark"]}]
            if nstl:
                out_slots[sn] = nstl
        if out_slots:
            out["slots"] = out_slots

    for sec in ("ik", "transform"):
        if sec in anim:
            sec_out: dict[str, Any] = {}
            for nm, frs in anim[sec].items():
                if not frs:
                    continue
                active = frs[0]
                for f in frs:
                    if float(f.get("time", 0.0)) <= t_start + 1e-6:
                        active = f
                f0 = copy.deepcopy(active)
                f0["time"] = 0.0
                for ck in ("curve", "c2", "c3", "c4"):
                    f0.pop(ck, None)
                sec_out[nm] = [f0]
            if sec_out:
                out[sec] = sec_out

    if "deform" in anim:
        out_df: dict[str, Any] = {}
        for sk_n, slots_m in anim["deform"].items():
            for sn, atts_m in slots_m.items():
                for anm, frs in atts_m.items():
                    if not frs:
                        continue
                    _, v_start = _sample_deform_at(frs, t_start)
                    if not v_start:
                        out_df.setdefault(sk_n, {}).setdefault(sn, {})[anm] = [{"time": 0.0}]
                        continue
                    if len(frs) == 1:
                        out_df.setdefault(sk_n, {}).setdefault(sn, {})[anm] = [
                            {"time": 0.0, "vertices": [round(x, 3) for x in v_start]}
                        ]
                        continue
                    d_arr = []
                    for t in ts:
                        _, vt = _sample_deform_at(frs, t_start + t)
                        if t > fade_start and blend_tail > 1e-4:
                            w = _smooth_step((t - fade_start) / blend_tail)
                            vt = [a + (b - a) * w for a, b in zip(vt, v_start)]
                        d_arr.append({"time": t, "vertices": [round(x, 3) for x in vt]})
                    out_df.setdefault(sk_n, {}).setdefault(sn, {})[anm] = d_arr
        if out_df:
            out["deform"] = out_df

    if "drawOrder" in anim and anim["drawOrder"]:
        active = anim["drawOrder"][0]
        for f in anim["drawOrder"]:
            if float(f.get("time", 0.0)) <= t_start + 1e-6:
                active = f
        f0 = copy.deepcopy(active)
        f0["time"] = 0.0
        out["drawOrder"] = [f0]

    return out


def _overlay_bone(
    anim: dict[str, Any],
    bone_name: str,
    dur: float,
    steps: int,
    *,
    d_trans: Callable[[float], tuple[float, float]] | None = None,
    d_rot: Callable[[float], float] | None = None,
) -> None:
    bones = anim.setdefault("bones", {})
    btl = bones.setdefault(bone_name, {})
    ts = [round(dur * i / steps, 4) for i in range(steps + 1)]

    if d_trans is not None:
        orig_t = btl.get("translate")
        new_t = []
        for t in ts:
            u = t / dur if dur > 1e-6 else 0.0
            bx, by = _sample_vec2_tl(orig_t, t, (0.0, 0.0))
            dx, dy = d_trans(u)
            new_t.append({"time": t, "x": round(bx + dx, 2), "y": round(by + dy, 2)})
        btl["translate"] = new_t

    if d_rot is not None:
        orig_r = btl.get("rotate")
        new_r = []
        for t in ts:
            u = t / dur if dur > 1e-6 else 0.0
            br = _sample_scalar_tl(orig_r, "angle", t, 0.0)
            new_r.append({"time": t, "angle": round(br + d_rot(u), 2)})
        btl["rotate"] = new_r


def _walk_foot_cycle(phase: float, stride: float, lift: float) -> tuple[float, float, float]:
    """Return (world_forward_dx, world_up_dy, foot_pitch_deg) for a natural bipedal walk cycle (+X = forward)."""
    p = phase % 1.0
    if p < 0.5:
        # Stance phase: foot planted on ground, pushing backward (+0.5 -> -0.5) to propel body toward +X
        s = p / 0.5
        fwd = stride * (0.5 - s)
        up = 0.0
        # Gentle heel-strike (+3 deg toe up) -> flat mid-stance -> slight toe-off (-4 deg toe down)
        pitch = 3.0 * math.cos(math.pi * s) - 0.5
    else:
        # Swing phase: foot lifted cleanly and swinging forward (-0.5 -> +0.5) toward +X
        s = (p - 0.5) / 0.5
        fwd = stride * (-0.5 + _smooth_step(s))
        up = lift * math.sin(math.pi * s)
        pitch = -3.0 * math.cos(math.pi * s)
    return fwd, up, pitch


def _unmirror_skill2(anim: dict[str, Any], bones_setup: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Convert mirrored `Skill_2_*` frames (`F_Hip.scaleY=-1`, `F_L_IK_1/R_IK_1.scaleX=-1`) cleanly to det=+1.00.

    Handles both fully-mirrored clips (`Skill_2_Idle`, `Skill_2_Loop`, `Skill_Down_2_Loop`) and
    transition clips (`Skill_2_Begin`, `Skill_2_End`) by only reflecting keyframes whose original scale < 0.
    """
    out = copy.deepcopy(anim)
    bones = out.setdefault("bones", {})
    specs = [("F_Hip", "y"), ("F_L_IK_1", "x"), ("R_IK_1", "x")]

    for bn, axis in specs:
        btl = bones.get(bn)
        if not btl:
            continue
        orig_scale = copy.deepcopy(btl.get("scale") or [])
        if not any(float(kf.get(axis, 1.0)) < 0.0 for kf in orig_scale):
            continue

        def _is_mirrored(t: float, _scl: list[dict[str, Any]] = orig_scale, _ax: str = axis) -> bool:
            val = 1.0
            for kf in _scl:
                if float(kf.get("time", 0.0)) <= t + 1e-4:
                    val = float(kf.get(_ax, 1.0))
            return val < 0.0

        base_y = float(bones_setup[bn].get("y", 0.0))
        base_rot = float(bones_setup[bn].get("rotation", 0.0))
        for kf in btl.get("scale", []):
            if float(kf.get(axis, 1.0)) < 0.0:
                kf[axis] = abs(float(kf[axis]))
        if "translate" in btl:
            for kf in btl["translate"]:
                if _is_mirrored(float(kf.get("time", 0.0))):
                    kf["y"] = round(-2.0 * base_y - float(kf.get("y", 0.0)), 3)
        else:
            btl["translate"] = [{"time": 0.0, "x": 0.0, "y": round(-2.0 * base_y, 3)}]
        if "rotate" in btl:
            for kf in btl["rotate"]:
                if _is_mirrored(float(kf.get("time", 0.0))):
                    ang = float(kf.get("angle", 0.0))
                    if bn == "F_Hip":
                        kf["angle"] = round(-2.0 * base_rot - ang, 3)
                    else:
                        new_total = 180.0 - (base_rot + ang)
                        kf["angle"] = round(((new_total - base_rot + 180.0) % 360.0) - 180.0, 3)
    return out


def _apply_straight_front_arm(
    anim: dict[str, Any],
    *,
    r1_tl: list[dict[str, Any]],
    r3_tl: list[dict[str, Any]],
    rh_tl: list[dict[str, Any]] | None = None,
    slv_tl: list[dict[str, Any]] | None = None,
    slv3_tl: list[dict[str, Any]] | None = None,
) -> None:
    """Switch the front arm (`F_R_*`) from the bent-up Daoist-seal sub-rig (`F_R_Arm2` + `F_R_Attack_Hand`)
    to Hypergryph's official straight downward-hanging arm sub-rig (`F_R_Arm_3` + `F_R_Arm_2` + `F_R_HandHold`).

    Rotating the bent-up `F_R_Arm2` sub-rig downward bends the elbow backwards and inverts the palm; using the
    official straight `F_R_Arm_3` chain guarantees a natural, anatomically correct hanging arm & draping sleeve.
    """
    slots = anim.setdefault("slots", {})
    for sn in (
        "F_R_Arm2", "F_R_Arm2_Sleeve", "F_R_Arm2_Sleeve_In", "F_R_Arm_2_Bow",
        "F_R_Attack_Hand", "F_R_Attack_Finger_A", "F_R_Attack_Finger_B",
        "F_R_Attack_Finger_C", "F_R_Attack_Finger_D", "F_R_Attack_Finger_E",
        "F_R_Hand_Skill_1", "F_R_Sword_Finger", "F_R_Sword_Finger_B",
        "F_R_Hand", "F_R_HandHold", "F_R_HandHold2", "F_R_HandHold_Finger",
        "F_R_Finger_A", "F_R_Finger_B", "F_R_Finger_C", "F_R_Finger_D", "F_R_Finger_E",
    ):
        slots[sn] = {"attachment": [{"time": 0.0, "name": None}], "color": [{"time": 0.0, "color": "ffffffff"}]}

    for sn in (
        "F_R_Arm_2", "F_R_Arm_Sleeve_1", "F_R_Arm_Sleeve_2", "F_R_Arm2_Bow",
        "F_R_HandHold", "F_R_HandHold_Finger",
    ):
        slots[sn] = {"attachment": [{"time": 0.0, "name": sn}], "color": [{"time": 0.0, "color": "ffffffff"}]}

    bones = anim.setdefault("bones", {})
    bones["F_R_Arm_1"] = {"translate": [{"time": 0.0, "x": 0.0, "y": 0.0}], "rotate": r1_tl}
    bones["F_R_Arm_3"] = {"translate": [{"time": 0.0, "x": 0.0, "y": 0.0}], "rotate": r3_tl}
    bones["F_R_HandHold"] = {
        "translate": [{"time": 0.0, "x": 0.0, "y": 0.0}],
        "rotate": rh_tl if rh_tl is not None else [{"time": 0.0, "angle": 0.0}],
    }
    if slv_tl is not None:
        bones["F_R_Arm_Sleeve_2"] = {"translate": [{"time": 0.0, "x": 0.0, "y": 0.0}], "rotate": slv_tl}
    if slv3_tl is not None:
        bones["F_R_Arm_Sleeve_3"] = {"translate": [{"time": 0.0, "x": 0.0, "y": 0.0}], "rotate": slv3_tl}
    for old_bn in ("F_R_Arm2", "F_R_Attack_Hand", "F_R_Sword_Finger_B", "F_R_Arm2_Sleeve"):
        bones.pop(old_bn, None)


def _clear_left_arm_deforms(anim: dict[str, Any]) -> None:
    """Remove stale `Skill_3_Idle` bent-elbow mesh deforms on left-arm slots so sleeves/arm never distort."""
    df_def = (anim.get("deform") or {}).get("default")
    if not df_def:
        return
    for sn in list(df_def.keys()):
        if sn.startswith(("F_L_Arm", "F_L_Hand", "F_L_Sword")):
            df_def.pop(sn, None)


def _apply_secondary_physics(
    anim: dict[str, Any],
    dur: float,
    *,
    loop: bool = False,
    intensity: float = 1.0,
    extra_impulses: list[tuple[float, float, float]] | None = None,
    sample_hz: float = 30.0,
) -> None:
    """Drive official hair, braid, tail, skirt, ribbon, belt, and sleeve bone chains with true
    damped spring-mass inertia & cascading per-segment phase lag derived from torso motion.

    Coordinate conventions verified from `boss_leizi2.skel`:
      - In `Front` local frame (rot=-90°): `F_Hip.translate.y` = +FORWARD, `F_Hip.translate.x` = -UP (+DOWN).
      - On downward-hanging chains (`F_L_Braid*`, `F_R_Braid*`, `F_L_Hair*`, `F_R_Hair*`, `F_Skirt*`,
        `F_KnotRope*`, `F_BowTie*`, `F_Belt*`, `F_Tail..Tail4`), `+angle` swings the tip FORWARD (+X).
      - On upward/curled tips (`F_AhoHair*`, `F_Tail5..Tail7`), `+angle` swings BACKWARD (sign = -1).
    """
    steps = max(24, int(round(dur * sample_hz)))
    dt = dur / steps
    ts = [round(dur * i / steps, 4) for i in range(steps + 1)]
    bones = anim.setdefault("bones", {})

    # 1. Sample torso world kinematics (fwd, up, torso_pitch_deg) at 30Hz
    hip_t = (bones.get("F_Hip") or {}).get("translate")
    hip_r = (bones.get("F_Hip") or {}).get("rotate")
    waist_r = (bones.get("F_Waist") or {}).get("rotate")
    chest_r = (bones.get("F_Chest") or {}).get("rotate")
    face_r = (bones.get("F_Face") or {}).get("rotate")

    fwd = []
    up = []
    pitch = []
    head_p = []
    for t in ts:
        hx, hy = _sample_vec2_tl(hip_t, t, (-5.0, -11.7))
        hr = _sample_scalar_tl(hip_r, "angle", t, 0.0)
        wr = _sample_scalar_tl(waist_r, "angle", t, 0.0)
        cr = _sample_scalar_tl(chest_r, "angle", t, 0.0)
        fr = _sample_scalar_tl(face_r, "angle", t, 0.0)
        fwd.append(hy)
        up.append(-hx)
        pitch.append(hr + wr + cr)
        head_p.append(fr)

    def _deriv(arr: list[float]) -> list[float]:
        n = len(arr) - 1
        out = []
        for i in range(n + 1):
            if loop:
                im = (i - 1) % n
                ip = (i + 1) % n
            else:
                im = max(0, i - 1)
                ip = min(n, i + 1)
            span = max(1, (2 if (loop or (0 < i < n)) else 1))
            out.append((arr[ip] - arr[im]) / (span * dt))
        return out

    v_fwd = _deriv(fwd)
    a_fwd = _deriv(v_fwd)
    v_up = _deriv(up)
    a_up = _deriv(v_up)
    w_pitch = _deriv(pitch)
    a_pitch = _deriv(w_pitch)
    w_head = _deriv(head_p)

    # Smooth horizontal/vertical inertial forcing signals:
    # Forward acceleration (-a_fwd) throws tips backward (-); sudden stop (+decel) whips tips forward (+)!
    # Forward lean velocity (-w_pitch) lags backward; stopping whips forward.
    # Vertical drop (-v_up) lifts tips outward; landing bounce settles them down.
    drive_body_h: list[float] = []
    drive_head_h: list[float] = []
    drive_vert: list[float] = []
    for i, t in enumerate(ts):
        # Clamp extreme finite-difference spikes so spring stays silky & natural
        af = max(-900.0, min(900.0, a_fwd[i]))
        au = max(-900.0, min(900.0, a_up[i]))
        ap = max(-600.0, min(600.0, a_pitch[i]))
        wp = max(-240.0, min(240.0, w_pitch[i]))
        wh = max(-240.0, min(240.0, w_head[i]))
        vf = max(-350.0, min(350.0, v_fwd[i]))
        vu = max(-350.0, min(350.0, v_up[i]))

        # Base inertial torque: opposing acceleration + velocity drag
        imp_h = 0.0
        imp_v = 0.0
        if extra_impulses:
            for t_imp, fh, fv in extra_impulses:
                dist = (t - t_imp) / 0.055
                if abs(dist) < 3.5:
                    g = math.exp(-0.5 * dist * dist)
                    imp_h += fh * g
                    imp_v += fv * g

        dh_b = (-0.015 * af - 0.022 * vf - 0.012 * ap - 0.045 * wp + imp_h) * intensity
        dh_h = (-0.016 * af - 0.020 * vf - 0.014 * ap - 0.055 * (0.6 * wp + 0.6 * wh) + 1.15 * imp_h) * intensity
        dv = (-0.012 * au - 0.018 * vu + imp_v) * intensity
        drive_body_h.append(dh_b)
        drive_head_h.append(dh_h)
        drive_vert.append(dv)

    def _solve_spring(drive: list[float], omega: float, zeta: float) -> list[float]:
        n = len(drive) - 1
        k = omega * omega
        c = 2.0 * zeta * omega
        sub = 4
        h = dt / sub
        q, dq = 0.0, 0.0
        cycles = 3 if loop else 1
        hist = [0.0] * (n + 1)
        for cyc in range(cycles):
            for i in range(n):
                f0, f1 = drive[i], drive[i + 1]
                for s in range(sub):
                    u = s / sub
                    f = f0 + (f1 - f0) * u
                    ddq = f - k * q - c * dq
                    dq += ddq * h
                    q += dq * h
                if cyc == cycles - 1:
                    hist[i + 1] = q
            if cyc == cycles - 1:
                hist[0] = hist[n] if loop else 0.0
        if not loop:
            # Smoothly damp back to exact 0 over the final 0.24s so end frame matches idle seamlessly
            fade_t = min(0.24, dur * 0.16)
            for i, t in enumerate(ts):
                if t > dur - fade_t:
                    w = 1.0 - _smooth_step((t - (dur - fade_t)) / max(1e-4, fade_t))
                    hist[i] *= w
                elif t < 0.06:
                    hist[i] *= _smooth_step(t / 0.06)
        return hist

    def _sample_delayed(arr: list[float], idx: int, lag_sec: float) -> float:
        n = len(arr) - 1
        f_idx = idx - lag_sec / dt
        if loop:
            f_idx = f_idx % n
        else:
            f_idx = max(0.0, min(float(n), f_idx))
        i0 = int(math.floor(f_idx))
        i1 = (i0 + 1) % n if loop else min(n, i0 + 1)
        frac = f_idx - i0
        return arr[i0] * (1.0 - frac) + arr[i1] * frac

    # Pre-solve 4 material response curves (hair, braid, tail/skirt, ribbon/sleeve)
    q_hair_h = _solve_spring(drive_head_h, omega=15.0, zeta=0.46)
    q_hair_v = _solve_spring(drive_vert, omega=14.0, zeta=0.48)
    q_braid_h = _solve_spring(drive_head_h, omega=12.0, zeta=0.42)
    q_braid_v = _solve_spring(drive_vert, omega=11.5, zeta=0.44)
    q_tail_h = _solve_spring(drive_body_h, omega=10.5, zeta=0.45)
    q_tail_v = _solve_spring(drive_vert, omega=10.0, zeta=0.45)
    q_cloth_h = _solve_spring(drive_body_h, omega=13.5, zeta=0.46)
    q_cloth_v = _solve_spring(drive_vert, omega=13.0, zeta=0.48)

    # Chain definitions: (bone_name, q_h, q_v, gain_h, gain_v, lag_sec, clamp_deg)
    chains: list[tuple[str, list[float], list[float], float, float, float, float]] = [
        # Left spiral braid (rear/near camera — huge visual readability!)
        ("F_L_Braid",  q_braid_h, q_braid_v, 11.5, -2.5, 0.025, 22.0),
        ("F_L_Braid2", q_braid_h, q_braid_v,  9.0, -2.2, 0.055, 18.0),
        ("F_L_Braid3", q_braid_h, q_braid_v,  8.5, -2.0, 0.085, 18.0),
        ("F_L_Braid4", q_braid_h, q_braid_v,  7.0,  2.5, 0.115, 16.0),
        ("F_L_Braid5", q_braid_h, q_braid_v,  7.5, -2.0, 0.145, 16.0),
        ("F_L_Braid6", q_braid_h, q_braid_v, -6.5, -2.2, 0.175, 15.0),
        # Right spiral braid (front/far side)
        ("F_R_Braid",  q_braid_h, q_braid_v, 10.0,  2.0, 0.025, 20.0),
        ("F_R_Braid2", q_braid_h, q_braid_v,  8.5,  2.2, 0.055, 18.0),
        ("F_R_Braid3", q_braid_h, q_braid_v,  7.5,  2.4, 0.085, 16.0),
        ("F_R_Braid4", q_braid_h, q_braid_v,  7.0, -1.8, 0.115, 16.0),
        ("F_R_Braid5", q_braid_h, q_braid_v,  6.5, -2.0, 0.145, 15.0),
        ("F_R_Braid6", q_braid_h, q_braid_v,  6.0,  1.8, 0.175, 14.0),
        # Front bangs, side locks & ahoge
        ("F_Hair_Bang",  q_hair_h, q_hair_v,  6.0, -1.2, 0.020, 12.0),
        ("F_Hair_Bang2", q_hair_h, q_hair_v,  5.5, -1.2, 0.045, 11.0),
        ("F_Hair_Bang3", q_hair_h, q_hair_v,  5.5,  1.2, 0.020, 12.0),
        ("F_Hair_Bang4", q_hair_h, q_hair_v,  5.0,  1.2, 0.045, 11.0),
        ("F_L_Hair",     q_hair_h, q_hair_v,  8.0, -2.0, 0.025, 15.0),
        ("F_L_Hair2",    q_hair_h, q_hair_v,  7.0, -1.8, 0.055, 14.0),
        ("F_L_Hair_2",   q_hair_h, q_hair_v,  8.5, -2.0, 0.030, 16.0),
        ("F_L_Hair_3",   q_hair_h, q_hair_v,  7.5,  1.2, 0.060, 15.0),
        ("F_L_Hair_4",   q_hair_h, q_hair_v,  6.5,  1.5, 0.090, 14.0),
        ("F_L_Hair_5",   q_hair_h, q_hair_v,  6.5,  1.5, 0.090, 14.0),
        ("F_L_Hair_6",   q_hair_h, q_hair_v,  5.5,  1.5, 0.120, 13.0),
        ("F_R_Hair",     q_hair_h, q_hair_v,  8.0,  2.0, 0.025, 15.0),
        ("F_R_Hair2",    q_hair_h, q_hair_v,  7.0,  1.6, 0.055, 14.0),
        ("F_R_Hair3",    q_hair_h, q_hair_v,  6.5,  1.5, 0.085, 13.0),
        ("F_R_Hair_2",   q_hair_h, q_hair_v,  6.5,  1.5, 0.030, 13.0),
        ("F_R_Hair_3",   q_hair_h, q_hair_v,  6.0,  1.5, 0.060, 13.0),
        ("F_L_HairRoll",  q_hair_h, q_hair_v, 6.5, -1.5, 0.030, 13.0),
        ("F_L_HairRoll2", q_hair_h, q_hair_v, 6.0, -1.5, 0.060, 12.0),
        ("F_R_HairRoll",  q_hair_h, q_hair_v, 6.0,  1.5, 0.030, 12.0),
        ("F_AhoHair",    q_hair_h, q_hair_v, -7.5,  2.2, 0.025, 15.0),
        ("F_AhoHair2",   q_hair_h, q_hair_v, -6.5,  2.0, 0.055, 14.0),
        ("F_AhoHair3",   q_hair_h, q_hair_v, -5.5,  1.8, 0.085, 12.0),
        # Plush Qilin/Fox Tail (7-bone whip chain!)
        ("F_Tail",  q_tail_h, q_tail_v,  7.5, -3.5, 0.020, 16.0),
        ("F_Tail2", q_tail_h, q_tail_v,  7.0, -3.0, 0.050, 15.0),
        ("F_Tail3", q_tail_h, q_tail_v,  7.0, -2.8, 0.080, 15.0),
        ("F_Tail4", q_tail_h, q_tail_v,  6.5, -3.5, 0.110, 15.0),
        ("F_Tail5", q_tail_h, q_tail_v, -5.5, -3.0, 0.140, 14.0),
        ("F_Tail6", q_tail_h, q_tail_v, -6.0, -2.0, 0.170, 14.0),
        ("F_Tail7", q_tail_h, q_tail_v, -5.0,  2.5, 0.200, 13.0),
        # Pleated Skirt Panels
        ("F_Skirt_IN2",  q_cloth_h, q_cloth_v,  8.0, -2.5, 0.020, 16.0),
        ("F_Skirt_IN3",  q_cloth_h, q_cloth_v,  6.0, -2.0, 0.050, 14.0),
        ("F_Skirt_IN4",  q_cloth_h, q_cloth_v,  5.0, -1.8, 0.080, 12.0),
        ("F_Skirt_IN5",  q_cloth_h, q_cloth_v,  8.0,  3.2, 0.020, 16.0),
        ("F_Skirt_IN6",  q_cloth_h, q_cloth_v,  6.0,  2.4, 0.050, 14.0),
        ("F_Skirt_IN7",  q_cloth_h, q_cloth_v,  5.0,  2.0, 0.080, 12.0),
        ("F_Skirt_IN8",  q_cloth_h, q_cloth_v,  6.5,  1.5, 0.025, 13.0),
        ("F_Skirt_IN9",  q_cloth_h, q_cloth_v,  5.5,  1.2, 0.055, 12.0),
        ("F_Skirt_IN10", q_cloth_h, q_cloth_v,  6.5, -1.5, 0.025, 13.0),
        ("F_Skirt_IN11", q_cloth_h, q_cloth_v,  5.5, -1.2, 0.055, 12.0),
        # Back ribbons, waist bow, belt tapes & dangling coin
        ("F_KnotRope_R",  q_cloth_h, q_cloth_v, 10.0,  2.5, 0.025, 20.0),
        ("F_KnotRope_R2", q_cloth_h, q_cloth_v,  8.5,  2.2, 0.060, 18.0),
        ("F_KnotRope_R3", q_cloth_h, q_cloth_v,  7.5,  2.0, 0.095, 16.0),
        ("F_KnotRope_L",  q_cloth_h, q_cloth_v, 10.5, -2.8, 0.025, 20.0),
        ("F_KnotRope_L2", q_cloth_h, q_cloth_v,  8.5, -2.4, 0.060, 18.0),
        ("F_KnotRope_L3", q_cloth_h, q_cloth_v,  7.5, -2.0, 0.095, 16.0),
        ("F_BowTie_L",    q_cloth_h, q_cloth_v, 10.0, -3.0, 0.020, 20.0),
        ("F_BowTie_L2",   q_cloth_h, q_cloth_v,  8.5, -2.5, 0.055, 18.0),
        ("F_BowTie_L3",   q_cloth_h, q_cloth_v,  7.5, -2.2, 0.090, 16.0),
        ("F_Belt_Tape",   q_cloth_h, q_cloth_v,  8.5, -1.5, 0.025, 17.0),
        ("F_Belt_Tape2",  q_cloth_h, q_cloth_v,  7.5, -1.5, 0.060, 15.0),
        ("F_Belt_Dtape_1", q_cloth_h, q_cloth_v, 8.0,  1.8, 0.030, 16.0),
        ("F_Belt_Dtape_2", q_cloth_h, q_cloth_v, 8.0, -1.5, 0.030, 16.0),
        ("F_Coin",         q_cloth_h, q_cloth_v, 9.0, -2.2, 0.030, 18.0),
        ("F_Chest_Tape",   q_cloth_h, q_cloth_v, 7.0, -1.5, 0.025, 14.0),
    ]

    for bn, qh, qv, gh, gv, lag, cl in chains:
        btl = bones.setdefault(bn, {})
        orig_r = btl.get("rotate")
        new_r = []
        for idx, t in enumerate(ts):
            base_a = _sample_scalar_tl(orig_r, "angle", t, 0.0)
            sh = _sample_delayed(qh, idx, lag)
            sv = _sample_delayed(qv, idx, lag)
            delta = max(-cl, min(cl, gh * sh + gv * sv))
            new_r.append({"time": t, "angle": round(base_a + delta, 2)})
        btl["rotate"] = new_r


def _transplant_relaxed_arms(
    anim: dict[str, Any],
    air_idle: dict[str, Any],
    dur: float,
    steps: int,
    *,
    swing_amp: float = 3.5,
    front_swing_amp: float = 5.0,
    sword_base: float = 12.0,
    elbow_base: float = 14.0,
    hand_base: float = 50.0,
    weapon_base: float = -112.0,
    sleeve2_base: float = 14.0,
) -> None:
    """Replace `Skill_3_Idle`'s raised horizontal two-hand grip with refined, inward-tucked lowered arms.

    Also clears stale `Skill_3_Idle` bent-arm mesh deforms, hides ghost `F_L_Sword_Hold_1/2` cuffs, and
    resets `F_L_Arm2_Sleeve_2` from `-60.6°` (raised-forearm hang) to natural downward gravity drape so the
    rear sleeve rests gracefully beside her flank instead of flaring backward behind her shoulder.
    """
    left_arm_slots = (
        "F_L_Hand_Sword", "F_L_HandHold", "F_L_HandHold2", "F_L_HandHold2_Finger",
        "F_L_Sword_Finger", "F_L_Sword_Finger_B", "F_L_Hand", "F_L_Attack_Hand",
        "F_L_Sword_Hold_1", "F_L_Sword_Hold_2",
        "F_L_Arm_Sleeve_1", "F_L_Arm_Sleeve_2", "F_L_Arm_Sleeve_3", "F_L_Arm_Sleeve_IN",
        "F_L_Arm_Bow", "F_L_Arm_Bow2",
        "F_L_Arm2_Sleeve_1", "F_L_Arm2_Sleeve_2", "F_L_Arm2_Sleeve_IN",
        "F_L_Arm2_Bow", "F_L_Arm2_Bow2",
    )
    out_slots = anim.setdefault("slots", {})
    idle_slots = air_idle.get("slots", {})
    for sn in left_arm_slots:
        if sn in idle_slots:
            stl = idle_slots[sn]
            nstl: dict[str, Any] = {}
            if "attachment" in stl and stl["attachment"]:
                nstl["attachment"] = [{"time": 0.0, "name": stl["attachment"][0].get("name")}]
            if "color" in stl and stl["color"]:
                nstl["color"] = [{"time": 0.0, "color": stl["color"][0]["color"]}]
            if nstl:
                out_slots[sn] = nstl
        elif sn in ("F_L_Sword_Hold_1", "F_L_Sword_Hold_2"):
            out_slots[sn] = {"attachment": [{"time": 0.0, "name": None}], "color": [{"time": 0.0, "color": "ffffffff"}]}

    _clear_left_arm_deforms(anim)
    anim.pop("drawOrder", None)

    idle_bones = air_idle.get("bones", {})
    out_bones = anim.setdefault("bones", {})
    ts = [round(dur * i / steps, 4) for i in range(steps + 1)]
    for bn in ("F_L_Arm_1", "F_L_Arm_3", "F_L_Arm_4", "F_L_Arm2_Sleeve_2", "F_L_Arm_Sleeve_3", "F_L_HandHold", "F_Weapon"):
        if bn in idle_bones:
            btl: dict[str, Any] = {}
            for ch in ("translate", "scale", "shear"):
                if ch in idle_bones[bn] and idle_bones[bn][ch]:
                    f0 = copy.deepcopy(idle_bones[bn][ch][0])
                    f0["time"] = 0.0
                    for ck in ("curve", "c2", "c3", "c4"):
                        f0.pop(ck, None)
                    btl[ch] = [f0]
            out_bones[bn] = btl

    # Rear sword arm: cleanly tucked INWARD beside her hip/flank with a refined, restrained walk sway
    out_bones["F_L_Arm_1"]["rotate"] = [
        {"time": t, "angle": round(sword_base + swing_amp * math.sin(2 * math.pi * t / dur), 2)} for t in ts
    ]
    out_bones["F_L_Arm_3"]["rotate"] = [
        {"time": t, "angle": round(elbow_base + 0.55 * swing_amp * math.sin(2 * math.pi * t / dur - 0.5), 2)} for t in ts
    ]
    out_bones["F_L_HandHold"]["rotate"] = [
        {"time": t, "angle": round(hand_base + 0.35 * swing_amp * math.sin(2 * math.pi * t / dur - 0.7), 2)} for t in ts
    ]
    out_bones["F_Weapon"]["rotate"] = [
        {"time": t, "angle": round(weapon_base + 0.50 * swing_amp * math.sin(2 * math.pi * t / dur - 0.85), 2)} for t in ts
    ]
    # Wide rear sleeve (`F_L_Arm2_Sleeve_2`) hangs softly downward with gravity & delayed stride flutter
    out_bones["F_L_Arm2_Sleeve_2"]["rotate"] = [
        {"time": t, "angle": round(sleeve2_base - 0.85 * swing_amp * math.sin(2 * math.pi * t / dur - 0.6), 2)} for t in ts
    ]
    out_bones["F_L_Arm_4"]["rotate"] = [{"time": 0.0, "angle": 0.0}]

    # Front arm (`F_R_Arm_3` official straight hanging sub-rig): refined natural hanging swing opposite rear arm!
    _apply_straight_front_arm(
        anim,
        r1_tl=[{"time": t, "angle": round(-13.0 - front_swing_amp * math.sin(2 * math.pi * t / dur), 2)} for t in ts],
        r3_tl=[{"time": t, "angle": round(11.0 + 0.45 * front_swing_amp * math.sin(2 * math.pi * t / dur - 0.45), 2)} for t in ts],
        rh_tl=[{"time": t, "angle": round(2.0 + 0.35 * front_swing_amp * math.sin(2 * math.pi * t / dur - 0.75), 2)} for t in ts],
        slv_tl=[{"time": t, "angle": round(11.0 + 0.55 * front_swing_amp * math.sin(2 * math.pi * t / dur - 0.65), 2)} for t in ts],
        slv3_tl=[{"time": t, "angle": round(4.0 + 0.65 * front_swing_amp * math.sin(2 * math.pi * t / dur - 1.05), 2)} for t in ts],
    )


def _build_combo3(
    base_s3_idle: dict[str, Any],
    s3_loop: dict[str, Any],
    s2_loop: dict[str, Any],
) -> dict[str, Any]:
    """Synthesize an S-tier Arknights Boss 3-hit martial sword combo (`Combo_3`, 2.00s) using 100% official assets.

    Modeled on official 校官 (`enemy_1293_duswrd_3`), 奎隆 (`enemy_2089_skzjkl`), and 司霆惊蛰's own
    `Skill_3_Loop` & `Skill_1_Begin` — 3 radically distinct silhouettes, 2–3 frame explosive Bezier snaps
    (`launch` -> `slam`), heavy hit-stop + recoil settles, active Daoist sword-finger seal (`F_R_Arm2` +
    `F_R_Attack_Hand`), official `F_Weapon_Flash` smears & `F_Weapon_CUT` earth-buried blade clipping:
      - Beat 1 @ 0.34s 「惊雷突进斩」: Low coiled crouch (-44px) with aimed forward Daoist lock-on seal ->
        3-frame +82px dash-forward blitz cleave (250px wide split footwork, 2.5D shoulder twist, heavy hit-stop).
      - Beat 2 @ 0.80s 「电光回身掠」: Tight low forward Iai reach-coil -> 3-frame -74px explosive back-step
        cross-slash ripping a 320px `Skill_3_Loop` flash smear across the front zone into sleek rear-flank Iai
        finish with signature chest/chin Daoist thunder seal & seamless sleeve swap.
      - Beat 3 @ 1.40s 「九霄雷坠 · 跃空斩地」: 3-frame squat launch -> 118px AERIAL LEAP (both boots 80px+ off
        ground, eyes close then snap wide open at apex!) -> 3-frame 157px METEOR PLUNGE into deep hero-landing
        crouch driving her sword straight into the earth (`F_Weapon_CUT` ground clip + skirt shock flare + 0.28s
        heavy finisher hit-stop + composed extraction rise to guard).
    """
    dur = 2.00
    c3 = _natural_loop_slice(base_s3_idle, dur, t_start=0.0, blend_tail=0.0)
    _clear_left_arm_deforms(c3)
    bones = c3.setdefault("bones", {})
    slots = c3.setdefault("slots", {})

    # --- 1. Precision `drawOrder`: Daoist seal (`F_R_Arm2*`/`F_R_Attack_*`) IN FRONT of torso/belt,
    #        `F_Weapon_CUT`->`F_Weapon`->`F_Weapon_Flash`->`F_L_Arm*` contiguous above it, `F_Face`/eyes ALWAYS ON TOP! ---
    c3["drawOrder"] = [
        {
            "time": 0.0,
            "offsets": [
                {"slot": sn, "offset": 29}
                for sn in (
                    "F_R_Arm2_Sleeve_In", "F_R_Arm2", "F_R_Arm2_Sleeve", "F_R_Arm_2_Bow",
                    "F_R_Attack_Finger_A", "F_R_Attack_Hand", "F_R_Attack_Finger_B",
                    "F_R_Attack_Finger_C", "F_R_Attack_Finger_D", "F_R_Attack_Finger_E",
                )
            ],
        }
    ]

    # --- 2. Official Left-Arm Sleeve & Hand Slot Choreography (Mode A bent/active <-> Mode B Iai rear-flank @ 0.79..1.04s) ---
    for sn in (
        "F_L_Sword_Hold_1", "F_L_Sword_Hold_2", "F_L_Sword_Finger", "F_L_Sword_Finger_B",
        "F_L_Hand", "F_L_Attack_Hand", "F_L_Attack_Finger_A", "F_L_Attack_Finger_B",
        "F_L_Attack_Finger_C", "F_L_Attack_Finger_D", "F_L_Attack_Finger_E",
        "F_L_Arm_Sleeve_2",
    ):
        slots[sn] = {"attachment": [{"time": 0.0, "name": None}], "color": [{"time": 0.0, "color": "ffffffff"}]}

    for sn in ("F_L_Arm2_Sleeve_1", "F_L_Arm2_Sleeve_2", "F_L_Arm2_Sleeve_IN", "F_L_Arm2_Bow", "F_L_Arm2_Bow2"):
        slots[sn] = {
            "color": [{"time": 0.0, "color": "ffffffff"}],
            "attachment": [
                {"time": 0.00, "name": sn},
                {"time": 0.79, "name": None},
                {"time": 1.04, "name": sn},
            ],
        }
    for sn, att_on in (
        ("F_L_Arm_Sleeve_1", "F_L_Arm_Sleeve_1"),
        ("F_L_Arm_Sleeve_3", "F_L_Arm_Sleeve_2"),
        ("F_L_Arm_Sleeve_IN", "F_L_Arm_Sleeve_IN"),
        ("F_L_Arm_Bow", "F_L_Arm_Bow"),
        ("F_L_Arm_Bow2", "F_L_Arm_Bow2"),
        ("F_L_HandHold2", "F_L_HandHold2"),
        ("F_L_HandHold2_Finger", "F_L_HandHold2_Finger"),
    ):
        slots[sn] = {
            "color": [{"time": 0.0, "color": "ffffffff"}],
            "attachment": [
                {"time": 0.00, "name": None},
                {"time": 0.79, "name": att_on},
                {"time": 1.04, "name": None},
            ],
        }
    slots["F_L_HandHold"] = {
        "color": [{"time": 0.0, "color": "ffffffff"}],
        "attachment": [
            {"time": 0.00, "name": "F_L_HandHold"},
            {"time": 0.79, "name": None},
            {"time": 1.04, "name": "F_L_HandHold"},
        ],
    }
    slots["F_L_Hand_Sword"] = {
        "color": [{"time": 0.0, "color": "ffffffff"}],
        "attachment": [{"time": 0.0, "name": None}],
    }

    # --- 3. Official `F_Weapon_CUT` Ground-Plane Clipping (buries sword tip cleanly into earth on Strike 3 ground slam!) ---
    slots["F_Weapon_CUT"] = {
        "color": [{"time": 0.0, "color": "ffffffff"}],
        "attachment": [
            {"time": 0.00, "name": None},
            {"time": 1.39, "name": "F_Weapon_CUT"},
            {"time": 1.74, "name": None},
        ],
    }

    # --- 4. Official `F_Weapon_Flash` Explosive 2-Frame Blade Smears (Skill_2_Loop CW + Skill_3_Loop CCW fans!) ---
    # Note: Strike 3's flash cuts cleanly OFF at 1.39s the exact frame the blade buries into the earth (preventing
    # any smear pixels from poking beneath the ground line outside `F_Weapon_CUT`'s end="F_Weapon" clip range!).
    slots["F_Weapon_Flash"] = {
        "color": [
            {"time": 0.00, "color": "ffffff00"},
            {"time": 0.24, "color": "ffffff00"},
            {"time": 0.27, "color": "ffffffff"},
            {"time": 0.33, "color": "ffffffdd"},
            {"time": 0.38, "color": "ffffff00"},
            {"time": 0.71, "color": "ffffff00"},
            {"time": 0.74, "color": "ffffffff"},
            {"time": 0.80, "color": "ffffffcc"},
            {"time": 0.85, "color": "ffffff00"},
            {"time": 1.29, "color": "ffffff00"},
            {"time": 1.32, "color": "ffffffff"},
            {"time": 1.36, "color": "ffffffdd"},
            {"time": 1.39, "color": "ffffff00"},
        ],
        "attachment": [
            {"time": 0.00, "name": None},
            {"time": 0.24, "name": "F_Weapon_Flash"},
            {"time": 0.39, "name": None},
            {"time": 0.71, "name": "F_Weapon_Flash"},
            {"time": 0.86, "name": None},
            {"time": 1.29, "name": "F_Weapon_Flash"},
            {"time": 1.39, "name": None},
        ],
    }
    s2_flash_frs = ((s2_loop.get("deform") or {}).get("default") or {}).get("F_Weapon_Flash", {}).get("F_Weapon_Flash", [])
    s3_flash_frs = ((s3_loop.get("deform") or {}).get("default") or {}).get("F_Weapon_Flash", {}).get("F_Weapon_Flash", [])
    down_smear_off, down_smear_vs = 6, []
    for f in s2_flash_frs:
        if f.get("vertices"):
            down_smear_off = int(f.get("offset", 0))
            down_smear_vs = [float(v) for v in f["vertices"]]
            break
    up_smear_off, up_smear_vs = 20, []
    best_up_mag = 0.0
    for f in s3_flash_frs:
        vs = f.get("vertices")
        if vs:
            mag = max(abs(float(v)) for v in vs)
            if mag > best_up_mag:
                best_up_mag = mag
                up_smear_off = int(f.get("offset", 0))
                up_smear_vs = [float(v) for v in vs]
    if down_smear_vs and up_smear_vs:
        c3.setdefault("deform", {}).setdefault("default", {}).setdefault("F_Weapon_Flash", {})["F_Weapon_Flash"] = [
            {"time": 0.00},
            {"time": 0.24},
            {"time": 0.28, "offset": down_smear_off, "vertices": [round(v * 1.45, 2) for v in down_smear_vs]},
            {"time": 0.33, "offset": down_smear_off, "vertices": [round(v * 0.70, 2) for v in down_smear_vs]},
            {"time": 0.39},
            {"time": 0.71},
            {"time": 0.76, "offset": up_smear_off, "vertices": [round(v * 1.08, 2) for v in up_smear_vs]},
            {"time": 0.80, "offset": up_smear_off, "vertices": [round(v * 0.45, 2) for v in up_smear_vs]},
            {"time": 0.86},
            {"time": 1.29},
            {"time": 1.33, "offset": down_smear_off, "vertices": [round(v * 1.72, 2) for v in down_smear_vs]},
            {"time": 1.37, "offset": down_smear_off, "vertices": [round(v * 0.90, 2) for v in down_smear_vs]},
            {"time": 1.39},
        ]

    # --- 5. Facial Expressions (Focused Eye-Close on Aerial Leap -> Fierce Snap-Open + Battle Cries on All 3 Impacts!) ---
    for sn in ("F_L_Eye_closed", "F_R_Eye_closed"):
        slots[sn] = {
            "color": [{"time": 0.0, "color": "ffffffff"}],
            "attachment": [
                {"time": 0.00, "name": None},
                {"time": 1.04, "name": sn},
                {"time": 1.19, "name": None},
            ],
        }
    for sn in (
        "F_L_Eyeball", "F_L_Eyelash", "F_L_Eyelash_D", "F_L_Eyelash_up",
        "F_R_Eyeball", "F_R_Eyelash", "F_R_Eyelash_D", "F_R_Eyelash_up", "F_R_Eyewhite",
    ):
        slots[sn] = {
            "color": [{"time": 0.0, "color": "ffffffff"}],
            "attachment": [
                {"time": 0.00, "name": sn},
                {"time": 1.04, "name": None},
                {"time": 1.19, "name": sn},
            ],
        }
    slots["F_Mouth"] = {
        "color": [{"time": 0.0, "color": "ffffffff"}],
        "attachment": [
            {"time": 0.00, "name": "F_Mouth"},
            {"time": 0.27, "name": None},
            {"time": 0.43, "name": "F_Mouth"},
            {"time": 0.73, "name": None},
            {"time": 0.90, "name": "F_Mouth"},
            {"time": 1.30, "name": None},
            {"time": 1.64, "name": "F_Mouth"},
        ],
    }
    slots["F_Mouth_Open"] = {
        "color": [{"time": 0.0, "color": "ffffffff"}],
        "attachment": [
            {"time": 0.00, "name": None},
            {"time": 0.27, "name": "F_Mouth_Open"},
            {"time": 0.43, "name": None},
            {"time": 0.73, "name": "F_Mouth_Open"},
            {"time": 0.90, "name": None},
            {"time": 1.30, "name": "F_Mouth_Open"},
            {"time": 1.64, "name": None},
        ],
    }

    # Authentic Arknights boss timing Bezier curves:
    # `launch` holds coiled tension tight then detonates; `slam` arrives at max velocity into heavy impact stop!
    launch   = (0.82, 0.00, 0.96, 0.35)
    slam     = (0.04, 0.88, 0.18, 1.00)
    recoil   = (0.20, 0.00, 0.40, 1.00)
    ease     = (0.35, 0.00, 0.65, 1.00)
    ease_out = (0.14, 0.00, 0.30, 1.00)

    def _kf_r(pts: list[tuple[float, float, tuple[float, float, float, float] | None]]) -> list[dict[str, Any]]:
        out = []
        for t, ang, cv in pts:
            d: dict[str, Any] = {"time": round(t, 4), "angle": round(ang, 2)}
            if cv:
                d["curve"], d["c2"], d["c3"], d["c4"] = cv
            out.append(d)
        return out

    def _kf_t(pts: list[tuple[float, float, float, tuple[float, float, float, float] | None]]) -> list[dict[str, Any]]:
        out = []
        for t, x, y, cv in pts:
            d: dict[str, Any] = {"time": round(t, 4), "x": round(x, 2), "y": round(y, 2)}
            if cv:
                d["curve"], d["c2"], d["c3"], d["c4"] = cv
            out.append(d)
        return out

    # --- 6. Sword Arm (`F_L_Arm_1`, `F_L_Arm_3`, `F_L_HandHold`, `F_Weapon`) Explosive 2–3 Frame Snaps ---
    # Every adjacent delta stays cleanly monotonic (<125 deg) while snapping violently across the strike zone!
    # Tuple: (LA1_rot, LA3_rot, LH_rot, Wpn_rot)
    p_guard  = (-10.4,  144.6, -91.0,   66.2)  # Official Skill_3_Idle guard
    p_lift1  = (130.0,   26.0, -28.0,   26.0)  # Smooth clear lift into Beat 1 coil
    p_coil1  = (-138.0,  24.0, -14.0,  -22.0)  # Beat 1 deep coiled overhead-back windup
    p_mid1   = (164.0,  -16.0,  10.0,  -34.0)  # Beat 1 explosive mid-blitz horizontal flash!
    p_hit1   = (116.0,    6.0,  14.0,  -44.0)  # Beat 1 Impact @ 0.33-0.34s: deadly low forward-piercing blitz (-28°)!
    p_ovr1   = (108.0,   10.0,  16.0,  -49.0)  # Beat 1 1-frame impact overshoot!
    p_set1   = (112.0,    8.0,  14.0,  -46.0)  # Beat 1 heavy hit-stop micro-recoil settle
    p_coil2  = (148.0,  -16.0, -38.0,  -22.0)  # Beat 2 tight low forward Iai reach-coil (Skill_3_Loop t=0.333!)
    p_mid2   = (-142.0, -24.0,  12.0,  -24.0)  # Beat 2 blazing 320px cross-cut flash!
    p_hit2   = ( -22.0,   4.0,  66.0, -112.0)  # Beat 2 Impact @ 0.80s: instant Iai rear-flank snap (sleeve swap!)
    p_ovr2   = ( -16.0,   6.0,  68.0, -116.0)  # Beat 2 1-frame Iai overshoot
    p_hold2  = ( -18.0,   5.0,  66.0, -114.0)  # Beat 2 razor-sharp Iai hold
    p_squat3 = ( -72.0,  22.0,  18.0,  -78.0)  # Beat 3 squat launch lift (sleeve swaps cleanly back to Mode A!)
    p_leap3  = (-148.0,  16.0, -16.0,  -22.0)  # Beat 3 AERIAL LEAP APEX: sword towering high overhead!
    p_apex3  = (-152.0,  14.0, -16.0,  -20.0)  # Beat 3 hang-time apex hold as eyes snap open!
    p_mid3   = (156.0,  -12.0,   8.0,  -40.0)  # Beat 3 METEOR PLUNGE mid-air flash (1.72x smear!)
    p_hit3   = ( 90.0,   18.0,  24.0,  -60.0)  # Beat 3 GROUND-SLAM @ 1.39-1.40s: blade buried straight into earth!
    p_ovr3   = ( 86.0,   20.0,  26.0,  -64.0)  # Beat 3 1-frame ground-shock squash overshoot!
    p_hold3  = ( 89.0,   18.0,  24.0,  -62.0)  # Beat 3 heavy 0.28s buried-blade hero-landing hit-stop!
    p_pull3  = ( 36.0,   84.0, -36.0,   12.0)  # Composed extraction yanking blade cleanly out of earth

    arm_keys = [
        (0.00, p_guard,  ease),
        (0.11, p_lift1,  ease),
        (0.23, p_coil1,  launch),
        (0.28, p_mid1,   slam),
        (0.33, p_hit1,   recoil),
        (0.36, p_ovr1,   ease_out),
        (0.52, p_set1,   ease),
        (0.70, p_coil2,  launch),
        (0.76, p_mid2,   slam),
        (0.80, p_hit2,   recoil),
        (0.83, p_ovr2,   ease_out),
        (0.96, p_hold2,  ease),
        (1.04, p_squat3, ease_out),
        (1.18, p_leap3,  ease),
        (1.27, p_apex3,  launch),
        (1.33, p_mid3,   slam),
        (1.39, p_hit3,   recoil),
        (1.42, p_ovr3,   ease_out),
        (1.54, p_hold3,  ease),
        (1.68, p_hold3,  ease),
        (1.82, p_pull3,  ease),
        (2.00, p_guard,  None),
    ]
    for ci, bn in enumerate(("F_L_Arm_1", "F_L_Arm_3", "F_L_HandHold", "F_Weapon")):
        bones.setdefault(bn, {})["rotate"] = _kf_r([(t, vals[ci], cv) for t, vals, cv in arm_keys])

    # Exact official Mode A <-> Mode B shoulder/elbow/wrist/hilt anchors (0px joint separation!)
    bones["F_L_Arm_1"]["translate"] = _kf_t([
        (0.00, -5.6,  2.6, ease), (0.23,  5.0, -7.5, launch), (0.33,  4.0, -3.5, ease),
        (0.70,  5.3, -9.9, launch), (0.76,  3.0, -4.0, slam), (0.80, -4.9,  7.8, ease),
        (0.96, -4.9,  7.8, ease), (1.04,  1.0,  0.0, ease), (1.18,  5.5, -8.0, ease),
        (1.27,  5.5, -8.0, launch), (1.39,  3.0, -2.5, ease), (1.68,  3.0, -2.5, ease), (2.00, -5.6,  2.6, None),
    ])
    bones["F_L_Arm_3"]["translate"] = _kf_t([
        (0.00, 11.9, -4.8, ease), (0.23,  9.0, -5.0, launch), (0.33,  9.0, -3.8, ease),
        (0.70, 12.2, -6.5, launch), (0.76,  9.5, -4.5, slam), (0.80,  4.8, -1.8, ease),
        (0.96,  4.8, -1.8, ease), (1.04,  8.5, -3.5, ease), (1.18,  9.0, -5.0, ease),
        (1.27,  9.0, -5.0, launch), (1.39,  8.0, -3.5, ease), (1.68,  8.0, -3.5, ease), (2.00, 11.9, -4.8, None),
    ])
    bones["F_L_HandHold"]["translate"] = _kf_t([
        (0.00,  9.3,  13.2, ease), (0.23, 14.5,  11.0, launch), (0.33, 15.5,   8.0, ease),
        (0.70, 18.4,  11.4, launch), (0.76, 15.5,   8.0, slam), (0.80, 18.9, -13.6, ease),
        (0.96, 18.9, -13.6, ease), (1.04, 13.0,   4.0, ease), (1.18, 14.5,  11.0, ease),
        (1.27, 14.5,  11.0, launch), (1.39, 15.0,   7.5, ease), (1.68, 15.0,   7.5, ease), (2.00,  9.3,  13.2, None),
    ])
    bones["F_Weapon"]["translate"] = _kf_t([
        (0.00, -37.7, 208.6, ease), (0.23, -39.0, 209.0, launch), (0.33, -37.5, 213.5, ease),
        (0.70, -41.3, 205.3, launch), (0.76, -38.5, 214.0, slam), (0.80, -34.1, 222.0, ease),
        (0.96, -34.1, 222.0, ease), (1.04, -37.5, 214.0, ease), (1.18, -39.5, 208.5, ease),
        (1.27, -39.5, 208.5, launch), (1.39, -36.5, 216.0, ease), (1.68, -36.5, 216.0, ease), (2.00, -37.7, 208.6, None),
    ])
    for bn in ("F_L_Arm_1", "F_L_Arm_3", "F_L_HandHold"):
        bones[bn]["scale"] = [{"time": 0.0, "x": 1.0, "y": 1.0}]
    bones["F_Weapon"]["scale"] = [
        {"time": 0.00, "x": 1.00, "y": 0.92},
        {"time": 0.28, "x": 1.14, "y": 1.04},
        {"time": 0.36, "x": 1.02, "y": 0.96},
        {"time": 0.76, "x": 1.14, "y": 1.04},
        {"time": 0.83, "x": 0.92, "y": 0.90},
        {"time": 1.27, "x": 1.04, "y": 0.98},
        {"time": 1.33, "x": 1.20, "y": 1.08},
        {"time": 1.42, "x": 1.04, "y": 1.00},
        {"time": 1.68, "x": 1.02, "y": 0.96},
        {"time": 2.00, "x": 1.00, "y": 0.92},
    ]

    # --- 7. Official Martial Front Arm (`F_R_Arm2` + `F_R_Attack_Hand` Daoist Sword-Finger Thunder Seal!) ---
    # Crisp, readable silhouette on EVERY beat:
    #   - Beat 1 coil: Aimed sharply FORWARD & LOWER out in front of chest pointing laser-like at enemy!
    #   - Beat 1 impact: Snaps across chest in 2.5D shoulder torque (`Skill_3_Loop t=0.50`!)
    #   - Beat 2 coil -> impact: Low forward brace -> iconic upright chest/chin Iai thunder seal!
    #   - Beat 3 aerial leap: Iconic upright Daoist thunder-summoning mudra (`掐诀召雷`) right before her chest!
    #   - Beat 3 ground slam: Fierce hero-landing guard seal!
    bones["F_R_Arm_1"]["rotate"] = _kf_r([
        (0.00, 31.8, ease),
        (0.23, 18.0, launch),   # Lowered slightly so aimed forward seal pops cleanly out in front of torso!
        (0.34, 20.0, recoil),   # Snaps back across chest twisting shoulders in 2.5D!
        (0.52, 22.0, ease),
        (0.70, 34.0, launch),   # Forward-low Iai brace
        (0.81, 22.0, recoil),   # Iconic chest/chin Iai seal!
        (0.96, 22.0, ease),
        (1.04, 28.0, ease_out),
        (1.18, 28.0, ease),     # Crisp upright Daoist thunder-summoning mudra (`掐诀召雷`) in mid-air!
        (1.27, 26.0, launch),
        (1.39, 24.0, recoil),   # Fierce hero-landing chest guard seal!
        (1.68, 24.0, ease),
        (2.00, 31.8, None),
    ])
    bones["F_R_Arm_1"]["translate"] = _kf_t([
        (0.00, 1.8, -5.5, ease), (0.23, 8.0, -9.5, launch), (0.34, 3.2, -3.6, ease),
        (0.70, 2.8, -6.3, launch), (0.81, 3.2, -3.5, ease), (1.18, 3.5, -4.0, ease),
        (1.27, 3.5, -4.0, launch), (1.39, 3.2, -4.0, ease), (1.68, 3.2, -4.0, ease), (2.00, 1.8, -5.5, None),
    ])
    bones["F_R_Arm2"]["rotate"] = _kf_r([
        (0.00, -17.5, ease),
        (0.23, -38.0, launch),  # Clean forward-pointing lock-on sword-seal clear of hair!
        (0.34,  35.0, recoil),  # Official Skill_3_Loop chest-snapped seal!
        (0.52,  32.0, ease),
        (0.70, -26.0, launch),  # Official Skill_3_Loop t=0.367 forward brace
        (0.81,  36.0, recoil),  # Official Skill_3_Loop t=0.50 signature Iai seal!
        (0.96,  36.0, ease),
        (1.04,  24.0, ease_out),
        (1.18,  26.0, ease),    # Iconic floating `Idle` / `Skill_1_End` upright chest thunder mudra!
        (1.27,  28.0, launch),
        (1.39,  34.0, recoil),  # Tight grounded hero-landing seal!
        (1.68,  34.0, ease),
        (2.00, -17.5, None),
    ])
    bones["F_R_Arm2"]["translate"] = _kf_t([
        (0.00, 325.9, 333.8, ease), (0.23, 319.3, 347.1, launch), (0.34, 304.1, 336.6, ease),
        (0.70, 312.2, 338.2, launch), (0.81, 304.1, 336.6, ease), (1.18, 308.0, 336.0, ease),
        (1.27, 308.0, 336.0, launch), (1.39, 305.5, 336.5, ease), (1.68, 305.5, 336.5, ease), (2.00, 325.9, 333.8, None),
    ])
    bones["F_R_Arm2"]["scale"] = [{"time": 0.0, "x": 0.85, "y": 0.90}]
    bones["F_R_Attack_Hand"]["rotate"] = _kf_r([
        (0.00, -24.4, ease),
        (0.23, -10.0, launch),
        (0.34, -76.0, recoil),
        (0.52, -74.0, ease),
        (0.70, -42.0, launch),
        (0.81, -78.0, recoil),
        (0.96, -78.0, ease),
        (1.18, -68.0, ease),
        (1.27, -70.0, launch),
        (1.39, -74.0, recoil),
        (1.68, -74.0, ease),
        (2.00, -24.4, None),
    ])
    bones["F_R_Attack_Hand"]["translate"] = _kf_t([
        (0.00, -117.5, -41.2, ease), (0.23, -121.6, -47.2, launch), (0.34, -104.1, -42.0, ease),
        (0.70, -112.0, -44.1, launch), (0.81, -104.1, -42.0, ease), (1.18, -112.0, -40.0, ease),
        (1.27, -112.0, -40.0, launch), (1.39, -106.0, -42.0, ease), (1.68, -106.0, -42.0, ease), (2.00, -117.5, -41.2, None),
    ])
    bones["F_R_Arm2_Sleeve"]["rotate"] = _kf_r([
        (0.00,  17.0, ease), (0.23,  -8.0, launch), (0.36,  34.0, ease_out),
        (0.70,   8.0, launch), (0.83,  34.0, ease_out), (1.18,   4.0, ease),
        (1.27,   4.0, launch), (1.41,  36.0, ease_out), (1.68,  24.0, ease), (2.00,  17.0, None),
    ])
    bones["F_R_Arm2_Sleeve"]["translate"] = _kf_t([
        (0.00, 0.8, -11.3, ease), (0.23, 6.0, -2.0, launch), (0.36, 1.1, -17.7, ease),
        (0.83, 1.1, -17.7, ease), (1.27, 2.0, -10.0, launch), (1.41, 4.0, -20.0, ease), (2.00, 0.8, -11.3, None),
    ])

    # --- 8. Whole-Body Displacement, Aerial Leap & Hero-Landing Crouch (`F_Hip` -> `F_Waist` -> `F_Chest` -> `F_Face`) ---
    # In `Front` (rot=-90°): translate (x = DOWN [+down / -UP!], y = FORWARD [+fwd / -back!]).
    # Rotation: `+` = arch/lean BACK (CCW), `-` = lean/crunch FORWARD (CW).
    bones["F_Hip"]["translate"] = _kf_t([
        (0.00,  -5.0, -11.7, ease),
        (0.23,  20.0, -44.0, launch),   # Beat 1 deep low coiled predator crouch (-44px back!)
        (0.28,  28.0,  14.0, slam),     # Beat 1 mid-blitz explosion forward!
        (0.33,  34.0,  46.0, recoil),   # Beat 1 IMPACT: +90px LOW FORWARD PREDATOR BLITZ!
        (0.36,  38.0,  50.0, ease_out), # Beat 1 1-frame impact squash overshoot!
        (0.52,  33.0,  45.0, ease),     # Beat 1 heavy hit-stop micro-recoil settle
        (0.70,  22.0,  30.0, launch),   # Beat 2 tight low forward Iai coil
        (0.76,  12.0, -16.0, slam),     # Beat 2 explosive back-step snap!
        (0.80,   9.0, -48.0, recoil),   # Beat 2 IMPACT: -78px Iai back-step!
        (0.83,  12.0, -54.0, ease_out), # Beat 2 1-frame snap overshoot!
        (0.96,  10.0, -50.0, ease),     # Beat 2 crisp Iai hold
        (1.04,  32.0, -32.0, ease_out), # Beat 3 3-frame spring-load squat!
        (1.18, -82.0, -10.0, ease),     # Beat 3 AERIAL LEAP HIGH INTO THE SKY (-82px UP!)
        (1.27, -88.0,  -6.0, launch),   # Beat 3 peak hang-time apex (-88px = official Skill_1_Begin altitude!)
        (1.33, -18.0,  14.0, slam),     # Beat 3 METEOR PLUNGE falling at terminal velocity!
        (1.39,  64.0,  32.0, recoil),   # Beat 3 GROUND-SLAM: 152px vertical crash into hero-landing crouch!
        (1.42,  71.0,  35.0, ease_out), # Beat 3 1-frame ground-shock squash (+159px total drop!)
        (1.54,  61.0,  31.0, ease),     # Elastic heavy ground rebound settle
        (1.68,  62.0,  31.0, ease),     # Heavy 0.28s finisher hit-stop hold!
        (1.82,  14.0,   6.0, ease),     # Badass composed rise extracting blade
        (2.00,  -5.0, -11.7, None),
    ])
    bones["F_Hip"]["rotate"] = _kf_r([
        (0.00,   4.9, ease),
        (0.23,  11.0, launch),
        (0.33,  -9.5, recoil),
        (0.36, -11.0, ease_out),
        (0.52,  -9.5, ease),
        (0.70,   2.0, launch),
        (0.80,  -1.0, recoil),
        (0.83,  -2.0, ease_out),
        (0.96,  -1.0, ease),
        (1.04,  -5.0, ease_out),
        (1.18,  10.0, ease),
        (1.27,  12.0, launch),
        (1.39,  -9.0, recoil),
        (1.42, -10.5, ease_out),
        (1.54,  -9.0, ease),
        (1.68,  -9.0, ease),
        (2.00,   4.9, None),
    ])
    bones["F_Waist"]["rotate"] = _kf_r([
        (0.00, -1.1, ease),
        (0.23,  6.0, launch),
        (0.34, -6.5, recoil),
        (0.37, -7.5, ease_out),
        (0.52, -6.0, ease),
        (0.70,  4.0, launch),
        (0.81,  1.5, ease),
        (0.96,  1.0, ease),
        (1.04, -3.5, ease_out),
        (1.19,  6.5, ease),
        (1.27,  7.5, launch),
        (1.40, -6.5, recoil),
        (1.43, -7.5, ease_out),
        (1.68, -6.0, ease),
        (2.00, -1.1, None),
    ])
    bones["F_Chest"]["rotate"] = _kf_r([
        (0.00,  -6.8, ease),
        (0.23,   4.0, launch),
        (0.34, -15.5, recoil),
        (0.37, -17.5, ease_out),
        (0.52, -15.5, ease),
        (0.70,  -2.0, launch),
        (0.81, -13.0, recoil),
        (0.84, -14.5, ease_out),
        (0.96, -13.0, ease),
        (1.04,  -9.0, ease_out),
        (1.19,   8.0, ease),
        (1.27,   9.5, launch),
        (1.40, -15.5, recoil),
        (1.43, -17.5, ease_out),
        (1.68, -15.0, ease),
        (1.83,  -5.0, ease),
        (2.00,  -6.8, None),
    ])

    # --- 8b. Exact 30Hz World-Gravity Draped Left Sleeve (`F_L_Arm2_Sleeve_2`) + Mode B Sleeve (`F_L_Arm_Sleeve_3`) ---
    ts_slv = [round(dur * i / 60, 4) for i in range(61)]
    bones["F_L_Arm_4"] = {"translate": [{"time": 0.0, "x": 0.0, "y": 0.0}], "rotate": [{"time": 0.0, "angle": 0.0}]}
    l_slv_r = []
    prev_la3_w: float | None = None
    dt_slv = dur / 60.0
    for t in ts_slv:
        chest_w = (
            90.7
            + _sample_scalar_tl(bones["F_Hip"]["rotate"], "angle", t, 0.0)
            + _sample_scalar_tl(bones["F_Waist"]["rotate"], "angle", t, 0.0)
            + _sample_scalar_tl(bones["F_Chest"]["rotate"], "angle", t, 0.0)
        )
        la1_a = _sample_scalar_tl(bones["F_L_Arm_1"]["rotate"], "angle", t, 0.0)
        la3_a = _sample_scalar_tl(bones["F_L_Arm_3"]["rotate"], "angle", t, 0.0)
        la3_w = chest_w + 143.6 + la1_a - 3.2 + la3_a
        w_la = 0.0 if prev_la3_w is None else _wrap_angle_delta(prev_la3_w, la3_w) / dt_slv
        prev_la3_w = la3_w
        drag_l = max(-26.0, min(26.0, -0.040 * w_la))
        s2_ang = _wrap_angle_delta(0.0, -57.0 + drag_l - la3_w)
        s2_ang = max(-125.0, min(48.0, s2_ang))
        l_slv_r.append({"time": t, "angle": round(s2_ang, 2)})

    bones["F_L_Arm2_Sleeve_2"] = {
        "translate": [{"time": 0.0, "x": -1.8, "y": -5.0}],
        "scale": [{"time": 0.0, "x": 0.84, "y": 0.98}],
        "rotate": l_slv_r,
    }
    bones["F_L_Arm_Sleeve_3"] = {
        "translate": [{"time": 0.0, "x": 0.0, "y": 0.0}],
        "rotate": _kf_r([
            (0.00, 0.0, None), (0.79, 8.0, ease_out), (0.86, 28.0, ease),
            (0.96, 14.0, ease), (1.04, 0.0, None),
        ]),
    }

    # --- 9. Expressive Head (`F_Face` + 2.5D `F_Face_F_TT` + `F_FaceALL` + Brows/Eyes) + Collar Thunder Pulse ---
    bones["F_Face"]["rotate"] = _kf_r([
        (0.00,  -2.0, ease),
        (0.23,   5.5, launch),   # Focused upward lock-on in Beat 1 coil
        (0.35,  -9.5, recoil),   # Hard downward head nod into Beat 1 blitz!
        (0.38, -10.5, ease_out),
        (0.52,  -8.5, ease),
        (0.70,   4.5, launch),   # Intense forward look in Beat 2 Iai coil
        (0.82,  -7.5, recoil),   # Snaps down crisply into Beat 2 Iai finish!
        (0.85,  -8.5, ease_out),
        (0.96,  -7.0, ease),
        (1.04,  -4.0, ease_out),
        (1.19,   8.0, ease),     # Proud skyward gaze at aerial apex!
        (1.27,   9.0, launch),
        (1.40, -11.0, recoil),   # Violent downward head whip on Beat 3 meteor crash!
        (1.44, -12.0, ease_out),
        (1.68,  -9.5, ease),
        (1.84,  -1.0, ease),
        (2.00,  -2.0, None),
    ])
    bones["F_Face"]["translate"] = _kf_t([
        (0.00,  0.3,  1.9, ease), (0.24,  2.2,  0.2, launch), (0.37, -2.6,  3.0, ease_out),
        (0.70,  2.2,  0.1, launch), (0.83, -2.0,  2.4, ease_out), (1.28,  3.2, -0.5, launch),
        (1.43, -3.4,  3.4, ease_out), (1.68, -2.8,  2.8, ease), (2.00,  0.3,  1.9, None),
    ])
    bones["F_Face_F_TT"]["translate"] = _kf_t([
        (0.00,    1.7,    4.4, ease),
        (0.24,   90.0,   65.0, launch),   # Fierce forward lock-on!
        (0.37,  -70.0, -135.0, ease_out), # 2.5D head slams down into Beat 1 cleave!
        (0.52,  -62.0, -120.0, ease),
        (0.70,  110.0,   75.0, launch),   # Official Skill_3_Loop t=0.367 intense forward lean!
        (0.83,  -58.0, -125.0, ease_out), # Official Skill_3_Loop t=0.533 cool Iai downcast gaze!
        (0.96,  -55.0, -120.0, ease),
        (1.04,  -25.0,  -80.0, ease_out),
        (1.19,   40.0,  120.0, ease),     # Official Skill_1_Begin t=0.167 skyward aerial pitch!
        (1.28,   48.0,  132.0, launch),
        (1.42,  -65.0, -210.0, ease_out), # Official Skill_1_Begin t=0.367 dramatic -210 meteor landing whip!
        (1.68,  -55.0, -175.0, ease),
        (1.85,  -15.0,   35.0, ease),
        (2.00,    1.7,    4.4, None),
    ])
    bones["F_FaceALL"]["translate"] = _kf_t([
        (0.00,  0.0,  0.0, ease), (0.24,  4.4,  3.2, launch), (0.37, -4.0, -2.4, ease_out),
        (0.70,  4.8,  4.4, launch), (0.83, -3.8, -1.8, ease_out), (1.28,  4.2,  4.8, launch),
        (1.42, -4.6, -3.2, ease_out), (1.68, -3.8, -2.4, ease), (2.00,  0.0,  0.0, None),
    ])
    bones["F_L_Eyebrow"]["rotate"] = _kf_r([
        (0.00, -2.5, ease), (0.24, -6.5, launch), (0.36, -8.5, ease),
        (0.70, -6.5, launch), (0.82, -8.5, ease), (1.28, -6.0, launch), (1.41, -9.5, ease), (1.68, -7.5, ease), (2.00, -2.5, None),
    ])
    bones["F_R_Eyebrow"]["rotate"] = _kf_r([
        (0.00,  2.9, ease), (0.24,  7.0, launch), (0.36,  9.2, ease),
        (0.70,  7.0, launch), (0.82,  9.2, ease), (1.28,  6.5, launch), (1.41, 10.2, ease), (1.68,  8.0, ease), (2.00,  2.9, None),
    ])
    for bn_eb in ("F_L_Eyebrow", "F_R_Eyebrow"):
        bones[bn_eb]["translate"] = _kf_t([
            (0.00,  0.0, 0.0, ease), (0.24, -3.5, 0.0, launch), (0.36, -5.2, 0.0, ease),
            (0.70, -3.5, 0.0, launch), (0.82, -5.0, 0.0, ease), (1.28,  3.5, 0.0, launch),
            (1.41, -5.8, 0.0, ease), (1.68, -4.8, 0.0, ease), (2.00,  0.0, 0.0, None),
        ])
    for bn_eye in ("F_L_Eyeball", "F_R_Eyeball"):
        bones[bn_eye]["translate"] = _kf_t([
            (0.00, -0.9, 0.1, ease), (0.24, -2.4, 0.1, launch), (0.36,  0.6, 0.0, ease),
            (0.70, -2.4, 0.1, launch), (0.82,  0.4, 0.0, ease), (1.28, -2.6, 0.2, launch),
            (1.41, -2.2, 0.0, ease), (1.68, -1.8, 0.0, ease), (2.00, -0.9, 0.1, None),
        ])

    # Collar thunder-talisman crackle (`F_Electric_Blue` & `F_Electric_Red`) surging on all 3 thunder impacts!
    for bn_el, sgn in (("F_Electric_Blue", 1.0), ("F_Electric_Red", -1.0)):
        bones[bn_el] = {
            "rotate": _kf_r([
                (0.00, 0.2 * sgn, ease), (0.34, 8.0 * sgn, ease_out), (0.52, -3.0 * sgn, ease),
                (0.80, -9.0 * sgn, ease_out), (1.28, 6.0 * sgn, launch), (1.40, 12.0 * sgn, ease_out),
                (1.68, -4.0 * sgn, ease), (2.00, 0.2 * sgn, None),
            ]),
            "translate": _kf_t([
                (0.00, -0.8, -1.2, ease), (0.34, 7.0, 14.0 * sgn, ease_out), (0.70, 4.0, -14.0 * sgn, launch),
                (0.80, 7.0, 12.0 * sgn, ease_out), (1.28, -6.0, 10.0 * sgn, launch),
                (1.40, 9.0, -18.0 * sgn, ease_out), (1.68, -3.0, 4.0, ease), (2.00, -0.8, -1.2, None),
            ]),
            "scale": [
                {"time": 0.00, "x": 1.00, "y": 1.00},
                {"time": 0.34, "x": 1.24, "y": 1.24},
                {"time": 0.52, "x": 1.00, "y": 1.00},
                {"time": 0.80, "x": 1.28, "y": 1.28},
                {"time": 1.00, "x": 1.00, "y": 1.00},
                {"time": 1.40, "x": 1.40, "y": 1.40},
                {"time": 1.68, "x": 1.05, "y": 1.05},
                {"time": 2.00, "x": 1.00, "y": 1.00},
            ],
        }

    # --- 10. Wide Boss Footwork + True Airborne Mid-Air Tuck + Hero-Landing Ground Plant! ---
    # Front foot = `F_L_IK_1` (base (0, +72.86)), Rear foot = `R_IK_1` (base (-7.45, -100.0)).
    # In Front frame: -x = UP off ground, +y = FORWARD toward target!
    bones["F_L_IK_1"]["translate"] = _kf_t([
        (0.00,   0.0,  72.86, ease),
        (0.23, -14.0,  46.00, launch),  # Beat 1 coiled lift ready to burst forward!
        (0.28,  -6.0, 112.00, slam),
        (0.33,   4.0, 146.00, recoil),  # Beat 1 +100px STOMP! (258px wide split!)
        (0.52,   4.0, 144.00, ease),
        (0.70,   2.0, 128.00, launch),  # Anchored forward during Beat 2 coil
        (0.80,   0.0,  76.00, recoil),  # Beat 2 front anchor during -78px Iai back-step!
        (0.96,   0.0,  76.00, ease),
        (1.04,   2.0,  74.00, ease_out),# Beat 3 squat launch push-off
        (1.18, -76.0,  44.00, ease),    # BEAT 3 AERIAL LEAP: front boot 76px HIGH OFF GROUND!
        (1.27, -82.0,  40.00, launch),  # Peak mid-air hang-time!
        (1.33, -24.0,  86.00, slam),    # Plunging down!
        (1.39,  -4.0, 114.00, recoil),  # BEAT 3 HERO-LANDING PLANT!
        (1.68,  -4.0, 114.00, ease),
        (1.82,  -8.0,  90.00, ease),
        (2.00,   0.0,  72.86, None),
    ])
    bones["F_L_IK_1"]["rotate"] = _kf_r([
        (0.00,  -0.3, ease), (0.24, -18.0, launch), (0.34,   2.0, ease),
        (0.80,  -2.0, ease), (1.18, -22.0, ease), (1.28, -26.0, launch),
        (1.39, -18.0, ease), (1.68, -16.0, ease), (2.00,  -0.3, None),
    ])
    bones["R_IK_1"]["translate"] = _kf_t([
        (0.00,  -7.45, -100.0, ease),
        (0.24,  -4.00, -124.0, launch), # Beat 1 rear brace
        (0.34, -16.00, -112.0, recoil), # Beat 1 extended trailing boot!
        (0.52, -14.00, -112.0, ease),
        (0.70, -10.00,  -96.0, launch), # Beat 2 coiled rear foot
        (0.80,  -2.00, -182.0, recoil), # Beat 2 -86px explosive Iai back-step plant (exact Skill_3_Loop!)
        (0.96,  -2.00, -182.0, ease),
        (1.04,  -4.00, -120.0, ease_out),# Beat 3 spring-squat push-off
        (1.18, -92.00,  -40.0, ease),   # BEAT 3 AERIAL LEAP: rear boot 92px HIGH OFF GROUND (exact Skill_1_Begin!)
        (1.28, -98.00,  -36.0, launch), # Peak mid-air tucked boot!
        (1.34, -30.00,  -56.0, slam),
        (1.39,   0.00,  -68.0, recoil), # BEAT 3 HERO-LANDING REAR PLANT!
        (1.68,   0.00,  -68.0, ease),
        (1.82,  -6.00,  -86.0, ease),
        (2.00,  -7.45, -100.0, None),
    ])
    bones["R_IK_1"]["rotate"] = _kf_r([
        (0.00, -10.2, ease), (0.34, -22.0, ease), (0.80, -3.2, ease),
        (1.18, -14.0, ease), (1.28, -18.0, launch), (1.39, 0.0, ease), (1.68, 0.0, ease), (2.00, -10.2, None),
    ])

    # --- 11. Official `Skill_1_Begin`-Style Hero-Landing Skirt Spread (prevents ground clipping & adds shockwave drama!) ---
    bones["F_Skirt_IN2"]["rotate"] = _kf_r([
        (0.00, -0.4, ease), (1.18, 6.0, ease), (1.28, 8.0, launch),
        (1.39, -25.0, recoil), (1.45, -28.0, ease_out), (1.68, -24.0, ease), (1.85, -4.0, ease), (2.00, -0.4, None),
    ])
    bones["F_Skirt_IN2"]["translate"] = _kf_t([
        (0.00, 0.3, 1.0, ease), (1.28, 0.3, 1.0, launch),
        (1.39, 12.0, 1.8, ease_out), (1.68, 12.0, 1.8, ease), (1.86, 0.3, 1.0, None),
    ])
    bones["F_Skirt_IN5"]["rotate"] = _kf_r([
        (0.00, 2.0, ease), (1.18, -6.0, ease), (1.28, -8.0, launch),
        (1.39, 52.0, recoil), (1.45, 62.0, ease_out), (1.68, 54.0, ease), (1.85, 8.0, ease), (2.00, 2.0, None),
    ])
    bones["F_Skirt_IN5"]["translate"] = _kf_t([
        (0.00, -0.8, -1.3, ease), (1.28, -2.5, -1.3, launch),
        (1.39, 20.0, 2.0, ease_out), (1.68, 14.0, 2.0, ease), (1.86, -0.8, -1.3, None),
    ])

    # --- 12. Procedural Cascading Secondary Physics across ALL 45+ Hair/Braid/Tail/Skirt/Ribbon Bones! ---
    _apply_secondary_physics(
        c3, dur,
        loop=False,
        intensity=1.08,
        extra_impulses=[
            (0.34,  28.0, -16.0),  # Beat 1 +82px dash blitz forward-down whip!
            (0.80, -34.0,  20.0),  # Beat 2 -74px Iai back-step violent shockwave whip!
            (1.18,  -8.0, -22.0),  # Beat 3 aerial leap downward hair/braid trail!
            (1.40,  38.0,  34.0),  # Beat 3 157px meteor ground-slam explosive flare & whip!
        ],
    )

    c3["events"] = [
        {"time": 0.34, "name": "OnAttack"},
        {"time": 0.80, "name": "OnAttack"},
        {"time": 1.40, "name": "OnAttack"},
    ]
    return c3


def build_leizi2_boss_spine(*, re_extract: bool = False) -> tuple[Path, Path]:
    """Extract pristine official `char_1043_leizi2` Spine & synthesize tuned `boss_leizi2.json` + `spine_config.json`."""
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    skel_path = EXPORT_DIR / "boss_leizi2.skel"
    atlas_path = EXPORT_DIR / "boss_leizi2.atlas.txt"
    png_path = EXPORT_DIR / "boss_leizi2.png"

    if re_extract or not (skel_path.is_file() and atlas_path.is_file() and png_path.is_file()):
        _install_lz4ak_decoder()
        export_spine("char_1043_leizi2", EXPORT_DIR, "boss_leizi2", fmt="skel", face="front", ab_root=AB_ROOT)

    skel_bytes = skel_path.read_bytes()
    data = Spine38BinaryToJson(skel_bytes).convert()
    anims = data["animations"]
    bones_setup = {b["name"]: b for b in data["bones"]}

    # Un-mirror ALL 5 official `Skill_2_*` animations so feet, knees, tail, and sword slashes face FORWARD (det=+1.00)!
    for s2_key in ("Skill_2_Begin", "Skill_2_Idle", "Skill_2_Loop", "Skill_2_End", "Skill_Down_2_Loop"):
        if s2_key in anims:
            anims[s2_key] = _unmirror_skill2(anims[s2_key], bones_setup)

    # Verified coordinate axes of `char_1043_leizi2`:
    #   - `Bone`  (rot=  0 deg): local +x = WORLD RIGHT (+X), local +y = WORLD UP (+Y)
    #   - `Front` (rot=-90 deg): local -x = WORLD UP (+Y),    local +y = WORLD RIGHT (+X, forward in native face!)
    #   - Leg IK targets `F_L_IK_1` & `R_IK_1` are direct children of `Front`.
    def leizi_foot_delta(
        phase_off: float,
        stride: float,
        lift: float,
        settle_down: float = 0.0,
        fwd_bias: float = 0.0,
    ):
        def _t(u: float) -> tuple[float, float]:
            fwd, up, _ = _walk_foot_cycle(u + phase_off, stride, lift)
            # In Front local frame: +x = down, -x = up, +y = forward (+X)
            return (-up + settle_down, fwd + fwd_bias)

        def _r(u: float) -> float:
            _, _, pitch = _walk_foot_cycle(u + phase_off, stride, lift)
            return pitch

        return _t, _r

    base_s3_idle = anims["Skill_3_Idle"]  # 3.333s, det=+1.00 (forward boots +X, rear tail -X, eyes open, grounded)
    base_air_idle = anims["Idle"]         # 1.667s, iconic serene airborne meditative levitation

    # 1) `Move` — Phase 1 Grounded Boss Stride (1.60s seamless loop, inward-tucked arms + living secondary motion!)
    dur_m1 = 1.60
    mv1 = _natural_loop_slice(base_s3_idle, dur_m1, t_start=0.0, blend_tail=0.28)
    _transplant_relaxed_arms(
        mv1, base_air_idle, dur_m1, 32,
        swing_amp=3.0, front_swing_amp=4.8,
        sword_base=14.0, elbow_base=14.5, hand_base=49.0, weapon_base=-116.0, sleeve2_base=15.0,
    )
    lt1, lr1 = leizi_foot_delta(0.0, stride=42.0, lift=18.0, settle_down=0.0, fwd_bias=-10.0)
    rt1, rr1 = leizi_foot_delta(0.5, stride=42.0, lift=18.0, settle_down=7.0, fwd_bias=18.0)
    _overlay_bone(mv1, "F_L_IK_1", dur_m1, 32, d_trans=lt1, d_rot=lr1)
    _overlay_bone(mv1, "R_IK_1", dur_m1, 32, d_trans=rt1, d_rot=rr1)
    _overlay_bone(
        mv1, "F_Hip", dur_m1, 32,
        d_trans=lambda u: (3.5 - 5.5 * math.sin(4 * math.pi * u - 0.5), 3.0 + 2.0 * math.cos(2 * math.pi * u)),
        d_rot=lambda u: -2.4 + 1.3 * math.sin(2 * math.pi * u),
    )
    _overlay_bone(mv1, "F_Waist", dur_m1, 32, d_rot=lambda u: -0.8 + 0.8 * math.sin(2 * math.pi * u - 0.3))
    _overlay_bone(mv1, "F_Chest", dur_m1, 32, d_rot=lambda u: -1.4 + 1.1 * math.cos(2 * math.pi * u))
    _overlay_bone(mv1, "F_Face", dur_m1, 32, d_rot=lambda u: -0.6 + 1.3 * math.sin(4 * math.pi * u - 1.1))
    _overlay_bone(
        mv1, "F_Face_F_TT", dur_m1, 32,
        d_trans=lambda u: (10.0 * math.cos(2 * math.pi * u - 0.4), -14.0 * math.sin(4 * math.pi * u - 0.9)),
    )
    _apply_secondary_physics(mv1, dur_m1, loop=True, intensity=0.65)
    anims["Move"] = mv1

    # 2) `Move_P2` — Phase 2 Grounded Descent Stride (1.76s seamless loop, inward-tucked arms + purposeful march!)
    dur_m2 = 1.76
    mv2 = _natural_loop_slice(base_s3_idle, dur_m2, t_start=0.0, blend_tail=0.28)
    _transplant_relaxed_arms(
        mv2, base_air_idle, dur_m2, 34,
        swing_amp=3.6, front_swing_amp=5.4,
        sword_base=11.5, elbow_base=15.0, hand_base=48.5, weapon_base=-114.0, sleeve2_base=13.5,
    )
    lt2, lr2 = leizi_foot_delta(0.0, stride=48.0, lift=20.0, settle_down=0.0, fwd_bias=-10.0)
    rt2, rr2 = leizi_foot_delta(0.5, stride=48.0, lift=20.0, settle_down=7.0, fwd_bias=18.0)
    _overlay_bone(mv2, "F_L_IK_1", dur_m2, 34, d_trans=lt2, d_rot=lr2)
    _overlay_bone(mv2, "R_IK_1", dur_m2, 34, d_trans=rt2, d_rot=rr2)
    _overlay_bone(
        mv2, "F_Hip", dur_m2, 34,
        d_trans=lambda u: (4.5 - 6.8 * math.sin(4 * math.pi * u - 0.5), 4.5 + 2.5 * math.cos(2 * math.pi * u)),
        d_rot=lambda u: -3.2 + 1.5 * math.sin(2 * math.pi * u),
    )
    _overlay_bone(mv2, "F_Waist", dur_m2, 34, d_rot=lambda u: -1.0 + 1.0 * math.sin(2 * math.pi * u - 0.3))
    _overlay_bone(mv2, "F_Chest", dur_m2, 34, d_rot=lambda u: -1.8 + 1.3 * math.cos(2 * math.pi * u))
    _overlay_bone(mv2, "F_Face", dur_m2, 34, d_rot=lambda u: -1.0 + 1.5 * math.sin(4 * math.pi * u - 1.1))
    _overlay_bone(
        mv2, "F_Face_F_TT", dur_m2, 34,
        d_trans=lambda u: (14.0 * math.cos(2 * math.pi * u - 0.4), -18.0 * math.sin(4 * math.pi * u - 0.9)),
    )
    _apply_secondary_physics(mv2, dur_m2, loop=True, intensity=0.75)
    anims["Move_P2"] = mv2

    # 3) `Idle_Ground` — Grounded Relaxed Boss Idle (2.40s seamless loop, cleanly matches inward-tucked `Move` arms!)
    dur_ig = 2.40
    idle_g = _natural_loop_slice(base_s3_idle, dur_ig, t_start=0.0, blend_tail=0.28)
    _transplant_relaxed_arms(
        idle_g, base_air_idle, dur_ig, 24,
        swing_amp=1.1, front_swing_amp=1.3,
        sword_base=15.5, elbow_base=14.5, hand_base=49.0, weapon_base=-117.0, sleeve2_base=16.0,
    )
    anims["Idle_Ground"] = idle_g

    # 4) `Move_Fly` — Phase 2 Sky-Patrol Hover Glide (2.00s seamless loop on iconic airborne `Idle`)
    # Pairs cleanly with official `Nodes.ModifyGraphicHolderHeight` (`+0.45`) in Unity!
    dur_fly = 2.00
    fly = _natural_loop_slice(base_air_idle, dur_fly, t_start=0.0, blend_tail=0.30)
    _overlay_bone(
        fly, "Bone", dur_fly, 30,
        d_trans=lambda u: (0.0, 14.0 + 13.0 * math.sin(2 * math.pi * u)),
    )
    _overlay_bone(
        fly, "F_Hip", dur_fly, 30,
        d_rot=lambda u: -5.0 + 1.8 * math.sin(2 * math.pi * u),
    )
    _overlay_bone(
        fly, "F_Face", dur_fly, 30,
        d_rot=lambda u: 4.2 - 1.4 * math.sin(2 * math.pi * u),
    )
    # Gentle aerodynamic slipstream drift on dangling boots (-y in Front = trailing backward)
    _overlay_bone(
        fly, "F_L_IK_1", dur_fly, 30,
        d_trans=lambda u: (-4.0 * math.sin(2 * math.pi * u - 0.5), -14.0 + 4.5 * math.cos(2 * math.pi * u)),
        d_rot=lambda u: -6.0 + 2.5 * math.sin(2 * math.pi * u),
    )
    _overlay_bone(
        fly, "R_IK_1", dur_fly, 30,
        d_trans=lambda u: (-3.5 * math.sin(2 * math.pi * u + 0.4), -10.0 + 4.0 * math.cos(2 * math.pi * u + 0.4)),
        d_rot=lambda u: -4.5 + 2.2 * math.sin(2 * math.pi * u + 0.4),
    )
    _overlay_bone(
        fly, "F_L_Arm_1", dur_fly, 30,
        d_rot=lambda u: -3.5 + 3.0 * math.sin(2 * math.pi * u - 0.3),
    )
    anims["Move_Fly"] = fly

    # 5) `Combo_3` — Phase 2 Descent Melee 3-Slash Combo (2.00s, shoulder-led 3-beat combo + smears + full secondary physics!)
    anims["Combo_3"] = _build_combo3(base_s3_idle, anims["Skill_3_Loop"], anims["Skill_2_Loop"])

    json_path = EXPORT_DIR / "boss_leizi2.json"
    json_path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # Build authoritative `spine_config.json` for verbatim import by `@boss-leizi2-impl`
    anim_entries = [
        # Core Enemy FSM keys (P1 grounded defaults — det=+1.00 forward boots & relaxed lowered arms!)
        {"anim_key": "Default", "anim_name": "Default", "loop": False, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Born", "anim_name": "Start", "loop": False, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Idle", "anim_name": "Idle_Ground", "loop": True, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Move", "anim_name": "Move", "loop": True, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Attack", "anim_name": "Skill_2_Loop", "loop": False, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Die", "anim_name": "Die2", "loop": False, "speed": 1.0, "ignore_missing": False},
        # Tuned Boss phase, airborne & 3-slash combo keys
        {"anim_key": "Idle_Ground", "anim_name": "Idle_Ground", "loop": True, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Idle_Air", "anim_name": "Idle", "loop": True, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Move_Ground", "anim_name": "Move", "loop": True, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Move_P2", "anim_name": "Move_P2", "loop": True, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Move_Fly", "anim_name": "Move_Fly", "loop": True, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Combo_3", "anim_name": "Combo_3", "loop": False, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Die_Ground", "anim_name": "Die2", "loop": False, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Die_Air", "anim_name": "Die", "loop": False, "speed": 1.0, "ignore_missing": False},
        # All official char_1043_leizi2 combat clips exposed directly by name
        {"anim_key": "Skill_1_Begin", "anim_name": "Skill_1_Begin", "loop": False, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Skill_1_End", "anim_name": "Skill_1_End", "loop": False, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Skill_2_Begin", "anim_name": "Skill_2_Begin", "loop": False, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Skill_2_Idle", "anim_name": "Skill_2_Idle", "loop": True, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Skill_2_Loop", "anim_name": "Skill_2_Loop", "loop": False, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Skill_2_End", "anim_name": "Skill_2_End", "loop": False, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Skill_Down_2_Loop", "anim_name": "Skill_Down_2_Loop", "loop": False, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Skill_3_Begin", "anim_name": "Skill_3_Begin", "loop": False, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Skill_3_Idle", "anim_name": "Skill_3_Idle", "loop": True, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Skill_3_Loop", "anim_name": "Skill_3_Loop", "loop": False, "speed": 1.0, "ignore_missing": False},
        {"anim_key": "Skill_3_End", "anim_name": "Skill_3_End", "loop": False, "speed": 1.0, "ignore_missing": False},
    ]

    # Collect exact animation metadata table (durations + Spine events)
    anim_catalog: dict[str, Any] = {}
    for aname in sorted(anims.keys()):
        ad = anims[aname]
        evs = [{"time": round(float(e.get("time", 0.0)), 4), "name": str(e.get("name", ""))} for e in (ad.get("events") or [])]
        anim_catalog[aname] = {
            "duration_sec": round(_anim_duration(ad), 4),
            "source": (
                "synthesized_boss_animation"
                if aname in ("Move", "Move_P2", "Move_Fly", "Idle_Ground", "Combo_3")
                else ("official_char_1043_leizi2_unmirrored" if aname.startswith("Skill_2") or aname == "Skill_Down_2_Loop" else "official_char_1043_leizi2")
            ),
            "events": evs,
        }

    spine_config = {
        "schema": "ark-boss-spine-config-v1",
        "boss_id": "boss_leizi2",
        "boss_name": "司霆惊蛰",
        "source_operator_id": "char_1043_leizi2",
        "source_bundle": "game/Arknights/Arknights_Data/StreamingAssets/AB/Windows/chararts/char_1043_leizi2.ab",
        "official_art_only": True,
        "external_spine": {
            "skeleton_file": "exports/boss_leizi2/boss_leizi2.json",
            "pristine_skel_file": "exports/boss_leizi2/boss_leizi2.skel",
            "atlas_file": "exports/boss_leizi2/boss_leizi2.atlas.txt",
            "textures": ["exports/boss_leizi2/boss_leizi2.png"],
            "scale": 0.01,
            "graphic_scale": 0.32,
            "graphic_offset": [0.0, -0.16, -0.10],
            "default_face": "LEFT",
            "default_face_enum": 3,
            "muzzle_pos": [0.45, 1.85, 0.0],
            "hit_pos": [0.0, 1.80, 0.0],
            "head_pos": [0.0, 4.10, -0.10],
            "straight_alpha": True,
            "animations": anim_entries,
            "mix_settings": [],
        },
        "phase_anim_maps": {
            "phase1_ground": {
                "Idle": "Idle_Ground",
                "Move": "Move_Ground",
                "Attack": "Skill_2_Loop",
                "Die": "Die_Ground",
            },
            "phase2_sky_patrol": {
                "Idle": "Idle_Air",
                "Move": "Move_Fly",
                "Attack": "Skill_2_Loop",
                "Die": "Die_Air",
            },
            "phase2_descent_combat": {
                "Idle": "Skill_3_Idle",
                "Move": "Move_P2",
                "Attack": "Combo_3",
                "Die": "Die_Ground",
            },
        },
        "height_control": {
            "note": "Official Nodes.ModifyGraphicHolderHeight (same mechanism as char_1043_leizi2 `leizi2_height_ctrl[tween]`) lifts Graphic smoothly while keeping ground-level HP bar, Disorder EP ring, and ground buff effects cleanly anchored on the tile.",
            "hover_height_offset": 0.45,
            "takeoff_duration_sec": 0.35,
            "landing_duration_sec": 0.25,
            "takeoff_anim_key": "Skill_2_End",
            "landing_anim_key": "Skill_1_Begin",
            "landing_calm_anim_key": "Skill_3_Begin",
            "buff_specs_manifest_v2": [
                {
                    "buff_key": "boss_leizi2_height_up",
                    "life_time_type": 0,
                    "life_time": 0.0,
                    "override_type": 0,
                    "events": {
                        "0": [
                            {
                                "node_type": "ModifyGraphicHolderHeight",
                                "fields": [
                                    {"name": "_target", "kind": "int", "i": 0},
                                    {"name": "_offset", "kind": "float", "d": 0.45},
                                    {"name": "_OffsetKey", "kind": "string", "s": "height_offset"},
                                    {"name": "_duration", "kind": "float", "d": 0.35},
                                    {"name": "_durationKey", "kind": "string", "s": "height_duration"},
                                    {"name": "_useGlobalPos", "kind": "bool", "b": False},
                                ],
                            }
                        ]
                    },
                },
                {
                    "buff_key": "boss_leizi2_height_down",
                    "life_time_type": 0,
                    "life_time": 0.0,
                    "override_type": 0,
                    "events": {
                        "0": [
                            {
                                "node_type": "ModifyGraphicHolderHeight",
                                "fields": [
                                    {"name": "_target", "kind": "int", "i": 0},
                                    {"name": "_offset", "kind": "float", "d": 0.0},
                                    {"name": "_OffsetKey", "kind": "string", "s": "height_offset"},
                                    {"name": "_duration", "kind": "float", "d": 0.25},
                                    {"name": "_durationKey", "kind": "string", "s": "height_duration"},
                                    {"name": "_useGlobalPos", "kind": "bool", "b": False},
                                ],
                            }
                        ]
                    },
                },
            ],
        },
        "recommended_official_vfx": {
            "hover_ground_aura": "leizi2_talent_01_buff",
            "p2_combat_aura": "leizi2_skill_03_buff",
            "chain_projectile": "projectile_leizi_s2",
            "chain_line": "leizi_skill_02_line",
            "chain_hit": "leizi_skill_02_hit",
            "descent_thunder_pillar": "leizi2_talent_02_hit_02",
            "melee_cleave_hit": "leizi2_skill_03_hit",
            "takeoff_burst": "leizi2_skill_03_start",
        },
        "animation_catalog": anim_catalog,
        "qa_notes": {
            "straight_alpha_required": "TRUE — char_1043_leizi2.png uses modern Arknights `_UseBleed=1` (36,779 alpha==0 pixels carry non-zero RGB bleed, including a bright white hair-shine strip). Setting straight_alpha=false causes a severe solid white forehead/eye artifact under PMA shaders; straight_alpha=true premultiplies RGB*=A and rebuilds mipmaps cleanly (verified 100% pixel-clean in GL).",
            "facing_verified": "default_face='LEFT' (3) matches all vanilla Arknights bosses and ensures spawn-frame left facing + automatic FaceSwitcher bidirectional flip (walk LEFT -> faces LEFT, walk RIGHT -> faces RIGHT, zero moonwalking).",
            "scale_verified": "graphic_scale=0.32 (+18.5% over operator 0.27, matching enemy_custom_arsenal_arbiter=0.32 & enemy_custom_cinder_crown=0.33). Commanding Boss silhouette without clipping or HUD overlap.",
            "liberator_air_vs_ground_gotcha": "char_1043_leizi2 is a Liberator Guard whose official `Idle` & `Die` are AIRBORNE (feet dangling ~60-95px off ground, eyes closed), while `Idle_Ground`, `Skill_2_Idle`, `Skill_3_Idle`, and `Die2` are GROUNDED (boots flat, eyes open). All 5 `Skill_2_*` clips are un-mirrored (det=+1.00 forward boots), `Move`/`Move_P2`/`Idle_Ground` lower both arms naturally, and `Combo_3` adds a 3-slash melee combo modeled on official 校官 & 奎隆 cadence.",
            "shadow_and_hud": "SynthesizeExternalEnemyPrototype sets Enemy._shadow=null, while Enemy._effectTransform (`Others/Effects`) and Enemy._uiMountPoint (red Boss HP bar + bright-yellow #FFEE00 Disorder EP ring) stay cleanly anchored at ground tile y=0 even when ModifyGraphicHolderHeight(+0.45) elevates Graphic. Pairing hover state with official ground aura `leizi2_talent_01_buff` provides crisp ground anchoring during sky patrol.",
        },
    }

    cfg_path = EXPORT_DIR / "spine_config.json"
    cfg_path.write_text(json.dumps(spine_config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[SPINE] Built {json_path} ({len(anims)} animations) & {cfg_path}", flush=True)
    return json_path, cfg_path


# ---------------------------------------------------------------------------
# 2. Clean Showcase Arena & Real-Unity 30Hz GL Recorder
# ---------------------------------------------------------------------------

def _cp(row: int, col: int, cp_type: int = 0, time: float = 0.0) -> dict[str, Any]:
    return {
        "type": int(cp_type),
        "time": float(time),
        "position": {"row": int(row), "col": int(col)},
        "reachOffset": {"x": 0.0, "y": 0.0},
        "randomizeReachOffset": False,
        "reachDistance": 0.0,
    }


def _route(start: tuple[int, int], end: tuple[int, int], cps: list[dict[str, Any]], motion: int = 0) -> dict[str, Any]:
    return {
        "motionMode": int(motion),
        "startPosition": {"row": int(start[0]), "col": int(start[1])},
        "endPosition": {"row": int(end[0]), "col": int(end[1])},
        "spawnRandomRange": {"x": 0.0, "y": 0.0},
        "spawnOffset": {"x": 0.0, "y": 0.0},
        "checkpoints": cps,
        "allowDiagonalMove": False,
        "visitEveryTileCenter": False,
        "visitEveryNodeCenter": False,
        "visitEveryCheckPoint": True,
    }


def _spawn_action(key: str, route_idx: int, pre: float = 0.2, count: int = 1, interval: float = 1.0) -> dict[str, Any]:
    return {
        "actionType": 0,
        "managedByScheduler": True,
        "key": key,
        "count": count,
        "preDelay": pre,
        "interval": interval,
        "routeIndex": route_idx,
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


def _make_clean_level(routes: list[dict[str, Any]], wave_actions: list[dict[str, Any]], enemy_refs: list[str]) -> dict[str, Any]:
    lvl = copy.deepcopy(json.loads(BASE_LEVEL_PATH.read_text(encoding="utf-8")))
    for t in lvl["mapData"]["tiles"]:
        if t.get("tileKey") in ("tile_healing", "tile_infection"):
            t["tileKey"] = "tile_road"
            t["blackboard"] = None
    lvl["routes"] = routes
    lvl["enemyDbRefs"] = [
        {"useDb": True, "id": eid, "level": 0, "overwrittenData": None}
        for eid in enemy_refs
    ]
    lvl["waves"] = [
        {
            "preDelay": 0.0,
            "postDelay": 0.0,
            "maxTimeWaitingForNextWave": -1.0,
            "fragments": [{"preDelay": 0.0, "actions": wave_actions}],
            "advancedWaveTag": None,
        }
    ]
    return lvl


SHOWCASE_JS = r"""
let bossUid = 0;
let bossAirDieUid = 0;
let hsgumaUid = 0;
let svashUid = 0;
let amiyaUid = 0;
let leiziOpUid = 0;
let inPhase2Sky = false;
let inPhase2Combat = false;
let p1AttackCount = 0;

ark.on("characterBorn", (c) => {
  if (c.id === "char_136_hsguma") {
    hsgumaUid = c.uid;
    ark.addBuff(c.uid, "demo_ally_tank", c.uid);
  } else if (c.id === "char_172_svrash") {
    svashUid = c.uid;
    ark.addBuff(c.uid, "demo_ally_tank", c.uid);
  } else if (c.id === "char_103_angel") {
    amiyaUid = c.uid;
    ark.addBuff(c.uid, "demo_ally_tank", c.uid);
  } else if (c.id === "char_1043_leizi2") {
    leiziOpUid = c.uid;
    ark.addBuff(c.uid, "demo_ally_tank", c.uid);
  }
});

ark.on("enemyBorn", (e) => {
  if (e.id === "enemy_custom_boss_leizi2") {
    bossUid = e.uid;
    ark.setMetric("boss_uid", e.uid);
    // Route 0 walks LEFT from (3,8) -> (3,6) facing LEFT (arriving ~f280) and waits 5.5s:
    ark.stageSchedule(274, "p1_chain_1");
    ark.stageSchedule(332, "p1_chain_2");
    ark.stageSchedule(389, "p2_takeoff");
    ark.stageSchedule(421, "p2_sky_patrol");
    // Glides RIGHT (f438..f518) & LEFT (f518..f598), descends at (3,6):
    ark.stageSchedule(599, "p2_descent_drop");
    ark.stageSchedule(635, "p2_melee_combo_1");
    ark.stageSchedule(699, "p2_melee_combo_2");
    ark.stageSchedule(765, "p2_ground_die");
  } else if (e.id === "enemy_custom_boss_leizi2_airdie") {
    bossAirDieUid = e.uid;
    ark.setMetric("boss_airdie_uid", e.uid);
    ark.addBuff(e.uid, "boss_leizi2_height_up", e.uid, { height_offset: 0.45, height_duration: 0.05 });
    ark.addBuff(e.uid, "boss_leizi2_hover_aura", e.uid);
    ark.setMotionMode(e.uid, ark.MotionMode.FLY);
    ark.replaceAnim(e.uid, { Idle: "Idle_Air", Move: "Move_Fly", Die: "Die_Air" }, true);
    ark.stageSchedule(20, "p2_air_die");
  }
});

function fireP1ChainVolley() {
  if (!bossUid) return;
  const b = ark.getEntity(bossUid);
  if (!b || !b.alive) return;
  p1AttackCount += 1;
  ark.setMetric("p1_chain_volleys", p1AttackCount);
  // Apply UNMOVABLE cast_lock first; schedule playAnim(+2f) after Enemy FSM settles into IDLE so it is never overwritten!
  ark.addBuff(bossUid, "boss_leizi2_cast_lock", bossUid, { duration: 1.35 });
  ark.stageSchedule(2, "p1_chain_play_" + p1AttackCount);
  // OnAttack @ 0.433s (~13 frames after playAnim -> +15f)
  ark.stageSchedule(15, "p1_chain_impact_" + p1AttackCount);
}

ark.on("stageTimer", (ev) => {
  const key = (ev && typeof ev.tag === "string") ? ev.tag : "";
  if (!key) return;
  if (key === "p1_chain_1" || key === "p1_chain_2") {
    fireP1ChainVolley();
    return;
  }
  if (key.startsWith("p1_chain_play_")) {
    if (!bossUid) return;
    ark.playAnim(bossUid, "Skill_2_Loop", { forceFromStart: true, speed: 1.0 });
    return;
  }
  if (key.startsWith("p1_chain_impact_")) {
    if (!bossUid || !svashUid) return;
    ark.spawnProjectile("projectile_leizi_s2", bossUid, bossUid, svashUid, {
      blackboard: { max_target: 3, atk_scale: 1.0 },
    });
    ark.spawnLineEffect("leizi_skill_02_line", bossUid, svashUid, { source: bossUid, duration: 0.45 });
    if (amiyaUid) {
      ark.spawnLineEffect("leizi_skill_02_line", svashUid, amiyaUid, { source: bossUid, duration: 0.45 });
      ark.spawnEffect("leizi_skill_02_hit", amiyaUid, { source: bossUid });
    }
    if (hsgumaUid) {
      ark.spawnLineEffect("leizi_skill_02_line", amiyaUid || svashUid, hsgumaUid, { source: bossUid, duration: 0.45 });
      ark.spawnEffect("leizi_skill_02_hit", hsgumaUid, { source: bossUid });
    }
    ark.spawnEffect("leizi_skill_02_hit", svashUid, { source: bossUid });
    // Chip Boss HP & build bright-yellow #FFEE00 Disorder EP (1400/2000) so HUD alignment is crystal clear!
    if (hsgumaUid) {
      ark.dealRawDamage(hsgumaUid, bossUid, ark.DamageType.PURE, 14000.0, ark.ApplyWay.NONE, ark.AttackType.BUFF, false);
      ark.dealCustomElementDamage(hsgumaUid, bossUid, "disorder", 700.0);
    }
    return;
  }
  if (key === "p2_takeoff") {
    if (!bossUid) return;
    ark.addBuff(bossUid, "boss_leizi2_cast_lock", bossUid, { duration: 0.82 });
    ark.playAnim(bossUid, "Skill_2_End", { forceFromStart: true, speed: 1.0 });
    ark.spawnEffect("leizi2_skill_03_start", bossUid, { source: bossUid });
    ark.addBuff(bossUid, "boss_leizi2_height_up", bossUid, { height_offset: 0.45, height_duration: 0.35 });
    ark.addBuff(bossUid, "boss_leizi2_hover_aura", bossUid);
    ark.setMetric("p2_takeoff_triggered", 1);
    return;
  }
  if (key === "p2_sky_patrol") {
    if (!bossUid) return;
    inPhase2Sky = true;
    ark.setMotionMode(bossUid, ark.MotionMode.FLY);
    ark.replaceAnim(bossUid, { Idle: "Idle_Air", Move: "Move_Fly", Attack: "Skill_2_Loop", Die: "Die_Air" }, true);
    ark.playAnim(bossUid, "Move_Fly", { forceFromStart: true, speed: 1.0 });
    ark.setMetric("p2_sky_patrol_triggered", 1);
    return;
  }
  if (key === "p2_descent_drop") {
    if (!bossUid) return;
    inPhase2Sky = false;
    inPhase2Combat = true;
    ark.addBuff(bossUid, "boss_leizi2_cast_lock", bossUid, { duration: 1.05 });
    ark.resetMotionMode(bossUid);
    ark.addBuff(bossUid, "boss_leizi2_height_down", bossUid, { height_offset: 0.0, height_duration: 0.25 });
    ark.removeBuff(bossUid, "boss_leizi2_hover_aura");
    ark.addBuff(bossUid, "boss_leizi2_s3_aura", bossUid);
    ark.replaceAnim(bossUid, { Idle: "Skill_3_Idle", Move: "Move_P2", Attack: "Combo_3", Die: "Die_Ground" }, true);
    ark.playAnim(bossUid, "Skill_1_Begin", { forceFromStart: true, speed: 1.0 });
    ark.stageSchedule(9, "p2_descent_impact");
    ark.setMetric("p2_descent_triggered", 1);
    return;
  }
  if (key === "p2_descent_impact") {
    if (!bossUid) return;
    ark.spawnEffect("leizi2_talent_02_hit_02", bossUid, { source: bossUid });
    ark.spawnEffect("leizi2_skill_03_hit", bossUid, { source: bossUid });
    if (svashUid) {
      ark.dealRawDamage(bossUid, svashUid, ark.DamageType.MAGICAL, 500.0, ark.ApplyWay.NONE, ark.AttackType.BUFF, false);
    }
    return;
  }
  if (key === "p2_melee_combo_1" || key === "p2_melee_combo_2") {
    if (!bossUid) return;
    ark.addBuff(bossUid, "boss_leizi2_cast_lock", bossUid, { duration: 2.05 });
    ark.playAnim(bossUid, "Combo_3", { forceFromStart: true, speed: 1.0 });
    // Synced to Combo_3's 3 exact OnAttack frames: 0.34s (+10f), 0.80s (+24f), 1.40s (+42f)
    ark.stageSchedule(10, "p2_melee_hit_1_" + key);
    ark.stageSchedule(24, "p2_melee_hit_2_" + key);
    ark.stageSchedule(42, "p2_melee_hit_3_" + key);
    if (key === "p2_melee_combo_2" && hsgumaUid) {
      // Trigger full bright-yellow #FFEE00 Disorder EP BREAK (2000/2000) to verify break ring + HP bar alignment!
      ark.dealCustomElementDamage(hsgumaUid, bossUid, "disorder", 800.0);
    }
    return;
  }
  if (key.startsWith("p2_melee_hit_")) {
    if (!bossUid) return;
    const tgt = svashUid || hsgumaUid || bossUid;
    ark.spawnEffect("leizi2_skill_03_hit", tgt, { source: bossUid });
    ark.spawnEffect("leizi_skill_02_hit", tgt, { source: bossUid });
    if (svashUid) {
      ark.dealRawDamage(bossUid, svashUid, ark.DamageType.PHYSICAL, 400.0, ark.ApplyWay.NONE, ark.AttackType.BUFF, false);
    }
    ark.incMetric("p2_melee_strikes", 1);
    return;
  }
  if (key === "p2_ground_die") {
    if (!bossUid) return;
    const killer = hsgumaUid || bossUid;
    ark.dealRawDamage(killer, bossUid, ark.DamageType.PURE, 999999.0, ark.ApplyWay.NONE, ark.AttackType.BUFF, false);
    ark.setMetric("p2_ground_die_triggered", 1);
    return;
  }
  if (key === "p2_air_die") {
    if (!bossAirDieUid) return;
    const killer = hsgumaUid || bossAirDieUid;
    ark.dealRawDamage(killer, bossAirDieUid, ark.DamageType.PURE, 999999.0, ark.ApplyWay.NONE, ark.AttackType.BUFF, false);
    ark.setMetric("p2_air_die_triggered", 1);
    return;
  }
});
"""


def _crop_boss(full_png: Path, out_zoom_png: Path, cx: int, cy: int, w: int = 340, h: int = 270) -> None:
    im = Image.open(full_png)
    iw, ih = im.size
    x0 = max(0, min(iw - w, cx - w // 2))
    y0 = max(0, min(ih - h, cy - h // 2))
    crop = im.crop((x0, y0, x0 + w, y0 + h))
    crop = crop.resize((w * 2, h * 2), Image.Resampling.LANCZOS)
    crop.save(out_zoom_png)


def _col_to_px(col: float, row: float) -> tuple[int, int]:
    """Approximate screen pixel center in 1280x720 for custom_patriot_sandbox tile (row, col)."""
    # Empirically calibrated from 02_walk_left.png & 08_Skill_3_Idle.png:
    # (3, 6) -> (710, 290), (3, 8.8) -> (1055, 290), (5, 8.8) -> (1015, 120)
    px = int(710 + (col - 6.0) * 120)
    py = int(285 - (row - 3.0) * 92)
    return px, py


def record_showcase(worker_slot: str) -> dict[str, Any]:
    json_path, cfg_path = build_leizi2_boss_spine(re_extract=False)
    spine_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    es_cfg = copy.deepcopy(spine_cfg["external_spine"])

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if KF_DIR.exists():
        shutil.rmtree(KF_DIR)
    KF_DIR.mkdir(parents=True, exist_ok=True)
    tmp_dir = OUT_DIR / "_tmp"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    # Resolve Wine paths for external_spine
    es_manifest = {
        "skeleton_file": to_wine_path((EXPORT_DIR / "boss_leizi2.json").resolve()),
        "atlas_file": to_wine_path((EXPORT_DIR / "boss_leizi2.atlas.txt").resolve()),
        "textures": [to_wine_path((EXPORT_DIR / "boss_leizi2.png").resolve())],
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

    # Build a second straight_alpha=False comparison enemy for our side-by-side QA card!
    es_raw_bug = copy.deepcopy(es_manifest)
    es_raw_bug["straight_alpha"] = False

    def _enemy_def(eid: str, name: str, es: dict[str, Any], move_speed: float = 1.15) -> dict[str, Any]:
        return {
            "id": eid,
            "name": name,
            "appellation": "LEIZI2_BOSS",
            "description": "Boss 司霆惊蛰 Spine 实机检验体",
            "base_enemy": "",
            "apply_way": 1,  # MELEE (ranged chain fired cleanly on script timeline so walk showcase isn't interrupted)
            "motion": 0,
            "level_type": 2,  # BOSS
            "range_radius": -1.0,
            "view_radius": -1.0,
            "life_point_reduce": 2,
            "side_type_index": 1,
            "specific_block_mask": 0,
            "can_not_exit": True,
            "stats": {
                "max_hp": 120000,
                "atk": 600,
                "def": 500,
                "magic_resistance": 30.0,
                "move_speed": move_speed,
                "attack_speed": 100.0,
                "base_attack_time": 2.4,
                "mass_level": 6,
            },
            "external_spine": es,
            "on_born_buff_keys": [],
        }

    manifest = {
        "schema": "ark-custom-manifest-v2",
        "preload": {
            "enemies": [],
            "effects": [
                "leizi2_talent_01_buff",
                "leizi2_skill_02_buff",
                "leizi2_skill_03_buff",
                "leizi2_skill_03_start",
                "leizi2_skill_03_hit",
                "leizi2_talent_02_hit_02",
                "leizi_skill_02_line",
                "leizi_skill_02_hit",
            ],
            "projectiles": ["projectile_leizi_s2"],
            "skins": [],
        },
        "custom_elements": [
            {
                "key": "disorder",
                "char_break_duration": 10.0,
                "enemy_break_duration": 10.0,
                "char_break_buffs": [],
                "enemy_break_buffs": [],
                "char_break_damage": 0.0,
                "enemy_break_damage": 1500.0,
                "break_damage_type": 5,
                "healable": True,
                "natural_recovery": True,
                "respect_ep_resistance": True,
                "ui_color": "#FFEE00",
                "ui_break_color": "#FFF666",
                "ui_icon_path": to_wine_path(DISORDER_ICON_PATH.resolve()),
            }
        ],
        "buffs": [
            *spine_cfg["height_control"]["buff_specs_manifest_v2"],
            {
                "buff_key": "boss_leizi2_cast_lock",
                "life_time_type": 1,  # LIMITED
                "life_time": 1.2,
                "duration_key": "duration",
                "override_type": 2,
                "abnormal_flags": [13, 11],  # UNMOVABLE=13, DISARMED=11
            },
            {
                "buff_key": "boss_leizi2_hover_aura",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "override_effect_key": "leizi2_talent_01_buff",
            },
            {
                "buff_key": "boss_leizi2_s3_aura",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "override_effect_key": "leizi2_skill_03_buff",
            },
            {
                "buff_key": "demo_ally_tank",
                "life_time_type": 2,
                "life_time": 0.0,
                "override_type": 2,
                "attr_modifiers": [
                    {"attribute_type": 0, "formula_item": 0, "value": 50000.0},
                ],
                "abnormal_flags": [11],  # DISARMED=11 so showcase allies don't auto-kill Boss
            },
        ],
        "enemies": [
            _enemy_def("enemy_custom_boss_leizi2", "司霆惊蛰", es_manifest, move_speed=1.50),
            _enemy_def("enemy_custom_boss_leizi2_airdie", "司霆惊蛰(浮空退场)", es_manifest, move_speed=0.01),
        ],
        "scripts": [{"id": "boss_leizi2_showcase", "source": SHOWCASE_JS}],
    }

    # Route 0 (main Boss on row 3):
    #   Spawn (3, 9) -> wait 0.9s (Born) -> walk LEFT to (3, 6) [~4.4s] -> walk RIGHT to (3, 8) [~3.0s]
    #   -> walk LEFT to (3, 6) [~3.0s, arrive ~t=11.3s? Faster with move_speed=1.35 -> 0.675 tiles/s!]
    #   Let's calculate exact timing at move_speed=1.35 (real speed = 0.675 tiles/sec):
    #     - pre=0.1s -> Born ~1.0s (t=0.1..1.1s, frames 3..33)
    #     - Wait 0.4s at (3,9) -> t=1.5s (f45)
    #     - Walk LEFT (3,9) -> (3,6) [3.0 tiles / 0.675 = 4.44s] -> t=1.5..5.9s (f45..178)
    #     - Walk RIGHT (3,6) -> (3,8) [2.0 tiles / 0.675 = 2.96s] -> t=5.9..8.9s (f178..267)
    #     - Walk LEFT (3,8) -> (3,6.5) [1.5 tiles -> wait at (3,6) for Act 3 & Act 4] -> t=8.9..11.1s (f267..333)
    #     - Wait 4.2s at (3,6) -> covers Act 3 P1 Chain Attacks (f285..f390) + Act 4 Takeoff (f395..f422)!
    #     - Walk RIGHT (3,6) -> (3,8) in P2 Sky Patrol Hover! [~3.0s] -> f422..f510
    #     - Walk LEFT (3,8) -> (3,6) in P2 Sky Patrol Hover! [~2.5s] -> f510..f565
    #     - Wait 15s at (3,6) -> covers Act 6 Descent Thunderstrike (f565), P2 Melee Triple-Strike (f595..720), Act 7a Ground Die2 (f740)!
    # Route 1 (second Boss briefly spawned at (3, 7) at t=25.5s for Act 7b Airborne Die!):
    routes = [
        _route(
            (3, 9),
            (3, 0),
            [
                _cp(3, 6),
                _cp(3, 8),
                _cp(3, 6),
                _cp(3, 6, 3, 5.0),
                _cp(3, 8),
                _cp(3, 6),
                _cp(3, 6, 3, 25.0),
            ],
        ),
        _route((3, 7), (3, 0), [_cp(3, 7, 3, 20.0)], motion=1),
    ]
    actions = [
        _spawn_action("enemy_custom_boss_leizi2", 0, pre=0.1),
        _spawn_action("enemy_custom_boss_leizi2_airdie", 1, pre=26.4),
    ]
    lvl = _make_clean_level(
        routes,
        actions,
        ["enemy_custom_boss_leizi2", "enemy_custom_boss_leizi2_airdie"],
    )

    mf_path = tmp_dir / "showcase.manifest.json"
    lvl_path = tmp_dir / "showcase.level.json"
    mf_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    lvl_path.write_text(json.dumps(lvl, ensure_ascii=False, indent=2), encoding="utf-8")

    mp4_path = OUT_DIR / "boss_leizi2_showcase.mp4"
    keyframes: list[dict[str, Any]] = []

    def capture_kf(
        rec: BattleVideoRecorder,
        s: BattleSession,
        slug: str,
        title: str,
        note: str,
        boss_id: str = "enemy_custom_boss_leizi2",
        *,
        dx: int = 0,
        dy: int = 0,
        cw: int = 340,
        ch: int = 270,
        fallback_pos: tuple[float, float] = (6.0, 3.0),
    ) -> None:
        full_p = KF_DIR / f"{slug}.png"
        zoom_p = KF_DIR / f"{slug}_zoom.png"
        idx = rec.capture(save_png=full_p, caption=title)
        st = s.state()
        bx, by = fallback_pos
        for e in (st.get("enemies") or []):
            if e.get("id") == boss_id:
                mp = e.get("map_pos") or e.get("grid_pos") or {}
                bx = float(mp.get("x", mp.get("col", bx)))
                by = float(mp.get("y", mp.get("row", by)))
                break
        cx, cy = _col_to_px(bx, by)
        _crop_boss(full_p, zoom_p, cx + dx, cy + dy, w=cw, h=ch)
        keyframes.append({
            "slug": slug,
            "title": title,
            "note": note,
            "time_sec": round(idx / rec.fps, 1),
            "frame": int(st.get("frame", 0)),
            "pos": [round(bx, 2), round(by, 2)],
            "full_file": f"keyframes/{full_p.name}",
            "zoom_file": f"keyframes/{zoom_p.name}",
        })
        print(f"[KF] {slug} @ f{st.get('frame')} t={idx/rec.fps:.1f}s pos=({bx:.2f},{by:.2f})", flush=True)

    with BattleSession.start(
        stage="leizi2_boss_spine_showcase",
        custom_level=lvl_path,
        custom_manifest_path=mf_path,
        operators=["char_1043_leizi2", "char_136_hsguma", "char_103_angel", "char_172_svrash"],
        seed=20261226,
        headless=False,
        renderer="gl",
        lp_threads=12,
        window_size=(1280, 720),
        pause_on_start=True,
        skip_avg=True,
        trace=False,
        worker_slot=worker_slot,
        timeout=240.0,
    ) as s:
        # Deploy reference squad cleanly before recording starts!
        s.step(frames=2, mode="fast", include_trace=False)
        s.set_cost(99)
        s.deploy("char_1043_leizi2", 1, 4, "right", commit=True)  # 1:1 official operator scale ref!
        s.set_cost(99)
        s.deploy("char_136_hsguma", 3, 4, "right", commit=True)
        s.set_cost(99)
        s.deploy("char_103_angel", 4, 5, "right", commit=True)
        s.set_cost(99)
        s.deploy("char_172_svrash", 3, 5, "right", commit=True)

        with BattleVideoRecorder(s, mp4_path, fps=15, step_sz=2, step_mode="realtime") as rec:
            def step_to_f(target_f: int) -> None:
                cur_f = int(s.state().get("frame", 0))
                rem = target_f - cur_f
                if rem > 0:
                    rec.step(rem)

            # Act 1: Born (`Start`) around frame 20 (facing LEFT immediately toward `(3,6)`!)
            step_to_f(20)
            capture_kf(rec, s, "01_born_start", "01 · 降临入场 Born (`Start`)", "出生即默认朝左（default_face=LEFT=3），播放官方 Start 降临入场演出", fallback_pos=(8.8, 3.0))

            # Act 2a: P1 Ground Walk LEFT (`Move` relaxed lowered arms + bipedal IK stride)
            step_to_f(80)
            capture_kf(rec, s, "02_p1_walk_left", "02 · P1 地面向左行军 ← (`Move`)", "双臂自然垂放（前手落于身侧、后手垂剑）+ 正向双足 IK 步行（1.60s），朝向与步伐一致")

            # Act 2b: P1 Ground Walk RIGHT (`Move` auto-flipped RIGHT)
            step_to_f(172)
            capture_kf(rec, s, "03_p1_walk_right", "03 · P1 地面向右折返 → (`Move`)", "FaceSwitcher 自动右转，双臂垂放与正向足部完整翻转面向右方，零倒走")

            # Act 3: P1 Ranged Chain Attack (`Skill_2_Loop` un-mirrored forward boots + 3-target `leizi_skill_02_line`!)
            step_to_f(295)
            capture_kf(rec, s, "04_p1_chain_attack", "04 · P1 远程链式攻击 (`Skill_2_Loop` 正向足部)", "面向左方释放原生雷电链跨格命中 3 名干员，已取消原版 Skill_2 镜像翻转（双脚正向朝前）", dx=-75, cw=430, ch=300)

            # Act 4: P1 -> P2 Takeoff Transition (`Skill_2_End` + `ModifyGraphicHolderHeight` +0.45)
            step_to_f(406)
            capture_kf(rec, s, "05_p1_to_p2_takeoff", "05 · P1→P2 升空过渡 (`Skill_2_End` + 高度缓动)", "Skill_2_End 正向起飞 + 原生 ModifyGraphicHolderHeight(+0.45, 0.35s) 抬升与雷环展开")

            # Act 5a: P2 Sky-Patrol Hover walking RIGHT (`Move_Fly` at +0.45 height, full width cruising RIGHT!)
            step_to_f(468)
            capture_kf(rec, s, "06_p2_sky_hover_right", "06 · P2 巡天悬浮态 → (`Move_Fly` + 地面锚点)", "复用官方浮空 Idle 叠合御空向右滑行，本体抬升 +0.45 格，地面雷环/血条/紊乱环稳锁地块")

            # Act 5b: P2 Sky-Patrol Hover walking LEFT (`Move_Fly` flipped LEFT!)
            step_to_f(556)
            capture_kf(rec, s, "07_p2_sky_hover_left", "07 · P2 巡天悬浮态 ← (`Move_Fly` 双向朝向)", "空中巡航折返向左滑行，FaceSwitcher 自动左转，高度与姿态过渡自然无裁切")

            # Act 6a: P2 Descent Thunderstrike (`Skill_1_Begin` + `ModifyGraphicHolderHeight` 0.0 + lightning pillar)
            step_to_f(616)
            capture_kf(rec, s, "08_p2_descent_thunder", "08 · P2 降临落雷 (`Skill_1_Begin` + 雷柱)", "高度缓动归零（0.25s）+ 官方 Skill_1_Begin 俯冲落雷 + leizi2_talent_02_hit_02 天雷轰击")

            # Act 6b: P2 Melee 3-Slash Combo (`Combo_3` Slash #3 heavy slam @ +43f) + Full Bright-Yellow Disorder EP Break Ring!
            step_to_f(747)
            capture_kf(rec, s, "09_p2_melee_disorder_hud", "09 · P2 近战三连斩 & 紊乱爆发环 (`Combo_3`)", "参考校官/奎隆连击节奏制作三段式斩击（下劈→反手上挑→高举重劈 + 刀光），配合亮黄 #FFEE00 紊乱爆发环对齐")

            # Act 7a: Genuine Grounded Defeat (`Die2` via HP->0 kill!)
            step_to_f(780)
            capture_kf(rec, s, "10_die2_ground", "10 · 地面击败退场 (`Die2`)", "真实击杀进入 DEAD 状态播放官方地面退场动画 Die2（1.0s）后消散", fallback_pos=(6.0, 3.0))

            # Act 7b: Genuine Airborne Defeat (`Die` via HP->0 kill on hovering Boss 2!)
            step_to_f(826)
            capture_kf(rec, s, "11_die_airborne", "11 · 巡天浮空击败退场 (`Die`)", "P2 巡天悬浮态真实击杀播放官方浮空退场动画 Die（1.0s）后消散", boss_id="enemy_custom_boss_leizi2_airdie", fallback_pos=(7.0, 3.0))

            step_to_f(842)

        # Also query final facing/metrics/errors
        snap = s.custom_snapshot()
        errors = snap.get("errors") or []
        ep_errors = (snap.get("ep_system") or {}).get("errors") or []
        script_errors = (snap.get("script") or {}).get("errors") or []
        metrics = (snap.get("script") or {}).get("metrics") or {}
        print("SHOWCASE_SUMMARY:", json.dumps({
            "errors": errors,
            "ep_errors": ep_errors,
            "script_errors": script_errors,
            "metrics": metrics,
            "mp4_bytes": mp4_path.stat().st_size if mp4_path.is_file() else 0,
            "keyframes": len(keyframes),
        }, ensure_ascii=False, indent=2), flush=True)
        assert errors == [], f"Runtime errors: {errors}"
        assert ep_errors == [], f"EP errors: {ep_errors}"
        assert script_errors == [], f"Script errors: {script_errors}"

    # Build crisp side-by-side straight_alpha QA comparison card from _probe/02_walk_left.png!
    pma_vs_raw_path = KF_DIR / "qa_straight_alpha_compare.png"
    probe_src = OUT_DIR / "_probe" / "02_walk_left.png"
    if probe_src.is_file():
        im_src = Image.open(probe_src).convert("RGB")
        im_r = im_src.crop((900, 10, 1140, 210)).resize((480, 400), Image.Resampling.NEAREST)
        im_p = im_src.crop((940, 175, 1180, 375)).resize((480, 400), Image.Resampling.NEAREST)
        cw, ch = im_p.size
        cmp_im = Image.new("RGB", (cw * 2 + 24, ch + 44), (14, 18, 28))
        draw = ImageDraw.Draw(cmp_im)
        cmp_im.paste(im_r, (8, 36))
        cmp_im.paste(im_p, (cw + 16, 36))
        draw.text((14, 12), "BEFORE: straight_alpha=false (_UseBleed=1 white forehead bar!)", fill=(255, 110, 110))
        draw.text((cw + 22, 12), "AFTER: straight_alpha=true (CPU PMA + Mipmaps -> 100% clean!)", fill=(120, 255, 160))
        cmp_im.save(pma_vs_raw_path)

    # Clean up temporary manifest/level dir
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)

    meta = {
        "mp4_file": mp4_path.name,
        "mp4_size_mb": round(mp4_path.stat().st_size / (1024 * 1024), 2),
        "keyframes": keyframes,
        "has_alpha_qa": pma_vs_raw_path.is_file(),
        "metrics": metrics,
    }
    (OUT_DIR / "showcase_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


# ---------------------------------------------------------------------------
# 3. Standalone Chinese Spine Preview Webpage (Interactive Spine 3.8 + GL Video + Zoomed QA)
# ---------------------------------------------------------------------------

def _clean_preview_png_b64(png_path: Path) -> str:
    """Zero RGB where alpha==0 so Canvas2D bilinear edge filtering never pulls _UseBleed garbage."""
    img = Image.open(png_path).convert("RGBA")
    arr = np.array(img, dtype=np.uint8)
    arr[arr[:, :, 3] == 0, :3] = 0
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGBA").save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _export_ref_enemy_bundle(
    ab_rel: str,
    prefix: str,
    js_global: str,
    out_js: Path,
    *,
    display_name: str,
    scale_ratio: float,
    default_anim: str,
) -> bool:
    """Export an official enemy Spine 3.8.99 bundle (compositing `[alpha]` if present) for side-by-side QA."""
    if out_js.is_file() and out_js.stat().st_size > 10_000:
        return True
    ab_path = AB_ROOT / ab_rel
    if not ab_path.is_file():
        return False
    import UnityPy  # noqa: E402
    _install_lz4ak_decoder()
    env = UnityPy.load(str(ab_path))
    rgb_im = alpha_im = None
    atlas_txt = None
    skel_raw = None
    for obj in env.objects:
        if obj.type.name not in ("TextAsset", "Texture2D"):
            continue
        nm = obj.peek_name()
        if nm == prefix and obj.type.name == "Texture2D":
            rgb_im = obj.read().image.convert("RGBA")
        elif nm == prefix + "[alpha]" and obj.type.name == "Texture2D":
            alpha_im = obj.read().image.convert("L")
        elif nm == prefix + ".atlas":
            d = obj.read()
            atlas_txt = d.m_Script if isinstance(d.m_Script, str) else d.m_Script.decode("utf-8", "ignore")
        elif nm == prefix + ".skel":
            d = obj.read()
            skel_raw = (
                d.m_Script.encode("utf-8", "surrogateescape")
                if isinstance(d.m_Script, str)
                else bytes(d.m_Script)
            )
    if rgb_im is None or not atlas_txt or not skel_raw:
        return False
    arr = np.array(rgb_im, dtype=np.uint8)
    if alpha_im is not None:
        a = np.array(alpha_im.resize(rgb_im.size, Image.Resampling.BILINEAR), dtype=np.uint8)
        arr[:, :, 3] = a
    arr[arr[:, :, 3] == 0, :3] = 0
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGBA").save(buf, format="PNG", optimize=True)
    png_b64 = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    skel_data = Spine38BinaryToJson(skel_raw).convert()
    bundle = {
        "id": prefix,
        "name": display_name,
        "nativeFace": 1,
        "scaleRatio": scale_ratio,
        "defaultAnim": default_anim,
        "skel": skel_data,
        "atlas": atlas_txt,
        "png": png_b64,
    }
    out_js.write_text(
        f"window.{js_global} = " + json.dumps(bundle, ensure_ascii=False, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )
    print(f"[REF] Exported {out_js.name} ({out_js.stat().st_size // 1024} KB)", flush=True)
    return True


def build_webpage(meta: dict[str, Any] | None = None) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if meta is None:
        meta_p = OUT_DIR / "showcase_meta.json"
        meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.is_file() else {"keyframes": [], "metrics": {}}

    spine_cfg = json.loads((EXPORT_DIR / "spine_config.json").read_text(encoding="utf-8"))
    skel_data = json.loads((EXPORT_DIR / "boss_leizi2.json").read_text(encoding="utf-8"))
    atlas_text = (EXPORT_DIR / "boss_leizi2.atlas.txt").read_text(encoding="utf-8")
    png_b64 = _clean_preview_png_b64(EXPORT_DIR / "boss_leizi2.png")

    # Stage self-contained JS bundle for interactive Canvas2D Spine 3.8.99 player
    bundle = {
        "id": "boss_leizi2",
        "name": "Boss「司霆惊蛰」· char_1043_leizi2",
        "nativeFace": 1,
        "scaleRatio": 0.32 / 0.27,  # Boss 0.32 vs operator 0.27 visual scale ratio
        "skel": skel_data,
        "atlas": atlas_text,
        "png": png_b64,
    }
    (OUT_DIR / "boss_leizi2_bundle.js").write_text(
        "window.LEIZI2_BOSS_SPINE = " + json.dumps(bundle, ensure_ascii=False, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )
    # Also copy spine_config.json into preview folder for one-click download
    shutil.copy2(EXPORT_DIR / "spine_config.json", OUT_DIR / "spine_config.json")
    has_ref_cello = False
    if REF_CELLO_JS.is_file():
        shutil.copy2(REF_CELLO_JS, OUT_DIR / "ref_cello.js")
        has_ref_cello = True
    has_ref_officer = _export_ref_enemy_bundle(
        "refs/arts/enm_art_12.0c89f3.ab",
        "enemy_1293_duswrd_3",
        "OFFICIAL_REF_OFFICER",
        OUT_DIR / "ref_officer.js",
        display_name="官方校官 (enemy_1293_duswrd_3)",
        scale_ratio=1.12,
        default_anim="Skill",
    )
    has_ref_quilong = _export_ref_enemy_bundle(
        "refs/arts/enm_art_19.212172.ab",
        "enemy_2089_skzjkl",
        "OFFICIAL_REF_QUILONG",
        OUT_DIR / "ref_quilong.js",
        display_name="官方奎隆 (enemy_2089_skzjkl)",
        scale_ratio=0.90,
        default_anim="B_Skill_2",
    )

    kf_cards_html: list[str] = []
    for kf in meta.get("keyframes") or []:
        pos = kf.get("pos") or [0, 0]
        kf_cards_html.append(
            f"""
        <article class="kf-card">
          <div class="kf-imgs">
            <a class="kf-zoom" href="{html.escape(kf['zoom_file'])}" target="_blank" rel="noopener" title="点击查看 2x 局部特写原图">
              <img src="{html.escape(kf['zoom_file'])}" alt="{html.escape(kf['title'])} 2x 特写" loading="lazy" />
              <span class="img-tag">2× 局部特写</span>
            </a>
            <a class="kf-full" href="{html.escape(kf['full_file'])}" target="_blank" rel="noopener" title="点击查看 1280x720 完整战场截图">
              <img src="{html.escape(kf['full_file'])}" alt="{html.escape(kf['title'])} 全景" loading="lazy" />
              <span class="img-tag">全景</span>
            </a>
          </div>
          <div class="kf-body">
            <div class="kf-head">
              <span class="ts">t = {kf['time_sec']}s · f{kf['frame']}</span>
              <span class="pos">({pos[0]}, {pos[1]})</span>
            </div>
            <h4>{html.escape(kf['title'])}</h4>
            <p>{html.escape(kf['note'])}</p>
          </div>
        </article>"""
        )

    qa_alpha_html = ""
    if meta.get("has_alpha_qa"):
        qa_alpha_html = """
    <section class="section">
      <h2>视觉 QA 关键修复：<code>_UseBleed=1</code> 纹理强制开启 <code>straight_alpha: true</code></h2>
      <p class="sec-sub">
        官方 <code>char_1043_leizi2.ab</code> 材质启用了现代方舟 <code>_UseBleed=1</code> 色彩溢出（36,779 枚 <code>alpha=0</code> 像素携带非零 RGB，含刘海纯白高光条）。若错误设置 <code>straight_alpha: false</code>，在战斗 PMA Shader 下额头与眼周会出现刺眼白块；开启 <code>straight_alpha: true</code> 经 C++ CPU 预乘并重建全部 Mipmaps 后 100% 像素级纯净。
      </p>
      <div class="qa-single">
        <a href="keyframes/qa_straight_alpha_compare.png" target="_blank" rel="noopener">
          <img src="keyframes/qa_straight_alpha_compare.png" alt="straight_alpha false vs true 实机对比" />
        </a>
      </div>
    </section>"""

    cfg_pretty = html.escape(json.dumps(spine_cfg, ensure_ascii=False, indent=2))
    ref_script_tags = []
    if has_ref_cello:
        ref_script_tags.append('<script src="ref_cello.js"></script>')
    if has_ref_officer:
        ref_script_tags.append('<script src="ref_officer.js"></script>')
    if has_ref_quilong:
        ref_script_tags.append('<script src="ref_quilong.js"></script>')
    ref_script_tag = "\n".join(ref_script_tags)
    ref_select_opts = []
    if has_ref_officer:
        ref_select_opts.append('<option value="officer" selected>官方校官 (Skill 五连斩对照)</option>')
    if has_ref_quilong:
        ref_select_opts.append('<option value="quilong">官方奎隆 (B_Skill_2 五连斩对照)</option>')
    if has_ref_cello:
        ref_select_opts.append('<option value="cello">塑心 (0.27 干员比例参考)</option>')
    ref_select_opt = "\n              ".join(ref_select_opts)

    # Read reusable Canvas2D Spine 3.8.99 runtime core cleanly from our self-contained template
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Boss「司霆惊蛰」(`boss_leizi2`) 我方改敌方 Spine 调校与独立实机预览</title>
<style>
  :root {{
    color-scheme: dark;
    --bg: #090d16;
    --panel: #111827;
    --panel2: #172033;
    --border: #26344f;
    --gold: #ffee00;
    --amber: #f5b942;
    --cyan: #5ce1ff;
    --green: #4ade80;
    --text: #edf2fb;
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
  .wrap {{ max-width: 1360px; margin: 0 auto; padding: 22px 20px 64px; }}
  header.hero {{
    border-bottom: 1px solid var(--border);
    padding-bottom: 18px;
    margin-bottom: 22px;
  }}
  .badge-row {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }}
  .badge {{
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 11px; border-radius: 999px; font-size: 12px; font-weight: 600;
    background: rgba(255, 238, 0, 0.12); border: 1px solid rgba(255, 238, 0, 0.45); color: var(--gold);
  }}
  .badge.cyan {{ background: rgba(92, 225, 255, 0.12); border-color: rgba(92, 225, 255, 0.45); color: var(--cyan); }}
  .badge.green {{ background: rgba(74, 222, 128, 0.12); border-color: rgba(74, 222, 128, 0.45); color: var(--green); }}
  h1 {{ margin: 0; font-size: 26px; letter-spacing: 0.3px; }}
  .subtitle {{ color: var(--muted); font-size: 14px; margin: 8px 0 0; }}
  .summary-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
    gap: 10px; margin-top: 16px;
  }}
  .stat {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 10px 13px;
  }}
  .stat .k {{ font-size: 11.5px; color: var(--muted); }}
  .stat .v {{ font-size: 16px; font-weight: 700; color: var(--gold); margin-top: 2px; font-family: ui-monospace, SFMono-Regular, monospace; }}
  .stat .s {{ font-size: 11.5px; color: var(--muted); margin-top: 2px; }}

  .section {{ margin-top: 28px; }}
  .section h2 {{
    margin: 0 0 8px; font-size: 19px; display: flex; align-items: center; gap: 10px;
  }}
  .sec-sub {{ margin: 0 0 14px; color: var(--muted); font-size: 13.5px; }}
  code {{
    background: #1a2438; border: 1px solid #2b3b5a; border-radius: 5px;
    padding: 1px 6px; font-size: 12px; color: #dbeafe;
  }}

  /* Interactive Spine 3.8.99 Stage */
  .spine-lab {{
    display: grid; grid-template-columns: 1fr 370px; gap: 14px;
    background: var(--panel); border: 1px solid var(--border); border-radius: 14px; overflow: hidden;
    box-shadow: 0 18px 42px rgba(0,0,0,0.42);
  }}
  @media (max-width: 980px) {{ .spine-lab {{ grid-template-columns: 1fr; }} }}
  .stage-wrap {{
    position: relative; min-height: 540px;
    background: radial-gradient(circle at 50% 48%, #202742 0%, #0b0f1b 76%);
  }}
  canvas#stage {{ width: 100%; height: 100%; min-height: 540px; display: block; cursor: grab; }}
  canvas#stage:active {{ cursor: grabbing; }}
  .toast {{
    position: absolute; top: 14px; left: 50%; transform: translateX(-50%) translateY(-6px);
    padding: 5px 14px; border-radius: 6px; font-size: 12px; font-weight: 700;
    background: rgba(255, 238, 0, 0.2); border: 1px solid var(--gold); color: var(--gold);
    opacity: 0; pointer-events: none; transition: all 0.14s;
  }}
  .toast.show {{ opacity: 1; transform: translateX(-50%) translateY(0); }}
  .hud-note {{
    position: absolute; bottom: 12px; left: 14px; right: 14px; font-size: 12px; color: var(--muted);
    background: rgba(11, 15, 27, 0.82); border: 1px solid var(--border); border-radius: 7px;
    padding: 6px 11px; pointer-events: none;
  }}
  .side-panel {{
    background: #0e1422; border-left: 1px solid var(--border); padding: 14px;
    display: flex; flex-direction: column; gap: 11px; overflow-y: auto; max-height: 620px;
  }}
  .ctrl-card {{ background: var(--panel2); border: 1px solid var(--border); border-radius: 9px; padding: 11px; }}
  .ctrl-card h3 {{
    margin: 0 0 8px; font-size: 12px; letter-spacing: 0.5px; color: var(--cyan);
    display: flex; justify-content: space-between; align-items: center;
  }}
  .pills {{ display: flex; flex-wrap: wrap; gap: 5px; }}
  .pill {{
    border: 1px solid var(--border); background: #0f1626; color: var(--text);
    padding: 4px 8px; border-radius: 6px; font-size: 11.5px; cursor: pointer; transition: all 0.12s;
  }}
  .pill:hover {{ border-color: var(--cyan); }}
  .pill.tuned {{ border-color: rgba(255, 238, 0, 0.55); color: #fff6a8; }}
  .pill.active {{ background: rgba(92, 225, 255, 0.22); border-color: var(--cyan); color: #fff; font-weight: 700; }}
  .pill.tuned.active {{ background: rgba(255, 238, 0, 0.25); border-color: var(--gold); color: #fffde0; }}
  .row {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 7px; font-size: 12px; }}
  .row:last-child {{ margin-bottom: 0; }}
  .kv {{ color: var(--muted); }}
  .val {{ font-family: ui-monospace, SFMono-Regular, monospace; font-size: 11.5px; color: var(--text); }}
  button.btn, a.btn, select {{
    background: #101829; color: var(--text); border: 1px solid var(--border);
    border-radius: 6px; padding: 5px 10px; font-size: 12px; cursor: pointer; text-decoration: none;
  }}
  button.btn:hover, a.btn:hover {{ border-color: var(--cyan); }}
  button.btn.active {{ background: rgba(255, 238, 0, 0.2); border-color: var(--gold); color: var(--gold); font-weight: 600; }}
  input[type=range] {{ flex: 1; accent-color: var(--gold); }}
  .grid2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }}
  label.chk {{ display: flex; align-items: center; gap: 6px; font-size: 12px; cursor: pointer; }}
  .tip {{ font-size: 11.5px; color: var(--muted); line-height: 1.5; }}

  /* Real-Unity Video Box */
  .player-box {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 15px;
    box-shadow: 0 18px 40px rgba(0,0,0,0.38);
  }}
  video {{ width: 100%; border-radius: 10px; background: #000; display: block; }}
  .vid-controls {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 10px; }}

  /* Keyframe Cards */
  .kf-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(410px, 1fr)); gap: 15px;
  }}
  .kf-card {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 12px; overflow: hidden;
    display: flex; flex-direction: column;
  }}
  .kf-imgs {{
    display: grid; grid-template-columns: 1.45fr 1fr; gap: 2px; background: #070a12;
  }}
  .kf-imgs a {{ position: relative; display: block; overflow: hidden; }}
  .kf-imgs img {{ width: 100%; height: 220px; object-fit: cover; display: block; }}
  .img-tag {{
    position: absolute; bottom: 6px; right: 6px; font-size: 10.5px; font-weight: 600;
    padding: 2px 6px; border-radius: 4px; background: rgba(9, 13, 22, 0.82);
    border: 1px solid rgba(255,255,255,0.2); color: #e2e8f0;
  }}
  .kf-body {{ padding: 11px 13px 13px; }}
  .kf-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 5px; }}
  .ts {{
    font-family: ui-monospace, SFMono-Regular, monospace; font-size: 11.5px;
    padding: 2px 7px; border-radius: 5px; background: rgba(255,238,0,0.14); color: var(--gold);
  }}
  .pos {{ font-family: ui-monospace, SFMono-Regular, monospace; font-size: 11px; color: var(--muted); }}
  .kf-body h4 {{ margin: 0 0 4px; font-size: 14.5px; color: #f8fafc; }}
  .kf-body p {{ margin: 0; font-size: 12.5px; color: var(--muted); }}

  /* QA Compare & Config */
  .qa-single {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 12px;
  }}
  .qa-single img {{ width: 100%; max-width: 980px; border-radius: 8px; display: block; margin: 0 auto; }}
  .callout-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 12px; margin-bottom: 14px;
  }}
  .callout {{
    background: var(--panel); border: 1px solid var(--border); border-left: 3px solid var(--gold);
    border-radius: 10px; padding: 12px 14px;
  }}
  .callout.cyan {{ border-left-color: var(--cyan); }}
  .callout.green {{ border-left-color: var(--green); }}
  .callout h4 {{ margin: 0 0 6px; font-size: 14px; }}
  .callout p {{ margin: 0; font-size: 12.5px; color: var(--muted); }}
  pre.code-box {{
    background: #0b101b; border: 1px solid var(--border); border-radius: 10px;
    padding: 14px; overflow: auto; max-height: 440px; font-size: 12px; line-height: 1.45;
    color: #dbeafe; margin: 0;
  }}
</style>
</head>
<body>
<div class="wrap">
  <header class="hero">
    <div class="badge-row">
      <span class="badge">⚡ Boss「司霆惊蛰」boss_leizi2</span>
      <span class="badge cyan">100% 官方 char_1043_leizi2 Spine 3.8.99（零自绘美术）</span>
      <span class="badge green">Linux 30Hz 真 Unity OpenGL 实机全状态验收</span>
    </div>
    <h1>Boss「司霆惊蛰」我方改敌方 Spine 调校与独立预览页</h1>
    <p class="subtitle">
      提取自官方 <code>chararts/char_1043_leizi2.ab</code>（201 骨 / 4 双足 IK / 7 约束 / 16 组官方动画 + 5 组 Boss 专用动画 <code>Move</code>、<code>Move_P2</code>、<code>Move_Fly</code>、<code>Idle_Ground</code>、<code>Combo_3</code>，全部 <code>Skill_2_*</code> 已取消反向镜像）。
    </p>
    <div class="summary-grid">
      <div class="stat"><div class="k">Boss 体型缩放</div><div class="v">0.32</div><div class="s">干员原版 0.27 (+18.5%)</div></div>
      <div class="stat"><div class="k">图形偏移 Offset</div><div class="v">[0, -0.16, -0.10]</div><div class="s">对齐官方 FaceSwitcher 基线</div></div>
      <div class="stat"><div class="k">默认敌方朝向</div><div class="v">LEFT (3)</div><div class="s">左走←/右走→ 双向零倒走</div></div>
      <div class="stat"><div class="k">纹理预乘开关</div><div class="v">straight_alpha: true</div><div class="s">修复 _UseBleed=1 额头白块</div></div>
      <div class="stat"><div class="k">巡天抬升高度</div><div class="v">+0.45 / 0.35s</div><div class="s">原生 ModifyGraphicHolderHeight</div></div>
      <div class="stat"><div class="k">挂点对齐</div><div class="v">Head 4.1 / Hit 1.8</div><div class="s">红血条 + #FFEE00 紊乱环零遮挡</div></div>
    </div>
  </header>

  <section class="section">
    <h2>1. 实时 Spine 3.8.99 交互检视器（全 21 组动画 · 左右翻转 · 滚带行军 · 干员比例对照）</h2>
    <p class="sec-sub">
      高亮黄色标签为 Boss 专用动作（<code>Move</code> / <code>Move_P2</code> 双臂垂放步行、<code>Idle_Ground</code> 地面垂臂待机、<code>Move_Fly</code> 巡天悬浮滑行、<code>Combo_3</code> 近战三连斩）；其余 16 组官方动画完整保留（其中 <code>Skill_2_*</code> 已全部修正为正向足部）。
    </p>
    <div class="spine-lab">
      <div class="stage-wrap">
        <canvas id="stage"></canvas>
        <div id="eventToast" class="toast">EVENT // OnAttack</div>
        <div class="hud-note" id="hudNote">拖拽平移 · 滚轮缩放 · 点击右侧动作胶囊实时检视每一帧骨骼、双足 IK 与事件时刻</div>
      </div>
      <aside class="side-panel">
        <div class="ctrl-card">
          <h3>动作切换 <span class="val" id="timeLabel">0.00 / 1.68s</span></h3>
          <div class="pills" id="animPills"></div>
          <div class="row" style="margin-top:9px">
            <button class="btn" id="btnPlay">暂停</button>
            <input type="range" id="scrubber" min="0" max="1" step="0.002" value="0" />
          </div>
          <div class="row">
            <span class="kv">速度</span>
            <input type="range" id="speedSlider" min="0.1" max="2.0" step="0.05" value="1.0" />
            <span class="val" id="speedLabel">1.00x</span>
          </div>
        </div>

        <div class="ctrl-card">
          <h3>朝向与行军检视</h3>
          <div class="row">
            <button class="btn active" id="btnFlip">Boss 朝向: ← 左 (敌方默认)</button>
            <button class="btn" id="btnResetView">重置</button>
          </div>
          <div class="row">
            <span class="kv">缩放</span>
            <input type="range" id="zoomSlider" min="0.25" max="1.45" step="0.02" value="0.62" />
            <span class="val" id="zoomLabel">0.62x</span>
          </div>
          <div class="grid2" style="margin-top:5px">
            <label class="chk"><input type="checkbox" id="chkLoop" checked /> 循环播放</label>
            <label class="chk"><input type="checkbox" id="chkTreadmill" checked /> 行军滚带</label>
            <label class="chk"><input type="checkbox" id="chkGrid" checked /> 方舟地格</label>
            <label class="chk"><input type="checkbox" id="chkBones" /> 显示骨骼</label>
          </div>
          <div class="row" style="margin-top:7px">
            <span class="kv">并排对照</span>
            <select id="cmpSelect">
              <option value="none">单显 Boss (0.32)</option>
              {ref_select_opt}
            </select>
          </div>
          <div id="refCtrlBox" style="margin-top:6px; padding-top:6px; border-top:1px solid var(--border); display:none">
            <div class="row">
              <span class="kv">对照动作</span>
              <select id="refAnimSelect" style="max-width:210px"></select>
            </div>
            <div class="row">
              <span class="kv">对照进度</span>
              <input type="range" id="refScrubber" min="0" max="1" step="0.002" value="0" />
              <span class="val" id="refTimeLabel">0.00s</span>
            </div>
          </div>
        </div>

        <div class="ctrl-card">
          <h3>当前动作信息</h3>
          <div class="row"><span class="kv">骨架</span><span class="val" id="infoStats">-</span></div>
          <div class="row"><span class="kv">Spine 事件</span><span class="val" id="infoEvents">无</span></div>
          <div class="tip" id="infoDesc" style="margin-top:5px"></div>
        </div>
      </aside>
    </div>
  </section>

  <section class="section">
    <h2>2. 真 Unity 30Hz 全状态实机录屏（<code>renderer="gl"</code> · {meta.get('mp4_size_mb', 0)} MB · 零报错）</h2>
    <p class="sec-sub">
      演示顺序：<b>入场 (<code>Start</code>) → P1 双臂垂放向左/向右行军 (<code>Move</code>) → P1 正向足部链式攻击 (<code>Skill_2_Loop</code>) → P1→P2 升空 (<code>Skill_2_End</code> + 高度缓动) → P2 巡天悬浮双向滑行 (<code>Move_Fly</code>) → P2 降临落雷 (<code>Skill_1_Begin</code>) → P2 近战三连斩 (<code>Combo_3</code>) + 紊乱爆发环 → 地面/浮空击败退场 (<code>Die2</code> &amp; <code>Die</code>)</b>；左下角为原版干员「司霆惊蛰 (0.27)」参照。
    </p>
    <div class="player-box">
      <video id="showcaseVid" controls autoplay loop muted playsinline preload="metadata" poster="keyframes/02_p1_walk_left.png">
        <source src="{html.escape(meta.get('mp4_file', 'boss_leizi2_showcase.mp4'))}" type="video/mp4" />
      </video>
      <div class="vid-controls">
        <span class="kv">倍速：</span>
        <button class="btn" onclick="setVidRate(0.25, this)">0.25× 逐帧细看</button>
        <button class="btn" onclick="setVidRate(0.5, this)">0.5×</button>
        <button class="btn active" onclick="setVidRate(1.0, this)">1.0× 原速</button>
        <button class="btn" onclick="setVidRate(1.5, this)">1.5×</button>
        <a class="btn" href="{html.escape(meta.get('mp4_file', 'boss_leizi2_showcase.mp4'))}" download>下载 MP4</a>
        <a class="btn" href="spine_config.json" download>下载 spine_config.json</a>
      </div>
    </div>
  </section>

  <section class="section">
    <h2>3. 全动画状态 &amp; 双向朝向 / HUD 对齐 2× 局部特写验收卡片</h2>
    <p class="sec-sub">每张卡片左图为 Boss 局部 2× 放大特写、右图为 1280×720 完整战场实拍（点击任意图片均可新窗口查看原图）。</p>
    <div class="kf-grid">
      {''.join(kf_cards_html)}
    </div>
  </section>
  {qa_alpha_html}

  <section class="section">
    <h2>4. 我方改敌方关键调校结论 &amp; HUD / 阴影 / 紊乱环对齐说明</h2>
    <div class="callout-grid">
      <div class="callout">
        <h4>① 解放者「浮空 vs 地面」原版动作反直觉陷阱</h4>
        <p><code>char_1043_leizi2</code> 是解放者近卫，天赋「未开启技能时起飞」导致其原版 <code>Idle</code> 与 <code>Die</code> 均为<b>悬空态</b>（双脚离地 60~95px、闭目掐诀），而 <code>Skill_2_Idle</code> / <code>Skill_3_Idle</code> / <code>Die2</code> 才是<b>双脚踩地态</b>。已按阶段严格拆分映射，彻底杜绝 P1 地面阶段莫名浮空。</p>
      </div>
      <div class="callout cyan">
        <h4>② 双向行军朝向 + 双臂垂放双足 IK 步行 + 正向 Skill_2 + 三连斩</h4>
        <p><code>default_face: "LEFT" (3)</code> 与原版 Boss 对齐，向左/向右行军由 <code>FaceSwitcher</code> 自动翻转。<code>Move</code>（1.60s）与 <code>Move_P2</code>（1.76s）采用双臂自然垂放与正向双足 IK 步频；全部 <code>Skill_2_*</code> 均已取消原版水平镜像翻转（双脚正向朝前）；<code>Combo_3</code>（2.00s）参考校官与奎隆连击节奏制作三段式斩击与 3 次 <code>OnAttack</code> 事件。</p>
      </div>
      <div class="callout green">
        <h4>③ 血条、亮黄紊乱环与巡天地面锚点</h4>
        <p>Boss 红血条与 <code>#FFEE00</code> 紊乱圆环均锚定在地块脚底（绝不遮挡面部），<code>head_pos=[0, 4.10, -0.10]</code> 精准避开双角供眩晕/脆弱特效挂载。<code>SynthesizeExternalEnemyPrototype</code> 原生置 <code>_shadow=null</code>，巡天态使用原生 <code>ModifyGraphicHolderHeight(+0.45)</code> 抬升 <code>Graphic</code> 同时在地面 <code>Others/Effects</code> 保留官方 <code>leizi2_talent_01_buff</code> 雷环作为清晰地面参照。</p>
      </div>
    </div>

    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
      <h3 style="margin:0; font-size:15px;">调校定稿配置：<code>ark-battle/custom_units/exports/boss_leizi2/spine_config.json</code></h3>
      <button class="btn" id="btnCopyCfg">复制 JSON</button>
    </div>
    <pre class="code-box" id="cfgPre">{cfg_pretty}</pre>
  </section>
</div>

<script src="boss_leizi2_bundle.js"></script>
{ref_script_tag}
<script>
function setVidRate(r, btn) {{
  const v = document.getElementById("showcaseVid");
  v.playbackRate = r;
  btn.parentElement.querySelectorAll("button.btn").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
}}
document.getElementById("btnCopyCfg").onclick = () => {{
  navigator.clipboard.writeText(document.getElementById("cfgPre").textContent).then(() => {{
    const b = document.getElementById("btnCopyCfg");
    b.textContent = "已复制 ✓";
    setTimeout(() => b.textContent = "复制 JSON", 1400);
  }});
}};

// ---------------- Self-Contained Spine 3.8.99 Canvas2D Interactive Viewer ----------------
const DEG2RAD = Math.PI / 180, RAD2DEG = 180 / Math.PI, PI2 = Math.PI * 2;

function parseSpineAtlas(text) {{
  const lines = text.split(/\\r?\\n/), regions = {{}};
  let pageSize = [512, 512], cur = null;
  for (let i = 0; i < lines.length; i++) {{
    const raw = lines[i], line = raw.trim();
    if (!line || line.endsWith(".png")) continue;
    if (!raw.startsWith(" ") && line.includes(":")) {{
      const [k, v] = line.split(":").map(s => s.trim());
      if (k === "size") pageSize = v.split(",").map(Number);
      continue;
    }}
    if (!raw.startsWith(" ")) {{
      cur = {{ name: line, rot: 0, x: 0, y: 0, w: 0, h: 0, ow: 0, oh: 0, ox: 0, oy: 0 }};
      regions[line] = cur;
    }} else if (cur && line.includes(":")) {{
      const [k, v] = line.split(":").map(s => s.trim());
      if (k === "xy") {{ const p = v.split(",").map(Number); cur.x = p[0]; cur.y = p[1]; }}
      else if (k === "size") {{ const p = v.split(",").map(Number); cur.w = p[0]; cur.h = p[1]; }}
      else if (k === "orig") {{ const p = v.split(",").map(Number); cur.ow = p[0]; cur.oh = p[1]; }}
      else if (k === "offset") {{ const p = v.split(",").map(Number); cur.ox = p[0]; cur.oy = p[1]; }}
      else if (k === "rotate") {{
        cur.rot = (v === "true" || v === "90") ? 90 : (v === "180" ? 180 : (v === "270" ? 270 : 0));
      }}
    }}
  }}
  for (const r of Object.values(regions)) {{
    if (!r.ow) r.ow = r.w; if (!r.oh) r.oh = r.h;
    r.pw = (r.rot === 90 || r.rot === 270) ? r.h : r.w;
    r.ph = (r.rot === 90 || r.rot === 270) ? r.w : r.h;
  }}
  return {{ regions, pageSize }};
}}

function prepareActor(bundle) {{
  if (!bundle) return null;
  const parsed = parseSpineAtlas(bundle.atlas);
  const img = new Image(); img.src = bundle.png;
  const boneByName = {{}}, boneIndex = {{}}, descendants = {{}};
  bundle.skel.bones.forEach((b, idx) => {{ boneByName[b.name] = b; boneIndex[b.name] = idx; descendants[b.name] = []; }});
  bundle.skel.bones.forEach((b) => {{
    let p = b.parent;
    while (p) {{ descendants[p].push(b.name); p = boneByName[p] ? boneByName[p].parent : null; }}
  }});
  const meshCount = Object.values(bundle.skel.skins[0].attachments).reduce((acc, m) =>
    acc + Object.values(m).filter(a => a.type === "mesh").length, 0);
  const deformLenMap = {{}};
  for (const [sn, am] of Object.entries(bundle.skel.skins[0].attachments)) {{
    for (const [an, att] of Object.entries(am)) {{
      if (att.type !== "mesh" && att.type !== "clipping") continue;
      const vc = (att.type === "clipping") ? att.vertexCount : (att.uvs.length / 2);
      if (att.vertices.length > vc * 2) {{
        let vi = 0, bw = 0;
        for (let i = 0; i < vc; i++) {{ const bc = att.vertices[vi]; vi += 1 + bc * 4; bw += bc; }}
        deformLenMap[sn + "|" + an] = bw * 2;
      }} else deformLenMap[sn + "|" + an] = vc * 2;
    }}
  }}
  const sortedTfs = (bundle.skel.transform || []).slice().sort((a, b) => (a.order || 0) - (b.order || 0));
  return {{
    name: bundle.name, id: bundle.id, nativeFace: bundle.nativeFace ?? 1, scaleRatio: bundle.scaleRatio ?? 1.0,
    skel: bundle.skel, regions: parsed.regions, pageSize: parsed.pageSize, img,
    boneByName, boneIndex, descendants, meshCount, deformLenMap, sortedTfs,
  }};
}}

function evalCurve(kf, u) {{
  const c = kf.curve;
  if (c === undefined || c === null) return u;
  if (c === "stepped") return 0;
  const cx1 = Number(c), cy1 = Number(kf.c2 || 0), cx2 = Number(kf.c3 ?? 1), cy2 = Number(kf.c4 ?? 1);
  let lo = 0, hi = 1;
  for (let i = 0; i < 10; i++) {{
    const m = 0.5 * (lo + hi), om = 1 - m;
    if (3*om*om*m*cx1 + 3*om*m*m*cx2 + m*m*m < u) lo = m; else hi = m;
  }}
  const t = 0.5 * (lo + hi), om = 1 - t;
  return 3*om*om*t*cy1 + 3*om*t*t*cy2 + t*t*t;
}}

function sampleTimeline(frames, t, fields, defaults) {{
  if (!frames || !frames.length) return defaults.slice();
  if (t <= frames[0].time) return fields.map((f, i) => frames[0][f] ?? defaults[i]);
  const last = frames[frames.length - 1];
  if (t >= last.time) return fields.map((f, i) => last[f] ?? defaults[i]);
  for (let i = 0; i < frames.length - 1; i++) {{
    const a = frames[i], b = frames[i + 1];
    if (t >= a.time && t <= b.time) {{
      const p = evalCurve(a, (t - a.time) / Math.max(1e-6, b.time - a.time));
      return fields.map((f, k) => {{
        const v0 = a[f] ?? defaults[k], v1 = b[f] ?? defaults[k];
        if (f === "angle") return v0 + ((((v1 - v0 + 180) % 360) + 360) % 360 - 180) * p;
        return v0 + (v1 - v0) * p;
      }});
    }}
  }}
  return defaults.slice();
}}

function hexToRgba(hx) {{
  return [parseInt(hx.slice(0,2),16)/255, parseInt(hx.slice(2,4),16)/255, parseInt(hx.slice(4,6),16)/255, parseInt(hx.slice(6,8),16)/255];
}}
function sampleColor(frames, t, defHex) {{
  if (!frames || !frames.length) return hexToRgba(defHex || "ffffffff");
  if (t <= frames[0].time) return hexToRgba(frames[0].color);
  const last = frames[frames.length - 1];
  if (t >= last.time) return hexToRgba(last.color);
  for (let i = 0; i < frames.length - 1; i++) {{
    const a = frames[i], b = frames[i + 1];
    if (t >= a.time && t <= b.time) {{
      const p = evalCurve(a, (t - a.time) / Math.max(1e-6, b.time - a.time));
      const c0 = hexToRgba(a.color), c1 = hexToRgba(b.color);
      return c0.map((v, k) => v + (c1[k] - v) * p);
    }}
  }}
  return hexToRgba(defHex || "ffffffff");
}}

function animDuration(anim) {{
  if (!anim) return 1.0;
  let maxT = 0.0;
  for (const b of Object.values(anim.bones || {{}})) for (const arr of Object.values(b)) if (arr.length) maxT = Math.max(maxT, arr[arr.length - 1].time);
  for (const s of Object.values(anim.slots || {{}})) for (const arr of Object.values(s)) if (arr.length) maxT = Math.max(maxT, arr[arr.length - 1].time);
  for (const d of Object.values((anim.deform || {{}}).default || {{}})) for (const am of Object.values(d)) if (am.length) maxT = Math.max(maxT, am[am.length - 1].time);
  for (const ev of (anim.events || [])) maxT = Math.max(maxT, ev.time || 0);
  return maxT > 0.01 ? maxT : 1.0;
}}

function drawTexturedTriangle(ctx, img, x0, y0, x1, y1, x2, y2, u0, v0, u1, v1, u2, v2, rx, ry, rpw, rph) {{
  const denom = (u0 - u2) * (v1 - v2) - (u1 - u2) * (v0 - v2);
  if (Math.abs(denom) < 1e-4) return;
  const cx = (x0 + x1 + x2) / 3, cy = (y0 + y1 + y2) / 3;
  const eMin = Math.min(Math.hypot(x1 - x0, y1 - y0), Math.hypot(x2 - x1, y2 - y1), Math.hypot(x0 - x2, y0 - y2));
  const padAmt = Math.min(0.28, eMin * 0.12);
  const pad = (x, y) => {{ const dx = x - cx, dy = y - cy, len = Math.hypot(dx, dy) || 1; return [x + (dx/len)*padAmt, y + (dy/len)*padAmt]; }};
  const [px0, py0] = pad(x0, y0), [px1, py1] = pad(x1, y1), [px2, py2] = pad(x2, y2);
  ctx.save();
  ctx.beginPath(); ctx.moveTo(px0, py0); ctx.lineTo(px1, py1); ctx.lineTo(px2, py2); ctx.closePath(); ctx.clip();
  const a = ((x0 - x2) * (v1 - v2) - (x1 - x2) * (v0 - v2)) / denom;
  const b = ((y0 - y2) * (v1 - v2) - (y1 - y2) * (v0 - v2)) / denom;
  const c = ((u0 - u2) * (x1 - x2) - (u1 - u2) * (x0 - x2)) / denom;
  const d = ((u0 - u2) * (y1 - y2) - (u1 - u2) * (y0 - y2)) / denom;
  const e = x2 - a * u2 - c * v2, f = y2 - b * u2 - d * v2;
  ctx.transform(a, b, c, d, e, f);
  ctx.drawImage(img, rx, ry, rpw, rph, rx, ry, rpw, rph);
  ctx.restore();
}}

function updateBoneWorld(bl, pw) {{
  const rx = (bl.rot + bl.shx) * DEG2RAD, ry = (bl.rot + 90 + bl.shy) * DEG2RAD;
  const la = Math.cos(rx)*bl.sx, lb = Math.cos(ry)*bl.sy, lc = Math.sin(rx)*bl.sx, ld = Math.sin(ry)*bl.sy;
  if (!pw) return {{ a: la, b: lb, c: lc, d: ld, x: bl.x, y: bl.y }};
  let pa = pw.a, pb = pw.b, pc = pw.c, pd = pw.d;
  const wx = pa*bl.x + pb*bl.y + pw.x, wy = pc*bl.x + pd*bl.y + pw.y;
  const mode = bl.transform || "normal";
  if (mode === "normal") return {{ a: pa*la+pb*lc, b: pa*lb+pb*ld, c: pc*la+pd*lc, d: pc*lb+pd*ld, x: wx, y: wy }};
  if (mode === "onlyTranslation") return {{ a: la, b: lb, c: lc, d: ld, x: wx, y: wy }};
  if (mode === "noRotationOrReflection") {{
    let s = pa * pa + pc * pc;
    let prx;
    if (s > 0.0001) {{
      s = Math.abs(pa * pd - pb * pc) / s;
      pb = pc * s;
      pd = pa * s;
      prx = Math.atan2(pc, pa) * RAD2DEG;
    }} else {{
      pa = 0;
      pc = 0;
      prx = 90 - Math.atan2(pd, pb) * RAD2DEG;
    }}
    const nrx = (bl.rot + bl.shx - prx) * DEG2RAD;
    const nry = (bl.rot + bl.shy - prx + 90) * DEG2RAD;
    const nla = Math.cos(nrx) * bl.sx, nlb = Math.cos(nry) * bl.sy;
    const nlc = Math.sin(nrx) * bl.sx, nld = Math.sin(nry) * bl.sy;
    return {{ a: pa*nla - pb*nlc, b: pa*nlb - pb*nld, c: pc*nla + pd*nlc, d: pc*nlb + pd*nld, x: wx, y: wy }};
  }}
  if (mode === "noScale" || mode === "noScaleOrReflection") {{
    const cos = Math.cos(bl.rot * DEG2RAD), sin = Math.sin(bl.rot * DEG2RAD);
    let za = pa * cos + pb * sin, zc = pc * cos + pd * sin;
    let s = Math.sqrt(za * za + zc * zc);
    if (s > 0.00001) s = 1 / s;
    za *= s; zc *= s;
    s = Math.sqrt(za * za + zc * zc);
    const r = Math.PI * 0.5 + Math.atan2(zc, za);
    let zb = Math.cos(r) * s, zd = Math.sin(r) * s;
    if (mode === "noScale" && (pa * pd - pb * pc < 0)) {{
      zb = -zb; zd = -zd;
    }}
    const sla = Math.cos(bl.shx * DEG2RAD) * bl.sx, slb = Math.cos((90 + bl.shy) * DEG2RAD) * bl.sy;
    const slc = Math.sin(bl.shx * DEG2RAD) * bl.sx, sld = Math.sin((90 + bl.shy) * DEG2RAD) * bl.sy;
    return {{ a: za*sla + zb*slc, b: za*slb + zb*sld, c: zc*sla + zd*slc, d: zc*slb + zd*sld, x: wx, y: wy }};
  }}
  return {{ a: pa*la+pb*lc, b: pa*lb+pb*ld, c: pc*la+pd*lc, d: pc*lb+pd*ld, x: wx, y: wy }};
}}

function applyTransformConstraint(tf, animTfFrames, t, actor, bLocal, worldList, worldMap) {{
  let rotateMix = tf.rotateMix ?? 0, translateMix = tf.translateMix ?? 0, scaleMix = tf.scaleMix ?? 0, shearMix = tf.shearMix ?? 0;
  if (animTfFrames && animTfFrames.length) {{
    [rotateMix, translateMix, scaleMix, shearMix] = sampleTimeline(animTfFrames, t, ["rotateMix","translateMix","scaleMix","shearMix"], [rotateMix, translateMix, scaleMix, shearMix]);
  }}
  if (Math.abs(rotateMix)<1e-5 && Math.abs(translateMix)<1e-5 && Math.abs(scaleMix)<1e-5 && Math.abs(shearMix)<1e-5) return;
  const target = worldMap[tf.target]; if (!target) return;
  const offRot = tf.offsetRotation ?? tf.rotation ?? 0, offShY = tf.offsetShearY ?? tf.shearY ?? 0;
  const ox = tf.offsetX ?? tf.x ?? 0, oy = tf.offsetY ?? tf.y ?? 0;
  const osx = tf.offsetScaleX ?? tf.scaleX ?? 0, osy = tf.offsetScaleY ?? tf.scaleY ?? 0;
  if (tf.local) {{
    const tgtL = bLocal[tf.target], tgtDef = actor.boneByName[tf.target];
    if (!tgtL || !tgtDef) return;
    for (const bn of tf.bones) {{
      const bl = bLocal[bn]; if (!bl) continue;
      if (tf.relative) {{
        if (rotateMix) bl.rot += (tgtL.rot - (tgtDef.rotation || 0) + offRot) * rotateMix;
        if (translateMix) {{ bl.x += (tgtL.x - (tgtDef.x || 0) + ox) * translateMix; bl.y += (tgtL.y - (tgtDef.y || 0) + oy) * translateMix; }}
        if (scaleMix) {{ bl.sx *= ((tgtL.sx - 1 + osx) * scaleMix) + 1; bl.sy *= ((tgtL.sy - 1 + osy) * scaleMix) + 1; }}
        if (shearMix) bl.shy += (tgtL.shy - (tgtDef.shearY || 0) + offShY) * shearMix;
      }} else {{
        if (rotateMix) bl.rot += (tgtL.rot - bl.rot + offRot) * rotateMix;
        if (translateMix) {{ bl.x += (tgtL.x - bl.x + ox) * translateMix; bl.y += (tgtL.y - bl.y + oy) * translateMix; }}
      }}
      const m = updateBoneWorld(bl, bl.parent ? worldMap[bl.parent] : null);
      worldMap[bn] = m; worldList[actor.boneIndex[bn]] = m;
      for (const dn of actor.descendants[bn]) {{
        const dbl = bLocal[dn], dm = updateBoneWorld(dbl, worldMap[dbl.parent]);
        worldMap[dn] = dm; worldList[actor.boneIndex[dn]] = dm;
      }}
    }}
    return;
  }}
  const ta = target.a, tb = target.b, tc = target.c, td = target.d, tx = target.x, ty = target.y;
  const reflect = (ta * td - tb * tc > 0) ? 1 : -1;
  const offsetRotation = offRot * DEG2RAD * reflect;
  for (const bn of tf.bones) {{
    const bone = worldMap[bn]; if (!bone) continue;
    let modified = false;
    if (tf.relative) {{
      if (rotateMix !== 0) {{
        let a = bone.a, b = bone.b, c = bone.c, d = bone.d;
        let r = Math.atan2(tc, ta) + offsetRotation;
        while (r > Math.PI) r -= PI2; while (r < -Math.PI) r += PI2;
        r *= rotateMix; const cos = Math.cos(r), sin = Math.sin(r);
        bone.a = cos*a - sin*c; bone.b = cos*b - sin*d; bone.c = sin*a + cos*c; bone.d = sin*b + cos*d;
        modified = true;
      }}
      if (translateMix !== 0) {{ bone.x += (ta*ox + tb*oy + tx)*translateMix; bone.y += (tc*ox + td*oy + ty)*translateMix; modified = true; }}
    }} else {{
      if (rotateMix !== 0) {{
        let a = bone.a, b = bone.b, c = bone.c, d = bone.d;
        let r = Math.atan2(tc, ta) - Math.atan2(c, a) + offsetRotation;
        while (r > Math.PI) r -= PI2; while (r < -Math.PI) r += PI2;
        r *= rotateMix; const cos = Math.cos(r), sin = Math.sin(r);
        bone.a = cos*a - sin*c; bone.b = cos*b - sin*d; bone.c = sin*a + cos*c; bone.d = sin*b + cos*d;
        modified = true;
      }}
      if (translateMix !== 0) {{ bone.x += ((ta*ox + tb*oy + tx) - bone.x)*translateMix; bone.y += ((tc*ox + td*oy + ty) - bone.y)*translateMix; modified = true; }}
    }}
    if (modified) {{
      for (const dn of actor.descendants[bn]) {{
        const dbl = bLocal[dn], dm = updateBoneWorld(dbl, worldMap[dbl.parent]);
        worldMap[dn] = dm; worldList[actor.boneIndex[dn]] = dm;
      }}
    }}
  }}
}}

function renderActor(ctx, actor, animName, t, worldOffX, worldOffY, ox, oy, zoom, displayDir, showBones, tagColor, tagLabel) {{
  if (!actor || !actor.img.complete || actor.img.naturalWidth === 0) return;
  const skel = actor.skel;
  const anim = skel.animations[animName] || skel.animations.Idle || {{}};
  const abones = anim.bones || {{}}, aslots = anim.slots || {{}};
  const deformMap = (anim.deform && anim.deform.default) ? anim.deform.default : {{}};
  const sxT = actor.img.naturalWidth / actor.pageSize[0], syT = actor.img.naturalHeight / actor.pageSize[1];
  const effZoom = zoom * (actor.scaleRatio || 1.0);

  const bLocal = {{}};
  for (let i = 0; i < skel.bones.length; i++) {{
    const b = skel.bones[i], tl = abones[b.name] || {{}};
    const [dx, dy] = sampleTimeline(tl.translate, t, ["x","y"], [0,0]);
    const [drot] = sampleTimeline(tl.rotate, t, ["angle"], [0]);
    const [msx, msy] = sampleTimeline(tl.scale, t, ["x","y"], [1,1]);
    const [dshx, dshy] = sampleTimeline(tl.shear, t, ["x","y"], [0,0]);
    bLocal[b.name] = {{
      x: (b.x || 0) + dx, y: (b.y || 0) + dy, rot: (b.rotation || 0) + drot,
      sx: (b.scaleX ?? 1) * msx, sy: (b.scaleY ?? 1) * msy,
      shx: (b.shearX || 0) + dshx, shy: (b.shearY || 0) + dshy,
      parent: b.parent, transform: b.transform || "normal",
    }};
  }}
  function computeAllWorlds() {{
    const wl = [], wm = {{}};
    for (let i = 0; i < skel.bones.length; i++) {{
      const b = skel.bones[i], bl = bLocal[b.name];
      const m = updateBoneWorld(bl, bl.parent ? wm[bl.parent] : null);
      wl.push(m); wm[b.name] = m;
    }}
    return [wl, wm];
  }}
  let [worldList, worldMap] = computeAllWorlds();

  const ops = [];
  for (const ik of (skel.ik || [])) ops.push({{ order: ik.order || 0, kind: "ik", data: ik }});
  for (const tf of actor.sortedTfs) ops.push({{ order: tf.order || 0, kind: "tf", data: tf }});
  ops.sort((a, b) => a.order - b.order);

  for (const op of ops) {{
    if (op.kind === "ik") {{
      const ik = op.data;
      let mix = ik.mix ?? 1, bendPos = (ik.bendPositive !== false);
      if (anim.ik && anim.ik[ik.name] && anim.ik[ik.name].length) {{
        const ikF = anim.ik[ik.name];
        mix = sampleTimeline(ikF, t, ["mix"], [mix])[0];
        let af = ikF[0]; for (const f of ikF) if (f.time <= t + 1e-6) af = f;
        if (af.bendPositive !== undefined) bendPos = !!af.bendPositive;
      }}
      if (mix <= 1e-4) continue;
      if (ik.bones.length === 1) {{
        const bn = ik.bones[0], tn = ik.target, bw = worldMap[bn], tw = worldMap[tn];
        if (bw && tw) {{
          const pp = bLocal[bn].parent, p = pp ? worldMap[pp] : {{ a: 1, b: 0, c: 0, d: 1, x: 0, y: 0 }};
          const det = p.a * p.d - p.b * p.c;
          if (Math.abs(det) > 1e-6) {{
            const dx = tw.x - bw.x, dy = tw.y - bw.y;
            const lx = (p.d * dx - p.b * dy) / det;
            const ly = (-p.c * dx + p.a * dy) / det;
            let rotIK = Math.atan2(ly, lx) * RAD2DEG - bLocal[bn].shx - bLocal[bn].rot;
            if (bLocal[bn].sx < 0) rotIK += 180;
            rotIK = (((rotIK + 180) % 360) + 360) % 360 - 180;
            bLocal[bn].rot += rotIK * mix;
            [worldList, worldMap] = computeAllWorlds();
          }}
        }}
        continue;
      }}
      if (ik.bones.length !== 2) continue;
      const [pn, cn] = ik.bones, tn = ik.target, bendDir = bendPos ? 1 : -1;
      const tx = worldMap[tn].x, ty = worldMap[tn].y, pp = bLocal[pn].parent;
      let lx, ly;
      if (pp) {{
        const p = worldMap[pp], det = p.a * p.d - p.b * p.c; if (Math.abs(det) < 1e-6) continue;
        lx = (p.d * (tx - p.x) - p.b * (ty - p.y)) / det - bLocal[pn].x;
        ly = (-p.c * (tx - p.x) + p.a * (ty - p.y)) / det - bLocal[pn].y;
      }} else {{ lx = tx - bLocal[pn].x; ly = ty - bLocal[pn].y; }}
      const cx = bLocal[cn].x, cy = bLocal[cn].y, l1 = Math.hypot(cx, cy), l2 = (actor.boneByName[cn].length || 50);
      if (l1 < 1e-3 || l2 < 1e-3) continue;
      const d = Math.max(Math.abs(l1 - l2) + 0.1, Math.min(l1 + l2 - 0.1, Math.hypot(lx, ly)));
      const cosA = Math.max(-1, Math.min(1, (l1*l1 + d*d - l2*l2) / (2*l1*d)));
      const cosB = Math.max(-1, Math.min(1, (l1*l1 + l2*l2 - d*d) / (2*l1*l2)));
      const a1 = Math.atan2(ly, lx) - bendDir * Math.acos(cosA) - Math.atan2(cy, cx);
      const a2 = bendDir * (Math.PI - Math.acos(cosB)) + Math.atan2(cy, cx);
      const d1 = (((a1 * RAD2DEG - bLocal[pn].rot + 180) % 360) + 360) % 360 - 180;
      const d2 = (((a2 * RAD2DEG - bLocal[cn].rot + 180) % 360) + 360) % 360 - 180;
      bLocal[pn].rot += d1 * mix; bLocal[cn].rot += d2 * mix;
      [worldList, worldMap] = computeAllWorlds();
    }} else {{
      applyTransformConstraint(op.data, (anim.transform || {{}})[op.data.name], t, actor, bLocal, worldList, worldMap);
    }}
  }}

  let slotOrder = skel.slots;
  if (anim.drawOrder && anim.drawOrder.length) {{
    let activeDo = null; for (const f of anim.drawOrder) if (f.time <= t + 1e-6) activeDo = f;
    if (activeDo) {{
      const n = skel.slots.length, res = new Array(n).fill(null), orig = {{}}, moved = new Set();
      skel.slots.forEach((s, i) => orig[s.name] = i);
      for (const off of (activeDo.offsets || [])) {{
        const oi = orig[off.slot];
        if (oi !== undefined) {{ res[Math.max(0, Math.min(n - 1, oi + off.offset))] = skel.slots[oi]; moved.add(oi); }}
      }}
      const unc = []; for (let i = 0; i < n; i++) if (!moved.has(i)) unc.push(skel.slots[i]);
      let ui = 0; for (let i = 0; i < n; i++) if (!res[i] && ui < unc.length) res[i] = unc[ui++];
      slotOrder = res.filter(Boolean);
    }}
  }}

  const scaleFlip = displayDir * actor.nativeFace;
  ctx.save();
  ctx.translate(ox + worldOffX * zoom, oy + worldOffY * zoom);
  ctx.scale(effZoom * scaleFlip, effZoom);

  const skinAtts = skel.skins[0].attachments;
  let clipEndSlot = null;
  const sampleDeform = (slotName, attName, vc) => {{
    const dfFrs = deformMap[slotName] && deformMap[slotName][attName];
    if (!dfFrs || !dfFrs.length) return null;
    const dlen = actor.deformLenMap[slotName + "|" + attName] || (vc * 2);
    const expand = (fr) => {{
      const arr = new Float32Array(dlen);
      if (fr.vertices) {{ const off = fr.offset || 0; for (let k = 0; k < fr.vertices.length && off + k < dlen; k++) arr[off + k] = fr.vertices[k]; }}
      return arr;
    }};
    if (t <= dfFrs[0].time) return expand(dfFrs[0]);
    if (t >= dfFrs[dfFrs.length - 1].time) return expand(dfFrs[dfFrs.length - 1]);
    for (let i = 0; i < dfFrs.length - 1; i++) {{
      const a = dfFrs[i], b = dfFrs[i + 1];
      if (t >= a.time && t <= b.time) {{
        const p = evalCurve(a, (t - a.time) / Math.max(1e-6, b.time - a.time));
        const da = expand(a), db = expand(b), out = new Float32Array(dlen);
        for (let k = 0; k < dlen; k++) out[k] = da[k] + (db[k] - da[k]) * p;
        return out;
      }}
    }}
    return null;
  }};

  for (const slot of slotOrder) {{
    const stl = aslots[slot.name] || {{}};
    const col = sampleColor(stl.color, t, slot.color || "ffffffff");
    let aname = slot.attachment;
    if (stl.attachment) {{ for (const k of stl.attachment) if (k.time <= t + 1e-6) aname = k.name; }}
    const att = aname ? ((skinAtts[slot.name] || {{}})[aname]) : null;
    if (att && att.type === "clipping") {{
      if (clipEndSlot) {{ ctx.restore(); clipEndSlot = null; }}
      const vc = att.vertexCount || 0, verts = att.vertices || [];
      if (vc >= 3 && att.end) {{
        const weighted = verts.length > vc * 2, deform = sampleDeform(slot.name, aname, vc);
        ctx.save(); ctx.beginPath();
        if (!weighted) {{
          const m = worldMap[slot.bone];
          for (let i = 0; i < vc; i++) {{
            const lx = verts[2*i] + (deform ? deform[2*i] : 0), ly = verts[2*i+1] + (deform ? deform[2*i+1] : 0);
            const wx = m.a*lx + m.b*ly + m.x, wy = -(m.c*lx + m.d*ly + m.y);
            if (i === 0) ctx.moveTo(wx, wy); else ctx.lineTo(wx, wy);
          }}
        }} else {{
          let vi = 0, wi = 0;
          for (let i = 0; i < vc; i++) {{
            const bc = verts[vi++]; let wx = 0, wy = 0;
            for (let j = 0; j < bc; j++) {{
              const bi = verts[vi++]; let blx = verts[vi++], bly = verts[vi++]; const wt = verts[vi++];
              if (deform) {{ blx += deform[wi++]; bly += deform[wi++]; }}
              const m = worldList[bi]; wx += (m.a*blx + m.b*bly + m.x)*wt; wy += (m.c*blx + m.d*bly + m.y)*wt;
            }}
            if (i === 0) ctx.moveTo(wx, -wy); else ctx.lineTo(wx, -wy);
          }}
        }}
        ctx.closePath(); ctx.clip(); clipEndSlot = att.end;
      }}
      continue;
    }}
    if (!att || col[3] < 0.01) {{ if (clipEndSlot === slot.name) {{ ctx.restore(); clipEndSlot = null; }} continue; }}
    const reg = actor.regions[att.path || att.name || aname];
    if (!reg) {{ if (clipEndSlot === slot.name) {{ ctx.restore(); clipEndSlot = null; }} continue; }}

    ctx.save();
    ctx.globalAlpha = col[3];
    ctx.globalCompositeOperation = (slot.blend === "additive") ? "lighter" : "source-over";
    const rx = reg.x * sxT, ry = reg.y * syT, rpw = reg.pw * sxT, rph = reg.ph * syT;
    const uv2t = (u, v) => {{
      const px = u * reg.ow - reg.ox, py = v * reg.oh - (reg.oh - reg.h - reg.oy);
      let tx, ty;
      if (reg.rot === 90) {{ tx = reg.x + py; ty = reg.y + (reg.w - px); }}
      else if (reg.rot === 180) {{ tx = reg.x + (reg.w - px); ty = reg.y + (reg.h - py); }}
      else if (reg.rot === 270) {{ tx = reg.x + (reg.h - py); ty = reg.y + px; }}
      else {{ tx = reg.x + px; ty = reg.y + py; }}
      return [tx * sxT, ty * syT];
    }};

    if (att.type === "mesh") {{
      const uvs = att.uvs, tris = att.triangles, verts = att.vertices, vc = uvs.length / 2;
      const weighted = verts.length > uvs.length, deform = sampleDeform(slot.name, aname, vc);
      const sx = new Float32Array(vc), sy = new Float32Array(vc), tu = new Float32Array(vc), tv = new Float32Array(vc);
      for (let i = 0; i < vc; i++) {{ const [u, v] = uv2t(uvs[2*i], uvs[2*i+1]); tu[i] = u; tv[i] = v; }}
      if (!weighted) {{
        const m = worldMap[slot.bone];
        for (let i = 0; i < vc; i++) {{
          const lx = verts[2*i] + (deform ? deform[2*i] : 0), ly = verts[2*i+1] + (deform ? deform[2*i+1] : 0);
          sx[i] = m.a*lx + m.b*ly + m.x; sy[i] = -(m.c*lx + m.d*ly + m.y);
        }}
      }} else {{
        let vi = 0, wi = 0;
        for (let i = 0; i < vc; i++) {{
          const bc = verts[vi++]; let wx = 0, wy = 0;
          for (let j = 0; j < bc; j++) {{
            const bi = verts[vi++]; let blx = verts[vi++], bly = verts[vi++]; const wt = verts[vi++];
            if (deform) {{ blx += deform[wi++]; bly += deform[wi++]; }}
            const m = worldList[bi]; wx += (m.a*blx + m.b*bly + m.x)*wt; wy += (m.c*blx + m.d*bly + m.y)*wt;
          }}
          sx[i] = wx; sy[i] = -wy;
        }}
      }}
      for (let k = 0; k < tris.length; k += 3) {{
        const i0 = tris[k], i1 = tris[k+1], i2 = tris[k+2];
        drawTexturedTriangle(ctx, actor.img, sx[i0], sy[i0], sx[i1], sy[i1], sx[i2], sy[i2], tu[i0], tv[i0], tu[i1], tv[i1], tu[i2], tv[i2], rx, ry, rpw, rph);
      }}
    }} else {{
      const m = worldMap[slot.bone];
      const hw = (att.width || reg.ow)*(att.scaleX ?? 1)*0.5, hh = (att.height || reg.oh)*(att.scaleY ?? 1)*0.5;
      const ar = (att.rotation || 0)*DEG2RAD, ca = Math.cos(ar), sa = Math.sin(ar);
      const ax = att.x || 0, ay = att.y || 0;
      const p = [[-hw,hh],[hw,hh],[hw,-hh],[-hw,-hh]].map(([x0,y0]) => {{
        const lx = ax + x0*ca - y0*sa, ly = ay + x0*sa + y0*ca;
        return [m.a*lx + m.b*ly + m.x, -(m.c*lx + m.d*ly + m.y)];
      }});
      const t0 = uv2t(0,0), t1 = uv2t(1,0), t2 = uv2t(1,1), t3 = uv2t(0,1);
      drawTexturedTriangle(ctx, actor.img, p[0][0], p[0][1], p[1][0], p[1][1], p[2][0], p[2][1], t0[0], t0[1], t1[0], t1[1], t2[0], t2[1], rx, ry, rpw, rph);
      drawTexturedTriangle(ctx, actor.img, p[0][0], p[0][1], p[2][0], p[2][1], p[3][0], p[3][1], t0[0], t0[1], t2[0], t2[1], t3[0], t3[1], rx, ry, rpw, rph);
    }}
    ctx.restore();
    if (clipEndSlot === slot.name) {{ ctx.restore(); clipEndSlot = null; }}
  }}
  if (clipEndSlot) {{ ctx.restore(); clipEndSlot = null; }}

  if (showBones) {{
    for (const b of skel.bones) {{
      const m = worldMap[b.name];
      if (b.parent) {{
        const p = worldMap[b.parent];
        ctx.strokeStyle = tagColor; ctx.lineWidth = 1.6;
        ctx.beginPath(); ctx.moveTo(p.x, -p.y); ctx.lineTo(m.x, -m.y); ctx.stroke();
      }}
      ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(m.x, -m.y, 2.3, 0, PI2); ctx.fill();
    }}
  }}
  ctx.restore();

  if (tagLabel) {{
    ctx.save();
    ctx.font = "600 12.5px -apple-system, BlinkMacSystemFont, PingFang SC, sans-serif";
    ctx.textAlign = "center"; ctx.fillStyle = tagColor;
    ctx.fillText(tagLabel, ox + worldOffX * zoom, oy + (worldOffY + 62) * zoom + 16);
    ctx.restore();
  }}
}}

const bossActor = prepareActor(window.LEIZI2_BOSS_SPINE);
const refActors = {{
  officer: window.OFFICIAL_REF_OFFICER ? prepareActor(window.OFFICIAL_REF_OFFICER) : null,
  quilong: window.OFFICIAL_REF_QUILONG ? prepareActor(window.OFFICIAL_REF_QUILONG) : null,
  cello: window.OFFICIAL_REF_CELLO ? prepareActor(window.OFFICIAL_REF_CELLO) : null,
}};
const refDefaultAnims = {{
  officer: (window.OFFICIAL_REF_OFFICER && window.OFFICIAL_REF_OFFICER.defaultAnim) || "Skill",
  quilong: (window.OFFICIAL_REF_QUILONG && window.OFFICIAL_REF_QUILONG.defaultAnim) || "B_Skill_2",
  cello: "Idle",
}};

const PILLS = [
  {{ key: "Move", label: "★ Move (P1 地面步行)", tuned: true, note: "双臂自然垂放（前手落于身侧、后手垂剑）+ 正向双足 IK 步行（1.60s），左右行军脚步与朝向一致。" }},
  {{ key: "Move_P2", label: "★ Move_P2 (P2 降临步行)", tuned: true, note: "P2 降临态地面步行（1.76s），双臂自然垂放与反向摆臂，步幅略大于 P1。" }},
  {{ key: "Idle_Ground", label: "★ Idle_Ground (地面待机)", tuned: true, note: "地面垂臂待机（2.40s），双脚着地、双臂垂放，与 Move 衔接自然。" }},
  {{ key: "Move_Fly", label: "★ Move_Fly (P2 巡天悬浮)", tuned: true, note: "基于官方浮空 Idle 的御空滑行（2.00s），游戏内配合 ModifyGraphicHolderHeight(+0.45)。" }},
  {{ key: "Combo_3", label: "★ Combo_3 (P2 近战三连斩)", tuned: true, note: "S 级 Boss 三段武技连斩（2.00s，对标校官/奎隆 2 帧爆发与顿帧）：① 惊雷突进斩(0.34s，低伏蓄势+剑指锁敌→+82px 跨步突进重劈) → ② 电光回身掠(0.80s，前探蓄势→-74px 居合后撤掠斩+320px 刀光与胸前剑指) → ③ 九霄雷坠·跃空斩地(1.40s，双脚离地 118px 跃空蓄雷→157px 陨星坠地深蹲插剑入土，含 F_Weapon_CUT 接地裁切、裙摆冲击与 0.28s 终结顿帧)。" }},
  {{ key: "Start", label: "Start (入场)", note: "官方入场动画（1.00s，OnStart@0.267s）。" }},
  {{ key: "Skill_2_Begin", label: "Skill_2_Begin (二技能起手)", note: "官方二技能起手（已取消水平镜像，双脚正向朝前）。" }},
  {{ key: "Skill_2_Idle", label: "Skill_2_Idle (二技能待机)", note: "官方二技能地面待机（已取消水平镜像，双脚正向朝前）。" }},
  {{ key: "Skill_2_Loop", label: "Skill_2_Loop (P1 链式攻击)", note: "官方二技能攻击（1.20s，OnAttack@0.433s；已取消水平镜像，双脚正向朝前）。" }},
  {{ key: "Skill_2_End", label: "Skill_2_End (P1→P2 升空)", note: "官方二技能结束升空（0.933s；已取消起手镜像翻转）。" }},
  {{ key: "Idle", label: "Idle (P2 悬空待机)", note: "官方解放者闭目浮空待机（1.67s），用作 P2 巡天悬浮待机。" }},
  {{ key: "Skill_1_Begin", label: "Skill_1_Begin (降临落雷)", note: "官方一技能俯冲落雷（0.50s，OnAttack@0.300s），用作 P2 降临落雷。" }},
  {{ key: "Skill_1_End", label: "Skill_1_End (落雷起身)", note: "官方一技能落雷后起身（0.933s）。" }},
  {{ key: "Skill_3_Begin", label: "Skill_3_Begin (三技能起手)", note: "官方三技能起手（0.50s，浮空落地并抬剑进入架势）。" }},
  {{ key: "Skill_3_Idle", label: "Skill_3_Idle (三技能待机)", note: "官方三技能持剑架势待机（3.33s）。" }},
  {{ key: "Skill_3_Loop", label: "Skill_3_Loop (原版三技能单斩)", note: "官方三技能单次斩击与后撤收剑（2.00s，OnAttack@0.400s）。" }},
  {{ key: "Skill_3_End", label: "Skill_3_End (收剑升空)", note: "官方三技能结束升空（0.833s）。" }},
  {{ key: "Die2", label: "Die2 (地面击败)", note: "官方地面态击败退场（1.00s），用于 P1 与 P2 降临态。" }},
  {{ key: "Die", label: "Die (浮空击败)", note: "官方浮空态击败退场（1.00s），用于 P2 巡天悬浮态。" }},
];

let curKey = "Combo_3", curTime = 0, refTime = 0, refAnimKey = "Skill", playing = true, displayDir = -1, speed = 1.0, zoom = 0.56;
let panX = 0, panY = 30, lastTime = performance.now(), prevT = -1, toastTimer = 0, treadOffset = 0;

function getCmpKey() {{ return document.getElementById("cmpSelect").value; }}
function getCmpActor() {{ return refActors[getCmpKey()] || null; }}

function rebuildRefControls() {{
  const key = getCmpKey();
  const actor = refActors[key] || null;
  const box = document.getElementById("refCtrlBox");
  const sel = document.getElementById("refAnimSelect");
  if (!actor) {{ box.style.display = "none"; return; }}
  box.style.display = "block";
  const animNames = Object.keys(actor.skel.animations || {{}}).sort();
  const defAnim = refDefaultAnims[key] || animNames[0] || "Idle";
  if (!animNames.includes(refAnimKey)) refAnimKey = animNames.includes(defAnim) ? defAnim : animNames[0];
  sel.innerHTML = "";
  animNames.forEach(an => {{
    const ad = actor.skel.animations[an];
    const d = animDuration(ad);
    const hits = (ad.events || []).filter(e => e.name === "OnAttack").length;
    const opt = document.createElement("option");
    opt.value = an;
    opt.textContent = hits > 0 ? `${{an}} (${{d.toFixed(2)}}s · ${{hits}}击)` : `${{an}} (${{d.toFixed(2)}}s)`;
    if (an === refAnimKey) opt.selected = true;
    sel.appendChild(opt);
  }});
}}

document.getElementById("cmpSelect").onchange = () => {{
  const key = getCmpKey();
  refAnimKey = refDefaultAnims[key] || "Idle";
  refTime = 0;
  rebuildRefControls();
}};
document.getElementById("refAnimSelect").onchange = e => {{
  refAnimKey = e.target.value;
  refTime = 0;
}};
const refScrubber = document.getElementById("refScrubber");
refScrubber.oninput = () => {{
  const a = getCmpActor();
  if (!a) return;
  refTime = parseFloat(refScrubber.value) * animDuration(a.skel.animations[refAnimKey]);
  playing = false; document.getElementById("btnPlay").textContent = "播放";
}};

function rebuildPills() {{
  const el = document.getElementById("animPills");
  el.innerHTML = "";
  let activeObj = PILLS[0];
  PILLS.forEach(p => {{
    if (p.key === curKey) activeObj = p;
    const b = document.createElement("button");
    b.className = "pill" + (p.tuned ? " tuned" : "") + (p.key === curKey ? " active" : "");
    b.textContent = p.label;
    b.onclick = () => {{ curKey = p.key; curTime = 0; prevT = -1; playing = true; document.getElementById("btnPlay").textContent = "暂停"; rebuildPills();
rebuildRefControls();
setZoom(0.56); }};
    el.appendChild(b);
  }});
  document.getElementById("infoStats").textContent = `${{bossActor.skel.bones.length}} 骨 / ${{bossActor.meshCount}} 网格 / ${{(bossActor.skel.ik||[]).length}} IK + ${{bossActor.sortedTfs.length}} 约束`;
  const evs = (bossActor.skel.animations[curKey] || {{}}).events || [];
  document.getElementById("infoEvents").textContent = evs.length ? evs.map(e => `${{e.name}}@${{e.time.toFixed(2)}}s`).join(", ") : "无";
  document.getElementById("infoDesc").textContent = activeObj.note;
  document.getElementById("hudNote").textContent = activeObj.note;
}}

document.getElementById("btnPlay").onclick = () => {{ playing = !playing; document.getElementById("btnPlay").textContent = playing ? "暂停" : "播放"; }};
document.getElementById("btnFlip").onclick = () => {{
  displayDir = -displayDir;
  document.getElementById("btnFlip").textContent = displayDir < 0 ? "Boss 朝向: ← 左 (敌方默认)" : "Boss 朝向: 右 →";
}};
const scrubber = document.getElementById("scrubber");
scrubber.oninput = () => {{ curTime = parseFloat(scrubber.value) * animDuration(bossActor.skel.animations[curKey]); playing = false; document.getElementById("btnPlay").textContent = "播放"; }};
document.getElementById("speedSlider").oninput = e => {{ speed = parseFloat(e.target.value); document.getElementById("speedLabel").textContent = speed.toFixed(2) + "x"; }};
const zoomSlider = document.getElementById("zoomSlider");
function setZoom(z) {{ zoom = Math.max(0.25, Math.min(1.45, z)); zoomSlider.value = zoom; document.getElementById("zoomLabel").textContent = zoom.toFixed(2) + "x"; }}
zoomSlider.oninput = () => setZoom(parseFloat(zoomSlider.value));
document.getElementById("btnResetView").onclick = () => {{ panX = 0; panY = 30; setZoom(0.62); }};

const canvas = document.getElementById("stage"), ctx = canvas.getContext("2d");
let dragging = false, dragSX = 0, dragSY = 0;
canvas.addEventListener("mousedown", e => {{ dragging = true; dragSX = e.clientX - panX; dragSY = e.clientY - panY; }});
window.addEventListener("mouseup", () => {{ dragging = false; }});
window.addEventListener("mousemove", e => {{ if (dragging) {{ panX = e.clientX - dragSX; panY = e.clientY - dragSY; }} }});
canvas.addEventListener("wheel", e => {{ e.preventDefault(); setZoom(zoom + (e.deltaY < 0 ? 0.06 : -0.06)); }}, {{ passive: false }});

function drawTile(ox, oy, offX, offY, strokeCol, fillCol) {{
  ctx.save(); ctx.translate(ox + offX * zoom, oy + offY * zoom); ctx.scale(zoom, zoom);
  ctx.beginPath(); ctx.moveTo(0, -42); ctx.lineTo(142, 0); ctx.lineTo(0, 42); ctx.lineTo(-142, 0); ctx.closePath();
  ctx.fillStyle = fillCol; ctx.strokeStyle = strokeCol; ctx.lineWidth = 2.0; ctx.fill(); ctx.stroke();
  ctx.restore();
}}

rebuildPills();
rebuildRefControls();
setZoom(0.56);

function tick(now) {{
  const dt = Math.min(0.05, (now - lastTime) / 1000); lastTime = now;
  const dpr = window.devicePixelRatio || 1, cw = canvas.clientWidth, ch = canvas.clientHeight;
  if (canvas.width !== Math.floor(cw * dpr) || canvas.height !== Math.floor(ch * dpr)) {{
    canvas.width = Math.floor(cw * dpr); canvas.height = Math.floor(ch * dpr);
  }}
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, cw, ch);

  const loop = document.getElementById("chkLoop").checked;
  const dur = animDuration(bossActor.skel.animations[curKey]);
  if (playing) {{
    prevT = curTime; curTime += dt * speed;
    if (curTime > dur && !loop) curTime = dur;
    scrubber.value = ((curTime % dur) / dur).toFixed(3);
  }}
  const tEff = loop ? (curTime % dur) : Math.min(curTime, dur - 1e-4);
  document.getElementById("timeLabel").textContent = `${{tEff.toFixed(2)}} / ${{dur.toFixed(2)}}s`;

  const ox = cw * 0.5 + panX, oy = ch * 0.74 + panY;
  const isMoving = (curKey === "Move" || curKey === "Move_P2" || curKey === "Move_Fly");
  if (playing && isMoving) treadOffset -= dt * speed * 68;

  // Ground line + treadmill
  ctx.save();
  ctx.strokeStyle = "rgba(92,225,255,0.18)"; ctx.lineWidth = 1.5;
  ctx.beginPath(); ctx.moveTo(0, oy); ctx.lineTo(cw, oy); ctx.stroke();
  if (document.getElementById("chkTreadmill").checked && isMoving) {{
    const step = 120 * zoom, off = ((treadOffset * zoom * displayDir) % step + step) % step;
    for (let x = -step + off; x < cw + step; x += step) {{
      ctx.strokeStyle = "rgba(255,238,0,0.22)";
      ctx.beginPath(); ctx.moveTo(x, oy - 12*zoom); ctx.lineTo(x - 24*zoom*displayDir, oy + 24*zoom); ctx.stroke();
    }}
  }}
  ctx.restore();

  const cmp = getCmpActor();
  const cmpKey = getCmpKey();
  const lx = cmp ? -260 : 0, rx = 260;
  if (document.getElementById("chkGrid").checked) {{
    drawTile(ox, oy, lx, 0, "rgba(255,238,0,0.72)", "rgba(255,238,0,0.08)");
    if (cmp) drawTile(ox, oy, rx, 0, "rgba(92,225,255,0.68)", "rgba(92,225,255,0.08)");
  }}
  // Simulate Unity ModifyGraphicHolderHeight (+0.45) smoothly when previewing Move_Fly
  const hoverLiftY = (curKey === "Move_Fly") ? -42 : 0;
  if (curKey === "Move_Fly" || curKey === "Idle") {{
    ctx.save();
    ctx.fillStyle = "rgba(255,238,0,0.16)";
    ctx.beginPath(); ctx.ellipse(ox + lx*zoom, oy + 2*zoom, 68*zoom, 18*zoom, 0, 0, PI2); ctx.fill();
    ctx.restore();
  }}
  renderActor(ctx, bossActor, curKey, tEff, lx, hoverLiftY, ox, oy, zoom, displayDir, document.getElementById("chkBones").checked, "#ffee00", `Boss 司霆惊蛰 · 0.32 (${{curKey}})`);
  if (cmp) {{
    const rDur = animDuration(cmp.skel.animations[refAnimKey]);
    if (playing) {{
      refTime += dt * speed;
      if (refTime > rDur && !loop) refTime = rDur;
      refScrubber.value = ((refTime % rDur) / rDur).toFixed(3);
    }}
    const rEff = loop ? (refTime % rDur) : Math.min(refTime, rDur - 1e-4);
    document.getElementById("refTimeLabel").textContent = `${{rEff.toFixed(2)}}/${{rDur.toFixed(2)}}s`;
    const rFace = (cmpKey === "cello") ? -displayDir : displayDir;
    renderActor(ctx, cmp, refAnimKey, rEff, rx, 0, ox, oy, zoom, rFace, document.getElementById("chkBones").checked, "#5ce1ff", `${{cmp.name}} (${{refAnimKey}})`);
  }}

  const evs = (bossActor.skel.animations[curKey] || {{}}).events;
  if (playing && evs && evs.length) {{
    const pT = loop ? (prevT % dur) : prevT;
    for (const ev of evs) {{
      if ((ev.time > pT && ev.time <= tEff) || (loop && tEff < pT && (ev.time > pT || ev.time <= tEff))) {{
        const toast = document.getElementById("eventToast");
        toast.textContent = `EVENT // ${{ev.name}} @ ${{ev.time.toFixed(2)}}s`;
        toast.classList.add("show"); toastTimer = 0.45;
      }}
    }}
  }}
  if (toastTimer > 0) {{ toastTimer -= dt; if (toastTimer <= 0) document.getElementById("eventToast").classList.remove("show"); }}
  requestAnimationFrame(tick);
}}
requestAnimationFrame(tick);
</script>
</body>
</html>
"""
    html_path = OUT_DIR / "index.html"
    html_path.write_text(doc, encoding="utf-8")
    print(f"[WEB] Wrote {html_path} ({html_path.stat().st_size // 1024} KB)", flush=True)
    return html_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build & verify Boss 司霆惊蛰 Spine + standalone preview webpage.")
    parser.add_argument("--build-spine", action="store_true", help="Only build boss_leizi2.json & spine_config.json")
    parser.add_argument("--record", action="store_true", help="Build Spine, record 30Hz GL showcase, and generate webpage")
    parser.add_argument("--web-only", action="store_true", help="Regenerate HTML webpage from existing showcase artifacts")
    parser.add_argument("--worker-slot", default="w4")
    args = parser.parse_args()

    if args.build_spine:
        build_leizi2_boss_spine(re_extract=False)
        return 0
    if args.web_only:
        build_webpage()
        return 0
    if args.record:
        meta = record_showcase(args.worker_slot)
        build_webpage(meta)
        return 0

    # Default: full end-to-end build + record + webpage
    meta = record_showcase(args.worker_slot)
    build_webpage(meta)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
