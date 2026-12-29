#!/usr/bin/env python3
"""Standalone offline helper to export raw Spine 3.8 assets from a local Arknights client
into a custom unit's external asset folder for testing when custom artwork is unavailable.

NOTE: This script is purely an offline creator/testing utility and is NOT part of the
runtime custom-operator API. At runtime, ArkStudioPlayer.exe loads only the exported raw
files declared in `external_spine` relative to the custom unit's manifest directory.

Examples:
    PYTHONPATH=src .venv/bin/python tools/export_vanilla_assets.py spine enemy_1514_smephi \\
        --out custom_units/assets/char_custom_ember_cantor/spine --name singer

    PYTHONPATH=src .venv/bin/python tools/export_vanilla_assets.py spine enemy_1543_cstlrs \\
        --out custom_units/assets/char_custom_astral_architect/spine --name kristen --format both
"""
from __future__ import annotations

import argparse
import ctypes
import json
from pathlib import Path
import struct
import sys
from typing import Any

import lz4.block
from PIL import Image
import UnityPy
from UnityPy.enums.BundleFile import CompressionFlags
from UnityPy.helpers import CompressionHelper

ARK_BATTLE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ARK_BATTLE_ROOT.parent
UNITS_DIR = ARK_BATTLE_ROOT / "custom_units"
if str(ARK_BATTLE_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))

from arkstudio.core.runtime_paths import resolve_client_ab_root as _ssot_resolve_ab_root  # noqa: E402
from arkstudio.materials.formats.unity_reader import locate_native_lz4ak as _locate_native_lz4ak  # noqa: E402

_LZ4AK_DIR = ARK_BATTLE_ROOT / "dependencies/lz4ak-native"
LZ4AK_SO = _locate_native_lz4ak() or (
    _LZ4AK_DIR / ("lz4ak_native.dll" if sys.platform == "win32" else ("liblz4ak_native.dylib" if sys.platform == "darwin" else "liblz4ak_native.so"))
)


def _install_lz4ak_decoder() -> None:
    lib_path = _locate_native_lz4ak() or LZ4AK_SO
    if not lib_path or not lib_path.is_file():
        raise FileNotFoundError(
            f"Missing native LZ4AK codec library under {_LZ4AK_DIR}. "
            "Build lz4ak_native first (or run Web Setup)."
        )
    lib = ctypes.CDLL(str(lib_path))
    lz4ak_fix = lib.lz4ak_fix_inplace
    lz4ak_fix.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t]
    lz4ak_fix.restype = ctypes.c_int

    def _decomp_lz4ak(compressed_data: bytes, uncompressed_size: int) -> bytes:
        buf = bytearray(compressed_data)
        raw = (ctypes.c_uint8 * len(buf)).from_buffer(buf)
        lz4ak_fix(ctypes.addressof(raw), len(buf), uncompressed_size)
        return lz4.block.decompress(buf, uncompressed_size)

    CompressionHelper.DECOMPRESSION_MAP[CompressionFlags.LZHAM] = _decomp_lz4ak


def _resolve_ab_root(explicit: str | None) -> Path:
    resolved = _ssot_resolve_ab_root(explicit, platform="Windows")
    if resolved is not None and resolved.is_dir():
        return resolved
    raise FileNotFoundError(
        "Could not locate Arknights StreamingAssets/AB/Windows directory; pass --ab-root or set "
        "ARKSTUDIO_AB_ROOT / ARKSTUDIO_CLIENT_DIR."
    )


# ---------------------------------------------------------------------------
# Full Spine 3.8 Binary (.skel) -> JSON converter (preserving Spine Events!)
# ---------------------------------------------------------------------------

_TRANSFORM_MODES = [
    "normal",
    "onlyTranslation",
    "noRotationOrReflection",
    "noScale",
    "noScaleOrReflection",
]
_BLEND_MODES = ["normal", "additive", "multiply", "screen"]


