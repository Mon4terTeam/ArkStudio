#!/usr/bin/env python3
"""Phase 2 Live Map Rebuild Verifier for the 4-Layer Arknights Custom Map System.

Rebuilds the 10 existing benchmark maps strictly through:
  CustomMapBuilder.from_theme_pack(base_config_path, theme_key, stage_id=stage_id)
with empty `lighting.shader_bundle == ""` (proving end-to-end C++ auto-discovery of
`ark-battle/assets/shaders/ark_scene_realtime_lights.ab`), plus 1 unmodified legacy
regression map (`ur8` / UR-8) proving 100% backward compatibility with `scene_native`.

Outputs (written under `ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/`):
  - ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/configs/<theme_key>_v2.json
  - ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/images/<tag>_{vanilla,legacy,rt_auto,v2}.png
  - ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/results.json
  - ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/index.html
"""
from __future__ import annotations

import argparse
import concurrent.futures
import html
import json
import queue
import shutil
import sys
import threading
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
from theme_adapters.native_scene_loader import prepare_native_historical_scene  # noqa: E402
from theme_adapters.theme_lighting_presets import THEME_LIGHTING_ADAPTERS  # noqa: E402

PACKS_ROOT = (ARK_BATTLE_ROOT / "state/scene_packs").resolve()
HIST_AB_ROOT = (ARK_BATTLE_ROOT / "state/historical_ab").resolve()
TMP_QA_DIR = (ARK_BATTLE_ROOT / "state/tmp_qa").resolve()
LEGACY_PREVIEW_DIR = (ARK_BATTLE_ROOT / "exports/video_preview/custom_map_preview").resolve()
OLD_RT_DIR = (LEGACY_PREVIEW_DIR / "rt_lights_10maps").resolve()

OUT_DIR = (LEGACY_PREVIEW_DIR / "custom_map_v2").resolve()
CONFIGS_DIR = OUT_DIR / "configs"
IMAGES_DIR = OUT_DIR / "images"

OPS = [
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 2},
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
]

BENCHMARK_MAPS: list[dict[str, Any]] = [
    {
        "tag": "ga2",
        "code": "GA-2",
        "stage_id": "act16side_02",
        "name": "拉特兰 · 吾导先路",
        "desc": "拉特兰洁白大理石强日照圣城（主阳色温校正 + 11 盏拱门面光）",
    },
    {
        "tag": "wd8",
        "code": "WD-8",
        "stage_id": "act18d0_08",
        "name": "切尔诺伯格 · 大雪将至",
        "desc": "极地雪原强日照废墟（高曝光与冷白雪面天光，修复暗灰回归）",
    },
    {
        "tag": "iw4",
        "code": "IW-4",
        "stage_id": "act15side_04",
        "name": "尚蜀古城 · 秉烛",
        "desc": "超密集百灯夜庭（119 盏实时局部灯，防重叠过曝）",
    },
    {
        "tag": "at7",
        "code": "AT-7",
        "stage_id": "act44side_07",
        "name": "东国夜市 · 冷月",
        "desc": "霓虹冷月夜市（48 盏局部灯，冷蓝夜空与暖色商铺对比）",
    },
    {
        "tag": "pv7",
        "code": "PV-7",
        "stage_id": "act38side_07",
        "name": "叙拉古新篇 · 地铁站厅",
        "desc": "暖伞咖啡座地铁站厅（45 盏面光/聚光，冷暖高对比）",
    },
    {
        "tag": "tl9",
        "code": "TL-9",
        "stage_id": "act55side_09",
        "name": "花园广场 · 自由的黄昏",
        "desc": "蓝调黄昏百灯广场（111 盏面光/点光，抑制过亮泛白）",
    },
    {
        "tag": "bp7",
        "code": "BP-7",
        "stage_id": "act34side_07",
        "name": "阿戈尔 · 深海之城",
        "desc": "深海金属暗巷（38 盏面光/点光，均衡红蓝金属高光）",
    },
    {
        "tag": "cw8",
        "code": "CW-8",
        "stage_id": "act25side_08",
        "name": "哥伦比亚 · 孤星实验室",
        "desc": "孤星科幻室内实验室（8 盏顶棚面光 + 透明玻璃）",
    },
    {
        "tag": "bb8",
        "code": "BB-8",
        "stage_id": "act33side_08",
        "name": "卡兹戴尔 · 巴别塔废墟",
        "desc": "巴别塔焦土废墟（25 盏暖红面光 + 强斜射日照，去除灰雾）",
    },
    {
        "tag": "at8",
        "code": "AT-8",
        "stage_id": "act44side_08",
        "name": "东国昭和街 · 逝川",
        "desc": "夕阳祭典昭和街（41 盏面光/点光，去除紫蓝灰雾还原暖橘黄昏）",
    },
]

