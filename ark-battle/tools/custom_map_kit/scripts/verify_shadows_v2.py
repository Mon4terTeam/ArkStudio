#!/usr/bin/env python3
"""Live A/B verification for Tier 1 (PCF Soft Shadows + Shadow Ambient Tint + Caster Upgrade)
& Tier 2 (128x128 GPU Heightfield Contact/Macro AO + 5-Step Local-Light Wall Occlusion Raymarch),
plus unified 18+1 map gallery builder for `custom_map_v2/`.
"""
from __future__ import annotations

import concurrent.futures
import copy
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
sys.path.insert(0, str(REPO_ROOT / "ark-battle/src"))
sys.path.insert(0, str(REPO_ROOT / "ark-battle/tools"))

from arkbattle import BattleSession  # noqa: E402
from arkbattle.session import stop_warm_players  # noqa: E402
from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from theme_adapters.theme_lighting_presets import THEME_LIGHTING_ADAPTERS  # noqa: E402

PREVIEW_ROOT = REPO_ROOT / "ark-battle/exports/video_preview/custom_map_preview"
OUT_DIR = PREVIEW_ROOT / "custom_map_v2"
IMG_DIR = OUT_DIR / "images"
CFG_DIR = OUT_DIR / "configs"
PACKS_ROOT = REPO_ROOT / "ark-battle/state/scene_packs"
TMP_QA_DIR = REPO_ROOT / "ark-battle/state/tmp_qa"

OPS = [
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 2},
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 2},
]

SHADOW_AB_TAGS = ["ga2", "wd8", "lt6", "dv8", "ic6", "he8", "bp7", "pv7"]

ALL_V2_TAGS = [
    "ga2", "wd8", "iw4", "at7", "pv7", "tl9", "bp7", "cw8", "bb8", "at8",
    "dv8", "ds8", "ic6", "he8", "m15_15", "sl6", "bi1", "lt6",
]


def _img_rgb(p: Path) -> np.ndarray:
    return np.asarray(Image.open(p).convert("RGB"), dtype=np.float32)


def _mae(a: Path, b: Path) -> float:
    return round(float(np.abs(_img_rgb(a) - _img_rgb(b)).mean()), 2)


def _rgb_mean(p: Path) -> list[float]:
    return [round(float(x), 1) for x in _img_rgb(p).mean(axis=(0, 1))]


def _settle_and_snap(
    sess: BattleSession,
    out_path: Path,
    pre_path: Path,
    frames: int = 10,
    min_diff_mae: float = 1.8,
) -> None:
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