class Spine38BinaryToJson:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0
        self.strings: list[str | None] = []

    def rb(self) -> int:
        v = self.data[self.pos]
        self.pos += 1
        return v

    def rsb(self) -> int:
        v = struct.unpack_from(">b", self.data, self.pos)[0]
        self.pos += 1
        return v

    def rbool(self) -> bool:
        return self.rb() != 0

    def rshort(self) -> int:
        v = struct.unpack_from(">h", self.data, self.pos)[0]
        self.pos += 2
        return v

    def rint32(self) -> int:
        v = struct.unpack_from(">i", self.data, self.pos)[0]
        self.pos += 4
        return v

    def rvarint(self, optimize_positive: bool = True) -> int:
        b = self.rb()
        res = b & 0x7F
        for s in (7, 14, 21, 28):
            if not (b & 0x80):
                break
            b = self.rb()
            res |= (b & 0x7F) << s
        res &= 0xFFFFFFFF
        if optimize_positive:
            return res - 0x100000000 if (res & 0x80000000) else res
        return (res >> 1) ^ -(res & 1)

    def rfloat(self) -> float:
        v = struct.unpack_from(">f", self.data, self.pos)[0]
        self.pos += 4
        return v

    def rstr(self) -> str | None:
        n = self.rvarint(True)
        if n == 0:
            return None
        if n == 1:
            return ""
        s = self.data[self.pos : self.pos + n - 1].decode("utf-8", "replace")
        self.pos += n - 1
        return s

    def rref(self) -> str | None:
        i = self.rvarint(True)
        return None if i == 0 else self.strings[i - 1]

    def rfa(self, n: int) -> list[float]:
        return [self.rfloat() for _ in range(n)]

    def rsa(self) -> list[int]:
        return [self.rshort() for _ in range(self.rvarint(True))]

    def rcolor_hex(self) -> str:
        c = struct.unpack_from(">I", self.data, self.pos)[0]
        self.pos += 4
        return f"{c:08x}"

    def rverts(self, vc: int) -> list[Any]:
        if not self.rbool():
            return [round(v, 3) for v in self.rfa(vc * 2)]
        out: list[Any] = []
        for _ in range(vc):
            bc = self.rvarint(True)
            out.append(bc)
            for _ in range(bc):
                out.append(self.rvarint(True))
                out.append(round(self.rfloat(), 3))
                out.append(round(self.rfloat(), 3))
                out.append(round(self.rfloat(), 4))
        return out

    def rcurve(self, frame: dict[str, Any]) -> None:
        ct = self.rb()
        if ct == 1:
            frame["curve"] = "stepped"
        elif ct == 2:
            frame["curve"] = round(self.rfloat(), 4)
            frame["c2"] = round(self.rfloat(), 4)
            frame["c3"] = round(self.rfloat(), 4)
            frame["c4"] = round(self.rfloat(), 4)

    def rattachment(self, name: str, nonessential: bool) -> dict[str, Any]:
        aname = self.rref() or name
        t = self.rb()
        if t == 0:  # region
            path = self.rref() or aname
            rot = self.rfloat()
            x = self.rfloat()
            y = self.rfloat()
            sx = self.rfloat()
            sy = self.rfloat()
            w = self.rfloat()
            h = self.rfloat()
            col = self.rcolor_hex()
            att: dict[str, Any] = {
                "type": "region",
                "x": round(x, 3),
                "y": round(y, 3),
                "width": round(w, 3),
                "height": round(h, 3),
            }
            if aname != name:
                att["name"] = aname
            if path != aname:
                att["path"] = path
            if abs(rot) > 1e-4:
                att["rotation"] = round(rot, 3)
            if abs(sx - 1.0) > 1e-4:
                att["scaleX"] = round(sx, 4)
            if abs(sy - 1.0) > 1e-4:
                att["scaleY"] = round(sy, 4)
            if col != "ffffffff":
                att["color"] = col
            return att
        if t == 1:  # boundingbox
            vc = self.rvarint(True)
            verts = self.rverts(vc)
            if nonessential:
                self.rint32()
            return {"type": "boundingbox", "vertexCount": vc, "vertices": verts}
        if t == 2:  # mesh
            path = self.rref() or aname
            col = self.rcolor_hex()
            vc = self.rvarint(True)
            uvs = [round(v, 5) for v in self.rfa(vc * 2)]
            tris = self.rsa()
            verts = self.rverts(vc)
            hull = self.rvarint(True)
            if nonessential:
                self.rsa()
                self.rfloat()
                self.rfloat()
            att = {"type": "mesh", "uvs": uvs, "triangles": tris, "vertices": verts, "hull": hull}
            if aname != name:
                att["name"] = aname
            if path != aname:
                att["path"] = path
            if col != "ffffffff":
                att["color"] = col
            return att
        if t == 3:  # linkedmesh
            path = self.rref() or aname
            col = self.rcolor_hex()
            sk = self.rref()
            parent = self.rref()
            deform = self.rbool()
            if nonessential:
                self.rfloat()
                self.rfloat()
            att = {"type": "linkedmesh", "parent": parent, "deform": deform}
            if sk:
                att["skin"] = sk
            if aname != name:
                att["name"] = aname
            if path != aname:
                att["path"] = path
            if col != "ffffffff":
                att["color"] = col
            return att
        if t == 4:  # path
            closed = self.rbool()
            cs = self.rbool()
            vc = self.rvarint(True)
            verts = self.rverts(vc)
            lengths = [round(v, 3) for v in self.rfa(vc // 3)]
            if nonessential:
                self.rint32()
            return {"type": "path", "closed": closed, "constantSpeed": cs, "vertexCount": vc, "vertices": verts, "lengths": lengths}
        if t == 5:  # point
            rot = self.rfloat()
            x = self.rfloat()
            y = self.rfloat()
            if nonessential:
                self.rint32()
            return {"type": "point", "rotation": round(rot, 3), "x": round(x, 3), "y": round(y, 3)}
        if t == 6:  # clipping
            end_slot = self.rvarint(True)
            vc = self.rvarint(True)
            verts = self.rverts(vc)
            if nonessential:
                self.rint32()
            return {"type": "clipping", "end": end_slot, "vertexCount": vc, "vertices": verts}
        raise ValueError(f"Unknown Spine 3.8 attachment type {t}")

    def convert(self) -> dict[str, Any]:
        sk_hash = self.rstr()
        ver = self.rstr()
        sk_x = self.rfloat()
        sk_y = self.rfloat()
        sk_w = self.rfloat()
        sk_h = self.rfloat()
        nonessential = self.rbool()
        if nonessential:
            self.rfloat()
            self.rstr()
            self.rstr()
        self.strings = [self.rstr() for _ in range(self.rvarint(True))]

        bones: list[dict[str, Any]] = []
        for i in range(self.rvarint(True)):
            nm = self.rstr()
            b: dict[str, Any] = {"name": nm}
            if i > 0:
                b["parent"] = bones[self.rvarint(True)]["name"]
            rot = self.rfloat()
            x = self.rfloat()
            y = self.rfloat()
            sx = self.rfloat()
            sy = self.rfloat()
            shx = self.rfloat()
            shy = self.rfloat()
            ln = self.rfloat()
            tm = self.rvarint(True)
            sr = self.rbool()
            if nonessential:
                self.rint32()
            if abs(ln) > 1e-4:
                b["length"] = round(ln, 3)
            if tm != 0:
                b["transform"] = _TRANSFORM_MODES[tm]
            if sr:
                b["skin"] = True
            if abs(x) > 1e-4:
                b["x"] = round(x, 3)
            if abs(y) > 1e-4:
                b["y"] = round(y, 3)
            if abs(rot) > 1e-4:
                b["rotation"] = round(rot, 3)
            if abs(sx - 1.0) > 1e-4:
                b["scaleX"] = round(sx, 4)
            if abs(sy - 1.0) > 1e-4:
                b["scaleY"] = round(sy, 4)
            if abs(shx) > 1e-4:
                b["shearX"] = round(shx, 3)
            if abs(shy) > 1e-4:
                b["shearY"] = round(shy, 3)
            bones.append(b)

        slots: list[dict[str, Any]] = []
        for _ in range(self.rvarint(True)):
            nm = self.rstr()
            bi = self.rvarint(True)
            col = self.rcolor_hex()
            dark = self.rcolor_hex()
            att = self.rref()
            bm = self.rvarint(True)
            s: dict[str, Any] = {"name": nm, "bone": bones[bi]["name"]}
            if col != "ffffffff":
                s["color"] = col
            if dark != "ffffffff":
                s["dark"] = dark[:6]
            if att:
                s["attachment"] = att
            if bm != 0:
                s["blend"] = _BLEND_MODES[bm]
            slots.append(s)

        iks: list[dict[str, Any]] = []
        for _ in range(self.rvarint(True)):
            nm = self.rstr()
            order = self.rvarint(True)
            sr = self.rbool()
            bl = [bones[self.rvarint(True)]["name"] for _ in range(self.rvarint(True))]
            tgt = bones[self.rvarint(True)]["name"]
            mix = self.rfloat()
            soft = self.rfloat()
            bd = self.rsb()
            comp = self.rbool()
            stretch = self.rbool()
            unif = self.rbool()
            ik: dict[str, Any] = {"name": nm, "order": order, "bones": bl, "target": tgt}
            if sr:
                ik["skin"] = True
            if abs(mix - 1.0) > 1e-4:
                ik["mix"] = round(mix, 4)
            if abs(soft) > 1e-4:
                ik["softness"] = round(soft, 3)
            if bd < 0:
                ik["bendPositive"] = False
            if comp:
                ik["compress"] = True
            if stretch:
                ik["stretch"] = True
            if unif:
                ik["uniform"] = True
            iks.append(ik)

        tfs: list[dict[str, Any]] = []
        for _ in range(self.rvarint(True)):
            nm = self.rstr()
            order = self.rvarint(True)
            sr = self.rbool()
            bl = [bones[self.rvarint(True)]["name"] for _ in range(self.rvarint(True))]
            tgt = bones[self.rvarint(True)]["name"]
            loc = self.rbool()
            rel = self.rbool()
            or_ = self.rfloat()
            ox = self.rfloat()
            oy = self.rfloat()
            osx = self.rfloat()
            osy = self.rfloat()
            oshy = self.rfloat()
            rm = self.rfloat()
            tm = self.rfloat()
            sm = self.rfloat()
            shm = self.rfloat()
            tf: dict[str, Any] = {
                "name": nm,
                "order": order,
                "bones": bl,
                "target": tgt,
                "rotateMix": round(rm, 4),
                "translateMix": round(tm, 4),
                "scaleMix": round(sm, 4),
                "shearMix": round(shm, 4),
            }
            if sr:
                tf["skin"] = True
            if loc:
                tf["local"] = True
            if rel:
                tf["relative"] = True
            if abs(or_) > 1e-4:
                tf["rotation"] = round(or_, 3)
            if abs(ox) > 1e-4:
                tf["x"] = round(ox, 3)
            if abs(oy) > 1e-4:
                tf["y"] = round(oy, 3)
            if abs(osx) > 1e-4:
                tf["scaleX"] = round(osx, 4)
            if abs(osy) > 1e-4:
                tf["scaleY"] = round(osy, 4)
            if abs(oshy) > 1e-4:
                tf["shearY"] = round(oshy, 3)
            tfs.append(tf)

        paths_out: list[dict[str, Any]] = []
        for _ in range(self.rvarint(True)):
            nm = self.rstr()
            order = self.rvarint(True)
            sr = self.rbool()
            bl = [bones[self.rvarint(True)]["name"] for _ in range(self.rvarint(True))]
            tgt = slots[self.rvarint(True)]["name"]
            pm = self.rvarint(True)
            sm = self.rvarint(True)
            rm = self.rvarint(True)
            or_ = self.rfloat()
            pos_v = self.rfloat()
            sp_v = self.rfloat()
            rmix = self.rfloat()
            tmix = self.rfloat()
            paths_out.append({
                "name": nm,
                "order": order,
                "bones": bl,
                "target": tgt,
                "positionMode": ["fixed", "percent"][pm],
                "spacingMode": ["length", "fixed", "percent"][sm],
                "rotateMode": ["tangent", "chain", "chainScale"][rm],
                "rotation": round(or_, 3),
                "position": round(pos_v, 4),
                "spacing": round(sp_v, 4),
                "rotateMix": round(rmix, 4),
                "translateMix": round(tmix, 4),
                **({"skin": True} if sr else {}),
            })

        def _fix_clipping_end(att: dict[str, Any]) -> dict[str, Any]:
            if att.get("type") == "clipping" and isinstance(att.get("end"), int):
                att["end"] = slots[att["end"]]["name"]
            return att

        skins: list[dict[str, Any]] = []
        sc = self.rvarint(True)
        def_atts: dict[str, dict[str, Any]] = {}
        for _ in range(sc):
            si = self.rvarint(True)
            sn = slots[si]["name"]
            def_atts[sn] = {}
            for _ in range(self.rvarint(True)):
                kn = self.rref()
                def_atts[sn][kn] = _fix_clipping_end(self.rattachment(kn, nonessential))
        skins.append({"name": "default", "attachments": def_atts})

        for _ in range(self.rvarint(True)):
            nm = self.rstr()
            s_bones = [bones[self.rvarint(True)]["name"] for _ in range(self.rvarint(True))]
            s_ik = [iks[self.rvarint(True)]["name"] for _ in range(self.rvarint(True))]
            s_tf = [tfs[self.rvarint(True)]["name"] for _ in range(self.rvarint(True))]
            s_path = [paths_out[self.rvarint(True)]["name"] for _ in range(self.rvarint(True))]
            s_atts: dict[str, dict[str, Any]] = {}
            for _ in range(self.rvarint(True)):
                si = self.rvarint(True)
                sn = slots[si]["name"]
                s_atts[sn] = {}
                for _ in range(self.rvarint(True)):
                    kn = self.rref()
                    s_atts[sn][kn] = _fix_clipping_end(self.rattachment(kn, nonessential))
            sk_obj: dict[str, Any] = {"name": nm, "attachments": s_atts}
            if s_bones:
                sk_obj["bones"] = s_bones
            if s_ik:
                sk_obj["ik"] = s_ik
            if s_tf:
                sk_obj["transform"] = s_tf
            if s_path:
                sk_obj["path"] = s_path
            skins.append(sk_obj)

        events_list: list[tuple[str, dict[str, Any], bool]] = []
        events_dict: dict[str, dict[str, Any]] = {}
        for _ in range(self.rvarint(True)):
            enm = self.rref()
            iv = self.rvarint(False)
            fv = self.rfloat()
            sv = self.rstr()
            ap = self.rstr()
            ev_obj: dict[str, Any] = {}
            if iv != 0:
                ev_obj["int"] = iv
            if abs(fv) > 1e-6:
                ev_obj["float"] = round(fv, 4)
            if sv:
                ev_obj["string"] = sv
            if ap:
                ev_obj["audio"] = ap
                ev_obj["volume"] = round(self.rfloat(), 4)
                ev_obj["balance"] = round(self.rfloat(), 4)
            events_list.append((enm, ev_obj, bool(ap)))
            events_dict[enm] = ev_obj

        anims: dict[str, Any] = {}
        for _ in range(self.rvarint(True)):
            aname = self.rstr()
            anim: dict[str, Any] = {}

            slots_tl: dict[str, Any] = {}
            for _ in range(self.rvarint(True)):
                sn = slots[self.rvarint(True)]["name"]
                stl: dict[str, Any] = {}
                for _ in range(self.rvarint(True)):
                    tt = self.rb()
                    fc = self.rvarint(True)
                    if tt == 0:
                        stl["attachment"] = [{"time": round(self.rfloat(), 4), "name": self.rref()} for _ in range(fc)]
                    elif tt == 1:
                        arr = []
                        for fi in range(fc):
                            fr: dict[str, Any] = {"time": round(self.rfloat(), 4), "color": self.rcolor_hex()}
                            if fi < fc - 1:
                                self.rcurve(fr)
                            arr.append(fr)
                        stl["color"] = arr
                    elif tt == 2:
                        arr = []
                        for fi in range(fc):
                            fr = {"time": round(self.rfloat(), 4), "light": self.rcolor_hex(), "dark": self.rcolor_hex()[:6]}
                            if fi < fc - 1:
                                self.rcurve(fr)
                            arr.append(fr)
                        stl["twoColor"] = arr
                if stl:
                    slots_tl[sn] = stl
            if slots_tl:
                anim["slots"] = slots_tl

            bones_tl: dict[str, Any] = {}
            for _ in range(self.rvarint(True)):
                bn = bones[self.rvarint(True)]["name"]
                btl: dict[str, Any] = {}
                for _ in range(self.rvarint(True)):
                    tt = self.rb()
                    fc = self.rvarint(True)
                    arr = []
                    for fi in range(fc):
                        t = round(self.rfloat(), 4)
                        if tt == 0:
                            fr = {"time": t, "angle": round(self.rfloat(), 3)}
                        else:
                            fr = {"time": t, "x": round(self.rfloat(), 3), "y": round(self.rfloat(), 3)}
                        if fi < fc - 1:
                            self.rcurve(fr)
                        arr.append(fr)
                    btl[["rotate", "translate", "scale", "shear"][tt]] = arr
                if btl:
                    bones_tl[bn] = btl
            if bones_tl:
                anim["bones"] = bones_tl

            ik_tl: dict[str, Any] = {}
            for _ in range(self.rvarint(True)):
                inm = iks[self.rvarint(True)]["name"]
                fc = self.rvarint(True)
                arr = []
                for fi in range(fc):
                    fr = {
                        "time": round(self.rfloat(), 4),
                        "mix": round(self.rfloat(), 4),
                        "softness": round(self.rfloat(), 3),
                        "bendPositive": self.rsb() > 0,
                        "compress": self.rbool(),
                        "stretch": self.rbool(),
                    }
                    if fi < fc - 1:
                        self.rcurve(fr)
                    arr.append(fr)
                ik_tl[inm] = arr
            if ik_tl:
                anim["ik"] = ik_tl

            tf_tl: dict[str, Any] = {}
            for _ in range(self.rvarint(True)):
                tnm = tfs[self.rvarint(True)]["name"]
                fc = self.rvarint(True)
                arr = []
                for fi in range(fc):
                    fr = {
                        "time": round(self.rfloat(), 4),
                        "rotateMix": round(self.rfloat(), 4),
                        "translateMix": round(self.rfloat(), 4),
                        "scaleMix": round(self.rfloat(), 4),
                        "shearMix": round(self.rfloat(), 4),
                    }
                    if fi < fc - 1:
                        self.rcurve(fr)
                    arr.append(fr)
                tf_tl[tnm] = arr
            if tf_tl:
                anim["transform"] = tf_tl

            path_tl: dict[str, Any] = {}
            for _ in range(self.rvarint(True)):
                pnm = paths_out[self.rvarint(True)]["name"]
                ptl: dict[str, Any] = {}
                for _ in range(self.rvarint(True)):
                    tt = self.rb()
                    fc = self.rvarint(True)
                    arr = []
                    for fi in range(fc):
                        t = round(self.rfloat(), 4)
                        if tt == 0:
                            fr = {"time": t, "position": round(self.rfloat(), 4)}
                        elif tt == 1:
                            fr = {"time": t, "spacing": round(self.rfloat(), 4)}
                        else:
                            fr = {"time": t, "rotateMix": round(self.rfloat(), 4), "translateMix": round(self.rfloat(), 4)}
                        if fi < fc - 1:
                            self.rcurve(fr)
                        arr.append(fr)
                    ptl[["position", "spacing", "mix"][tt]] = arr
                if ptl:
                    path_tl[pnm] = ptl
            if path_tl:
                anim["path"] = path_tl

            deform_tl: dict[str, Any] = {}
            for _ in range(self.rvarint(True)):
                sk_name = skins[self.rvarint(True)]["name"]
                for _ in range(self.rvarint(True)):
                    sn = slots[self.rvarint(True)]["name"]
                    for _ in range(self.rvarint(True)):
                        anm = self.rref()
                        fc = self.rvarint(True)
                        arr = []
                        for fi in range(fc):
                            t = round(self.rfloat(), 4)
                            end = self.rvarint(True)
                            fr = {"time": t}
                            if end > 0:
                                start = self.rvarint(True)
                                vals = [round(self.rfloat(), 3) for _ in range(end)]
                                if start > 0:
                                    fr["offset"] = start
                                fr["vertices"] = vals
                            if fi < fc - 1:
                                self.rcurve(fr)
                            arr.append(fr)
                        deform_tl.setdefault(sk_name, {}).setdefault(sn, {})[anm] = arr
            if deform_tl:
                anim["deform"] = deform_tl

            dc = self.rvarint(True)
            if dc > 0:
                do_arr = []
                for _ in range(dc):
                    t = round(self.rfloat(), 4)
                    oc = self.rvarint(True)
                    offs = [{"slot": slots[self.rvarint(True)]["name"], "offset": self.rvarint(True)} for _ in range(oc)]
                    do_arr.append({"time": t, "offsets": offs})
                anim["drawOrder"] = do_arr

            ev_count = self.rvarint(True)
            if ev_count > 0:
                ev_arr = []
                for _ in range(ev_count):
                    t = round(self.rfloat(), 4)
                    ei = self.rvarint(True)
                    enm, base_ev, has_audio = events_list[ei]
                    iv = self.rvarint(False)
                    fv = self.rfloat()
                    has_s = self.rbool()
                    sv = self.rstr() if has_s else None
                    ev_f: dict[str, Any] = {"time": t, "name": enm}
                    if iv != base_ev.get("int", 0):
                        ev_f["int"] = iv
                    if abs(fv - base_ev.get("float", 0.0)) > 1e-6:
                        ev_f["float"] = round(fv, 4)
                    if has_s and sv != base_ev.get("string"):
                        ev_f["string"] = sv or ""
                    if has_audio:
                        ev_f["volume"] = round(self.rfloat(), 4)
                        ev_f["balance"] = round(self.rfloat(), 4)
                    ev_arr.append(ev_f)
                anim["events"] = ev_arr

            anims[aname] = anim

        if self.pos != len(self.data):
            raise ValueError(f"Spine 3.8 binary EOF mismatch: pos={self.pos} len={len(self.data)}")

        out: dict[str, Any] = {
            "skeleton": {
                "spine": ver,
                "hash": sk_hash,
                "x": round(sk_x, 2),
                "y": round(sk_y, 2),
                "width": round(sk_w, 2),
                "height": round(sk_h, 2),
            },
            "bones": bones,
            "slots": slots,
            "skins": skins,
            "animations": anims,
        }
        if iks:
            out["ik"] = iks
        if tfs:
            out["transform"] = tfs
        if paths_out:
            out["path"] = paths_out
        if events_dict:
            out["events"] = events_dict
        return out


# ---------------------------------------------------------------------------
# Arknights AB Asset Lookup & Extraction
# ---------------------------------------------------------------------------

def _iter_candidate_art_abs(ab_root: Path, unit_id: str) -> list[Path]:
    cands: list[Path] = []
    if unit_id.startswith("enemy_"):
        cands.extend(sorted((ab_root / "refs/arts").glob("enm_art_*.ab")))
        cands.extend(sorted((ab_root / "battle").glob("enm_pfb_*.ab")))
    else:
        base_id = unit_id.split("#", 1)[0].split("@", 1)[0]
        for sub in ("charpack", "chararts", "skinpack", "battle/prefabs/skins"):
            d = ab_root / sub
            if d.is_dir():
                cands.extend(sorted(d.glob(f"*{base_id}*.ab")))
        if not cands:
            cands.extend(sorted(ab_root.rglob(f"*{base_id}*.ab")))
    # Deduplicate preserving order
    seen: set[Path] = set()
    uniq: list[Path] = []
    for p in cands:
        if p not in seen and p.is_file():
            seen.add(p)
            uniq.append(p)
    return uniq


def _iter_candidate_prefab_abs(ab_root: Path, unit_id: str) -> list[Path]:
    cands: list[Path] = []
    if unit_id.startswith("enemy_"):
        cands.extend(sorted((ab_root / "battle").glob("enm_pfb_*.ab")))
    else:
        base_id = unit_id.split("#", 1)[0].split("@", 1)[0]
        for sub in ("skinpack", "chararts", "charpack"):
            d = ab_root / sub
            if d.is_dir():
                cands.extend(sorted(d.glob(f"*{base_id}*.ab")))
    return [p for p in cands if p.is_file()]


def _extract_spine_assets_from_abs(
    ab_paths: list[Path],
    unit_id: str,
    face: str,
) -> tuple[Path, bytes, str, dict[str, Image.Image]]:
    """Find (.skel bytes, .atlas text, {tex_name: PIL RGBA Image}) matching unit_id.

    First follows the exact Unity `SkeletonDataAsset -> SpineAtlasAsset -> Material ->
    (_MainTex, _AlphaTex)` `m_PathID` graph so operator `chararts/` bundles with duplicate
    Front/Back `m_Name` assets pair each skeleton with its exact atlas and textures.
    Falls back to name-based matching only if no `SkeletonDataAsset` graph is present.
    """
    low_uid = unit_id.lower()
    want_face = face.lower()

    def _read_text_bytes(obj: Any) -> bytes:
        data = obj.read()
        raw = data.m_Script
        return raw.encode("utf-8", "surrogateescape") if isinstance(raw, str) else bytes(raw)

    def _merge_rgb_alpha(rgb_img: Image.Image, alpha_img: Image.Image | None) -> Image.Image:
        if alpha_img is None:
            return rgb_img.convert("RGBA")
        rgb_rgba = rgb_img.convert("RGBA")
        a_rgba = alpha_img.convert("RGBA")
        if a_rgba.size != rgb_rgba.size:
            a_rgba = a_rgba.resize(rgb_rgba.size, Image.Resampling.BILINEAR)
        r, g, b, _ = rgb_rgba.split()
        a_ch = a_rgba.split()[0]
        return Image.merge("RGBA", (r, g, b, a_ch))

    def _parse_atlas_pages(atlas_text: str) -> list[str]:
        pages: list[str] = []
        lines = atlas_text.splitlines()
        for i, line in enumerate(lines):
            stripped = line.strip()
            if stripped.lower().endswith(".png") and (i == 0 or not lines[i - 1].strip()):
                pages.append(stripped)
        return pages

    for ab_path in ab_paths:
        try:
            env = UnityPy.load(str(ab_path))
        except Exception:
            continue

        objs = {o.path_id: o for o in env.objects}

        # Pass 1: Exact m_PathID graph via SkeletonDataAsset -> SpineAtlasAsset -> Material -> Texture2D
        sda_candidates: list[dict[str, Any]] = []
        for obj in env.objects:
            if obj.type.name != "MonoBehaviour":
                continue
            try:
                tt = obj.read_typetree()
            except Exception:
                continue
            if "skeletonJSON" not in tt or "atlasAssets" not in tt:
                continue
            sda_name = str(tt.get("m_Name") or "")
            sj_pid = int((tt.get("skeletonJSON") or {}).get("m_PathID", 0))
            sj_obj = objs.get(sj_pid)
            if not sj_obj or sj_obj.type.name != "TextAsset":
                continue
            sj_name = str(getattr(sj_obj.read(), "m_Name", "") or "")
            if low_uid not in sda_name.lower() and low_uid not in sj_name.lower():
                continue
            if sj_name.lower().startswith("build_") or sda_name.lower().startswith("build_"):
                continue
            aa_list = tt.get("atlasAssets") or []
            if not aa_list:
                continue
            aa_pid = int((aa_list[0] or {}).get("m_PathID", 0))
            aa_obj = objs.get(aa_pid)
            if not aa_obj:
                continue
            try:
                at = aa_obj.read_typetree()
            except Exception:
                continue
            af_pid = int((at.get("atlasFile") or {}).get("m_PathID", 0))
            af_obj = objs.get(af_pid)
            if not af_obj or af_obj.type.name != "TextAsset":
                continue
            skel_bytes = _read_text_bytes(sj_obj)
            atlas_text = _read_text_bytes(af_obj).decode("utf-8", "replace")
            page_names = _parse_atlas_pages(atlas_text)
            if not page_names:
                continue
            mat_pids = [int((m or {}).get("m_PathID", 0)) for m in (at.get("materials") or [])]
            mat_imgs: list[Image.Image] = []
            for mpid in mat_pids:
                mobj = objs.get(mpid)
                if not mobj:
                    continue
                mt = mobj.read_typetree()
                tex_envs = (mt.get("m_SavedProperties") or {}).get("m_TexEnvs") or []
                main_pid = 0
                alpha_pid = 0
                for k, v in tex_envs:
                    tpid = int((v.get("m_Texture") or {}).get("m_PathID", 0)) if isinstance(v, dict) else 0
                    if k == "_MainTex":
                        main_pid = tpid
                    elif k == "_AlphaTex":
                        alpha_pid = tpid
                main_obj = objs.get(main_pid)
                if not main_obj or main_obj.type.name != "Texture2D":
                    continue
                alpha_obj = objs.get(alpha_pid) if alpha_pid else None
                rgb_img = main_obj.read().image
                alpha_img = alpha_obj.read().image if (alpha_obj and alpha_obj.type.name == "Texture2D") else None
                mat_imgs.append(_merge_rgb_alpha(rgb_img, alpha_img))
            if len(mat_imgs) != len(page_names):
                continue
            f_cnt = skel_bytes.count(b"F_")
            b_cnt = skel_bytes.count(b"B_")
            sda_candidates.append({
                "name": sj_name,
                "skel_bytes": skel_bytes,
                "atlas_text": atlas_text,
                "merged_pages": {pg: img for pg, img in zip(page_names, mat_imgs)},
                "f_cnt": f_cnt,
                "b_cnt": b_cnt,
            })

        if sda_candidates:
            if not unit_id.startswith("enemy_") and len(sda_candidates) > 1:
                if want_face == "back":
                    chosen = max(sda_candidates, key=lambda c: (want_face in c["name"].lower(), c["b_cnt"] - c["f_cnt"]))
                else:
                    chosen = max(sda_candidates, key=lambda c: (want_face in c["name"].lower(), c["f_cnt"] - c["b_cnt"]))
            else:
                chosen = sda_candidates[0]
            return ab_path, chosen["skel_bytes"], chosen["atlas_text"], chosen["merged_pages"]

        # Pass 2: Name-based fallback for bundles without SkeletonDataAsset components
        text_assets: dict[str, bytes] = {}
        textures_raw: dict[str, Image.Image] = {}
        for obj in env.objects:
            tname = obj.type.name
            if tname == "TextAsset":
                data = obj.read()
                nm = str(getattr(data, "m_Name", "") or "")
                if low_uid in nm.lower():
                    text_assets[nm] = _read_text_bytes(obj)
            elif tname == "Texture2D":
                data = obj.read()
                nm = str(getattr(data, "m_Name", "") or "")
                if low_uid in nm.lower():
                    textures_raw[nm] = data.image.convert("RGBA")

        skel_cands = [k for k in text_assets if ".skel" in k.lower()]
        atlas_cands = [k for k in text_assets if ".atlas" in k.lower()]
        if not skel_cands or not atlas_cands:
            continue

        def _pick(cands: list[str]) -> str:
            non_build = [c for c in cands if not c.lower().startswith("build_")]
            pool = non_build or cands
            if not unit_id.startswith("enemy_"):
                faced = [c for c in pool if want_face in c.lower()]
                if faced:
                    pool = faced
            exact = [c for c in pool if c.lower().startswith(low_uid)]
            return sorted(exact or pool, key=len)[0]

        skel_key = _pick(skel_cands)
        atlas_key = _pick(atlas_cands)
        skel_bytes = text_assets[skel_key]
        atlas_text = text_assets[atlas_key].decode("utf-8", "replace")
        page_names = _parse_atlas_pages(atlas_text)
        if not page_names:
            raise RuntimeError(f"Atlas '{atlas_key}' in {ab_path.name} contains no .png page entries")

        merged_pages: dict[str, Image.Image] = {}
        for page_file in page_names:
            stem = Path(page_file).stem
            rgb_img = textures_raw.get(stem)
            if rgb_img is None:
                for tk, tv in textures_raw.items():
                    if tk.lower() == stem.lower():
                        rgb_img = tv
                        break
            if rgb_img is None:
                raise RuntimeError(
                    f"Missing Texture2D '{stem}' for atlas page '{page_file}' in {ab_path.name} "
                    f"(found: {sorted(textures_raw.keys())})"
                )

            alpha_img = None
            for cand_alpha in (f"{stem}[alpha]", f"{stem}_alpha", f"{stem}[Alpha]"):
                for tk, tv in textures_raw.items():
                    if tk.lower() == cand_alpha.lower():
                        alpha_img = tv
                        break
                if alpha_img is not None:
                    break
            merged_pages[page_file] = _merge_rgb_alpha(rgb_img, alpha_img)

        return ab_path, skel_bytes, atlas_text, merged_pages

    raise FileNotFoundError(
        f"Could not find Spine (.skel + .atlas + Texture2D) for '{unit_id}' across {len(ab_paths)} bundles"
    )


def _extract_prefab_metadata(ab_paths: list[Path], unit_id: str) -> dict[str, Any]:
    """Extract Graphic scale/offset, FaceSwitcher default_face, mount points, and _animations."""
    meta: dict[str, Any] = {
        "graphic_scale": 0.27,
        "graphic_offset": [0.0, -0.20, -0.06],
        "default_face": "RIGHT",
        "muzzle_pos": [0.0, 1.5, 0.0],
        "hit_pos": [0.0, 1.3, 0.0],
        "head_pos": [0.0, 3.0, -0.2],
        "animations": [],
    }
    low_uid = unit_id.lower()

    for ab_path in ab_paths:
        try:
            env = UnityPy.load(str(ab_path))
        except Exception:
            continue
        objs = {o.path_id: o for o in env.objects}

        def _read(pid: int) -> dict[str, Any]:
            oo = objs.get(pid)
            if not oo:
                return {}
            try:
                return oo.read_typetree()
            except Exception:
                return {}

        root_go = None
        for o in env.objects:
            if o.type.name != "GameObject":
                continue
            d = _read(o.path_id)
            nm = str(d.get("m_Name") or "")
            if nm.lower() == low_uid or (not unit_id.startswith("enemy_") and nm.lower().startswith(f"battle_{low_uid}")):
                root_go = d
                break
        if root_go is None and not unit_id.startswith("enemy_"):
            # chararts/ battle skin prefabs store FaceSwitcher + SpineAnimator directly on a skin root GO
            for o in env.objects:
                if o.type.name != "MonoBehaviour":
                    continue
                cd = _read(o.path_id)
                if "_animations" in cd and "_faceSwitcher" in cd:
                    go_pid = int((cd.get("m_GameObject") or {}).get("m_PathID", 0))
                    if go_pid in objs:
                        root_go = _read(go_pid)
                        break
        if root_go is None:
            continue

        found_graphic = False

        def _walk(tf_pid: int) -> None:
            nonlocal found_graphic
            td = _read(tf_pid)
            go = _read((td.get("m_GameObject") or {}).get("m_PathID", 0))
            name = str(go.get("m_Name") or "")
            pos = td.get("m_LocalPosition") or {}
            scl = td.get("m_LocalScale") or {}
            vec_pos = [round(float(pos.get("x", 0.0)), 4), round(float(pos.get("y", 0.0)), 4), round(float(pos.get("z", 0.0)), 4)]
            if name == "Graphic":
                found_graphic = True
                meta["graphic_scale"] = round(float(scl.get("x", 0.27)), 4)
                meta["graphic_offset"] = vec_pos
            elif name == "FaceSwitcher" and not found_graphic:
                fs_sx = float(scl.get("x", 1.0))
                if 0.05 < abs(fs_sx) < 0.9:
                    meta["graphic_scale"] = round(fs_sx, 4)
                    meta["graphic_offset"] = vec_pos
            elif name == "Muzzle":
                meta["muzzle_pos"] = vec_pos
            elif name == "HitPoint":
                meta["hit_pos"] = vec_pos
            elif name == "HeadPoint":
                meta["head_pos"] = vec_pos

            for c in go.get("m_Component") or []:
                cpid = (c.get("component") or {}).get("m_PathID", 0)
                co = objs.get(cpid)
                if not co or co.type.name != "MonoBehaviour":
                    continue
                cd = _read(cpid)
                if "_defaultLOrR" in cd and "_switchTime" in cd:
                    meta["default_face"] = "LEFT" if int(cd["_defaultLOrR"]) == 3 else "RIGHT"
                if "_animations" in cd and isinstance(cd["_animations"], list):
                    anims = []
                    for a in cd["_animations"]:
                        if isinstance(a, dict) and a.get("animKey") and a.get("animName"):
                            anims.append({
                                "anim_key": str(a["animKey"]),
                                "anim_name": str(a["animName"]),
                                "loop": bool(a.get("loop", False)),
                                "speed": round(float(a.get("speed", 1.0)), 4),
                                "ignore_missing": bool(a.get("ignoreMissing", False)),
                            })
                    if anims:
                        meta["animations"] = anims

            for ch in td.get("m_Children") or []:
                _walk(int(ch.get("m_PathID", 0)))

        for c in root_go.get("m_Component") or []:
            cpid = (c.get("component") or {}).get("m_PathID", 0)
            if cpid in objs and objs[cpid].type.name == "Transform":
                _walk(cpid)
                if meta["animations"]:
                    return meta
                break

    return meta


def export_spine(
    unit_id: str,
    out_dir: Path,
    stem: str,
    *,
    fmt: str = "skel",
    face: str = "front",
    ab_root: Path,
) -> dict[str, Any]:
    art_abs = _iter_candidate_art_abs(ab_root, unit_id)
    pfb_abs = _iter_candidate_prefab_abs(ab_root, unit_id)
    src_ab, skel_bytes, atlas_text, merged_pages = _extract_spine_assets_from_abs(art_abs, unit_id, face)
    meta = _extract_prefab_metadata(pfb_abs, unit_id)

    out_dir.mkdir(parents=True, exist_ok=True)

    # Save PNG page(s) and rewrite atlas page header lines cleanly to <stem>.png / <stem>_2.png
    page_rename: dict[str, str] = {}
    tex_files: list[Path] = []
    detected_straight_alpha = False
    for idx, (orig_png, img) in enumerate(merged_pages.items()):
        new_png_name = f"{stem}.png" if idx == 0 else f"{stem}_{idx + 1}.png"
        page_rename[orig_png] = new_png_name
        tex_path = out_dir / new_png_name
        rgba = img.convert("RGBA")
        # Detect straight-alpha / color-bleed pages (modern Arknights `_UseBleed=1` operator
        # spines like Logos/Talulah carry non-zero RGB where alpha < RGB; under PMA shaders
        # these require `straight_alpha: true` for CPU RGB*=A premultiplication).
        px = rgba.tobytes()
        non_opaque = 0
        exceeds_alpha = 0
        for off in range(0, len(px), 4):
            a = px[off + 3]
            if a < 250:
                non_opaque += 1
                if max(px[off], px[off + 1], px[off + 2]) > a + 8:
                    exceeds_alpha += 1
        if non_opaque > 0 and (exceeds_alpha / non_opaque) > 0.05:
            detected_straight_alpha = True
        rgba.save(tex_path, format="PNG")
        tex_files.append(tex_path)

    rewritten_lines: list[str] = []
    for line in atlas_text.splitlines():
        s = line.strip()
        if s in page_rename:
            rewritten_lines.append(page_rename[s])
        else:
            rewritten_lines.append(line)
    atlas_out = out_dir / f"{stem}.atlas.txt"
    atlas_out.write_text("\n".join(rewritten_lines) + "\n", encoding="utf-8")

    written_skels: list[Path] = []
    primary_skel: Path | None = None
    if fmt in ("skel", "both"):
        skel_out = out_dir / f"{stem}.skel"
        skel_out.write_bytes(skel_bytes)
        written_skels.append(skel_out)
        primary_skel = skel_out
    if fmt in ("json", "both"):
        parsed_json = Spine38BinaryToJson(skel_bytes).convert()
        json_out = out_dir / f"{stem}.json"
        json_out.write_text(json.dumps(parsed_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written_skels.append(json_out)
        if primary_skel is None:
            primary_skel = json_out

    assert primary_skel is not None

    def _rel(p: Path) -> str:
        try:
            return p.resolve().relative_to(UNITS_DIR.resolve()).as_posix()
        except ValueError:
            return p.resolve().as_posix()

    external_spine_snippet: dict[str, Any] = {
        "skeleton_file": _rel(primary_skel),
        "atlas_file": _rel(atlas_out),
        "textures": [_rel(tp) for tp in tex_files],
        "scale": 0.01,
        "graphic_scale": meta["graphic_scale"],
        "graphic_offset": meta["graphic_offset"],
        "default_face": meta["default_face"],
        "muzzle_pos": meta["muzzle_pos"],
        "hit_pos": meta["hit_pos"],
        "head_pos": meta["head_pos"],
        "straight_alpha": detected_straight_alpha,
        "animations": meta["animations"],
    }
    meta_out = out_dir / f"{stem}.meta.json"
    meta_payload = {
        "source_unit_id": unit_id,
        "source_bundle": src_ab.name,
        "exported_files": [p.name for p in written_skels + [atlas_out] + tex_files],
        "external_spine": external_spine_snippet,
    }
    meta_out.write_text(json.dumps(meta_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "source_unit_id": unit_id,
        "source_bundle": str(src_ab),
        "out_dir": str(out_dir.resolve()),
        "meta_file": str(meta_out.resolve()),
        "external_spine": external_spine_snippet,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline tool to export raw Spine 3.8 test assets from a local Arknights client."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sp = sub.add_parser("spine", help="Export Spine 3.8 (.skel/.json + .atlas.txt + RGBA .png + .meta.json)")
    p_sp.add_argument("unit_id", help="Vanilla enemy_* or char_* ID (e.g. enemy_1514_smephi, enemy_1543_cstlrs)")
    p_sp.add_argument("--out", required=True, help="Output directory for exported Spine files")
    p_sp.add_argument("--name", default="", help="Output file stem (default: unit_id)")
    p_sp.add_argument("--format", choices=("skel", "json", "both"), default="skel", help="Skeleton output format")
    p_sp.add_argument("--face", choices=("front", "back"), default="front", help="Face variant for char_* operators")
    p_sp.add_argument("--ab-root", default=None, help="Optional StreamingAssets/AB/Windows directory override")

    args = parser.parse_args(argv)
    _install_lz4ak_decoder()
    ab_root = _resolve_ab_root(args.ab_root)

    if args.cmd == "spine":
        stem = args.name.strip() or args.unit_id.strip()
        res = export_spine(
            args.unit_id.strip(),
            Path(args.out),
            stem,
            fmt=args.format,
            face=args.face,
            ab_root=ab_root,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