LEGACY_REGRESSION_MAP: dict[str, Any] = {
    "tag": "ur8",
    "code": "UR-8",
    "stage_id": "act47side_08",
    "name": "现实之上六百米 · 机械空中城（Legacy 兼容回归）",
    "desc": "未经修改直接加载原 gallery map_config.json（验证 scene_native 路径与天窗透空零回归）",
    "native_hist": True,
    "hist_rel": "Windows/scenes/activities/act47side/level_act47side_08/level_act47side_08.ab",
    "legacy_regression": True,
}

ALL_SPECS: list[dict[str, Any]] = [*BENCHMARK_MAPS, LEGACY_REGRESSION_MAP]


def _image_metrics(path_a: Path, path_b: Path) -> dict[str, Any]:
    ia = np.asarray(Image.open(path_a).convert("RGB"), dtype=np.float32)
    ib = np.asarray(Image.open(path_b).convert("RGB"), dtype=np.float32)
    mae = float(np.abs(ia - ib).mean())
    ma = [round(float(x), 1) for x in ia.mean(axis=(0, 1))]
    mb = [round(float(x), 1) for x in ib.mean(axis=(0, 1))]
    return {"mae": round(mae, 2), "rgb_a": ma, "rgb_b": mb}


def _settle_and_snap(
    session: BattleSession,
    out_path: Path,
    frames: int = 10,
    diff_against: Path | None = None,
    min_diff_mae: float = 1.8,
) -> None:
    session.step(frames=frames, mode="realtime")
    time.sleep(0.35)
    session.screenshot(out_path)
    if diff_against is not None and diff_against.exists():
        for _ in range(4):
            if _image_metrics(diff_against, out_path)["mae"] >= min_diff_mae:
                break
            session.step(frames=4, mode="realtime")
            time.sleep(0.40)
            session.screenshot(out_path)


def _prepare_config(spec: dict[str, Any]) -> tuple[dict[str, Any], Path | None]:
    """Build v2 config strictly via CustomMapBuilder.from_theme_pack (or load unmodified ur8)."""
    tag = spec["tag"]
    base_cfg_path = PACKS_ROOT / tag / "map_config.json"
    if not base_cfg_path.is_file():
        raise FileNotFoundError(f"Base scene pack map_config.json missing: {base_cfg_path}")

    if spec.get("legacy_regression"):
        cfg = json.loads(base_cfg_path.read_text(encoding="utf-8"))
        return cfg, None

    builder = CustomMapBuilder.from_theme_pack(
        base_cfg_path,
        tag,
        stage_id=spec["stage_id"],
    )
    warnings = builder.validate()
    if warnings:
        raise AssertionError(f"{tag}: CustomMapBuilder.validate() returned warnings: {warnings}")

    cfg = builder.to_config()
    lighting = cfg.get("lighting") or {}
    if lighting.get("shader_bundle", None) != "":
        raise AssertionError(
            f"{tag}: expected empty lighting.shader_bundle for C++ auto-discovery, "
            f"got {lighting.get('shader_bundle')!r}"
        )
    if lighting.get("renderer") != "realtime_pbr":
        raise AssertionError(f"{tag}: expected renderer=='realtime_pbr', got {lighting.get('renderer')!r}")

    saved_path = CONFIGS_DIR / f"{tag}_v2.json"
    builder.save(saved_path)
    return cfg, saved_path


def _copy_reference_images(tag: str, is_legacy: bool) -> dict[str, Path]:
    """Copy reference PNGs into IMAGES_DIR so custom_map_v2/index.html is 100% self-contained."""
    src_van = LEGACY_PREVIEW_DIR / f"{tag}_1_vanilla.png"
    src_leg = LEGACY_PREVIEW_DIR / f"{tag}_2_repro.png"
    if not src_van.is_file():
        raise FileNotFoundError(f"Vanilla reference PNG missing: {src_van}")
    if not src_leg.is_file():
        raise FileNotFoundError(f"Legacy scene_native PNG missing: {src_leg}")

    dst_van = IMAGES_DIR / f"{tag}_vanilla.png"
    dst_leg = IMAGES_DIR / f"{tag}_legacy.png"
    shutil.copy2(src_van, dst_van)
    shutil.copy2(src_leg, dst_leg)

    out: dict[str, Path] = {
        "vanilla": dst_van,
        "legacy": dst_leg,
    }
    if not is_legacy:
        src_rt = OLD_RT_DIR / f"{tag}_rt_auto.png"
        if not src_rt.is_file():
            raise FileNotFoundError(f"Old rt_auto reference PNG missing: {src_rt}")
        dst_rt = IMAGES_DIR / f"{tag}_rt_auto.png"
        shutil.copy2(src_rt, dst_rt)
        out["rt_auto"] = dst_rt
    return out


