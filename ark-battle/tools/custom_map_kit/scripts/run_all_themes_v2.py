#!/usr/bin/env python3
"""Universal 121-Theme Custom Map v2 + Tier 1&2 Real-Time Shadows Capture Runner.

Rebuilds and captures Arknights themes through the canonical 4-layer stack:
  CustomMapBuilder.from_theme_pack(base_cfg_path, tag, stage_id=stage_id)
with Tier 1+2 real-time shadows enabled natively from `theme_lighting_presets.py`
and empty `lighting.shader_bundle == ""` (C++ auto-discovery).

Supports all 3 stage modes seamlessly:
  - `standard` (107 live Windows stages)
  - `native_hist` (13 Windows/Android historical stages via `prepare_native_historical_scene`)
  - `standalone` (1 legacy Android standalone stage: `hist_mazerelic`, with donor alignment)

Design invariants:
  - Strictly 1 persistent warm ArkStudioPlayer per invocation (`--slot <unique_worker_slot>`).
  - NEVER writes to `/tmp`; temporary pre-rebuild frames live under
    `ark-battle/state/tmp_qa/<slot>/` and are cleaned up in `finally:`.
  - Always calls `stop_warm_players(key=slot)` in `finally:` so our warm daemon is
    torn down without disturbing other parallel shard workers.
  - Supports `--dry-run` for zero-GPU static validation of configs, bundles, and paths.

Examples:
  python3 ark-battle/tools/custom_map_kit/scripts/run_all_themes_v2.py --tags ga2 wd8 --slot w1
  python3 ark-battle/tools/custom_map_kit/scripts/run_all_themes_v2.py --shard ark-battle/tools/theme_adapters/presets/shard_1.py --slot s1 --skip-existing
  python3 ark-battle/tools/custom_map_kit/scripts/run_all_themes_v2.py --all --slot all_v2 --skip-existing --update-gallery
  python3 ark-battle/tools/custom_map_kit/scripts/run_all_themes_v2.py --tags ga2 wd8 bi1 --dry-run
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[4]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))
sys.path.insert(0, str(ARK_BATTLE_ROOT / "tools"))

from arkbattle import BattleSession  # noqa: E402
from arkbattle.session import stop_warm_players  # noqa: E402
from custom_map_kit import CustomMapBuilder  # noqa: E402
from theme_adapters.light_extractor import find_stage_scene_ab  # noqa: E402
from theme_adapters.native_scene_loader import prepare_native_historical_scene  # noqa: E402
from theme_adapters.theme_lighting_presets import (  # noqa: E402
    THEME_LIGHTING_ADAPTERS,
    get_theme_adapter_meta,
    has_theme_adapter,
    reload_theme_adapters,
)

PREVIEW_ROOT = (ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview").resolve()
OUT_DIR = (PREVIEW_ROOT / "custom_map_v2").resolve()
IMG_DIR = OUT_DIR / "images"
CFG_DIR = OUT_DIR / "configs"
PACKS_ROOT = (ARK_BATTLE_ROOT / "state/scene_packs").resolve()
HIST_AB_ROOT = (ARK_BATTLE_ROOT / "state/historical_ab").resolve()
TMP_QA_ROOT = (ARK_BATTLE_ROOT / "state/tmp_qa").resolve()
PRESETS_DIR = (ARK_BATTLE_ROOT / "tools/theme_adapters/presets").resolve()

ZERO_SHELL_SCENE = "empty_scene"

OPS = [
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 2},
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
]


def _img_rgb(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.float32)


def _mae(path_a: Path, path_b: Path) -> float:
    return round(float(np.abs(_img_rgb(path_a) - _img_rgb(path_b)).mean()), 2)


def _rgb_mean(path: Path) -> list[float]:
    return [round(float(x), 1) for x in _img_rgb(path).mean(axis=(0, 1))]


def _png_is_valid(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        with Image.open(path) as im:
            im.load()
        return True
    except Exception:
        return False


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{int(time.time() * 1000)}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _align_standalone_scene(session: BattleSession, pal: dict[str, Any]) -> str:
    """Re-center Map._anchorTransform & Tile(r,c) to exact authored historical (wx, wy, wz)
    and frame Camera.main cleanly for standalone legacy stages (matches verify_gallery_pipeline.py)."""
    cell_z = pal.get("cell_z") or []
    z_lua = "{" + ",".join(f"{float(z):.4f}" for z in cell_z) + "}"
    return session.lua_eval(f"""
