#!/usr/bin/env python3
"""Single-command Custom Map Creator Renderer & 30Hz Playable Smoke CLI.

Renders any declarative v2 ``map_config.json`` (with optional arbitrary W x H
``custom_level.json``) through ``ArkStudioPlayer.exe``, verifies zero C++ errors and
real-time PBR + Tier 1&2 shadow invariants, and optionally runs a live 30Hz combat
smoke test (deploying an operator and stepping frames).

Design invariants:
  - Strictly 1 persistent warm ArkStudioPlayer per invocation (`--slot <slot>`).
  - NEVER writes to `/tmp`; temporary files live under `ark-battle/state/tmp_qa/<slot>/`
    and are removed in `finally:`.
  - Always tears down `--slot` cleanly via `stop_warm_players(key=slot)` in `finally:`
    (unless `--keep-warm` is explicitly requested).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[3]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))
sys.path.insert(0, str(ARK_BATTLE_ROOT / "tools"))

from arkbattle import BattleSession  # noqa: E402
from arkbattle.session import stop_warm_players  # noqa: E402
from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from custom_map_kit.runtime_helpers import (  # noqa: E402
    DEFAULT_OPS,
    EMPTY_BATTLE_SCENE,
    choose_smoke_deploy,
)

TMP_QA_ROOT = (ARK_BATTLE_ROOT / "state/tmp_qa").resolve()


def _img_rgb(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"), dtype=np.float32)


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
    except OSError:
        return False


def _settle_and_snap(
    sess: BattleSession,
    out_path: Path,
    pre_path: Path | None = None,
    *,
    frames: int = 12,
    min_diff_mae: float = 1.2,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sess.step(frames=max(1, int(frames)), mode="realtime")
    time.sleep(0.35)
    sess.screenshot(out_path)
    if pre_path is not None and pre_path.is_file():
        for _ in range(4):
            if _mae(pre_path, out_path) >= min_diff_mae:
                break
            sess.step(frames=6, mode="realtime")
            time.sleep(0.40)
            sess.screenshot(out_path)


def _parse_pos(raw: str | None) -> tuple[int, int] | None:
    if not raw:
        return None
    parts = [p.strip() for p in str(raw).replace(" ", ",").split(",") if p.strip()]
    if len(parts) != 2:
        raise ValueError(f"--deploy-pos must be 'row,col', got {raw!r}")
    return int(parts[0]), int(parts[1])


def render_custom_map(
    *,
    config_path: str | Path,
    out_path: str | Path,
    level_path: str | Path | None = None,
    gameplay_out_path: str | Path | None = None,
    meta_out_path: str | Path | None = None,
    slot: str = "sw_custom",
    scene_name: str = EMPTY_BATTLE_SCENE,
    stage: str | None = None,
    step_frames: int = 12,
    deploy_test: bool = False,
    deploy_op: str | None = None,
    deploy_pos: tuple[int, int] | None = None,
    deploy_dir: str = "right",
    gameplay_frames: int = 90,
    operators: list[dict[str, Any]] | None = None,
    keep_warm: bool = False,
) -> dict[str, Any]:
    """Render a custom map config (and optional custom level) live and verify runtime invariants."""
    t0 = time.monotonic()
    cfg_file = Path(config_path).resolve()
    if not cfg_file.is_file():
        raise FileNotFoundError(f"Config JSON not found: {cfg_file}")

    builder = CustomMapBuilder.from_config_file(cfg_file)
    cfg = builder.to_config()
    ar = str(cfg.get("asset_root") or "").strip()
    if not ar or ar == ".":
        cfg["asset_root"] = str(cfg_file.parent)
        builder.set_asset_root(cfg_file.parent)
    elif not Path(ar).is_absolute():
        resolved_ar = (cfg_file.parent / ar).resolve()
        cfg["asset_root"] = str(resolved_ar)
        builder.set_asset_root(resolved_ar)

    validation_warnings = builder.validate(check_files=True)

    lvl_doc: dict[str, Any] | None = None
    grid_w: int | None = None
    grid_h: int | None = None
    if level_path is not None:
        lvl_file = Path(level_path).resolve()
        if not lvl_file.is_file():
            raise FileNotFoundError(f"Custom level JSON not found: {lvl_file}")
        lvl_doc = json.loads(lvl_file.read_text(encoding="utf-8"))
        m_rows = (lvl_doc.get("mapData") or {}).get("map") or []
        if m_rows and isinstance(m_rows[0], list):
            grid_h = len(m_rows)
            grid_w = len(m_rows[0])

    safe_slot = str(slot).strip().replace("/", "_") or "sw_custom"
    slot_tmp_dir = TMP_QA_ROOT / safe_slot
    slot_tmp_dir.mkdir(parents=True, exist_ok=True)
    pre_snap = slot_tmp_dir / "pre_rebuild.png"

    out_png = Path(out_path).resolve()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    gp_png = Path(gameplay_out_path).resolve() if gameplay_out_path else None
    if gp_png is not None:
        gp_png.parent.mkdir(parents=True, exist_ok=True)

    eff_ops = list(operators) if operators is not None else list(DEFAULT_OPS)
    if deploy_op and not any(
        (o.get("id") if isinstance(o, dict) else o) == deploy_op for o in eff_ops
    ):
        eff_ops.append({"id": deploy_op, "evolvePhase": 2, "level": 90, "skillIndex": 1})

    lighting_cfg = cfg.get("lighting") or {}
    expect_rt = str(lighting_cfg.get("renderer", "realtime_pbr")) == "realtime_pbr"
    shadows_cfg = lighting_cfg.get("shadows") or {}
    expect_hf = expect_rt and bool(shadows_cfg.get("heightfield_enabled", True))
    expect_hq_shadows = expect_rt and bool(shadows_cfg.get("high_quality", True))

    cm: dict[str, Any] = {}
    gameplay_report: dict[str, Any] | None = None
    eff_scene_name = str(scene_name or EMPTY_BATTLE_SCENE).strip() or EMPTY_BATTLE_SCENE

    try:
        start_kwargs: dict[str, Any] = {
            "operators": eff_ops,
            "headless": False,
            "warm": True,
            "warm_key": safe_slot,
            "worker_slot": safe_slot,
            "display": "auto",
            "trace": False,
        }
        if lvl_doc is not None:
            start_kwargs["stage"] = stage or f"custom_{cfg_file.stem}"
            start_kwargs["custom_level"] = lvl_doc
            start_kwargs["scene_name"] = eff_scene_name
        else:
            if not stage:
                raise ValueError("render_custom_map requires --level or --stage <official_stage>")
            start_kwargs["stage"] = stage

        with BattleSession.start(**start_kwargs) as sess:
            sess.step(frames=6, mode="realtime")
            time.sleep(0.25)
            sess.screenshot(pre_snap)

            resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
            cm = resp.get("custom_map") or {}

            errors = cm.get("errors") or []
            if errors:
                raise AssertionError(f"C++ custom_map_rebuild reported errors: {errors}")
            if expect_rt and cm.get("realtime_shader_loaded") is not True:
                raise AssertionError(
                    f"Expected realtime_shader_loaded=True, got {cm.get('realtime_shader_loaded')!r}"
                )
            if expect_hf and cm.get("heightfield_uploaded") is not True:
                raise AssertionError(
                    f"Expected heightfield_uploaded=True, got {cm.get('heightfield_uploaded')!r}"
                )
            if expect_hq_shadows and int(cm.get("qs_shadows", -1)) != 2:
                raise AssertionError(
                    f"Expected qs_shadows==2, got {cm.get('qs_shadows')!r}"
                )

            if not deploy_test or gp_png is not None:
                _settle_and_snap(sess, out_png, pre_snap, frames=step_frames)
                if not _png_is_valid(out_png):
                    raise RuntimeError(f"Invalid output PNG written to {out_png}")

            if deploy_test:
                st_before = sess.state()
                chosen_op, dep_r, dep_c = choose_smoke_deploy(sess, deploy_op, deploy_pos)
                if float(st_before.get("cost") or 0.0) < 25.0:
                    sess.step(frames=90, mode="fast", include_trace=False)

                dep_res = sess.deploy(chosen_op, dep_r, dep_c, direction=deploy_dir, commit=True)
                step_res = sess.step(
                    frames=max(1, int(gameplay_frames)),
                    mode="realtime",
                    include_trace=False,
                )
                time.sleep(0.35)

                target_gp_png = gp_png if gp_png is not None else out_png
                sess.screenshot(target_gp_png)
                if not _png_is_valid(target_gp_png):
                    raise RuntimeError(f"Invalid gameplay PNG written to {target_gp_png}")

                st_after = step_res.get("state") or sess.state()
                gameplay_report = {
                    "deployed_op": chosen_op,
                    "deploy_pos": [dep_r, dep_c],
                    "deploy_dir": deploy_dir,
                    "deploy_ok": bool(dep_res.get("ok", True)),
                    "end_frame": int(st_after.get("frame") or 0),
                    "elapsed_seconds": st_after.get("elapsed_seconds"),
                    "characters_count": len(st_after.get("characters") or []),
                    "enemies_count": len(st_after.get("enemies") or []),
                    "kill_count": int(st_after.get("kill_count") or 0),
                    "life_points": int(
                        st_after["life_point"]
                        if st_after.get("life_point") is not None
                        else (st_after.get("life_points") or 0)
                    ),
                    "gameplay_image": str(target_gp_png),
                    "gameplay_rgb_mean": _rgb_mean(target_gp_png),
                }
    finally:
        if not keep_warm:
            stop_warm_players(key=safe_slot)
        if slot_tmp_dir.exists():
            shutil.rmtree(slot_tmp_dir, ignore_errors=True)

    elapsed = round(time.monotonic() - t0, 2)
    ss_rep = cm.get("special_surfaces") if isinstance(cm.get("special_surfaces"), dict) else {}
    report: dict[str, Any] = {
        "config_path": str(cfg_file),
        "level_path": str(Path(level_path).resolve()) if level_path else None,
        "scene_name": eff_scene_name,
        "out_path": str(out_png),
        "rgb_mean": _rgb_mean(out_png),
        "grid_size": [grid_w, grid_h] if (grid_w and grid_h) else None,
        "validation_warnings": validation_warnings,
        "elapsed_seconds": elapsed,
        "runtime": {
            "build_ms": round(float(cm.get("build_ms") or 0.0), 1),
            "primary_shader": cm.get("primary_shader", ""),
            "lighting_renderer": cm.get("lighting_renderer", ""),
            "realtime_shader_loaded": bool(cm.get("realtime_shader_loaded", False)),
            "resolved_shader_bundle": cm.get("resolved_shader_bundle", ""),
            "local_lights_uploaded": int(cm.get("local_lights_uploaded") or 0),
            "lighting_exposure": round(float(cm.get("lighting_exposure") or 1.0), 4),
            "heightfield_uploaded": bool(cm.get("heightfield_uploaded", False)),
            "qs_shadows": int(cm.get("qs_shadows", -1)),
            "total_vertices": int(cm.get("total_vertices") or 0),
            "water_cells": int(ss_rep.get("water_cells", cm.get("water_cells") or 0)),
            "extra_water_layers": int(
                ss_rep.get("extra_water_layers", cm.get("extra_water_layers") or 0)
            ),
            "native_highlights_attached": int(cm.get("native_highlights_attached") or 0),
            "errors": cm.get("errors") or [],
        },
        "gameplay": gameplay_report,
    }

    if meta_out_path is not None:
        mp = Path(meta_out_path).resolve()
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render any v2 Custom Map config (with optional custom_level.json) & verify runtime invariants"
    )
    parser.add_argument("--config", type=Path, required=True, help="Path to map_config.json")
    parser.add_argument("--level", type=Path, default=None, help="Optional path to custom_level.json")
    parser.add_argument("--out", type=Path, required=True, help="Output PNG screenshot path")
    parser.add_argument("--gameplay-out", type=Path, default=None, help="Optional second PNG path for post-deploy 30Hz combat frame when --deploy-test is set")
    parser.add_argument("--meta-out", type=Path, default=None, help="Optional JSON metadata output path")
    parser.add_argument("--slot", default="sw_custom", help="Unique warm-player slot (default: sw_custom)")
    parser.add_argument("--scene-name", default=EMPTY_BATTLE_SCENE, help="Battle scene name (default: empty_scene)")
    parser.add_argument("--stage", default=None, help="Optional official stage ID when rendering without --level")
    parser.add_argument("--step-frames", type=int, default=12, help="Realtime frames to step after custom_map_rebuild before capturing --out (default: 12)")
    parser.add_argument("--deploy-test", action="store_true", help="Run a live 30Hz playable combat smoke test (deploy operator + step gameplay frames)")
    parser.add_argument("--deploy-op", default=None, help="Operator ID for --deploy-test")
    parser.add_argument("--deploy-pos", default=None, help="Optional 'row,col' for --deploy-test")
    parser.add_argument("--deploy-dir", default="right", choices=("up", "down", "left", "right"), help="Operator facing direction for --deploy-test (default: right)")
    parser.add_argument("--gameplay-frames", type=int, default=90, help="30Hz frames to step after deploying operator in --deploy-test (default: 90)")
    parser.add_argument("--keep-warm", action="store_true", help="Leave warm player running after exit (default: stop cleanly in finally)")
    args = parser.parse_args(argv)

    rep = render_custom_map(
        config_path=args.config,
        out_path=args.out,
        level_path=args.level,
        gameplay_out_path=args.gameplay_out,
        meta_out_path=args.meta_out,
        slot=args.slot,
        scene_name=args.scene_name,
        stage=args.stage,
        step_frames=args.step_frames,
        deploy_test=args.deploy_test,
        deploy_op=args.deploy_op,
        deploy_pos=_parse_pos(args.deploy_pos),
        deploy_dir=args.deploy_dir,
        gameplay_frames=args.gameplay_frames,
        keep_warm=args.keep_warm,
    )
    rt = rep["runtime"]
    print(
        f"render_custom_map OK ({rep['elapsed_seconds']}s): out={rep['out_path']} "
        f"RGB={rep['rgb_mean']} rt={rt['realtime_shader_loaded']} hm={rt['heightfield_uploaded']} "
        f"qs={rt['qs_shadows']} L={rt['local_lights_uploaded']} verts={rt['total_vertices']} "
        f"errs={rt['errors']} warns={len(rep['validation_warnings'])}",
        flush=True,
    )
    if rep["gameplay"]:
        gp = rep["gameplay"]
        print(
            f"  deploy_test OK: op={gp['deployed_op']}@{gp['deploy_pos']} frame={gp['end_frame']} "
            f"chars={gp['characters_count']} enemies={gp['enemies_count']} kills={gp['kill_count']} "
            f"img={gp['gameplay_image']}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