def _verify_one(spec: dict[str, Any], slot: str, print_lock: threading.Lock) -> dict[str, Any]:
    tag = spec["tag"]
    is_legacy = bool(spec.get("legacy_regression", False))
    cfg, saved_cfg_path = _prepare_config(spec)
    refs = _copy_reference_images(tag, is_legacy)

    p_v2 = IMAGES_DIR / f"{tag}_v2.png"
    p_pre = TMP_QA_DIR / f"{tag}_pre_rebuild.png"

    nat_bundle: tuple[Path, list[Path]] | None = None
    lvl_doc: dict[str, Any] | None = None
    if spec.get("native_hist"):
        scene_ab = HIST_AB_ROOT / spec["hist_rel"]
        nat_bundle = prepare_native_historical_scene(scene_ab)
        lvl_doc = json.loads((PACKS_ROOT / tag / "custom_level.json").read_text(encoding="utf-8"))

    cm: dict[str, Any] = {}
    last_exc: Exception | None = None

    for attempt in range(2):
        try:
            start_kwargs: dict[str, Any] = {
                "operators": OPS,
                "headless": False,
                "warm": (attempt == 0),
                "worker_slot": slot,
                "display": "auto",
                "trace": False,
            }
            if nat_bundle is not None and lvl_doc is not None:
                start_kwargs["stage"] = f"native_{tag}"
                start_kwargs["custom_level"] = lvl_doc
                start_kwargs["external_scene_bundle"] = nat_bundle[0]
                start_kwargs["external_dep_bundles"] = nat_bundle[1]
            else:
                start_kwargs["stage"] = spec["stage_id"]

            with BattleSession.start(**start_kwargs) as s:
                s.step(frames=8, mode="realtime")
                time.sleep(0.28)
                s.screenshot(p_pre)

                res = s.client.request({"cmd": "custom_map_rebuild", "config": cfg})
                cm = res.get("custom_map", {})

                errors = cm.get("errors") or []
                if errors:
                    raise AssertionError(f"{tag}: C++ custom_map reported errors: {errors}")

                if is_legacy:
                    if cm.get("lighting_renderer") != "scene_native":
                        raise AssertionError(
                            f"{tag}: expected lighting_renderer=='scene_native', "
                            f"got {cm.get('lighting_renderer')!r}"
                        )
                else:
                    if cm.get("lighting_renderer") != "realtime_pbr":
                        raise AssertionError(
                            f"{tag}: expected lighting_renderer=='realtime_pbr', "
                            f"got {cm.get('lighting_renderer')!r}"
                        )
                    if cm.get("realtime_shader_loaded") is not True:
                        raise AssertionError(
                            f"{tag}: realtime_shader_loaded is {cm.get('realtime_shader_loaded')!r}"
                        )
                    uploaded = int(cm.get("local_lights_uploaded") or 0)
                    if uploaded <= 0:
                        raise AssertionError(f"{tag}: expected local_lights_uploaded > 0, got {uploaded}")
                    expected_exp = float((cfg.get("lighting") or {}).get("exposure", 1.0))
                    actual_exp = float(cm.get("lighting_exposure", -999.0))
                    if abs(actual_exp - expected_exp) > 1e-3:
                        raise AssertionError(
                            f"{tag}: lighting_exposure mismatch: runtime={actual_exp} vs config={expected_exp}"
                        )
                    resolved_bundle = str(cm.get("resolved_shader_bundle") or "")
                    if "ark_scene_realtime_lights.ab" not in resolved_bundle:
                        raise AssertionError(
                            f"{tag}: C++ auto-discovery did not resolve ark_scene_realtime_lights.ab "
                            f"(got {resolved_bundle!r})"
                        )

                _settle_and_snap(s, p_v2, frames=10, diff_against=p_pre, min_diff_mae=2.0)

            last_exc = None
            break
        except Exception as exc:
            last_exc = exc
            with print_lock:
                print(
                    f"  [{slot}] {spec['code']:5s} RETRY ({attempt + 1}/2) after "
                    f"{type(exc).__name__}: {exc}",
                    flush=True,
                )
            time.sleep(1.5)

    if last_exc is not None:
        raise last_exc

    m_leg = _image_metrics(refs["vanilla"], refs["legacy"])
    m_v2 = _image_metrics(refs["vanilla"], p_v2)
    m_rt = _image_metrics(refs["vanilla"], refs["rt_auto"]) if "rt_auto" in refs else None

    lighting_cfg = cfg.get("lighting") or {}
    local_lights = lighting_cfg.get("local_lights") or []
    n_area = sum(1 for l in local_lights if int(l.get("type", -1)) == 3)
    n_point = sum(1 for l in local_lights if int(l.get("type", -1)) == 2)
    n_spot = sum(1 for l in local_lights if int(l.get("type", -1)) == 0)

    rec: dict[str, Any] = {
        "tag": tag,
        "code": spec["code"],
        "stage_id": spec["stage_id"],
        "name": spec["name"],
        "desc": spec["desc"],
        "legacy_regression": is_legacy,
        "config_path": str(saved_cfg_path.relative_to(OUT_DIR)) if saved_cfg_path else None,
        "images": {
            "vanilla": str(refs["vanilla"].relative_to(OUT_DIR)),
            "legacy": str(refs["legacy"].relative_to(OUT_DIR)),
            "rt_auto": str(refs["rt_auto"].relative_to(OUT_DIR)) if "rt_auto" in refs else None,
            "v2": str(p_v2.relative_to(OUT_DIR)),
        },
        "mae": {
            "legacy": m_leg["mae"],
            "rt_auto": m_rt["mae"] if m_rt else None,
            "v2": m_v2["mae"],
            "delta_vs_legacy": round(m_v2["mae"] - m_leg["mae"], 2),
            "delta_vs_rt_auto": round(m_v2["mae"] - m_rt["mae"], 2) if m_rt else None,
        },
        "rgb": {
            "vanilla": m_v2["rgb_a"],
            "legacy": m_leg["rgb_b"],
            "rt_auto": m_rt["rgb_b"] if m_rt else None,
            "v2": m_v2["rgb_b"],
        },
        "runtime": {
            "build_ms": round(float(cm.get("build_ms") or 0.0), 1),
            "primary_shader": cm.get("primary_shader", ""),
            "lighting_renderer": cm.get("lighting_renderer", ""),
            "realtime_shader_loaded": bool(cm.get("realtime_shader_loaded", False)),
            "resolved_shader_bundle": cm.get("resolved_shader_bundle", ""),
            "local_lights_uploaded": int(cm.get("local_lights_uploaded") or 0),
            "lighting_exposure": round(float(cm.get("lighting_exposure") or 1.0), 4),
            "active_directional_lights": int(cm.get("active_directional_lights") or 0),
            "native_highlights_attached": int(cm.get("native_highlights_attached") or 0),
            "total_vertices": int(cm.get("total_vertices") or 0),
            "errors": cm.get("errors") or [],
        },
        "lighting_summary": (
            {
                "mood": (THEME_LIGHTING_ADAPTERS.get(tag) or {}).get("mood", ""),
                "exposure": lighting_cfg.get("exposure"),
                "ambient_sky": (lighting_cfg.get("ambient") or {}).get("sky"),
                "area_scale": lighting_cfg.get("area_scale"),
                "point_scale": lighting_cfg.get("point_scale"),
                "dir_scale": lighting_cfg.get("dir_scale"),
                "spec_scale": lighting_cfg.get("spec_scale"),
                "tonemap_knee": lighting_cfg.get("tonemap_knee"),
                "sun_color": (lighting_cfg.get("sun") or {}).get("color"),
                "sun_intensity": (lighting_cfg.get("sun") or {}).get("intensity"),
                "counts": {"area": n_area, "point": n_point, "spot": n_spot},
            }
            if not is_legacy
            else {"renderer": "scene_native"}
        ),
    }

    with print_lock:
        if is_legacy:
            print(
                f"  [{slot}] {spec['code']:5s} [LEGACY] DONE: renderer={rec['runtime']['lighting_renderer']} "
                f"MAE={rec['mae']['v2']:.2f} (prev={rec['mae']['legacy']:.2f}, d={rec['mae']['delta_vs_legacy']:+.2f}) "
                f"RGB={rec['rgb']['vanilla']}->{rec['rgb']['v2']} errs={rec['runtime']['errors']}",
                flush=True,
            )
        else:
            print(
                f"  [{slot}] {spec['code']:5s} [V2 PBR] DONE: exp={rec['runtime']['lighting_exposure']} "
                f"lights={rec['runtime']['local_lights_uploaded']}({n_area}A/{n_point}P/{n_spot}S) "
                f"MAE={rec['mae']['legacy']:.2f}(leg) / {rec['mae']['rt_auto']:.2f}(rt) -> {rec['mae']['v2']:.2f}(v2) "
                f"[dLeg={rec['mae']['delta_vs_legacy']:+.2f}, dRT={rec['mae']['delta_vs_rt_auto']:+.2f}] "
                f"RGB={rec['rgb']['vanilla']}->{rec['rgb']['v2']} errs={rec['runtime']['errors']}",
                flush=True,
            )
    return rec