xlua.private_accessible(CS.Torappu.Battle.Map)
local m = CS.Torappu.Battle.Map.instance
local w, h = m.width, m.height
local zs = {z_lua}
if m._anchorTransform ~= nil then
    m._anchorTransform.position = CS.UnityEngine.Vector3(-(w - 1) * 0.5, -(h - 1) * 0.5, 0)
end
for r = 0, h - 1 do
    for c = 0, w - 1 do
        local tile = m:GetTile(r, c)
        if tile ~= nil then
            local p = tile.transform.position
            local tz = zs[r * w + c + 1]
            if tz == nil then tz = p.z end
            tile.transform.position = CS.UnityEngine.Vector3(c - (w - 1) * 0.5, r - (h - 1) * 0.5, tz)
        end
    end
end
local cc = CS.Torappu.Battle.CameraController.instance
local cam = CS.UnityEngine.Camera.main
local scale = math.max(w / 11.2, h / 7.2, 1.0)
local z = -10.63 * scale
local y = -6.60 * scale + 0.35
if cc ~= nil then cc.enabled = false end
cam.transform.position = CS.UnityEngine.Vector3(0, y, z)
cam.transform.eulerAngles = CS.UnityEngine.Vector3(330, 0, 0)
cam.fieldOfView = 40.0
if cam.farClipPlane < 180.0 then cam.farClipPlane = 180.0 end
return string.format("ALIGNED %dx%d cam=(0,%.2f,%.2f)", w, h, y, z)
""")


def _settle_and_snap(
    sess: BattleSession,
    out_path: Path,
    pre_path: Path,
    frames: int = 10,
    min_diff_mae: float = 1.8,
) -> None:
    """Step frames, let Xvfb/D3D11 present settle, and retry until frame diverges from pre-rebuild."""
    sess.step(frames=frames, mode="realtime")
    time.sleep(0.35)
    sess.screenshot(out_path)
    if pre_path.is_file():
        for _ in range(5):
            if _mae(pre_path, out_path) >= min_diff_mae:
                break
            sess.step(frames=6, mode="realtime")
            time.sleep(0.40)
            sess.screenshot(out_path)


def _stage_mode(st: dict[str, Any]) -> str:
    if st.get("standalone"):
        return "standalone"
    if st.get("native_hist"):
        return "native_hist"
    return "standard"


def _load_gallery_stages() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    gm_path = PREVIEW_ROOT / "gallery_manifest.json"
    if not gm_path.is_file():
        raise FileNotFoundError(f"gallery_manifest.json not found: {gm_path}")
    stages = json.loads(gm_path.read_text(encoding="utf-8")).get("stages") or []
    return stages, {s["tag"]: s for s in stages}


def _load_tags_from_shard(shard_file: Path) -> list[str]:
    """Load tag list from a preset `.py` shard (`ADAPTERS` / `TAGS`), `.json`, or newline `.txt`."""
    p = shard_file.resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Shard file not found: {p}")

    if p.suffix == ".py":
        try:
            rel_to_presets = p.relative_to(PRESETS_DIR)
            if len(rel_to_presets.parts) == 1:
                mod = importlib.import_module(f"theme_adapters.presets.{p.stem}")
                mod = importlib.reload(mod)
            else:
                raise ValueError("nested")
        except ValueError:
            spec = importlib.util.spec_from_file_location(f"_shard_{p.stem}", str(p))
            if spec is None or spec.loader is None:
                raise RuntimeError(f"Unable to import shard module: {p}")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)

        if isinstance(getattr(mod, "ADAPTERS", None), dict):
            return list(mod.ADAPTERS.keys())
        if isinstance(getattr(mod, "TAGS", None), (list, tuple)):
            return [str(t).strip() for t in mod.TAGS if str(t).strip()]
        raise ValueError(f"Python shard {p} defines neither ADAPTERS dict nor TAGS list")

    if p.suffix == ".json":
        doc = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(doc, list):
            return [str(x["tag"] if isinstance(x, dict) else x).strip() for x in doc]
        if isinstance(doc, dict):
            if isinstance(doc.get("tags"), list):
                return [str(x).strip() for x in doc["tags"] if str(x).strip()]
            if isinstance(doc.get("themes"), list):
                return [str(x["tag"]).strip() for x in doc["themes"] if isinstance(x, dict) and x.get("tag")]
        raise ValueError(f"Unrecognized JSON shard schema in {p}")

    tags: list[str] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        for tok in line.replace(",", " ").split():
            if tok:
                tags.append(tok)
    return tags


def _has_existing_v2_shadows(tag: str) -> bool:
    res_path = OUT_DIR / f"results_{tag}.json"
    img_path = IMG_DIR / f"{tag}_v2_shadows.png"
    if not res_path.is_file() or not _png_is_valid(img_path):
        return False
    try:
        rec = json.loads(res_path.read_text(encoding="utf-8"))
    except Exception:
        return False
    rt = rec.get("runtime") or {}
    return (
        bool(rec.get("has_shadows_v2"))
        and rt.get("realtime_shader_loaded") is True
        and rt.get("heightfield_uploaded") is True
        and int(rt.get("qs_shadows", -1)) == 2
        and (rt.get("errors") or []) == []
    )


def _prepare_and_validate_config(
    st: dict[str, Any],
) -> tuple[CustomMapBuilder, dict[str, Any], dict[str, Any], Path]:
    """Build and statically validate the canonical v2 + Tier 1&2 shadow config for a stage."""
    tag = st["tag"]
    stage_id = st["stage_id"]
    if not has_theme_adapter(tag):
        raise KeyError(
            f"{tag} ({st['code']}): no lighting adapter found in theme_lighting_presets "
            f"(loaded {len(THEME_LIGHTING_ADAPTERS)} adapters)"
        )

    base_cfg_path = PACKS_ROOT / tag / "map_config.json"
    if not base_cfg_path.is_file():
        raise FileNotFoundError(f"{tag}: missing base scene pack map_config.json at {base_cfg_path}")

    scene_ab = find_stage_scene_ab(stage_id) or find_stage_scene_ab(tag)
    if scene_ab is None:
        raise FileNotFoundError(f"{tag}: could not resolve scene .ab for stage_id={stage_id!r}")

    builder = CustomMapBuilder.from_theme_pack(
        base_cfg_path,
        tag,
        stage_id=stage_id,
    )
    warns = builder.validate()
    if warns:
        raise AssertionError(f"{tag}: CustomMapBuilder.validate() returned warnings: {warns}")

    cfg = builder.to_config()
    lighting = cfg.get("lighting") or {}
    if lighting.get("renderer") != "realtime_pbr":
        raise AssertionError(f"{tag}: expected lighting.renderer=='realtime_pbr', got {lighting.get('renderer')!r}")
    if lighting.get("shader_bundle", None) != "":
        raise AssertionError(
            f"{tag}: expected empty lighting.shader_bundle for C++ auto-discovery, "
            f"got {lighting.get('shader_bundle')!r}"
        )
    shadows = lighting.get("shadows") or {}
    if shadows.get("high_quality") is not True or shadows.get("heightfield_enabled") is not True:
        raise AssertionError(
            f"{tag}: expected Tier 1&2 shadows enabled (high_quality=True, heightfield_enabled=True), "
            f"got {shadows!r}"
        )

    meta = get_theme_adapter_meta(tag)
    return builder, cfg, meta, scene_ab


def _validate_stage_prerequisites(st: dict[str, Any]) -> None:
    """Verify reference PNGs and mode-specific pack files exist before running."""
    tag = st["tag"]
    mode = _stage_mode(st)

    van_existing = IMG_DIR / f"{tag}_vanilla.png"
    leg_existing = IMG_DIR / f"{tag}_legacy.png"
    src_van = PREVIEW_ROOT / f"{tag}_1_vanilla.png"
    src_leg = PREVIEW_ROOT / f"{tag}_2_repro.png"
    if not _png_is_valid(van_existing) and not src_van.is_file():
        raise FileNotFoundError(
            f"{tag}: missing vanilla reference PNG in both {van_existing} and {src_van}"
        )
    if not _png_is_valid(leg_existing) and not src_leg.is_file():
        raise FileNotFoundError(
            f"{tag}: missing legacy reference PNG in both {leg_existing} and {src_leg}"
        )

    if mode in ("native_hist", "standalone"):
        lvl_path = PACKS_ROOT / tag / "custom_level.json"
        if not lvl_path.is_file():
            raise FileNotFoundError(f"{tag} ({mode}): missing {lvl_path}")
        hist_rel = st.get("hist_rel")
        if not hist_rel or not (HIST_AB_ROOT / hist_rel).is_file():
            raise FileNotFoundError(f"{tag} ({mode}): missing historical scene AB {hist_rel!r}")
    if mode == "standalone":
        pal_path = PACKS_ROOT / tag / "palette_index.json"
        if not pal_path.is_file():
            raise FileNotFoundError(f"{tag} (standalone): missing {pal_path}")


def _ensure_reference_images(tag: str) -> dict[str, Path | None]:
    """Copy vanilla/legacy PNGs into custom_map_v2/images/ if absent; preserve preshadow/rt_auto."""
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    van_dst = IMG_DIR / f"{tag}_vanilla.png"
    leg_dst = IMG_DIR / f"{tag}_legacy.png"

    if not _png_is_valid(van_dst):
        src_van = PREVIEW_ROOT / f"{tag}_1_vanilla.png"
        if not src_van.is_file():
            raise FileNotFoundError(f"{tag}: missing vanilla reference PNG {van_dst} / {src_van}")
        shutil.copy2(src_van, van_dst)
    if not _png_is_valid(leg_dst):
        src_leg = PREVIEW_ROOT / f"{tag}_2_repro.png"
        if not src_leg.is_file():
            raise FileNotFoundError(f"{tag}: missing legacy reference PNG {leg_dst} / {src_leg}")
        shutil.copy2(src_leg, leg_dst)

    # Preserve pre-shadow v2 capture if it exists from an earlier non-shadow run
    v2_old = IMG_DIR / f"{tag}_v2.png"
    v2_pre = IMG_DIR / f"{tag}_v2_preshadow.png"
    if not _png_is_valid(v2_pre) and _png_is_valid(v2_old):
        shutil.copy2(v2_old, v2_pre)

    rt_auto = IMG_DIR / f"{tag}_rt_auto.png"
    return {
        "vanilla": van_dst,
        "legacy": leg_dst,
        "preshadow": v2_pre if _png_is_valid(v2_pre) else None,
        "rt_auto": rt_auto if _png_is_valid(rt_auto) else None,
    }


def _capture_one(
    st: dict[str, Any],
    *,
    slot: str,
    slot_tmp_dir: Path,
    dry_run: bool,
) -> dict[str, Any]:
    tag = st["tag"]
    stage_id = st["stage_id"]
    mode = _stage_mode(st)

    _validate_stage_prerequisites(st)
    builder, cfg, meta, scene_ab = _prepare_and_validate_config(st)
    lighting_cfg = cfg["lighting"]
    local_lights = lighting_cfg.get("local_lights") or []
    n_area = sum(1 for l in local_lights if int(l.get("type", -1)) == 3)
    n_point = sum(1 for l in local_lights if int(l.get("type", -1)) == 2)
    n_spot = sum(1 for l in local_lights if int(l.get("type", -1)) == 0)

    if dry_run:
        return {
            "tag": tag,
            "code": st["code"],
            "stage_id": stage_id,
            "mode": mode,
            "dry_run": True,
            "scene_ab": str(scene_ab),
            "mood": meta["mood"],
            "source_module": meta["source_module"],
            "exposure": lighting_cfg["exposure"],
            "local_lights_count": len(local_lights),
            "counts": {"area": n_area, "point": n_point, "spot": n_spot, "total": len(local_lights)},
            "status": "DRY_RUN_OK",
        }

    CFG_DIR.mkdir(parents=True, exist_ok=True)
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    slot_tmp_dir.mkdir(parents=True, exist_ok=True)

    refs = _ensure_reference_images(tag)
    cfg_out = CFG_DIR / f"{tag}_v2_shadows.json"
    builder.save(cfg_out)

    sh_path = IMG_DIR / f"{tag}_v2_shadows.png"
    pre_snap = slot_tmp_dir / f"{tag}_pre_rebuild.png"

    nat_bundle: tuple[Path, list[Path]] | None = None
    lvl_doc: dict[str, Any] | None = None
    pal_doc: dict[str, Any] | None = None

    if mode == "native_hist":
        hist_ab = HIST_AB_ROOT / st["hist_rel"]
        nat_bundle = prepare_native_historical_scene(hist_ab)
        if nat_bundle is None:
            raise RuntimeError(f"{tag}: prepare_native_historical_scene({hist_ab}) returned None")
        lvl_doc = json.loads((PACKS_ROOT / tag / "custom_level.json").read_text(encoding="utf-8"))
    elif mode == "standalone":
        lvl_doc = json.loads((PACKS_ROOT / tag / "custom_level.json").read_text(encoding="utf-8"))
        pal_doc = json.loads((PACKS_ROOT / tag / "palette_index.json").read_text(encoding="utf-8"))

    cm: dict[str, Any] = {}
    last_exc: Exception | None = None

    for attempt in range(2):
        try:
            start_kwargs: dict[str, Any] = {
                "operators": OPS,
                "headless": False,
                "warm": (attempt == 0),
                "warm_key": slot,
                "worker_slot": slot,
                "display": "auto",
                "trace": False,
            }
            if mode == "native_hist" and nat_bundle is not None and lvl_doc is not None:
                start_kwargs["stage"] = f"native_{tag}"
                start_kwargs["custom_level"] = lvl_doc
                start_kwargs["external_scene_bundle"] = nat_bundle[0]
                start_kwargs["external_dep_bundles"] = nat_bundle[1]
            elif mode == "standalone" and lvl_doc is not None:
                start_kwargs["stage"] = f"standalone_{tag}"
                start_kwargs["custom_level"] = lvl_doc
                start_kwargs["scene_name"] = ZERO_SHELL_SCENE
            else:
                start_kwargs["stage"] = stage_id

            with BattleSession.start(**start_kwargs) as sess:
                if mode == "standalone" and pal_doc is not None:
                    _align_standalone_scene(sess, pal_doc)

                sess.step(frames=12 if mode == "standard" else 8, mode="realtime")
                time.sleep(0.28)
                sess.screenshot(pre_snap)

                resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
                cm = resp.get("custom_map") or {}

                # Strict runtime invariant checks
                errors = cm.get("errors") or []
                if errors:
                    raise AssertionError(f"{tag}: C++ custom_map reported errors: {errors}")
                if cm.get("lighting_renderer") != "realtime_pbr":
                    raise AssertionError(
                        f"{tag}: expected lighting_renderer=='realtime_pbr', "
                        f"got {cm.get('lighting_renderer')!r}"
                    )
                if cm.get("realtime_shader_loaded") is not True:
                    raise AssertionError(
                        f"{tag}: realtime_shader_loaded is {cm.get('realtime_shader_loaded')!r}"
                    )
                if cm.get("heightfield_uploaded") is not True:
                    raise AssertionError(
                        f"{tag}: heightfield_uploaded is {cm.get('heightfield_uploaded')!r}"
                    )
                if int(cm.get("qs_shadows", -1)) != 2:
                    raise AssertionError(
                        f"{tag}: expected qs_shadows==2 (QualitySettings.shadows=All), "
                        f"got {cm.get('qs_shadows')!r}"
                    )
                resolved_bundle = str(cm.get("resolved_shader_bundle") or "")
                if resolved_bundle and "ark_scene_realtime_lights.ab" not in resolved_bundle:
                    raise AssertionError(
                        f"{tag}: unexpected resolved_shader_bundle={resolved_bundle!r}"
                    )
                expected_exp = float(lighting_cfg.get("exposure", 1.0))
                actual_exp = float(cm.get("lighting_exposure", -999.0))
                if abs(actual_exp - expected_exp) > 1e-2:
                    raise AssertionError(
                        f"{tag}: lighting_exposure mismatch runtime={actual_exp} vs config={expected_exp}"
                    )

                _settle_and_snap(sess, sh_path, pre_snap, frames=10, min_diff_mae=1.8)

            if not _png_is_valid(sh_path):
                raise RuntimeError(f"{tag}: captured screenshot is missing or invalid: {sh_path}")

            last_exc = None
            break
        except Exception as exc:
            last_exc = exc
            print(
                f"  [{slot}] {st['code']:10s} ({tag}) RETRY ({attempt + 1}/2) after "
                f"{type(exc).__name__}: {exc}",
                flush=True,
            )
            if attempt == 0:
                # Tear down potentially stuck warm daemon for our slot before cold retry
                stop_warm_players(key=slot)
                time.sleep(1.5)

    if last_exc is not None:
        raise last_exc

    van_path = refs["vanilla"]
    leg_path = refs["legacy"]
    pre_path = refs["preshadow"]
    rt_path = refs["rt_auto"]
    assert van_path is not None and leg_path is not None

    mae_leg = _mae(van_path, leg_path)
    mae_sh = _mae(van_path, sh_path)
    mae_pre = _mae(van_path, pre_path) if pre_path is not None else None
    mae_rt = _mae(van_path, rt_path) if rt_path is not None else None

    rgb_van = _rgb_mean(van_path)
    rgb_leg = _rgb_mean(leg_path)
    rgb_sh = _rgb_mean(sh_path)
    rgb_pre = _rgb_mean(pre_path) if pre_path is not None else None
    rgb_rt = _rgb_mean(rt_path) if rt_path is not None else None

    sun_cfg = lighting_cfg.get("sun") or {}
    rec: dict[str, Any] = {
        "tag": tag,
        "code": st["code"],
        "stage_id": stage_id,
        "name": st["name"],
        "theme_label": st.get("theme_label", ""),
        "mode": mode,
        "tags": list(st.get("tags") or []),
        "desc": meta["title"],
        "legacy_regression": False,
        "has_shadows_v2": True,
        "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "config_path": str(cfg_out.relative_to(OUT_DIR)),
        "images": {
            "vanilla": str(van_path.relative_to(OUT_DIR)),
            "legacy": str(leg_path.relative_to(OUT_DIR)),
            "rt_auto": str(rt_path.relative_to(OUT_DIR)) if rt_path is not None else None,
            "preshadow": str(pre_path.relative_to(OUT_DIR)) if pre_path is not None else None,
            "v2": str(sh_path.relative_to(OUT_DIR)),
            "v2_shadows": str(sh_path.relative_to(OUT_DIR)),
        },
        "mae": {
            "legacy": mae_leg,
            "rt_auto": mae_rt,
            "preshadow": mae_pre,
            "v2": mae_sh,
            "shadows": mae_sh,
            "delta_vs_legacy": round(mae_sh - mae_leg, 2),
            "delta_vs_rt_auto": round(mae_sh - mae_rt, 2) if mae_rt is not None else None,
            "delta_vs_preshadow": round(mae_sh - mae_pre, 2) if mae_pre is not None else None,
        },
        "rgb": {
            "vanilla": rgb_van,
            "legacy": rgb_leg,
            "rt_auto": rgb_rt,
            "preshadow": rgb_pre,
            "v2": rgb_sh,
        },
        "runtime": {
            "build_ms": round(float(cm.get("build_ms") or 0.0), 1),
            "primary_shader": cm.get("primary_shader", ""),
            "lighting_renderer": cm.get("lighting_renderer", ""),
            "realtime_shader_loaded": bool(cm.get("realtime_shader_loaded", False)),
            "resolved_shader_bundle": cm.get("resolved_shader_bundle", ""),
            "local_lights_uploaded": int(cm.get("local_lights_uploaded") or 0),
            "lighting_exposure": round(float(cm.get("lighting_exposure") or 1.0), 4),
            "heightfield_uploaded": bool(cm.get("heightfield_uploaded", False)),
            "shadow_casters_upgraded": int(cm.get("shadow_casters_upgraded") or 0),
            "qs_shadows": int(cm.get("qs_shadows", -1)),
            "qs_shadow_res": int(cm.get("qs_shadow_res", -1)),
            "qs_shadow_casc": int(cm.get("qs_shadow_casc", -1)),
            "qs_shadow_dist": round(float(cm.get("qs_shadow_dist", -1.0)), 1),
            "cam_depth_mode": int(cm.get("cam_depth_mode", -1)),
            "hidden_baked_renderers": int(cm.get("hidden_baked_renderers") or 0),
            "preserved_bg_renderers": int(cm.get("preserved_bg_renderers") or 0),
            "active_directional_lights": int(cm.get("active_directional_lights") or 0),
            "native_highlights_attached": int(cm.get("native_highlights_attached") or 0),
            "total_vertices": int(cm.get("total_vertices") or 0),
            "errors": cm.get("errors") or [],
        },
        "lighting_summary": {
            "mood": meta["mood"],
            "source_module": meta["source_module"],
            "sun_policy": meta["sun_policy"],
            "exposure": lighting_cfg.get("exposure"),
            "ambient_sky": (lighting_cfg.get("ambient") or {}).get("sky"),
            "area_scale": lighting_cfg.get("area_scale"),
            "point_scale": lighting_cfg.get("point_scale"),
            "dir_scale": lighting_cfg.get("dir_scale"),
            "spec_scale": lighting_cfg.get("spec_scale"),
            "tonemap_knee": lighting_cfg.get("tonemap_knee"),
            "sun_color": sun_cfg.get("color"),
            "sun_intensity": sun_cfg.get("intensity"),
            "sun_shadow_strength": sun_cfg.get("shadow_strength"),
            "shadows": lighting_cfg.get("shadows"),
            "counts": {"area": n_area, "point": n_point, "spot": n_spot, "total": len(local_lights)},
        },
    }

    _atomic_write_json(OUT_DIR / f"results_{tag}.json", rec)
    dp_s = f", Δpre={rec['mae']['delta_vs_preshadow']:+.2f}" if rec["mae"]["delta_vs_preshadow"] is not None else ""
    print(
        f"  [{slot}] {st['code']:10s} ({tag:15s}) [{mode:11s}] DONE: "
        f"MAE {mae_leg:5.2f} -> {mae_sh:5.2f} (Δleg={rec['mae']['delta_vs_legacy']:+.2f}{dp_s}) "
        f"L={rec['runtime']['local_lights_uploaded']}({n_area}A/{n_point}P/{n_spot}S) "
        f"hm={rec['runtime']['heightfield_uploaded']} qs={rec['runtime']['qs_shadows']} "
        f"RGB={rgb_van}->{rgb_sh} errs={rec['runtime']['errors']}",
        flush=True,
    )
    return rec


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Universal 121-Theme Custom Map v2 + Tier 1&2 Shadow Capture Runner"
    )
    sel = parser.add_mutually_exclusive_group(required=True)
    sel.add_argument("--tags", nargs="+", help="Explicit list of theme tags to capture (e.g. ga2 wd8)")
    sel.add_argument("--shard", type=Path, help="Shard file (.py preset module, .json, or .txt list of tags)")
    sel.add_argument("--all", action="store_true", help="Run all 121 themes from gallery_manifest.json")

    parser.add_argument(
        "--slot",
        default="v2_runner",
        help="Unique warm-player worker slot (strictly 1 warm player per invocation)",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip tags that already have a valid results_<tag>.json + images/<tag>_v2_shadows.png",
    )
    parser.add_argument(
        "--only-adapted",
        action="store_true",
        help="With --all or --shard, skip tags without a registered adapter instead of failing",
    )
    parser.add_argument(
        "--update-gallery",
        action="store_true",
        help="Regenerate unified custom_map_v2/index.html + results.json after finishing",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate adapters, scene ABs, configs, and pack files WITHOUT launching ArkStudioPlayer",
    )
    parser.add_argument(
        "--fail-fast",
        action="store_true",
        help="Abort immediately on first theme failure",
    )
    args = parser.parse_args(argv)

    # Refresh preset discovery in case new shard modules were written before invocation
    reload_theme_adapters(reload_modules=True)
    stages, by_tag = _load_gallery_stages()

    if args.tags:
        requested_tags = [t.strip() for t in args.tags if t.strip()]
    elif args.shard:
        requested_tags = _load_tags_from_shard(args.shard)
    else:
        requested_tags = [s["tag"] for s in stages]

    # Deduplicate preserving order
    seen: set[str] = set()
    ordered_tags: list[str] = []
    for t in requested_tags:
        if t not in seen:
            seen.add(t)
            ordered_tags.append(t)

    unknown = [t for t in ordered_tags if t not in by_tag]
    if unknown:
        print(f"ERROR: Unknown tag(s) not in gallery_manifest.json: {unknown}", file=sys.stderr)
        return 2

    if args.only_adapted:
        ordered_tags = [t for t in ordered_tags if has_theme_adapter(t)]

    slot = str(args.slot).strip().replace("/", "_") or "v2_runner"
    slot_tmp_dir = TMP_QA_ROOT / slot

    t0 = time.monotonic()
    succeeded: list[dict[str, Any]] = []
    skipped: list[str] = []
    failed: list[tuple[str, str]] = []

    print(
        f"run_all_themes_v2: {len(ordered_tags)} target tag(s) | slot={slot} | "
        f"dry_run={args.dry_run} | skip_existing={args.skip_existing} | "
        f"loaded_adapters={len(THEME_LIGHTING_ADAPTERS)}",
        flush=True,
    )

    try:
        for idx, tag in enumerate(ordered_tags, 1):
            st = by_tag[tag]
            if args.skip_existing and not args.dry_run and _has_existing_v2_shadows(tag):
                skipped.append(tag)
                print(f"  [{idx:3d}/{len(ordered_tags)}] [{slot}] {st['code']:10s} ({tag}) SKIP (existing v2+shadows)", flush=True)
                continue

            try:
                rec = _capture_one(st, slot=slot, slot_tmp_dir=slot_tmp_dir, dry_run=args.dry_run)
                succeeded.append(rec)
                if args.dry_run:
                    print(
                        f"  [{idx:3d}/{len(ordered_tags)}] [DRY-RUN] {st['code']:10s} ({tag:15s}) "
                        f"[{rec['mode']:11s}] mood={rec['mood']:17s} exp={rec['exposure']:<5} "
                        f"L={rec['local_lights_count']:3d} mod={rec['source_module']} OK",
                        flush=True,
                    )
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
                failed.append((tag, err_msg))
                print(
                    f"  [{idx:3d}/{len(ordered_tags)}] [{slot}] {st['code']:10s} ({tag}) FAILED: {err_msg}",
                    file=sys.stderr,
                    flush=True,
                )
                if args.fail_fast:
                    break
    finally:
        if not args.dry_run:
            stop_warm_players(key=slot)
            if slot_tmp_dir.exists():
                shutil.rmtree(slot_tmp_dir, ignore_errors=True)

    elapsed = time.monotonic() - t0
    print(
        f"\nSUMMARY ({elapsed:.1f}s): ok={len(succeeded)} skipped={len(skipped)} failed={len(failed)}",
        flush=True,
    )
    if succeeded and not args.dry_run:
        mean_leg = sum(r["mae"]["legacy"] for r in succeeded) / len(succeeded)
        mean_sh = sum(r["mae"]["v2"] for r in succeeded) / len(succeeded)
        wins = sum(1 for r in succeeded if r["mae"]["v2"] < r["mae"]["legacy"])
        print(
            f"  Batch MAE: {mean_leg:.2f} -> {mean_sh:.2f} (Δ={mean_sh - mean_leg:+.2f}, {wins}/{len(succeeded)} wins)",
            flush=True,
        )
    if failed:
        print("  FAILURES:", file=sys.stderr)
        for tag, err in failed:
            print(f"    - {tag}: {err}", file=sys.stderr)

    if args.update_gallery and not args.dry_run:
        from custom_map_kit.scripts import build_v2_gallery

        build_v2_gallery.main()

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
