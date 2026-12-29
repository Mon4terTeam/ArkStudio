#!/usr/bin/env python3
"""Record an uncluttered, empty-arena 30fps zero-drop showcase focused exclusively on
Boss「司霆惊蛰」P2's Eased Sky Dive -> Overhead Anticipation Lift (+0.45 -> +1.25) ->
Rapid Meteor Slam (+1.25 -> 0.0) -> Native `Skill_1_Begin` Sword-Plunge「追责」+ 10% Barrier + Combo_3.

Outputs to `ark-battle/exports/video_preview/leizi2_slam_demo/`:
  - `leizi2_slam_demo.mp4`         (1.0x @ 30fps zero-drop full sequence)
  - `leizi2_slam_demo_slowmo.mp4`  (0.25x slow-motion focus on Dive -> Lift -> Slam -> Plunge)
  - `slam_sequence_strip.png`      (2-frame interval strip across the full Dive -> Lift -> Slam arc)
  - `index.html`                   (standalone player with 0.15x/0.25x/0.5x/1.0x + +/-1f step controls)
"""
from __future__ import annotations

import argparse
import html
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[3]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))
sys.path.insert(0, str(ARK_BATTLE_ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from arkbattle.session import BattleSession  # noqa: E402
from arkbattle.video import BattleVideoRecorder  # noqa: E402
from build_boss_leizi2_stage import (  # noqa: E402
    MANIFEST_OUT_PATH,
    build_boss_leizi2_manifest,
    compile_leizi2_stage_level_and_map,
)
from custom_map_kit.runtime_helpers import EMPTY_BATTLE_SCENE  # noqa: E402

OUT_DIR = ARK_BATTLE_ROOT / "exports" / "video_preview" / "leizi2_slam_demo"
TELEMETRY_PATH = OUT_DIR / "slam_demo_telemetry.json"


def _build_empty_east_arena() -> tuple[dict[str, Any], dict[str, Any]]:
    """Strip mobs, traps, pillars, blight water, and visual clutter from East Arena so
    ONLY wide-open bright mirror floor + Boss P2 + 1 quiet Defender (`char_2025_shu`) remain."""
    map_cfg, lvl_doc = compile_leizi2_stage_level_and_map(
        inject_boss_wave=False,
        initial_cost=99,
        max_life_point=30,
    )

    # 1. Open up East Arena (`rows 1..7, cols 18..28`) into clean flat walkable lowland tiles
    #    (keep start/end portals at borders, zero obstacles or highground walls in the middle!)
    map_2d = lvl_doc["mapData"]["map"]
    tiles = lvl_doc["mapData"]["tiles"]
    h = len(map_2d)
    w = len(map_2d[0])
    for r in range(1, h - 1):
        for c in range(18, w - 1):
            t = tiles[int(map_2d[r][c])]
            tk = str(t.get("tileKey") or "")
            if tk in ("tile_start", "tile_flystart", "tile_end"):
                continue
            t["tileKey"] = "tile_road"
            t["heightType"] = 0
            t["buildableType"] = 1  # MELEE walkable & buildable
            t["passableMask"] = 3   # ALL

    # 2. Remove ALL traps / sluices / pillars & extra water layers / props in East Arena
    pre = lvl_doc.get("predefines") or {}
    pre["tokenInsts"] = []
    map_cfg["props"] = [
        p for p in (map_cfg.get("props") or [])
        if float(((p.get("pos") or [0])[0] if isinstance(p.get("pos"), list) else p.get("col", 0))) < 15
    ]
    map_cfg["cell_overrides"] = [
        co for co in (map_cfg.get("cell_overrides") or [])
        if int(co.get("col", 0)) < 15
    ]
    # Remove Cropland red/green blight water layers so the floor stays crisp, bright, high-contrast!
    map_cfg["water_layers"] = []
    map_cfg["enable_water_system"] = False
    # Clean, high-contrast dim slate lighting so Boss golden silhouette, shadow & lightning pop sharply!
    map_cfg["lighting"] = {
        "exposure": 0.78,
        "dir_color": [0.72, 0.80, 0.95],
        "dir_intensity": 0.95,
        "ambient_scale": 0.65,
    }
    # Snap camera immediately onto East Arena (`x = +8.5`) at battle start — zero pan wait!
    map_cfg["director"] = [
        {
            "id": "snap_empty_east",
            "once": True,
            "on": {"event": "battle_start"},
            "do": [
                {
                    "delay": 0.0,
                    "action": "camera.move",
                    "offset": [8.5, -0.88, -1.72],
                    "duration": 0.0,
                    "tween": False,
                },
            ],
        }
    ]

    # 3. Single wave: ONLY 1x `enemy_boss_leizi2_p2` on `extraRoutes[2]` (`boss_fly_loop`), zero mobs!
    lvl_doc["branches"] = {}
    lvl_doc["waves"] = [
        {
            "preDelay": 0.0,
            "postDelay": 0.0,
            "maxTimeWaitingForNextWave": -1.0,
            "fragments": [
                {
                    "preDelay": 0.0,
                    "actions": [
                        {
                            "actionType": 0,
                            "managedByScheduler": True,
                            "key": "enemy_boss_leizi2_p2",
                            "count": 1,
                            "preDelay": 0.2,
                            "interval": 1.0,
                            "routeIndex": 2,
                            "useExtraRoute": True,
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
                    ],
                }
            ],
        }
    ]
    return map_cfg, lvl_doc


def _find_enemy(state: dict[str, Any], eid: str) -> dict[str, Any] | None:
    for e in state.get("enemies") or []:
        if e.get("id") == eid:
            return e
    return None


def _build_slowmo_and_strip(
    mp4_path: Path,
    slowmo_path: Path,
    strip_path: Path,
    dive_vid_frame: int,
    lift_vid_frame: int,
    slam_drop_vid_frame: int,
    zhuize_vid_frame: int,
    fourway_vid_frame: int,
    total_vid_frames: int,
) -> dict[str, Any]:
    """Generate 0.25x slow-motion MP4 of the Trail Dive -> Lift -> Slam+Thunder -> Post-Slam 4-Way window
    and a 16-frame contact strip across every single milestone."""
    # Slow-motion window: from 0.4s before Dive start to 1.4s after Post-Slam 4-Way burst
    start_f = max(0, dive_vid_frame - 12)
    end_f = min(total_vid_frames - 1, max(zhuize_vid_frame, fourway_vid_frame) + 42)
    start_sec = start_f / 30.0
    dur_sec = max(1.0, (end_f - start_f) / 30.0)

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-ss",
            f"{start_sec:.4f}",
            "-t",
            f"{dur_sec:.4f}",
            "-i",
            str(mp4_path),
            "-vf",
            "setpts=4.0*PTS",
            "-r",
            "30",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "18",
            "-movflags",
            "+faststart",
            str(slowmo_path),
        ],
        check=True,
    )

    apex_f = slam_drop_vid_frame if slam_drop_vid_frame >= 0 else max(lift_vid_frame + 6, zhuize_vid_frame - 5)
    fw_f = fourway_vid_frame if fourway_vid_frame >= 0 else zhuize_vid_frame + 6
    dive_span = max(12, lift_vid_frame - dive_vid_frame) if lift_vid_frame > dive_vid_frame else 18
    # 16 frames covering:
    #   Row 1: Dive Start -> Trail 25% -> Trail 50% -> Trail 75%
    #   Row 2: Lift Start -> Lift Mid -> Cast Start / Apex -> Slam Drop Start
    #   Row 3: Slam Mid -> Slam Impact + Thunderbolt + Barrier -> Slam+2f -> Slam+4f
    #   Row 4: Post-Slam 4-Way Start (ON_CAST_END) -> 4-Way+2f -> 4-Way+5f -> 4-Way+8f
    raw_indices = [
        dive_vid_frame,
        dive_vid_frame + round(dive_span * 0.25),
        dive_vid_frame + round(dive_span * 0.50),
        dive_vid_frame + round(dive_span * 0.75),
        lift_vid_frame,
        lift_vid_frame + 4,
        apex_f - 2,
        apex_f,
        apex_f + 2,
        zhuize_vid_frame,
        zhuize_vid_frame + 2,
        zhuize_vid_frame + 4,
        fw_f,
        fw_f + 2,
        fw_f + 5,
        fw_f + 8,
    ]
    indices = [max(0, min(total_vid_frames - 1, int(x))) for x in raw_indices]
    uniq: list[int] = []
    for idx in indices:
        if idx not in uniq:
            uniq.append(idx)
    while len(uniq) < 16:
        cand = min(total_vid_frames - 1, uniq[-1] + 2)
        if cand in uniq:
            break
        uniq.append(cand)

    tmp_dir = OUT_DIR / "_tmp_strip"
    tmp_dir.mkdir(exist_ok=True)
    tiles_im: list[Image.Image] = []
    try:
        for i, fidx in enumerate(uniq):
            fp = tmp_dir / f"s_{i:02d}.png"
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-ss",
                    f"{fidx / 30.0:.4f}",
                    "-i",
                    str(mp4_path),
                    "-frames:v",
                    "1",
                    str(fp),
                ],
                check=True,
            )
            im = Image.open(fp).convert("RGB")
            w2, h2 = int(im.width * 0.45), int(im.height * 0.45)
            im = im.resize((w2, h2), Image.Resampling.LANCZOS)
            dr = ImageDraw.Draw(im)
            tag = f"f={fidx} ({fidx / 30.0:.2f}s)"
            if fidx == dive_vid_frame:
                tag += " [DIVE START]"
            elif fidx == lift_vid_frame:
                tag += " [LIFT START]"
            elif fidx == apex_f:
                tag += " [APEX SLAM DROP]"
            elif fidx == zhuize_vid_frame:
                tag += " [SLAM+THUNDER+BARRIER]"
            elif fidx == fw_f:
                tag += " [POST-SLAM 4-WAY]"
            dr.rectangle([0, 0, 345, 24], fill=(0, 0, 0))
            dr.text((6, 5), tag, fill=(255, 240, 0))
            tiles_im.append(im)

        cols = 4
        rows = (len(tiles_im) + cols - 1) // cols
        cw, ch = tiles_im[0].size
        sheet = Image.new("RGB", (cw * cols, ch * rows), (10, 14, 22))
        for i, im in enumerate(tiles_im):
            sheet.paste(im, ((i % cols) * cw, (i // cols) * ch))
        sheet.save(strip_path)
    finally:
        for fp in tmp_dir.glob("*.png"):
            fp.unlink(missing_ok=True)
        tmp_dir.rmdir()

    return {
        "slowmo_start_frame": start_f,
        "slowmo_end_frame": end_f,
        "slowmo_bytes": slowmo_path.stat().st_size,
        "strip_frames": uniq,
        "strip_size": list(sheet.size),
    }


def _build_portal(tel: dict[str, Any]) -> Path:
    cb = int(time.time())
    vid = tel["video"]
    dive_sec = max(0.0, round(float(tel["dive_vid_frame"]) / 30.0 - 0.25, 2))
    lift_sec = max(0.0, round(float(tel["lift_vid_frame"]) / 30.0, 2))
    slam_sec = max(0.0, round(float(tel["slam_vid_frame"]) / 30.0, 2))
    fourway_sec = max(0.0, round(float(tel.get("fourway_vid_frame", tel["slam_vid_frame"] + 6)) / 30.0, 2))
    dive_ev = tel.get("dive_event") or {}
    dur_ms = int(round(float(dive_ev.get("diveDurationSec", 0.65)) * 1000))
    mp4_mb = round(vid["mp4_bytes"] / (1024 * 1024), 2)
    slow_mb = round(tel["post"]["slowmo_bytes"] / (1024 * 1024), 2)

    page = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>司霆惊蛰 · 纯净空场变速俯冲与抬升下砸展示（30fps）</title>
<style>
  :root {{
    color-scheme: dark;
    --bg: #080c14;
    --panel: #101725;
    --panel2: #162033;
    --border: #24334e;
    --gold: #ffee00;
    --cyan: #5ce1ff;
    --green: #4ade80;
    --text: #ebf1fa;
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
  .topnav {{
    position: sticky; top: 0; z-index: 40;
    background: rgba(8, 12, 20, 0.92); backdrop-filter: blur(10px);
    border-bottom: 1px solid var(--border);
  }}
  .topnav-inner {{
    max-width: 1360px; margin: 0 auto; padding: 10px 20px;
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
  }}
  .brand {{ font-weight: 700; font-size: 14px; color: var(--gold); }}
  .nav-links {{ display: flex; flex-wrap: wrap; gap: 8px; }}
  .nav-link {{
    padding: 6px 12px; border-radius: 8px; font-size: 12.5px; font-weight: 600;
    text-decoration: none; color: var(--text); background: var(--panel2); border: 1px solid var(--border);
  }}
  .nav-link.active {{ border-color: rgba(255, 238, 0, 0.6); background: rgba(255, 238, 0, 0.14); color: var(--gold); }}
  .wrap {{ max-width: 1360px; margin: 0 auto; padding: 24px 20px 64px; }}
  h1 {{ margin: 0 0 6px; font-size: 23px; }}
  .sub {{ color: var(--muted); font-size: 13.5px; margin: 0 0 18px; }}
  .grid2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(560px, 1fr)); gap: 16px; }}
  .card {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 15px;
  }}
  .card h2 {{ margin: 0 0 10px; font-size: 15.5px; color: var(--gold); }}
  video {{ width: 100%; border-radius: 10px; background: #000; display: block; }}
  .controls {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; align-items: center; }}
  .btn {{
    background: var(--panel2); color: var(--text); border: 1px solid var(--border);
    border-radius: 7px; padding: 5px 10px; font-size: 12px; cursor: pointer; text-decoration: none;
  }}
  .btn:hover {{ border-color: var(--cyan); }}
  .btn.active {{ background: rgba(255, 238, 0, 0.18); border-color: var(--gold); color: var(--gold); font-weight: 700; }}
  .strip-box {{ margin-top: 22px; background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 15px; }}
  .strip-box h2 {{ margin: 0 0 8px; font-size: 16px; color: var(--cyan); }}
  .strip-box img {{ width: 100%; border-radius: 8px; display: block; }}
</style>
</head>
<body>
<nav class="topnav">
  <div class="topnav-inner">
    <div class="brand">司霆惊蛰 · 空场下砸单独展示（30fps）</div>
    <div class="nav-links">
      <a class="nav-link active" href="/leizi2_slam_demo/index.html">空场下砸展示</a>
      <a class="nav-link" href="/leizi2_boss_showcase/index.html">完整双幕实战</a>
      <a class="nav-link" href="/leizi2_boss_spine/index.html">Boss Spine 预览</a>
      <a class="nav-link" href="/editor/">地图编辑器</a>
    </div>
  </div>
</nav>
<div class="wrap">
  <h1>司霆惊蛰 · 纯净空场「变速冲刺 → 蓄力抬升 → 砸地落雷 → 四向电波」展示</h1>
  <p class="sub">
    原生 <code>EmptyAnimatedAbility (Skill_1_Begin)</code> 事件链驱动（零定时器补丁）：干净的 <code>ease_in_out_cubic</code> 变速俯冲切入（{dur_ms}ms）→ 目标上方纯净抬升至 +1.42 → <code>ON_SPELL_ON</code> 精确同帧砸地 0.0 伴随落雷 + 10% 屏障 → <code>ON_CAST_END</code> 砸地后释放四方向攻击特效。
  </p>

  <div class="grid2">
    <section class="card">
      <h2>1.0x 原速完整录屏（{vid['game_duration_sec']}s @ 30fps · {mp4_mb} MB）</h2>
      <video id="v1" controls loop playsinline preload="auto">
        <source src="leizi2_slam_demo.mp4?v={cb}" type="video/mp4" />
      </video>
      <div class="controls">
        <button class="btn" onclick="setRate('v1', 0.15, this)">0.15x</button>
        <button class="btn" onclick="setRate('v1', 0.25, this)">0.25x</button>
        <button class="btn" onclick="setRate('v1', 0.5, this)">0.5x</button>
        <button class="btn active" onclick="setRate('v1', 1.0, this)">1.0x</button>
        <button class="btn" onclick="stepFrame('v1', -1)">-1 帧</button>
        <button class="btn" onclick="stepFrame('v1', 1)">+1 帧</button>
        <button class="btn" onclick="seek('v1', {dive_sec})">跳到变速俯冲</button>
        <button class="btn" onclick="seek('v1', {lift_sec})">跳到抬升蓄力</button>
        <button class="btn" onclick="seek('v1', {slam_sec})">跳到砸地落雷</button>
        <button class="btn" onclick="seek('v1', {fourway_sec})">跳到砸地后四向波</button>
      </div>
    </section>

    <section class="card">
      <h2>0.25x 慢放特写（俯冲 → 抬升顶点 → 极速下砸 · {slow_mb} MB）</h2>
      <video id="v2" controls loop playsinline preload="auto">
        <source src="leizi2_slam_demo_slowmo.mp4?v={cb}" type="video/mp4" />
      </video>
      <div class="controls">
        <button class="btn" onclick="stepFrame('v2', -1)">-1 帧</button>
        <button class="btn" onclick="stepFrame('v2', 1)">+1 帧</button>
        <a class="btn" href="leizi2_slam_demo.mp4" download>下载原速 MP4</a>
        <a class="btn" href="leizi2_slam_demo_slowmo.mp4" download>下载 0.25x 慢放 MP4</a>
      </div>
    </section>
  </div>

  <section class="strip-box">
    <h2>逐帧展开图（变速俯冲 → 抬升蓄力 → 砸地落雷+屏障 → 砸地后四方向攻击特效）</h2>
    <img src="slam_sequence_strip.png?v={cb}" alt="Dive Lift Slam Sequence" />
  </section>
</div>

<script>
function setRate(id, r, btn) {{
  const v = document.getElementById(id);
  v.playbackRate = r;
  btn.parentElement.querySelectorAll('button').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
}}
function seek(id, sec) {{
  const v = document.getElementById(id);
  v.currentTime = sec;
  v.play().catch(() => {{}});
}}
function stepFrame(id, delta) {{
  const v = document.getElementById(id);
  v.pause();
  v.currentTime = Math.max(0, v.currentTime + delta / 30.0);
}}
</script>
</body>
</html>
"""
    html_path = OUT_DIR / "index.html"
    html_path.write_text(page, encoding="utf-8")
    return html_path


def run_demo(*, slot: str = "w1", lp_threads: int = 16, seed: int = 20261228) -> dict[str, Any]:
    t0 = time.monotonic()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if not MANIFEST_OUT_PATH.exists():
        build_boss_leizi2_manifest(validate_ts=True)

    map_cfg, lvl_doc = _build_empty_east_arena()
    scene_name = EMPTY_BATTLE_SCENE

    mp4_path = OUT_DIR / "leizi2_slam_demo.mp4"
    slowmo_path = OUT_DIR / "leizi2_slam_demo_slowmo.mp4"
    strip_path = OUT_DIR / "slam_sequence_strip.png"

    ops = [{"id": "char_2025_shu", "phase": 2, "level": 90, "skill_index": 2}]

    with BattleSession.start(
        stage="custom_leizi2_slam_demo",
        custom_level=lvl_doc,
        custom_map=map_cfg,
        custom_manifest_path=MANIFEST_OUT_PATH,
        scene_name=scene_name,
        operators=ops,
        seed=seed,
        headless=False,
        window_size=(1280, 720),
        renderer="gl",
        lp_threads=lp_threads,
        pause_on_start=True,
        skip_avg=True,
        trace=False,
        worker_slot=slot,
        timeout=240.0,
    ) as sess:
        # 1. Headless-fast warm-up (~2s wall): spawn Boss P2 and advance to 19/20 ATK stacks
        #    so Dive #1 triggers 100% purely via `stacks_20` (ZERO rebound orbs, ZERO invincible glare!).
        #    Deploy quiet Shu on the OPPOSITE side of the empty arena (~5.5-6 tiles diagonal distance!)
        #    so the eased horizontal swoop + overhead lift + meteor slam read with maximum clarity!
        sess.step(frames=20, mode="fast", include_trace=False)
        sess.step(frames=1650, mode="fast", include_trace=False)
        for _ in range(25):
            snap = sess.custom_snapshot()
            m = (snap.get("script") or {}).get("metrics") or {}
            if int(m.get("p2_cur_atk_stacks", 0)) >= 19:
                break
            sess.step(frames=6, mode="fast", include_trace=False)

        bp2_pre = _find_enemy(sess.state(), "enemy_boss_leizi2_p2")
        bx = float((bp2_pre or {}).get("x", 21.0))
        by = float((bp2_pre or {}).get("y", 5.0))
        # Place Shu cleanly at `(2, 20)` (bottom-left!) since Boss cruises right to `(4.3, 26)` right as stack 20 hits ->
        # guaranteed ~6.5-tile LONG DIAGONAL SWOOP right-to-left across the entire empty open floor!
        shu_col = 20
        shu_row = 2
        shu_dir = "right"
        sess.set_cost(99)
        sess.deploy("char_2025_shu", shu_row, shu_col, shu_dir)
        sess.step(frames=4, mode="fast", include_trace=False)
        for ch in sess.state().get("characters") or []:
            if ch.get("id") == "char_2025_shu":
                sess.set_god_mode(int(ch["instance_uid"]), True)

        print(
            f"[WARMUP] Ready to record @ f={sess.state().get('frame')} "
            f"boss_pos=({bx:.2f}, {by:.2f}) -> Shu=({shu_row}, {shu_col}) "
            f"stacks={(sess.custom_snapshot().get('script') or {}).get('metrics', {}).get('p2_cur_atk_stacks')}",
            flush=True,
        )

        # 2. Record pure 30fps zero-drop GL video (~8-10s = ~250-300 frames -> ~1 min wall!)
        dive_vid_frame = -1
        lift_vid_frame = -1
        slam_drop_vid_frame = -1
        slam_vid_frame = -1
        fourway_vid_frame = -1
        dive_event: dict[str, Any] = {}
        land_event: dict[str, Any] = {}
        post_slam_frames = 0

        with BattleVideoRecorder(
            sess,
            mp4_path,
            fps=30,
            step_sz=1,
            step_mode="realtime",
            crf=18,
            preset="fast",
        ) as rec:
            for _i in range(360):
                rec.step(1)
                vid_f = rec.captured_frames - 1
                snap = sess.custom_snapshot()
                m = (snap.get("script") or {}).get("metrics") or {}
                evs = (snap.get("script") or {}).get("events") or []

                if dive_vid_frame < 0 and int(m.get("p2_eased_dives", 0)) >= 1:
                    dive_vid_frame = vid_f
                    for e in reversed(evs):
                        if e.get("ev") == "boss_p2_descent_start":
                            dive_event = e
                            break
                    print(f"  [REC] Dive+Trail started @ vid_f={vid_f} (game_f={sess.state().get('frame')}): {dive_event}", flush=True)

                if lift_vid_frame < 0 and int(m.get("p2_landing_lift_starts", 0)) >= 1:
                    lift_vid_frame = vid_f
                    print(f"  [REC] Overhead Lift started @ vid_f={vid_f} (game_f={sess.state().get('frame')})", flush=True)

                if slam_drop_vid_frame < 0 and int(m.get("p2_landing_slam_starts", 0)) >= 1:
                    slam_drop_vid_frame = vid_f
                    print(f"  [REC] Apex Slam Drop started @ vid_f={vid_f} (game_f={sess.state().get('frame')}, apex={m.get('p2_landing_last_apex_height')})", flush=True)

                if slam_vid_frame < 0 and int(m.get("p2_zhuize_casts", 0)) >= 1:
                    slam_vid_frame = vid_f
                    for e in reversed(evs):
                        if e.get("ev") == "boss_p2_landed":
                            land_event = e
                            break
                    print(f"  [REC] Slam Impact + Thunderbolt + Barrier @ vid_f={vid_f} (game_f={sess.state().get('frame')}, impactH={m.get('p2_zhuize_last_impact_height')})", flush=True)

                if fourway_vid_frame < 0 and int(m.get("p2_post_slam_fourway_vfx", 0)) >= 1:
                    fourway_vid_frame = vid_f
                    print(f"  [REC] Post-Slam 4-Way Attack VFX @ vid_f={vid_f} (game_f={sess.state().get('frame')}, +{vid_f - slam_vid_frame}f after slam)", flush=True)

                if slam_vid_frame >= 0:
                    post_slam_frames += 1
                    # Keep ~4.2s (126f) after Slam so viewer sees Thunderbolt -> 4-Way Wave -> Combo_3 cleanly!
                    if post_slam_frames >= 126:
                        break

            vstats = rec.close()
            final_snap = sess.custom_snapshot()

    if dive_vid_frame < 0:
        raise RuntimeError("Boss P2 never triggered Dive during empty-arena recording!")
    if slam_vid_frame < 0:
        slam_vid_frame = min(vstats["captured_frames"] - 1, dive_vid_frame + 28)

    post = _build_slowmo_and_strip(
        mp4_path,
        slowmo_path,
        strip_path,
        dive_vid_frame,
        lift_vid_frame,
        slam_drop_vid_frame,
        slam_vid_frame,
        fourway_vid_frame,
        int(vstats["captured_frames"]),
    )

    sc = final_snap.get("script") or {}
    ep = final_snap.get("ep_system") or {}
    tel = {
        "elapsed_wall_sec": round(time.monotonic() - t0, 2),
        "dive_vid_frame": dive_vid_frame,
        "lift_vid_frame": lift_vid_frame,
        "slam_drop_vid_frame": slam_drop_vid_frame,
        "slam_vid_frame": slam_vid_frame,
        "fourway_vid_frame": fourway_vid_frame,
        "dive_event": dive_event,
        "land_event": land_event,
        "video": vstats,
        "post": post,
        "metrics": sc.get("metrics") or {},
        "runtime_errors": final_snap.get("errors") or [],
        "script_errors": sc.get("errors") or [],
        "ep_errors": ep.get("errors") or [],
    }
    TELEMETRY_PATH.write_text(json.dumps(tel, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    html_path = _build_portal(tel)

    print(
        f"\n=== EMPTY-ARENA SLAM DEMO COMPLETE ===\n"
        f"  MP4:    {mp4_path} ({vstats['game_duration_sec']}s @ {vstats['fps']}fps, {vstats['captured_frames']}f)\n"
        f"  Slowmo: {slowmo_path} ({post['slowmo_bytes']/(1024*1024):.2f} MB)\n"
        f"  Strip:  {strip_path} {post['strip_size']}\n"
        f"  Portal: {html_path}\n"
        f"  Dive@f{dive_vid_frame} -> Lift@f{lift_vid_frame} -> Slam@f{slam_vid_frame} | Errors: {len(tel['runtime_errors'])}/{len(tel['script_errors'])}/{len(tel['ep_errors'])}",
        flush=True,
    )
    return tel


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", default="w1")
    ap.add_argument("--lp-threads", type=int, default=16)
    ap.add_argument("--seed", type=int, default=20261228)
    args = ap.parse_args()
    run_demo(slot=args.slot, lp_threads=args.lp_threads, seed=args.seed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