def _badge_class(delta: float) -> str:
    if delta <= -1.0:
        return "good"
    if delta >= 1.5:
        return "warn"
    return "tie"


def _fmt_delta(delta: float | None) -> str:
    if delta is None:
        return "—"
    return f"{delta:+.2f}"


def _render_html(summary: dict[str, Any]) -> str:
    maps_v2 = [m for m in summary["maps"] if not m.get("legacy_regression")]
    legacy_maps = [m for m in summary["maps"] if m.get("legacy_regression")]
    agg = summary["aggregate"]

    table_rows: list[str] = []
    for m in summary["maps"]:
        is_leg = bool(m.get("legacy_regression"))
        mae = m["mae"]
        rt = m["runtime"]
        d_leg = mae["delta_vs_legacy"]
        d_rt = mae["delta_vs_rt_auto"]
        cls_leg = _badge_class(d_leg)
        cls_rt = _badge_class(d_rt) if d_rt is not None else "tie"
        rt_cell = f"{mae['rt_auto']:.2f}" if mae["rt_auto"] is not None else "—"
        drt_cell = f'<span class="pill {cls_rt}">{_fmt_delta(d_rt)}</span>' if d_rt is not None else "—"
        mode_tag = (
            '<span class="pill neutral">scene_native</span>'
            if is_leg
            else '<span class="pill pbr">realtime_pbr</span>'
        )
        lights_cell = str(rt["local_lights_uploaded"]) if not is_leg else "—"
        exp_cell = f"{rt['lighting_exposure']:.2f}"
        table_rows.append(
            f"""<tr>
              <td><a href="#card-{html.escape(m['tag'])}"><b>{html.escape(m['code'])}</b></a></td>
              <td>{html.escape(m['name'])}</td>
              <td>{mode_tag}</td>
              <td class="num">{mae['legacy']:.2f}</td>
              <td class="num">{rt_cell}</td>
              <td class="num"><b>{mae['v2']:.2f}</b></td>
              <td class="num"><span class="pill {cls_leg}">{_fmt_delta(d_leg)}</span></td>
              <td class="num">{drt_cell}</td>
              <td class="num">{exp_cell}</td>
              <td class="num">{lights_cell}</td>
              <td class="num">{len(rt['errors'])}</td>
            </tr>"""
        )

    cards_html: list[str] = []
    for m in maps_v2:
        tag = html.escape(m["tag"])
        mae = m["mae"]
        rgb = m["rgb"]
        rt = m["runtime"]
        ls = m["lighting_summary"]
        cnt = ls.get("counts") or {}
        d_leg = mae["delta_vs_legacy"]
        d_rt = mae["delta_vs_rt_auto"]
        cfg_href = html.escape(m["config_path"] or "")
        bundle_short = html.escape(
            Path(rt["resolved_shader_bundle"]).name if rt["resolved_shader_bundle"] else "auto"
        )

        cards_html.append(
            f"""<section class="card" id="card-{tag}">
  <div class="card-head">
    <div>
      <h2>{html.escape(m['code'])} · {html.escape(m['name'])} <span class="desc">— {html.escape(m['desc'])}</span></h2>
    </div>
    <div class="badges">
      <span class="badge {_badge_class(d_leg)}">vs Legacy: {mae['legacy']:.2f} → {mae['v2']:.2f} ({_fmt_delta(d_leg)})</span>
      <span class="badge {_badge_class(d_rt)}">vs rt_auto: {mae['rt_auto']:.2f} → {mae['v2']:.2f} ({_fmt_delta(d_rt)})</span>
      <span class="badge good">Errors: {len(rt['errors'])}</span>
    </div>
  </div>
  <p class="meta">
    Renderer: <b>{html.escape(rt['lighting_renderer'])}</b> (shader auto-discovered: <code>{bundle_short}</code>) ｜
    Exposure: <b>{rt['lighting_exposure']:.2f}</b> ｜
    Local Lights: <b>{rt['local_lights_uploaded']}</b> ({cnt.get('area', 0)}A / {cnt.get('point', 0)}P / {cnt.get('spot', 0)}S) ｜
    Scales: area=<b>{ls.get('area_scale')}</b>, pt=<b>{ls.get('point_scale')}</b>, dir=<b>{ls.get('dir_scale')}</b>, spec=<b>{ls.get('spec_scale')}</b>, knee=<b>{ls.get('tonemap_knee')}</b> ｜
    Ambient Sky: <b>{ls.get('ambient_sky')}</b> ｜
    Build: <b>{rt['build_ms']}ms</b> ｜
    RGB (Van → v2): <b>{rgb['vanilla']}</b> → <b>{rgb['v2']}</b> (Old RT: {rgb['rt_auto']}) ｜
    <a href="{cfg_href}">v2 JSON</a>
  </p>
  <div class="grid4">
    <figure>
      <figcaption>1. Vanilla (Official Baked)</figcaption>
      <img src="{html.escape(m['images']['vanilla'])}" loading="lazy" alt="{tag} vanilla">
    </figure>
    <figure>
      <figcaption>2. Legacy scene_native (MAE {mae['legacy']:.2f})</figcaption>
      <img src="{html.escape(m['images']['legacy'])}" loading="lazy" alt="{tag} legacy">
    </figure>
    <figure>
      <figcaption>3. Old Prototype rt_auto (MAE {mae['rt_auto']:.2f})</figcaption>
      <img src="{html.escape(m['images']['rt_auto'])}" loading="lazy" alt="{tag} rt_auto">
    </figure>
    <figure class="hi">
      <figcaption>4. New 4-Layer v2 (MAE {mae['v2']:.2f}, {_fmt_delta(d_leg)})</figcaption>
      <img src="{html.escape(m['images']['v2'])}" loading="lazy" alt="{tag} v2">
    </figure>
  </div>
</section>"""
        )

    legacy_html: list[str] = []
    for m in legacy_maps:
        tag = html.escape(m["tag"])
        mae = m["mae"]
        rgb = m["rgb"]
        rt = m["runtime"]
        legacy_html.append(
            f"""<section class="card legacy-card" id="card-{tag}">
  <div class="card-head">
    <div>
      <h2>{html.escape(m['code'])} · {html.escape(m['name'])} <span class="desc">— {html.escape(m['desc'])}</span></h2>
    </div>
    <div class="badges">
      <span class="badge neutral">Renderer: {html.escape(rt['lighting_renderer'])}</span>
      <span class="badge good">MAE {mae['v2']:.2f} (prev {mae['legacy']:.2f}, {_fmt_delta(mae['delta_vs_legacy'])})</span>
      <span class="badge good">Errors: {len(rt['errors'])}</span>
    </div>
  </div>
  <p class="meta">
    Loaded <b>UNMODIFIED</b> from <code>state/scene_packs/ur8/map_config.json</code> ｜
    Renderer: <b>{html.escape(rt['lighting_renderer'])}</b> ｜
    Realtime Shader Loaded: <b>{rt['realtime_shader_loaded']}</b> ｜
    Native Highlights Attached: <b>{rt['native_highlights_attached']}</b> ｜
    Build: <b>{rt['build_ms']}ms</b> ｜
    RGB (Van → Live): <b>{rgb['vanilla']}</b> → <b>{rgb['v2']}</b>
  </p>
  <div class="grid3">
    <figure>
      <figcaption>1. Vanilla UR-8 (Historical Native)</figcaption>
      <img src="{html.escape(m['images']['vanilla'])}" loading="lazy" alt="{tag} vanilla">
    </figure>
    <figure>
      <figcaption>2. Baseline Gallery scene_native (MAE {mae['legacy']:.2f})</figcaption>
      <img src="{html.escape(m['images']['legacy'])}" loading="lazy" alt="{tag} baseline">
    </figure>
    <figure class="hi">
      <figcaption>3. Live Regression scene_native (MAE {mae['v2']:.2f})</figcaption>
      <img src="{html.escape(m['images']['v2'])}" loading="lazy" alt="{tag} live">
    </figure>
  </div>
</section>"""
        )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Custom Map v2 · 4-Layer Architecture Live Rebuild Verification (10+1 Maps)</title>