def run_shadow_ab(tags: list[str]) -> list[dict[str, Any]]:
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    CFG_DIR.mkdir(parents=True, exist_ok=True)
    TMP_QA_DIR.mkdir(parents=True, exist_ok=True)

    gm = json.loads((PREVIEW_ROOT / "gallery_manifest.json").read_text(encoding="utf-8"))
    by_tag = {s["tag"]: s for s in gm["stages"]}

    # Load previous pre-shadow results for baseline comparison
    prev_res: dict[str, dict[str, Any]] = {}
    main_res_path = OUT_DIR / "results.json"
    if main_res_path.is_file():
        for m in json.loads(main_res_path.read_text(encoding="utf-8")).get("maps", []):
            prev_res[m["tag"]] = m
    for rp in OUT_DIR.glob("results_*.json"):
        m = json.loads(rp.read_text(encoding="utf-8"))
        prev_res[m["tag"]] = m

    slot_pool: queue.Queue[str] = queue.Queue()
    for i in range(2):
        slot_pool.put(f"sh_w{i}")
    print_lock = threading.Lock()

    def _capture_one(tag: str) -> dict[str, Any]:
        slot = slot_pool.get()
        try:
            st = by_tag[tag]
            stage_id = st["stage_id"]
            base_cfg_path = PACKS_ROOT / tag / "map_config.json"

            # Preserve pre-shadow v2 capture for direct A/B side-by-side comparison!
            v2_pre_path = IMG_DIR / f"{tag}_v2_preshadow.png"
            v2_cur_path = IMG_DIR / f"{tag}_v2.png"
            if not v2_pre_path.is_file() and v2_cur_path.is_file():
                shutil.copy2(v2_cur_path, v2_pre_path)

            van_path = IMG_DIR / f"{tag}_vanilla.png"
            leg_path = IMG_DIR / f"{tag}_legacy.png"
            if not van_path.is_file():
                shutil.copy2(PREVIEW_ROOT / f"{tag}_1_vanilla.png", van_path)
            if not leg_path.is_file():
                shutil.copy2(PREVIEW_ROOT / f"{tag}_2_repro.png", leg_path)

            builder = CustomMapBuilder.from_theme_pack(
                base_cfg_path, tag, stage_id=stage_id
            )
            warns = builder.validate()
            assert warns == [], f"{tag} validate warnings: {warns}"
            cfg = builder.to_config()
            cfg_out = CFG_DIR / f"{tag}_v2_shadows.json"
            builder.save(cfg_out)

            # Check whether v2_pre_path is missing or corrupted; if so, capture a fresh pre-shadow v2 too!
            need_pre_capture = True
            if v2_pre_path.is_file():
                try:
                    Image.open(v2_pre_path).load()
                    need_pre_capture = False
                except Exception:
                    v2_pre_path.unlink(missing_ok=True)

            sh_path = IMG_DIR / f"{tag}_v2_shadows.png"
            pre_snap = TMP_QA_DIR / f"{tag}_pre_shadow_ab.png"
            with BattleSession.start(
                stage=stage_id,
                operators=OPS,
                headless=False,
                warm=True,
                worker_slot=slot,
                display="auto",
                trace=False,
            ) as sess:
                sess.step(frames=20, mode="realtime")
                time.sleep(0.28)
                sess.screenshot(pre_snap)

                if need_pre_capture:
                    b_pre = CustomMapBuilder.from_theme_pack(base_cfg_path, tag, stage_id=stage_id)
                    cfg_pre = b_pre.to_config()
                    b_pre.save(CFG_DIR / f"{tag}_v2.json")
                    sess.client.request({"cmd": "custom_map_rebuild", "config": cfg_pre})
                    _settle_and_snap(sess, v2_pre_path, pre_snap, frames=10)
                    shutil.copy2(v2_pre_path, v2_cur_path)

                resp = sess.client.request({"cmd": "custom_map_rebuild", "config": cfg})
                cm = resp["custom_map"]
                _settle_and_snap(sess, sh_path, pre_snap, frames=10)

            mae_leg = _mae(van_path, leg_path)
            mae_pre = None
            rgb_pre = None
            if v2_pre_path.is_file():
                try:
                    mae_pre = _mae(van_path, v2_pre_path)
                    rgb_pre = _rgb_mean(v2_pre_path)
                except Exception:
                    mae_pre = None
                    rgb_pre = None
            mae_sh = _mae(van_path, sh_path)
            rgb_van = _rgb_mean(van_path)
            rgb_sh = _rgb_mean(sh_path)

            rec = {
                "tag": tag,
                "code": st["code"],
                "stage_id": stage_id,
                "name": st["name"],
                "mae_legacy": mae_leg,
                "mae_preshadow": mae_pre,
                "mae_shadows": mae_sh,
                "delta_vs_legacy": round(mae_sh - mae_leg, 2),
                "delta_vs_preshadow": round(mae_sh - mae_pre, 2) if mae_pre is not None else None,
                "rgb_vanilla": rgb_van,
                "rgb_preshadow": rgb_pre,
                "rgb_shadows": rgb_sh,
                "runtime": {
                    "build_ms": round(float(cm.get("build_ms", 0.0)), 1),
                    "primary_shader": cm.get("primary_shader", ""),
                    "lighting_renderer": cm.get("lighting_renderer", ""),
                    "realtime_shader_loaded": bool(cm.get("realtime_shader_loaded", False)),
                    "local_lights_uploaded": int(cm.get("local_lights_uploaded", 0)),
                    "lighting_exposure": round(float(cm.get("lighting_exposure", 1.0)), 3),
                    "heightfield_uploaded": bool(cm.get("heightfield_uploaded", False)),
                    "shadow_casters_upgraded": int(cm.get("shadow_casters_upgraded", 0)),
                    "qs_shadows": int(cm.get("qs_shadows", -1)),
                    "qs_shadow_res": int(cm.get("qs_shadow_res", -1)),
                    "qs_shadow_casc": int(cm.get("qs_shadow_casc", -1)),
                    "qs_shadow_dist": round(float(cm.get("qs_shadow_dist", -1.0)), 1),
                    "cam_depth_mode": int(cm.get("cam_depth_mode", -1)),
                    "hidden_baked_renderers": int(cm.get("hidden_baked_renderers", 0)),
                    "preserved_bg_renderers": int(cm.get("preserved_bg_renderers", 0)),
                    "active_directional_lights": int(cm.get("active_directional_lights", 0)),
                    "errors": cm.get("errors", []),
                },
            }
            with print_lock:
                dp = f"{rec['delta_vs_preshadow']:+.2f}" if rec["delta_vs_preshadow"] is not None else "n/a"
                print(
                    f"[{slot}] {st['code']:5s} ({tag:6s}): leg={mae_leg:5.2f} pre={mae_pre} -> sh={mae_sh:5.2f} "
                    f"(Δleg={rec['delta_vs_legacy']:+.2f}, Δpre={dp}) "
                    f"hm={rec['runtime']['heightfield_uploaded']} qs=({rec['runtime']['qs_shadows']}/{rec['runtime']['qs_shadow_res']}/{rec['runtime']['qs_shadow_casc']}c/{rec['runtime']['qs_shadow_dist']}u) dtm={rec['runtime']['cam_depth_mode']} "
                    f"casters+={rec['runtime']['shadow_casters_upgraded']} "
                    f"RGB={rgb_van}->{rgb_sh} errs={rec['runtime']['errors']}",
                    flush=True,
                )
            return rec
        finally:
            slot_pool.put(slot)

    results: list[dict[str, Any]] = []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            results = list(ex.map(_capture_one, tags))
    finally:
        stop_warm_players()

    # Merge into existing shadows_ab_results.json when running a subset of tags
    merged_by_tag: dict[str, dict[str, Any]] = {}
    ab_json = OUT_DIR / "shadows_ab_results.json"
    if ab_json.is_file():
        for m in json.loads(ab_json.read_text(encoding="utf-8")).get("maps", []):
            merged_by_tag[m["tag"]] = m
    for r in results:
        merged_by_tag[r["tag"]] = r
    ordered = [merged_by_tag[t] for t in SHADOW_AB_TAGS if t in merged_by_tag]
    for t, r in merged_by_tag.items():
        if t not in SHADOW_AB_TAGS:
            ordered.append(r)

    ab_json.write_text(
        json.dumps(
            {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "maps": ordered},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    write_shadows_ab_html(ordered)
    return ordered


def write_shadows_ab_html(results: list[dict[str, Any]]) -> None:
    mean_leg = round(sum(r["mae_legacy"] for r in results) / len(results), 2)
    pre_vals = [r["mae_preshadow"] for r in results if r["mae_preshadow"] is not None]
    mean_pre = round(sum(pre_vals) / len(pre_vals), 2) if pre_vals else 0.0
    mean_sh = round(sum(r["mae_shadows"] for r in results) / len(results), 2)

    cards = []
    for r in results:
        tag = r["tag"]
        rt = r["runtime"]
        dp = r["delta_vs_preshadow"]
        dp_str = f"{dp:+.2f}" if dp is not None else "—"
        dp_cls = "good" if (dp is not None and dp <= 0) else "warn"
        dl_cls = "good" if r["delta_vs_legacy"] <= 0 else "warn"
        cards.append(f"""
        <section class="card">
          <div class="card-head">
            <div>
              <h2>{html.escape(r['code'])} · {html.escape(r['name'])}</h2>
              <div class="meta">
                <code>{html.escape(r['stage_id'])}</code> ·
                Shader: <code>{html.escape(rt['primary_shader'])}</code> ·
                Exposure: <b>{rt['lighting_exposure']}</b> ·
                Local Lights: <b>{rt['local_lights_uploaded']}</b> ·
                Heightfield AO: <b>{'ON' if rt['heightfield_uploaded'] else 'OFF'}</b> ·
                Casters Upgraded: <b>+{rt['shadow_casters_upgraded']}</b> ·
                Errors: <b>{len(rt['errors'])}</b>
              </div>
            </div>
            <div class="badges">
              <span class="badge {dl_cls}">Δ vs Legacy: {r['delta_vs_legacy']:+.2f}</span>
              <span class="badge {dp_cls}">Δ vs Pre-Shadow v2: {dp_str}</span>
            </div>
          </div>
          <div class="grid4">
            <figure>
              <img src="images/{tag}_vanilla.png" loading="lazy" />
              <figcaption>1. 官方原版 Vanilla · RGB {r['rgb_vanilla']}</figcaption>
            </figure>
            <figure>
              <img src="images/{tag}_legacy.png" loading="lazy" />
              <figcaption>2. 旧版 scene_native · MAE <b>{r['mae_legacy']}</b></figcaption>
            </figure>
            <figure>
              <img src="images/{tag}_v2_preshadow.png" loading="lazy" />
              <figcaption>3. 重构 v2（原版阴影）· MAE <b>{r['mae_preshadow']}</b></figcaption>
            </figure>
            <figure>
              <img src="images/{tag}_v2_shadows.png" loading="lazy" />
              <figcaption>4. 重构 v2 + Tier 1&amp;2 实时阴影/高度场AO · MAE <b>{r['mae_shadows']}</b></figcaption>
            </figure>
          </div>
        </section>
        """)

    page = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>明日方舟自定义地图 v2 · Tier 1+2 实时阴影与高度场 AO 对比</title>
<style>
  body {{ margin: 0; font-family: system-ui, -apple-system, sans-serif; background: #0d1117; color: #e6edf3; }}
  header {{ padding: 20px 28px; border-bottom: 1px solid #30363d; background: #161b22; }}
  header h1 {{ margin: 0 0 8px 0; font-size: 22px; }}
  header p {{ margin: 4px 0; color: #8b949e; font-size: 14px; }}
  .nav {{ margin-top: 10px; display: flex; gap: 12px; }}
  .nav a {{ color: #58a6ff; text-decoration: none; font-weight: 600; }}
  main {{ padding: 20px 28px; display: flex; flex-direction: column; gap: 22px; }}
  .card {{ background: #161b22; border: 1px solid #30363d; border-radius: 10px; padding: 16px; }}
  .card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 12px; flex-wrap: wrap; }}
  .card-head h2 {{ margin: 0 0 4px 0; font-size: 17px; }}
  .meta {{ color: #8b949e; font-size: 13px; }}
  .badges {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .badge {{ padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; }}
  .badge.good {{ background: #1f6feb33; color: #79c0ff; border: 1px solid #388bfd66; }}
  .badge.warn {{ background: #9e6a0333; color: #e3b341; border: 1px solid #bb800966; }}
  .grid4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; }}
  figure {{ margin: 0; background: #0d1117; border: 1px solid #21262d; border-radius: 8px; overflow: hidden; }}
  img {{ width: 100%; display: block; cursor: zoom-in; }}
  figcaption {{ padding: 6px 8px; font-size: 12px; color: #c9d1d9; text-align: center; }}
  .lightbox {{ display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.88); z-index: 9999; align-items: center; justify-content: center; padding: 20px; }}
  .lightbox.open {{ display: flex; }}
  .lightbox img {{ max-width: 95vw; max-height: 92vh; width: auto; border-radius: 8px; border: 1px solid #30363d; cursor: zoom-out; }}
</style>
</head>
<body>
<header>
  <h1>Tier 1 + Tier 2 实时阴影与 GPU 高度场 AO A/B 对比（{len(results)} 张代表图）</h1>
  <p>
    Tier 1：4 级联 VeryHigh 实时方向光阴影 + 65u 视锥 + 外围建筑/ShadowsOnly 投射体保留 + 9-tap PCF 软阴影 + 阴影冷调环境压暗；
    Tier 2：纯 C++20 实时 128×128 GPU 高度场贴图（Contact AO 墙脚接触阴影 + Macro 建筑群 AO + 局部灯 5 步挡墙 Raymarch）。
  </p>
  <p>
    <b>{len(results)} 图均值 MAE</b>：旧版 scene_native <b>{mean_leg}</b> ｜ 重构 v2（原阴影）<b>{mean_pre}</b> ｜ <b>重构 v2 + Tier 1&amp;2 实时阴影 {mean_sh}</b>
    （Δ vs 旧版 <b>{mean_sh - mean_leg:+.2f}</b>，Δ vs 无新阴影 <b>{mean_sh - mean_pre:+.2f}</b>）
  </p>
  <div class="nav">
    <a href="index.html">← 返回 18+1 完整 v2 总览画廊</a>
  </div>
</header>
<main>
{''.join(cards)}
</main>
<div class="lightbox" id="lb" onclick="this.classList.remove('open')"><img id="lb-img" src="" alt="zoom" /></div>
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
    (OUT_DIR / "shadows_ab.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    tags = sys.argv[1:] if len(sys.argv) > 1 else SHADOW_AB_TAGS
    run_shadow_ab(tags)