<style>
  :root {{
    --bg: #0d1117;
    --surface: #161b22;
    --surface-2: #1c222b;
    --border: #30363d;
    --text: #e6edf3;
    --muted: #8b949e;
    --accent: #58a6ff;
    --green: #3fb950;
    --amber: #d29922;
    --red: #f85149;
    --purple: #a371f7;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 20px 24px 40px;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Noto Sans CJK SC", sans-serif;
    line-height: 1.5;
  }}
  a {{ color: var(--accent); text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  /* Non-sticky header so the full viewport stays scrollable */
  header {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 18px 22px;
    margin-bottom: 18px;
  }}
  header h1 {{ margin: 0 0 6px; font-size: 22px; }}
  header p {{ margin: 0; color: var(--muted); font-size: 14px; }}
  .kpi-row {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 12px;
    margin-top: 14px;
  }}
  .kpi {{
    background: var(--surface-2);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px 14px;
  }}
  .kpi .label {{ font-size: 12px; color: var(--muted); }}
  .kpi .val {{ font-size: 20px; font-weight: 700; margin-top: 2px; }}
  .kpi .sub {{ font-size: 12px; color: var(--muted); }}
  .table-wrap {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 14px 16px;
    margin-bottom: 22px;
    overflow-x: auto;
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ padding: 8px 10px; border-bottom: 1px solid #262c36; text-align: left; white-space: nowrap; }}
  th {{ color: var(--muted); font-weight: 600; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  tr:last-child td {{ border-bottom: none; }}
  .pill, .badge {{
    display: inline-block;
    padding: 2px 9px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
  }}
  .pill.good, .badge.good {{ background: #163822; color: var(--green); border: 1px solid #2ea043; }}
  .pill.tie, .badge.tie {{ background: #2b2615; color: var(--amber); border: 1px solid #9e6a03; }}
  .pill.warn, .badge.warn {{ background: #3b1b1e; color: var(--red); border: 1px solid #da3633; }}
  .pill.pbr {{ background: #192b47; color: var(--accent); border: 1px solid #1f6feb; }}
  .pill.neutral, .badge.neutral {{ background: #25203a; color: var(--purple); border: 1px solid #6e40c9; }}
  .card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 16px;
    margin-bottom: 22px;
  }}
  .legacy-card {{ border-color: #6e40c9; }}
  .card-head {{
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 12px;
    flex-wrap: wrap;
    margin-bottom: 6px;
  }}
  .card h2 {{ margin: 0; font-size: 17px; }}
  .desc {{ font-weight: 400; color: var(--muted); font-size: 13.5px; }}
  .badges {{ display: flex; gap: 6px; flex-wrap: wrap; }}
  .meta {{ margin: 0 0 12px; font-size: 12.5px; color: #9da7b3; line-height: 1.6; }}
  .meta b {{ color: #e6edf3; }}
  .meta code {{ background: #0d1117; padding: 1px 5px; border-radius: 4px; color: #79c0ff; }}
  .grid4 {{
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 10px;
  }}
  .grid3 {{
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 10px;
  }}
  @media (max-width: 1200px) {{
    .grid4 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .grid3 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  }}
  @media (max-width: 720px) {{
    .grid4, .grid3 {{ grid-template-columns: repeat(1, minmax(0, 1fr)); }}
  }}
  figure {{
    margin: 0;
    background: #0d1117;
    border: 1px solid #262c36;
    border-radius: 8px;
    overflow: hidden;
  }}
  figure.hi {{ border-color: #388bfd; }}
  figcaption {{
    padding: 6px 9px;
    font-size: 12px;
    color: #c9d1d9;
    border-bottom: 1px solid #262c36;
  }}
  figure.hi figcaption {{ color: #79c0ff; font-weight: 600; }}
  img {{ width: 100%; display: block; cursor: zoom-in; }}
  .lightbox {{
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(0,0,0,0.88);
    z-index: 9999;
    align-items: center;
    justify-content: center;
    padding: 20px;
  }}
  .lightbox.open {{ display: flex; }}
  .lightbox img {{ max-width: 95vw; max-height: 92vh; width: auto; border-radius: 8px; border: 1px solid var(--border); cursor: zoom-out; }}
</style>
</head>
<body>
<header>
  <h1>Arknights Custom Map v2 · 4-Layer Live Rebuild Verification (10 Benchmark Maps + 1 Legacy Regression)</h1>
  <p>
    Generated {html.escape(summary['generated_at'])} · All 10 v2 maps rebuilt strictly via
    <code>CustomMapBuilder.from_theme_pack(..., stage_id=...)</code> with empty <code>shader_bundle=""</code>
    (proving C++ auto-discovery of <code>ark_scene_realtime_lights.ab</code>). Exact full-frame MAE vs official Vanilla PNGs.
  </p>
  <div class="kpi-row">
    <div class="kpi">
      <div class="label">10-Map Mean MAE (Legacy → v2)</div>
      <div class="val">{agg['mean_legacy_mae']:.2f} → {agg['mean_v2_mae']:.2f}</div>
      <div class="sub">Delta vs Legacy: {_fmt_delta(agg['mean_delta_vs_legacy'])} ({agg['wins_vs_legacy']}/10 better)</div>
    </div>
    <div class="kpi">
      <div class="label">10-Map Mean MAE (rt_auto → v2)</div>
      <div class="val">{agg['mean_rt_auto_mae']:.2f} → {agg['mean_v2_mae']:.2f}</div>
      <div class="sub">Delta vs Prototype: {_fmt_delta(agg['mean_delta_vs_rt_auto'])} ({agg['wins_vs_rt_auto']}/10 better)</div>
    </div>
    <div class="kpi">
      <div class="label">C++ Auto-Discovery &amp; Errors</div>
      <div class="val">{agg['v2_shader_loaded']}/10 PBR · {agg['total_errors']} Errors</div>
      <div class="sub">UR-8 Legacy: {agg['ur8_renderer']} · 0 Warnings</div>
    </div>
  </div>
</header>

<div class="table-wrap">
  <table>
    <thead>
      <tr>
        <th>Map</th>
        <th>Theme</th>
        <th>Renderer</th>
        <th class="num">Legacy MAE</th>
        <th class="num">Old rt_auto MAE</th>
        <th class="num">New v2 MAE</th>
        <th class="num">Δ vs Legacy</th>
        <th class="num">Δ vs rt_auto</th>
        <th class="num">Exposure</th>
        <th class="num">Local Lights</th>
        <th class="num">Errors</th>
      </tr>
    </thead>
    <tbody>
      {''.join(table_rows)}
    </tbody>
  </table>
</div>

{''.join(cards_html)}
{''.join(legacy_html)}

<div class="lightbox" id="lb" onclick="this.classList.remove('open')"><img id="lb-img" src="" alt="zoom"></div>
<script>
document.querySelectorAll('figure img').forEach(img => {{
  img.addEventListener('click', () => {{
    document.getElementById('lb-img').src = img.src;
    document.getElementById('lb').classList.add('open');
  }});
}});
document.addEventListener('keydown', e => {{
  if (e.key === 'Escape') document.getElementById('lb').classList.remove('open');
}});
</script>
</body>
</html>
"""


def _build_summary(results_by_tag: dict[str, dict[str, Any]]) -> dict[str, Any]:
    ordered = [results_by_tag[s["tag"]] for s in ALL_SPECS if s["tag"] in results_by_tag]
    v2_maps = [m for m in ordered if not m.get("legacy_regression")]
    ur8 = next((m for m in ordered if m["tag"] == "ur8"), None)

    n = max(1, len(v2_maps))
    mean_leg = round(sum(m["mae"]["legacy"] for m in v2_maps) / n, 2)
    mean_rt = round(sum(m["mae"]["rt_auto"] for m in v2_maps if m["mae"]["rt_auto"] is not None) / n, 2)
    mean_v2 = round(sum(m["mae"]["v2"] for m in v2_maps) / n, 2)
    wins_leg = sum(1 for m in v2_maps if m["mae"]["v2"] < m["mae"]["legacy"])
    wins_rt = sum(
        1 for m in v2_maps
        if m["mae"]["rt_auto"] is not None and m["mae"]["v2"] < m["mae"]["rt_auto"]
    )
    total_errors = sum(len(m["runtime"]["errors"]) for m in ordered)
    v2_shader_loaded = sum(1 for m in v2_maps if m["runtime"]["realtime_shader_loaded"])

    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "metric": "exact_full_frame_mae_rgb",
        "aggregate": {
            "v2_maps_count": len(v2_maps),
            "total_maps": len(ordered),
            "mean_legacy_mae": mean_leg,
            "mean_rt_auto_mae": mean_rt,
            "mean_v2_mae": mean_v2,
            "mean_delta_vs_legacy": round(mean_v2 - mean_leg, 2),
            "mean_delta_vs_rt_auto": round(mean_v2 - mean_rt, 2),
            "wins_vs_legacy": wins_leg,
            "wins_vs_rt_auto": wins_rt,
            "v2_shader_loaded": v2_shader_loaded,
            "total_errors": total_errors,
            "ur8_renderer": (ur8["runtime"]["lighting_renderer"] if ur8 else "not_run"),
        },
        "maps": ordered,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Live 4-layer custom_map v2 verification (10+1 maps)")
    parser.add_argument(
        "--only",
        nargs="*",
        default=None,
        help="Optional subset of tags to re-run (e.g. --only ga2 wd8)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=2,
        help="Max parallel warm ArkStudioPlayer workers (capped at 2)",
    )
    args = parser.parse_args()

    t0 = time.monotonic()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    CONFIGS_DIR.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    TMP_QA_DIR.mkdir(parents=True, exist_ok=True)

    wanted = {t.strip().lower() for t in args.only} if args.only else None
    selected = [s for s in ALL_SPECS if (wanted is None or s["tag"] in wanted)]
    if not selected:
        raise SystemExit(f"No matching maps for --only {args.only}")

    results_path = OUT_DIR / "results.json"
    results_by_tag: dict[str, dict[str, Any]] = {}
    if results_path.exists():
        try:
            prev = json.loads(results_path.read_text(encoding="utf-8"))
            for item in prev.get("maps") or []:
                results_by_tag[item["tag"]] = item
        except Exception:
            pass

    n_workers = max(1, min(2, int(args.workers), len(selected)))
    slot_pool: queue.Queue[str] = queue.Queue()
    for wi in range(n_workers):
        slot_pool.put(f"v2_qa_w{wi}")
    print_lock = threading.Lock()

    def _run_spec(spec: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        slot = slot_pool.get()
        try:
            rec = _verify_one(spec, slot, print_lock)
            return spec["tag"], rec
        finally:
            slot_pool.put(slot)

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as ex:
            futures = [ex.submit(_run_spec, spec) for spec in selected]
            for fut in concurrent.futures.as_completed(futures):
                tag, rec = fut.result()
                results_by_tag[tag] = rec
    finally:
        try:
            stop_warm_players()
        finally:
            if TMP_QA_DIR.exists():
                shutil.rmtree(TMP_QA_DIR, ignore_errors=True)

    summary = _build_summary(results_by_tag)
    results_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    html_path = OUT_DIR / "index.html"
    html_path.write_text(_render_html(summary), encoding="utf-8")

    agg = summary["aggregate"]
    print(
        f"\nFINISHED {len(selected)}/{len(ALL_SPECS)} maps in {time.monotonic() - t0:.1f}s | "
        f"10-map mean MAE: Legacy {agg['mean_legacy_mae']:.2f} / rt_auto {agg['mean_rt_auto_mae']:.2f} -> "
        f"v2 {agg['mean_v2_mae']:.2f} (dLeg={agg['mean_delta_vs_legacy']:+.2f}, dRT={agg['mean_delta_vs_rt_auto']:+.2f}) | "
        f"errors={agg['total_errors']} pbr_loaded={agg['v2_shader_loaded']}/10",
        flush=True,
    )
    print(f"Results JSON: {results_path}", flush=True)
    print(f"Gallery HTML: {html_path}", flush=True)


if __name__ == "__main__":
    main()
