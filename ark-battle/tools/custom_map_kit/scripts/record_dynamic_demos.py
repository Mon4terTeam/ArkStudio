#!/usr/bin/env python3
"""Record 3 complex real-Unity 30Hz H.264 MP4 video demos showcasing:
  1. Giant 32x18 3-Biome Draggable Map with Fog of War + live X11 mouse dragging & zoom levels
  2. Dual-Sanctuary 24x9 3-Phase Dynamic Map with scripted camera pan, outer-ring expansion,
     live pit collapse, platform raising, 3D altar visual layer dissolve, and lighting shifts
  3. Floating Archipelago 28x14 Hybrid Draggable + Multi-Phase Ocean Battle with real shore water,
     wooden suspension bridges, storm deck breaches, bridge collapse, and live X11 drag inspection

Outputs MP4 videos, keyframe PNGs, metadata JSONs, and a responsive HTML5 showcase page into:
  ark-battle/exports/video_preview/custom_map_preview/custom_map_v2/dynamic_demos/
"""
from __future__ import annotations

import argparse
import ctypes
import html
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[4]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
TOOLS_DIR = ARK_BATTLE_ROOT / "tools"
SRC_DIR = ARK_BATTLE_ROOT / "src"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from arkbattle import BattleSession  # noqa: E402
from arkbattle.video import BattleVideoRecorder  # noqa: E402
from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402
from custom_map_kit.runtime_helpers import EMPTY_BATTLE_SCENE  # noqa: E402

OUT_ROOT = (
    ARK_BATTLE_ROOT
    / "exports"
    / "video_preview"
    / "custom_map_preview"
    / "custom_map_v2"
    / "dynamic_demos"
).resolve()
TMP_ROOT = (ARK_BATTLE_ROOT / "state" / "tmp_qa" / "dynamic_demos").resolve()

SQUAD_OPS = [
    "char_136_hsguma",
    "char_202_demkni",
    "char_017_huang",
    "char_172_svrash",
    "char_180_amgoat",
    "char_103_angel",
    "char_147_shining",
    "char_102_texas",
]


# ---------------------------------------------------------------------------
# Smooth real X11 Mouse Dragging (libXtst) synchronized frame-by-frame with recording
# ---------------------------------------------------------------------------
class X11MouseDriver:
    """Real XTest mouse controller targeting a running Xvfb display."""

    def __init__(self, display: str) -> None:
        self._x11 = ctypes.CDLL("libX11.so.6")
        self._xtst = ctypes.CDLL("libXtst.so.6")
        self._x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self._x11.XOpenDisplay.restype = ctypes.c_void_p
        self._x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self._x11.XCloseDisplay.restype = ctypes.c_int
        self._x11.XFlush.argtypes = [ctypes.c_void_p]
        self._x11.XFlush.restype = ctypes.c_int
        self._xtst.XTestFakeMotionEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_ulong,
        ]
        self._xtst.XTestFakeMotionEvent.restype = ctypes.c_int
        self._xtst.XTestFakeButtonEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_ulong,
        ]
        self._xtst.XTestFakeButtonEvent.restype = ctypes.c_int

        self._dpy = self._x11.XOpenDisplay(str(display).encode("utf-8"))
        if not self._dpy:
            raise RuntimeError(f"XOpenDisplay({display!r}) failed for X11MouseDriver")

    def close(self) -> None:
        if self._dpy:
            try:
                self._x11.XCloseDisplay(self._dpy)
            finally:
                self._dpy = None

    def move(self, x: int, y: int) -> None:
        if not self._dpy:
            return
        self._xtst.XTestFakeMotionEvent(self._dpy, -1, int(x), int(y), 0)
        self._x11.XFlush(self._dpy)

    def button(self, btn: int, pressed: bool) -> None:
        if not self._dpy:
            return
        self._xtst.XTestFakeButtonEvent(self._dpy, int(btn), 1 if pressed else 0, 0)
        self._x11.XFlush(self._dpy)

    def drag_recorded(
        self,
        rec: BattleVideoRecorder,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        *,
        video_frames: int = 24,
        game_frames_per_step: int = 2,
    ) -> None:
        """Perform a smooth real left-button mouse drag while recording each frame."""
        steps = max(4, int(video_frames))
        self.move(x0, y0)
        time.sleep(0.015)
        self.button(1, True)
        time.sleep(0.015)
        rec.step(game_frames_per_step)
        for i in range(1, steps + 1):
            t = i / steps
            # Smooth ease-in-out curve for cinematic human drag feel
            s = t * t * (3.0 - 2.0 * t)
            cx = int(round(x0 + (x1 - x0) * s))
            cy = int(round(y0 + (y1 - y0) * s))
            self.move(cx, cy)
            rec.step(game_frames_per_step)
        self.button(1, False)
        time.sleep(0.015)
        rec.step(game_frames_per_step * 2)


def _set_draggable_view_level(session: BattleSession, view_level: int) -> None:
    lvl = max(0, min(4, int(view_level)))
    lua = f"""
    local cc = CS.Torappu.Battle.CameraController.instance
    if cc ~= nil then
        local vl = CS.Torappu.Battle.CameraViewLevel.__CastFrom({lvl})
        pcall(function() cc:SetCameraDefaultView(vl) end)
    end
    return "ok"
    """
    try:
        session.lua_eval(lua)
    except Exception:
        pass


def _read_camera_pos(session: BattleSession) -> str:
    lua = """
    local cam = CS.UnityEngine.Camera.main
    if cam == nil then return "none" end
    local p = cam.transform.position
    return string.format("(%.2f,%.2f,%.2f)", p.x, p.y, p.z)
    """
    try:
        return str(session.lua_eval(lua))
    except Exception:
        return "err"


def _safe_deploy(session: BattleSession, char_id: str, row: int, col: int, direction: str) -> bool:
    try:
        session.set_cost(99)
        session.deploy(char_id, row, col, direction=direction.lower())
        return True
    except Exception as exc:
        print(f"  [deploy_warn] {char_id}@({row},{col}): {exc}", flush=True)
        return False


def _save_kf(rec: BattleVideoRecorder, kf_dir: Path, name: str, caption: str) -> dict[str, Any]:
    path = kf_dir / f"{name}.png"
    idx = rec.capture(save_png=path, caption=caption)
    return {
        "file": f"{kf_dir.parent.name}/{kf_dir.name}/{path.name}",
        "caption": caption,
        "time_sec": round(idx / rec.fps, 1),
    }


def _prepare_demo_session(
    demo_tag: str,
    demo_subdir: str,
    builder: CustomMapBuilder,
    lvl: CustomLevelBuilder,
    *,
    slot: str,
    seed: int,
    renderer: str,
    lp_threads: int,
) -> tuple[Path, Path, Path, list[str], BattleSession]:
    """Reset output/temp dirs, validate map config, and launch a clean recording BattleSession."""
    demo_dir = OUT_ROOT / demo_subdir
    kf_dir = demo_dir / "keyframes"
    if demo_dir.exists():
        shutil.rmtree(demo_dir)
    kf_dir.mkdir(parents=True, exist_ok=True)

    tmp_dir = TMP_ROOT / demo_tag
    tmp_dir.mkdir(parents=True, exist_ok=True)
    lvl_path = tmp_dir / "custom_level.json"
    lvl.save(lvl_path)

    cfg = builder.to_config()
    warns = builder.validate(check_files=True)
    print(f"[{demo_tag}] validate warnings: {warns} renderer={renderer} lp_threads={lp_threads}", flush=True)

    session = BattleSession.start(
        custom_level=lvl_path,
        custom_map=cfg,
        scene_name=EMPTY_BATTLE_SCENE,
        operators=SQUAD_OPS,
        seed=seed,
        headless=False,
        warm=False,
        worker_slot=slot,
        window_size=(1280, 720),
        renderer=renderer,
        lp_threads=lp_threads,
        pause_on_start=True,
        trace=False,
        ensure_lab=False,
        fast_opening=True,
        fast_cleanup=True,
    )
    return demo_dir, kf_dir, tmp_dir, warns, session


def _cleanup_demo_tmp(tmp_dir: Path) -> None:
    shutil.rmtree(tmp_dir, ignore_errors=True)
    try:
        if TMP_ROOT.is_dir() and not any(TMP_ROOT.iterdir()):
            TMP_ROOT.rmdir()
    except OSError:
        pass


# ---------------------------------------------------------------------------
# DEMO 1: 32x18 Giant 3-Biome Draggable Map + Fog of War + Live X11 Mouse Drag
# ---------------------------------------------------------------------------
def build_demo_1() -> tuple[CustomMapBuilder, CustomLevelBuilder]:
    W, H = 32, 18
    lvl = CustomLevelBuilder(W, H, level_id="demo_giant_biomes_32x18")
    lvl.set_options(initial_cost=99, max_cost=99, life_points=10, character_limit=10)
    lvl.mount_camera("draggable", view_level=2, start_grid=(8, 7))
    lvl.add_map_tag("sandbox_1")
    lvl.add_env_system("env_004_fog")

    # Fill outer border with highland fortress walls; interior defaults to road
    lvl.fill_rect(0, 0, H - 1, W - 1, "tile_road")
    lvl.fill_rect(0, 0, 1, W - 1, "tile_forbidden")
    lvl.fill_rect(H - 2, 0, H - 1, W - 1, "tile_forbidden")
    lvl.fill_rect(0, 0, H - 1, 0, "tile_forbidden")
    lvl.fill_rect(0, W - 1, H - 1, W - 1, "tile_forbidden")

    # Biome 1 (West, cols 1..10): Oasis Citadel with highland ramparts & healing runes
    lvl.fill_rect(3, 3, 5, 5, "tile_wall")
    lvl.fill_rect(12, 3, 14, 5, "tile_wall")
    lvl.fill_rect(7, 6, 10, 7, "tile_wall")
    lvl.set_tile(8, 2, "tile_end")
    lvl.set_tile(9, 2, "tile_end")
    lvl.set_tile(8, 5, "tile_healing")
    lvl.set_tile(9, 5, "tile_healing")
    lvl.set_tile(6, 8, "tile_healing")
    lvl.set_tile(11, 8, "tile_healing")

    # Biome 2 (Center, cols 11..20): Turquoise Dossoles Lagoon with dual stone causeways & sniper islands
    lvl.fill_rect(2, 11, H - 3, 20, "tile_deepwater")
    # North & South causeway bridges crossing the lagoon
    lvl.fill_rect(5, 11, 6, 20, "tile_road")
    lvl.fill_rect(11, 11, 12, 20, "tile_road")
    # Central reef island sniper bastion
    lvl.fill_rect(7, 14, 10, 17, "tile_wall")
    lvl.fill_rect(8, 15, 9, 16, "tile_healing")
    # Wooden mid-bridge connectors (intact dynamic=8.0 via set_functional_tile)
    lvl.set_functional_tile(7, 15, "tile_woodrd", blackboard={"dynamic": 8.0})
    lvl.set_functional_tile(10, 15, "tile_woodrd", blackboard={"dynamic": 8.0})

    # Biome 3 (East, cols 21..30): Salt-Sand Volcanic Rift with quicksand, lava pits & enemy gates
    lvl.fill_rect(3, 22, 4, 24, "tile_wall")
    lvl.fill_rect(13, 22, 14, 24, "tile_wall")
    lvl.fill_rect(7, 23, 10, 24, "tile_quicksand")
    lvl.fill_rect(8, 26, 9, 27, "tile_hole")
    lvl.fill_rect(5, 27, 6, 28, "tile_wall")
    lvl.fill_rect(11, 27, 12, 28, "tile_wall")
    lvl.set_tile(4, 30, "tile_start")
    lvl.set_tile(8, 30, "tile_start")
    lvl.set_tile(13, 30, "tile_start")

    # Enemies & multi-lane routes crossing all 3 biomes
    lvl.add_enemy_ref("enemy_1000_gopro", level=0)
    lvl.add_enemy_ref("enemy_1006_shield", level=0)
    lvl.add_enemy_ref("enemy_1014_rogue", level=0)
    lvl.add_enemy_ref("enemy_1007_slime", level=0)

    r_north = lvl.add_route(
        start=(4, 30),
        end=(8, 2),
        checkpoints=[(5, 22), (5, 16), (5, 10), (6, 4)],
    )
    r_south = lvl.add_route(
        start=(13, 30),
        end=(9, 2),
        checkpoints=[(12, 22), (12, 16), (12, 10), (11, 4)],
    )
    r_mid = lvl.add_route(
        start=(8, 30),
        end=(8, 2),
        checkpoints=[(6, 25), (6, 18), (6, 9), (8, 5)],
    )

    lvl.add_spawn("enemy_1000_gopro", count=10, route_index=r_north, interval=1.6, pre_delay=0.4)
    lvl.add_spawn("enemy_1006_shield", count=6, route_index=r_south, interval=2.4, pre_delay=0.8)
    lvl.add_spawn("enemy_1014_rogue", count=10, route_index=r_mid, interval=1.4, pre_delay=1.2)
    lvl.add_spawn("enemy_1007_slime", count=8, route_index=r_north, interval=2.0, pre_delay=2.0)

    b = (
        CustomMapBuilder.from_theme_pack("sandbox_1", mode="standalone", map_size=(W, H))
        .mount_theme_pack("act12side")
        .mount_theme_pack("act39side")
        .mount_camera("draggable", view_level=2, start_grid=(8, 7))
        .mount_vision("fog")
        .add_water_region(
            2,
            11,
            H - 3,
            20,
            water="MT_Dosshore_water_01",
            theme="act12side",
            surface_z=0.06,
            basin_depth=0.55,
        )
        .apply_mood_preset("daylight_crisp")
        .apply_shadow_profile("outdoor_crisp")
    )

    # Biome landmark props across all 3 zones
    for r, c in [(3, 3), (14, 3), (7, 7), (10, 7)]:
        b.place_prop("s_outworld_highground_731442cc2c", r, c, theme="sandbox_1")
    for r, c in [(7, 14), (10, 14), (7, 17), (10, 17)]:
        b.place_prop("s_outworld_out_9ca8d77347", r, c, theme="act12side")
    for r, c in [(3, 22), (14, 22), (5, 28), (12, 28)]:
        b.place_prop("s_outworld_engine_3141d1db09", r, c, theme="act39side")
    for r, c in [(4, 24), (13, 24)]:
        b.place_prop("s_outworld_barrels_c813a4738c", r, c, theme="act39side")

    # Warm torches & lanterns across the 3 zones
    def _pt(r: int, c: int, col_rgb: tuple[float, float, float], inten: float, rng: float, h: float) -> None:
        b.add_point_light((c - (W - 1) * 0.5, r - (H - 1) * 0.5, -h), col_rgb, intensity=inten, range_=rng)

    _pt(8, 5, (1.0, 0.85, 0.55), 2.4, 5.5, 1.8)
    _pt(8, 15, (0.45, 0.92, 1.0), 2.8, 6.5, 2.2)
    _pt(8, 25, (1.0, 0.48, 0.22), 3.2, 6.5, 2.0)

    return b, lvl


def record_demo_1(slot: str = "demo_w1", *, renderer: str = "vulkan", lp_threads: int = 8) -> dict[str, Any]:
    b, lvl = build_demo_1()
    demo_dir, kf_dir, tmp_dir, warns, session = _prepare_demo_session(
        "demo_1", "demo_1_giant_biomes", b, lvl, slot=slot, seed=101, renderer=renderer, lp_threads=lp_threads,
    )
    kfs: list[dict[str, Any]] = []
    cam_log: list[dict[str, Any]] = []
    mouse: X11MouseDriver | None = None
    try:
        session.set_cost(99)
        session.step(frames=12, mode="realtime", include_trace=False)
        # Deploy operators across West Oasis, Center Lagoon Island, and East Rift so fog reveals across biomes!
        _safe_deploy(session, "char_136_hsguma", 6, 8, "right")
        _safe_deploy(session, "char_202_demkni", 11, 8, "right")
        _safe_deploy(session, "char_180_amgoat", 7, 7, "right")
        _safe_deploy(session, "char_103_angel", 7, 16, "right")
        _safe_deploy(session, "char_172_svrash", 6, 19, "right")
        _safe_deploy(session, "char_017_huang", 11, 19, "right")
        session.step(frames=18, mode="realtime", include_trace=False)

        assert session.display is not None
        mouse = X11MouseDriver(session.display)
        mp4_path = demo_dir / "demo_1_giant_biomes.mp4"
        with BattleVideoRecorder(session, mp4_path, fps=15, step_sz=2, step_mode="realtime") as rec:
            cam_log.append({"stage": "start_west", "pos": _read_camera_pos(session)})
            kfs.append(_save_kf(rec, kf_dir, "kf_01_west_oasis", "开局西区·绿洲沙城与迷雾阵地"))
            rec.step(30)  # 1.0s settle & combat

            # Smooth X11 mouse drag 1: West Oasis -> Center Turquoise Lagoon
            mouse.drag_recorded(rec, 1020, 380, 260, 380, video_frames=28, game_frames_per_step=2)
            cam_log.append({"stage": "after_drag_1_lagoon", "pos": _read_camera_pos(session)})
            kfs.append(_save_kf(rec, kf_dir, "kf_02_center_lagoon", "实机鼠标拖拽至中区·碧海跨海长桥"))
            rec.step(24)

            # Smooth X11 mouse drag 2: Center Lagoon -> East Volcanic Salt-Sand Rift
            mouse.drag_recorded(rec, 1020, 380, 260, 380, video_frames=28, game_frames_per_step=2)
            cam_log.append({"stage": "after_drag_2_east_rift", "pos": _read_camera_pos(session)})
            kfs.append(_save_kf(rec, kf_dir, "kf_03_east_rift", "继续拖至东区·盐漠流沙与火山裂谷"))
            rec.step(26)

            # Smooth X11 mouse drag 3: Diagonal pan North-West across bridge & sniper bastion
            mouse.drag_recorded(rec, 340, 240, 920, 490, video_frames=24, game_frames_per_step=2)
            rec.step(16)

            # Zoom out to strategic wide view_level=4 & pan across center
            _set_draggable_view_level(session, 4)
            rec.step(20)
            mouse.drag_recorded(rec, 420, 420, 860, 340, video_frames=22, game_frames_per_step=2)
            cam_log.append({"stage": "wide_overview", "pos": _read_camera_pos(session)})
            kfs.append(_save_kf(rec, kf_dir, "kf_04_wide_zoom", "切换广角视野档位·俯瞰三生态交界战场"))
            rec.step(24)

            stats = rec.close()
    finally:
        if mouse is not None:
            mouse.close()
        session.close()
        _cleanup_demo_tmp(tmp_dir)

    meta = {
        "id": "demo_1_giant_biomes",
        "title": "Demo 1 · 32×18 三生态超大自由拖拽战场",
        "subtitle": "生息演算绿洲 × 多索雷斯真实碧海 × 盐漠流沙裂谷 · 576 格实机 X11 鼠标拖拽 + 全图战争迷雾 + 视野缩放切换",
        "tags": ["32×18 超大地图", "自由拖拽镜头", "全图战争迷雾", "真实海面水体", "三主题跨装"],
        "mp4": "demo_1_giant_biomes/demo_1_giant_biomes.mp4",
        "duration_sec": stats["game_duration_sec"],
        "size_mb": round(stats["mp4_bytes"] / (1024 * 1024), 2),
        "keyframes": kfs,
        "camera_log": cam_log,
        "warnings": warns,
    }
    (demo_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[demo_1] DONE {stats['mp4']} ({meta['duration_sec']}s, {meta['size_mb']} MB) cams={cam_log}", flush=True)
    return meta


# ---------------------------------------------------------------------------
# DEMO 2: 24x9 Dual-Sanctuary 3-Phase Dynamic Map (LevelDirector + TileMutator + Scripted Pan)
# ---------------------------------------------------------------------------
def build_demo_2() -> tuple[CustomMapBuilder, CustomLevelBuilder]:
    W, H = 24, 9
    lvl = CustomLevelBuilder(W, H, level_id="demo_dual_sanctuary_24x9")
    lvl.set_options(initial_cost=99, max_cost=99, life_points=10, character_limit=10)

    lvl.fill_rect(0, 0, H - 1, W - 1, "tile_road")
    lvl.fill_rect(0, 0, 0, W - 1, "tile_forbidden")
    lvl.fill_rect(H - 1, 0, H - 1, W - 1, "tile_forbidden")
    lvl.fill_rect(0, 0, H - 1, 0, "tile_forbidden")
    lvl.fill_rect(0, W - 1, H - 1, W - 1, "tile_forbidden")

    # East Sanctuary (cols 12..22)
    lvl.fill_rect(1, 13, 2, 21, "tile_wall")
    lvl.fill_rect(6, 13, 7, 21, "tile_wall")
    lvl.set_tile(4, 22, "tile_start")
    lvl.set_tile(3, 22, "tile_start")
    lvl.set_tile(4, 12, "tile_end")

    # Central Bridge / Gate (cols 10..12)
    lvl.fill_rect(1, 10, 2, 12, "tile_wall")
    lvl.fill_rect(6, 10, 7, 12, "tile_wall")

    # West Abyssal Sanctuary (cols 1..9)
    lvl.fill_rect(1, 2, 2, 8, "tile_wall")
    lvl.fill_rect(6, 2, 7, 8, "tile_wall")
    lvl.set_tile(4, 1, "tile_start")
    lvl.set_tile(5, 1, "tile_start")
    lvl.set_tile(4, 9, "tile_end")

    lvl.add_enemy_ref("enemy_1000_gopro", level=0)
    lvl.add_enemy_ref("enemy_1006_shield", level=0)
    lvl.add_enemy_ref("enemy_1014_rogue", level=0)
    lvl.add_enemy_ref("enemy_1007_slime", level=0)

    # Route 0: East center (walks right across cells (4,17) & (4,18) which collapse into pits at Phase 2!)
    r_east_mid = lvl.add_route(start=(4, 22), end=(4, 12), checkpoints=[(4, 19), (4, 16), (4, 13)])
    # Route 1: East flank (skirts north/south around collapsed pits)
    r_east_flank = lvl.add_route(start=(3, 22), end=(4, 12), checkpoints=[(3, 19), (3, 15), (4, 13)])
    # Route 2: West wing assault (active during Phase 3 camera pan!)
    r_west_main = lvl.add_route(start=(4, 1), end=(4, 9), checkpoints=[(4, 3), (4, 6), (4, 8)])
    r_west_low = lvl.add_route(start=(5, 1), end=(4, 9), checkpoints=[(5, 4), (5, 7), (4, 8)])

    lvl.add_spawn("enemy_1000_gopro", count=8, route_index=r_east_mid, interval=1.1, pre_delay=0.4)
    lvl.add_spawn("enemy_1006_shield", count=5, route_index=r_east_flank, interval=1.8, pre_delay=1.2)
    lvl.add_spawn("enemy_1014_rogue", count=8, route_index=r_east_mid, interval=1.2, pre_delay=5.0)
    lvl.add_spawn("enemy_1000_gopro", count=10, route_index=r_west_main, interval=1.0, pre_delay=11.5)
    lvl.add_spawn("enemy_1006_shield", count=6, route_index=r_west_low, interval=1.6, pre_delay=12.0)
    lvl.add_spawn("enemy_1007_slime", count=8, route_index=r_west_main, interval=1.2, pre_delay=13.0)

    b = (
        CustomMapBuilder.from_theme_pack("rogue4_b-7", mode="standalone", map_size=(W, H))
        .mount_theme_pack("act42side_10")
        .mount_camera("scripted_move", origin_offset=(0.0, 0.0, 0.0), move_time=2.2)
        .apply_mood_preset("daylight_crisp")
        .apply_shadow_profile("outdoor_crisp")
        # Regions for multi-phase terrain choreography
        .define_region("east_outer_expansion", rects=[[1, 15, 1, 19], [7, 15, 7, 19]])
        .define_region("east_pit_collapse", tiles=[[4, 17], [4, 18], [5, 17], [5, 18]])
        .define_region("east_raise_platforms", tiles=[[3, 16], [5, 15]])
        .define_region("west_hidden_wing", rects=[[1, 3, 1, 7], [7, 3, 7, 7]])
        .define_region("west_heal_runes", tiles=[[4, 6], [5, 6]])
        # Visual Layers dissolved in during Phase 2 & Phase 3 (framed along outer rims so combat lane stays crisp)
        .add_visual_layer("phase2_sanctuary_altar", initial_visible=False)
        .add_prop_to_layer("phase2_sanctuary_altar", "s_outworld_halo_4f6aca94ab", 7, 17, theme="act42side_10")
        .add_prop_to_layer("phase2_sanctuary_altar", "s_outworld_pillar_5572208c24", 1, 16, theme="act42side_10")
        .add_prop_to_layer("phase2_sanctuary_altar", "s_outworld_pillar_5572208c24", 1, 19, theme="act42side_10")
        .add_prop_to_layer("phase2_sanctuary_altar", "s_outworld_pillar_5572208c24", 7, 15, theme="act42side_10")
        .add_prop_to_layer("phase2_sanctuary_altar", "s_outworld_pillar_5572208c24", 7, 19, theme="act42side_10")
        .add_visual_layer("phase3_west_monoliths", initial_visible=False)
        .add_prop_to_layer("phase3_west_monoliths", "s_outworld_halo_4f6aca94ab", 7, 5, theme="act42side_10")
        .add_prop_to_layer("phase3_west_monoliths", "s_outworld_pillar_5572208c24", 1, 3, theme="act42side_10")
        .add_prop_to_layer("phase3_west_monoliths", "s_outworld_pillar_5572208c24", 1, 7, theme="act42side_10")
        .add_prop_to_layer("phase3_west_monoliths", "s_outworld_pillar_5572208c24", 7, 3, theme="act42side_10")
        .add_prop_to_layer("phase3_west_monoliths", "s_outworld_pillar_5572208c24", 7, 7, theme="act42side_10")
        .set_var("phase", 1)
        # Rule 1 (t=0): Frame East Sanctuary immediately and hide outer expansion rings
        .add_director_rule(
            "phase1_init_hide",
            on={"event": "battle_start"},
            do=[
                {
                    "delay": 0.0,
                    "action": "camera.move",
                    "offset": [5.5, 0.0, 0.0],
                    "duration": 0.0,
                    "tween": False,
                },
                {
                    "delay": 0.0,
                    "action": "tile.set_state",
                    "region": "east_outer_expansion",
                    "buildable": "NONE",
                    "passable": False,
                    "visible": False,
                    "block_input": True,
                    "transition": {"type": "instant", "duration": 0.0},
                },
                {
                    "delay": 0.0,
                    "action": "tile.set_state",
                    "region": "west_hidden_wing",
                    "buildable": "NONE",
                    "passable": False,
                    "visible": False,
                    "block_input": True,
                    "transition": {"type": "instant", "duration": 0.0},
                },
            ],
        )
        # Rule 2 (t=6.0s): Phase 2 Cataclysm in East Sanctuary!
        .add_director_rule(
            "phase2_cataclysm",
            on={"event": "time", "at": 6.0},
            do=[
                {"delay": 0.0, "action": "var.set", "key": "phase", "value": 2},
                {"delay": 0.0, "action": "camera.shake", "duration": 0.6, "intensity": 0.32},
                {
                    "delay": 0.0,
                    "action": "lighting.set",
                    "exposure": 1.05,
                    "dir_color": [1.0, 0.58, 0.34],
                    "dir_intensity": 1.45,
                    "ambient_scale": 0.78,
                    "duration": 1.2,
                },
                {
                    "delay": 0.1,
                    "action": "tile.set_state",
                    "region": "east_outer_expansion",
                    "restore_initial": True,
                    "visible": True,
                    "block_input": False,
                    "transition": {"type": "dissolve", "duration": 0.85},
                },
                {
                    "delay": 0.2,
                    "action": "tile.set_tile_type",
                    "region": "east_pit_collapse",
                    "tile_key": "tile_hole",
                    "height_type": "LOWLAND",
                    "buildable": "NONE",
                    "passable": True,
                    "occupants": {"mode": "keep", "respawn_ratio": 1.0},
                    "transition": {"type": "dissolve", "duration": 0.5},
                },
                {
                    "delay": 0.3,
                    "action": "tile.set_tile_type",
                    "region": "east_raise_platforms",
                    "tile_key": "tile_wall",
                    "height_type": "HIGHLAND",
                    "buildable": "RANGED",
                    "passable": False,
                    "occupants": {"mode": "keep", "respawn_ratio": 1.0},
                    "transition": {"type": "dissolve", "duration": 0.5},
                },
                {
                    "delay": 0.25,
                    "action": "visual_layer.set_active",
                    "layer": "phase2_sanctuary_altar",
                    "visible": True,
                    "transition": {"type": "dissolve", "duration": 0.9},
                },
            ],
        )
        # Rule 3 (t=12.2s): Phase 3 Smooth Scripted Camera Pan -> West Abyssal Wing!
        .add_director_rule(
            "phase3_west_transition",
            on={"event": "time", "at": 12.2},
            do=[
                {"delay": 0.0, "action": "var.set", "key": "phase", "value": 3},
                {"delay": 0.0, "action": "camera.shake", "duration": 0.35, "intensity": 0.2},
                {
                    "delay": 0.1,
                    "action": "camera.move",
                    "offset": [-11.5, 0.0, 0.0],
                    "duration": 2.2,
                    "tween": True,
                },
                {
                    "delay": 0.2,
                    "action": "lighting.set",
                    "exposure": 0.88,
                    "dir_color": [0.55, 0.72, 1.0],
                    "dir_intensity": 1.05,
                    "ambient_scale": 0.62,
                    "duration": 1.8,
                },
                {
                    "delay": 1.2,
                    "action": "tile.set_state",
                    "region": "west_hidden_wing",
                    "restore_initial": True,
                    "visible": True,
                    "block_input": False,
                    "transition": {"type": "dissolve", "duration": 0.8},
                },
                {
                    "delay": 1.3,
                    "action": "visual_layer.set_active",
                    "layer": "phase3_west_monoliths",
                    "visible": True,
                    "transition": {"type": "dissolve", "duration": 0.9},
                },
                {
                    "delay": 1.4,
                    "action": "tile.set_tile_type",
                    "region": "west_heal_runes",
                    "tile_key": "tile_healing",
                    "height_type": "LOWLAND",
                    "buildable": "MELEE",
                    "passable": True,
                    "occupants": {"mode": "keep", "respawn_ratio": 1.0},
                    "transition": {"type": "dissolve", "duration": 0.4},
                },
            ],
        )
    )

    # Permanent sanctuary architectural props & atmospheric point lights
    for r, c in [(2, 13), (6, 13), (2, 21), (6, 21), (2, 8), (6, 8)]:
        b.place_prop("s_outworld_obejct_b7fd341af7", r, c, theme="rogue4_b-7")
    b.add_point_light((17 - (W - 1) * 0.5, 4 - (H - 1) * 0.5, -2.2), (1.0, 0.75, 0.35), intensity=2.8, range_=6.5)
    b.add_point_light((5 - (W - 1) * 0.5, 4 - (H - 1) * 0.5, -2.4), (0.45, 0.75, 1.0), intensity=3.6, range_=7.0)

    return b, lvl


def record_demo_2(slot: str = "demo_w2", *, renderer: str = "vulkan", lp_threads: int = 8) -> dict[str, Any]:
    b, lvl = build_demo_2()
    demo_dir, kf_dir, tmp_dir, warns, session = _prepare_demo_session(
        "demo_2", "demo_2_dual_sanctuary", b, lvl, slot=slot, seed=202, renderer=renderer, lp_threads=lp_threads,
    )
    kfs: list[dict[str, Any]] = []
    cam_log: list[dict[str, Any]] = []
    director_tel: dict[str, Any] = {}
    try:
        session.set_cost(99)
        session.step(frames=10, mode="realtime", include_trace=False)
        # Deploy defenders in both East Sanctuary and West Abyssal Wing
        _safe_deploy(session, "char_136_hsguma", 4, 14, "right")
        _safe_deploy(session, "char_180_amgoat", 2, 14, "right")
        _safe_deploy(session, "char_103_angel", 6, 14, "right")
        _safe_deploy(session, "char_202_demkni", 4, 7, "left")
        _safe_deploy(session, "char_172_svrash", 5, 7, "left")
        _safe_deploy(session, "char_147_shining", 2, 7, "left")

        mp4_path = demo_dir / "demo_2_dual_sanctuary.mp4"
        with BattleVideoRecorder(session, mp4_path, fps=15, step_sz=2, step_mode="realtime") as rec:
            # Phase 1 (0s .. 5.5s): East Sanctuary golden daylight combat
            rec.step(30)
            cam_log.append({"stage": "phase1_east", "pos": _read_camera_pos(session)})
            kfs.append(_save_kf(rec, kf_dir, "kf_01_phase1_east", "一阶段·白昼东圣殿（外环隐藏）"))
            rec.step(130)  # advance to ~5.7s

            # Phase 2 trigger (6.0s): capture quake, pit collapse, platform rise, altar dissolve & sunset
            rec.step(40)  # ~7.0s (mid-dissolve!)
            cam_log.append({"stage": "phase2_cataclysm", "pos": _read_camera_pos(session)})
            kfs.append(_save_kf(rec, kf_dir, "kf_02_phase2_cataclysm", "二阶段·震屏塌坑 + 升台 + 外环扩图 + 祭坛显现"))
            rec.step(140)  # ~11.7s

            # Phase 3 trigger (12.2s): smooth 2.2s camera pan across the dual arena to West Wing!
            rec.step(48)  # ~13.3s (mid-pan!)
            cam_log.append({"stage": "phase3_mid_pan", "pos": _read_camera_pos(session)})
            kfs.append(_save_kf(rec, kf_dir, "kf_03_phase3_pan", "三阶段·平滑横推镜头转场中"))
            rec.step(64)  # ~15.4s (west wing arrived + monoliths dissolved in + heal runes active!)
            cam_log.append({"stage": "phase3_west", "pos": _read_camera_pos(session)})
            kfs.append(_save_kf(rec, kf_dir, "kf_04_phase3_west", "三阶段·暗夜西秘境（圣环显形 + 医疗符文 + 双线激战）"))
            rec.step(110)  # ~19.1s combat finale

            st_resp = session.client.request({"cmd": "custom_map_status"}, timeout=10.0)
            director_tel = (st_resp.get("custom_map") or {}).get("director") or {}
            stats = rec.close()
    finally:
        session.close()
        _cleanup_demo_tmp(tmp_dir)

    meta = {
        "id": "demo_2_dual_sanctuary",
        "title": "Demo 2 · 24×9 双穹圣殿三阶段转场地图",
        "subtitle": "一阶段白昼东圣殿 → 二阶段震屏塌坑 / 升台 / 外环扩图 / 祭坛显现 → 三阶段平滑推镜切暗夜西秘境",
        "tags": ["24×9 双战区", "三阶段演进", "平滑推镜转场", "实时塌坑升台", "视觉层溶解", "昼夜光影切换"],
        "mp4": "demo_2_dual_sanctuary/demo_2_dual_sanctuary.mp4",
        "duration_sec": stats["game_duration_sec"],
        "size_mb": round(stats["mp4_bytes"] / (1024 * 1024), 2),
        "keyframes": kfs,
        "camera_log": cam_log,
        "director": director_tel,
        "warnings": warns,
    }
    (demo_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[demo_2] DONE {stats['mp4']} ({meta['duration_sec']}s, {meta['size_mb']} MB) cams={cam_log} director={director_tel}", flush=True)
    return meta


# ---------------------------------------------------------------------------
# DEMO 3: 28x14 Hybrid Giant Draggable Ocean + Multi-Phase Bridge & Deck Breach
# ---------------------------------------------------------------------------
def build_demo_3() -> tuple[CustomMapBuilder, CustomLevelBuilder]:
    W, H = 28, 14
    lvl = CustomLevelBuilder(W, H, level_id="demo_storm_archipelago_28x14")
    lvl.set_options(initial_cost=99, max_cost=99, life_points=10, character_limit=10)
    lvl.mount_camera("draggable", view_level=2, start_grid=(7, 15))

    # Entire 28x14 world is real Dossoles ocean!
    lvl.fill_rect(0, 0, H - 1, W - 1, "tile_deepwater")

    # Central Flagship Wooden Deck (cols 9..18, rows 4..9)
    lvl.fill_rect(4, 9, 9, 18, "tile_road")
    # Armored gunwale crate highlands along South (row 4) and North (row 9), leaving 2-tile boarding gates at cols 14..15
    lvl.fill_rect(4, 10, 4, 13, "tile_wall")
    lvl.fill_rect(4, 16, 4, 17, "tile_wall")
    lvl.fill_rect(9, 10, 9, 13, "tile_wall")
    lvl.fill_rect(9, 16, 9, 17, "tile_wall")
    # Stern command platform (Captain's helm + skylight hatch)
    lvl.fill_rect(6, 12, 7, 13, "tile_wall")
    # Blue gates at West stern of flagship
    lvl.set_tile(6, 9, "tile_end")
    lvl.set_tile(7, 9, "tile_end")

    # 3 Outer Pirate Boarding Skiffs: South (rows 0..1), East (cols 22..25), North (rows 12..13)
    lvl.fill_rect(0, 13, 1, 16, "tile_road")
    lvl.set_tile(0, 14, "tile_start")
    lvl.set_tile(0, 15, "tile_start")
    lvl.fill_rect(5, 22, 8, 25, "tile_road")
    lvl.fill_rect(5, 23, 5, 24, "tile_wall")
    lvl.fill_rect(8, 23, 8, 24, "tile_wall")
    lvl.set_tile(6, 25, "tile_start")
    lvl.set_tile(7, 25, "tile_start")
    lvl.fill_rect(12, 13, 13, 16, "tile_road")
    lvl.set_tile(13, 14, "tile_start")
    lvl.set_tile(13, 15, "tile_start")

    # Authentic `act39side` (出苍白海) 3D Suspension Rope Bridges (`tile_quicksand` modes 5..8 & 13..16,
    # spawning verbatim `map_057_tunnel_*_finished` & `_hook_finished` with iron grappling hooks clamped
    # onto the flagship deck edge and `in_rope_mark` safe walkability directly over turquoise ocean!):
    # - South suspension bridge (screen-bottom, rows 2->3 going UP onto row 4; collapses into sea at Phase 2!)
    for c in (14, 15):
        lvl.set_functional_tile(2, c, "tile_quicksand", blackboard={"dynamic": 5.0})
        lvl.set_functional_tile(3, c, "tile_quicksand", blackboard={"dynamic": 13.0})
    # - East main boarding suspension bridge (cols 21->20->19 going LEFT onto col 18!)
    for r in (6, 7):
        lvl.set_functional_tile(r, 21, "tile_quicksand", blackboard={"dynamic": 8.0})
        lvl.set_functional_tile(r, 20, "tile_quicksand", blackboard={"dynamic": 8.0})
        lvl.set_functional_tile(r, 19, "tile_quicksand", blackboard={"dynamic": 16.0})
    # - North suspension bridge (screen-top, rows 11->10 going DOWN onto row 9!)
    for c in (14, 15):
        lvl.set_functional_tile(11, c, "tile_quicksand", blackboard={"dynamic": 7.0})
        lvl.set_functional_tile(10, c, "tile_quicksand", blackboard={"dynamic": 15.0})

    lvl.add_enemy_ref("enemy_10043_sailor", level=0)
    lvl.add_enemy_ref("enemy_1006_shield", level=0)
    lvl.add_enemy_ref("enemy_1014_rogue", level=0)

    r_east = lvl.add_route(start=(6, 25), end=(6, 9), checkpoints=[(6, 21), (6, 18), (6, 16), (5, 13), (6, 10)])
    r_east2 = lvl.add_route(start=(7, 25), end=(7, 9), checkpoints=[(7, 21), (7, 18), (7, 16), (8, 13), (7, 10)])
    r_south = lvl.add_route(start=(0, 14), end=(6, 9), checkpoints=[(2, 14), (4, 14), (5, 14), (5, 11)])
    r_north = lvl.add_route(start=(13, 14), end=(7, 9), checkpoints=[(11, 14), (9, 14), (8, 14), (8, 11)])

    # Pirates & shieldguards marching across all 3 suspension bridges onto the flagship deck!
    lvl.add_spawn("enemy_10043_sailor", count=10, route_index=r_east, interval=1.1, pre_delay=0.0)
    lvl.add_spawn("enemy_1006_shield", count=6, route_index=r_east2, interval=1.8, pre_delay=0.2)
    lvl.add_spawn("enemy_1014_rogue", count=8, route_index=r_south, interval=1.2, pre_delay=0.0)
    lvl.add_spawn("enemy_10043_sailor", count=6, route_index=r_north, interval=1.6, pre_delay=0.4)

    b = (
        CustomMapBuilder.from_theme_pack("act39side", mode="standalone", map_size=(W, H))
        .mount_theme_pack("act12side")
        .mount_camera("draggable", view_level=2, start_grid=(7, 15))
        .add_water_region(
            0,
            0,
            H - 1,
            W - 1,
            water="MT_Dosshore_water_01",
            theme="act12side",
            surface_z=0.06,
            basin_depth=0.58,
        )
        # Hide solid slab beneath `tile_quicksand` so the official `act39side` 3D suspension rope bridges
        # (`map_057_tunnel_*_finished`) span directly over the shimmering turquoise ocean!
        .set_tile_key_style("tile_quicksand", {"hide_base_cell": True, "hide_base_surface": True})
        .apply_mood_preset("daylight_crisp")
        .apply_shadow_profile("outdoor_crisp")
        # Regions for Phase 2 Storm Deck Breach & TRUE South (screen-bottom) Suspension Bridge Destruction
        .define_region("deck_breach_holes", tiles=[[6, 16], [7, 16], [6, 17], [7, 17]])
        .define_region("south_bridge_collapse", rects=[[2, 14, 3, 15]])
        .define_region("emergency_heal_deck", tiles=[[5, 12], [8, 12]])
        # Phase 2 Cohesive Nautical Visual Layer (ship engine vents & coiled rigging — zero operator occlusion!)
        .add_visual_layer("storm_deck_fortifications", initial_visible=False)
        .add_prop_to_layer("storm_deck_fortifications", "s_outworld_engineb_5dd5e076ec", 4, 11, theme="act39side")
        .add_prop_to_layer("storm_deck_fortifications", "s_outworld_engineb_5dd5e076ec", 9, 11, theme="act39side")
        .add_prop_to_layer("storm_deck_fortifications", "s_outworld_barrels_c813a4738c", 4, 17, theme="act39side")
        .add_prop_to_layer("storm_deck_fortifications", "s_outworld_barrels_c813a4738c", 9, 17, theme="act39side")
        .set_var("phase", 1)
        # Rule 1 (t=7.2s): Storm hits -> center deck breaches into turquoise sea + South suspension bridge snaps!
        .add_director_rule(
            "phase2_storm_breach",
            on={"event": "time", "at": 7.2},
            do=[
                {"delay": 0.0, "action": "var.set", "key": "phase", "value": 2},
                {"delay": 0.0, "action": "camera.shake", "duration": 0.65, "intensity": 0.35},
                {
                    "delay": 0.0,
                    "action": "lighting.set",
                    "exposure": 0.82,
                    "dir_color": [0.50, 0.70, 1.0],
                    "dir_intensity": 0.95,
                    "ambient_scale": 0.60,
                    "duration": 1.2,
                },
                {
                    "delay": 0.15,
                    "action": "tile.set_tile_type",
                    "region": "deck_breach_holes",
                    "tile_key": "tile_hole",
                    "height_type": "LOWLAND",
                    "buildable": "NONE",
                    "passable": True,
                    "occupants": {"mode": "keep", "respawn_ratio": 1.0},
                    "transition": {"type": "dissolve", "duration": 0.5},
                },
                # Step 1: Replace `tile_quicksand` bridge with `tile_deepwater` -> clears native suspension bridge & drops enemies!
                {
                    "delay": 0.2,
                    "action": "tile.set_tile_type",
                    "region": "south_bridge_collapse",
                    "tile_key": "tile_deepwater",
                    "height_type": "LOWLAND",
                    "buildable": "NONE",
                    "passable": False,
                    "occupants": {"mode": "kill", "respawn_ratio": 1.0},
                    "transition": {"type": "instant", "duration": 0.0},
                },
                # Step 2: Hide rebuilt solid cell mesh so pure shimmering turquoise sea opens up!
                {
                    "delay": 0.25,
                    "action": "tile.set_state",
                    "region": "south_bridge_collapse",
                    "buildable": "NONE",
                    "passable": False,
                    "visible": False,
                    "block_input": True,
                    "transition": {"type": "dissolve", "duration": 0.45},
                },
                {
                    "delay": 0.3,
                    "action": "visual_layer.set_active",
                    "layer": "storm_deck_fortifications",
                    "visible": True,
                    "transition": {"type": "dissolve", "duration": 0.75},
                },
                {
                    "delay": 0.35,
                    "action": "tile.set_tile_type",
                    "region": "emergency_heal_deck",
                    "tile_key": "tile_healing",
                    "height_type": "LOWLAND",
                    "buildable": "MELEE",
                    "passable": True,
                    "occupants": {"mode": "keep", "respawn_ratio": 1.0},
                    "transition": {"type": "dissolve", "duration": 0.4},
                },
            ],
        )
        # Rule 2 (t=14.2s): Storm clears into warm balanced sunrise over the turquoise sea!
        .add_director_rule(
            "phase3_dawn_clear",
            on={"event": "time", "at": 14.2},
            do=[
                {"delay": 0.0, "action": "var.set", "key": "phase", "value": 3},
                {
                    "delay": 0.0,
                    "action": "lighting.set",
                    "exposure": 1.00,
                    "dir_color": [1.0, 0.89, 0.74],
                    "dir_intensity": 1.22,
                    "ambient_scale": 0.84,
                    "duration": 1.6,
                },
            ],
        )
    )

    # Cohesive `act39side` (出苍白海) nautical ship props across flagship & boarding skiffs
    for c in (10, 12, 16):
        b.place_prop("s_outworld_fenceb_e18044db60", 4, c, theme="act39side")
        b.place_prop("s_outworld_fenceb_e18044db60", 9, c, theme="act39side")
    b.place_prop("s_outworld_rudder_c50fa03051", 6, 12, theme="act39side")
    b.place_prop("s_outworld_cabinb_967d4c68bc", 7, 12, theme="act39side")
    b.place_prop("s_outworld_roller_c3f2586719", 4, 16, theme="act39side")
    b.place_prop("s_outworld_roller_c3f2586719", 9, 16, theme="act39side")
    for r, c in [(5, 23), (8, 23)]:
        b.place_prop("s_outworld_barrels_c813a4738c", r, c, theme="act39side")
    b.add_point_light((12 - (W - 1) * 0.5, 6 - (H - 1) * 0.5, -2.2), (1.0, 0.72, 0.36), intensity=2.4, range_=6.5)
    b.add_point_light((20 - (W - 1) * 0.5, 6 - (H - 1) * 0.5, -2.0), (0.45, 0.90, 1.0), intensity=2.0, range_=6.0)

    return b, lvl


def record_demo_3(slot: str = "demo_w3", *, renderer: str = "vulkan", lp_threads: int = 8) -> dict[str, Any]:
    b, lvl = build_demo_3()
    demo_dir, kf_dir, tmp_dir, warns, session = _prepare_demo_session(
        "demo_3", "demo_3_storm_archipelago", b, lvl, slot=slot, seed=303, renderer=renderer, lp_threads=lp_threads,
    )
    kfs: list[dict[str, Any]] = []
    cam_log: list[dict[str, Any]] = []
    director_tel: dict[str, Any] = {}
    mouse: X11MouseDriver | None = None
    try:
        session.set_cost(99)
        session.step(frames=12, mode="realtime", include_trace=False)
        _safe_deploy(session, "char_136_hsguma", 5, 14, "right")
        _safe_deploy(session, "char_202_demkni", 8, 14, "right")
        _safe_deploy(session, "char_180_amgoat", 4, 13, "right")
        _safe_deploy(session, "char_103_angel", 9, 13, "right")
        _safe_deploy(session, "char_172_svrash", 6, 11, "right")
        _safe_deploy(session, "char_017_huang", 7, 11, "right")
        # Let opening route preview finish so pirates are already advancing toward the suspension bridges!
        session.step(frames=56, mode="realtime", include_trace=False)

        assert session.display is not None
        mouse = X11MouseDriver(session.display)
        mp4_path = demo_dir / "demo_3_storm_archipelago.mp4"
        with BattleVideoRecorder(session, mp4_path, fps=15, step_sz=2, step_mode="realtime") as rec:
            cam_log.append({"stage": "phase1_deck", "pos": _read_camera_pos(session)})
            # Drag East immediately to watch pirates marching across the `act39side` 3D suspension rope bridge!
            mouse.drag_recorded(rec, 920, 380, 480, 380, video_frames=22, game_frames_per_step=2)
            rec.step(42)
            kfs.append(_save_kf(rec, kf_dir, "kf_01_sunny_bridges", "一阶段·出苍白海木质战船与3D悬索桥登船"))
            # Drag back to central main deck just as Phase 2 Storm Breach hits at t=7.2s!
            mouse.drag_recorded(rec, 480, 380, 920, 380, video_frames=22, game_frames_per_step=2)
            rec.step(46)  # advances past t=7.2s Phase 2 Storm Breach + South suspension bridge snap!

            kfs.append(_save_kf(rec, kf_dir, "kf_02_storm_breach", "二阶段·暴风夜袭 + 甲板破开露海 + 南悬索桥崩断"))
            rec.step(36)

            # Live X11 mouse drag inspecting the truly collapsed South suspension bridge (screen-bottom open sea gap!)
            mouse.drag_recorded(rec, 640, 480, 640, 220, video_frames=20, game_frames_per_step=2)
            cam_log.append({"stage": "inspect_south_collapse", "pos": _read_camera_pos(session)})
            kfs.append(_save_kf(rec, kf_dir, "kf_03_drag_inspect", "实机鼠标拖拽向南巡视崩断成海面的南悬索桥缺口"))
            rec.step(34)

            # Drag back & zoom out to view_level=4 as Phase 3 balanced golden dawn clears the storm!
            mouse.drag_recorded(rec, 640, 260, 640, 460, video_frames=18, game_frames_per_step=2)
            _set_draggable_view_level(session, 4)
            rec.step(64)
            cam_log.append({"stage": "phase3_dawn_overview", "pos": _read_camera_pos(session)})
            kfs.append(_save_kf(rec, kf_dir, "kf_04_dawn_overview", "三阶段·暴风放晴 + 广角俯瞰战船与双侧悬索桥全景"))
            rec.step(28)

            st_resp = session.client.request({"cmd": "custom_map_status"}, timeout=10.0)
            director_tel = (st_resp.get("custom_map") or {}).get("director") or {}
            stats = rec.close()
    finally:
        if mouse is not None:
            mouse.close()
        session.close()
        _cleanup_demo_tmp(tmp_dir)

    meta = {
        "id": "demo_3_storm_archipelago",
        "title": "Demo 3 · 28×14 海上战船悬索桥攻防（拖拽大地图 × 多阶段风暴破损）",
        "subtitle": "出苍白海木质旗舰 × 多索雷斯真实碧海 + 原版 3D 悬索桥接舷登船 + 实机鼠标拖拽 + 二阶段暴风夜甲板破开露海/南悬索桥崩断 + 三阶段放晴全景俯瞰",
        "tags": ["28×14 海上旗舰", "出苍白海 3D 悬索桥", "拖拽 × 多阶段融合", "真实环绕海面", "甲板破损断桥"],
        "mp4": "demo_3_storm_archipelago/demo_3_storm_archipelago.mp4",
        "duration_sec": stats["game_duration_sec"],
        "size_mb": round(stats["mp4_bytes"] / (1024 * 1024), 2),
        "keyframes": kfs,
        "camera_log": cam_log,
        "director": director_tel,
        "warnings": warns,
    }
    (demo_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[demo_3] DONE {stats['mp4']} ({meta['duration_sec']}s, {meta['size_mb']} MB) director={director_tel}", flush=True)
    return meta


# ---------------------------------------------------------------------------
# Unified Dark-Mode HTML5 Video Showcase Page
# ---------------------------------------------------------------------------
def build_showcase_html() -> Path:
    metas: list[dict[str, Any]] = []
    for sub in ("demo_1_giant_biomes", "demo_2_dual_sanctuary", "demo_3_storm_archipelago"):
        mp = OUT_ROOT / sub / "meta.json"
        if mp.is_file():
            metas.append(json.loads(mp.read_text(encoding="utf-8")))

    bust = int(time.time())
    cards_html: list[str] = []
    for m in metas:
        tags_html = "".join(f'<span class="tag">{html.escape(t)}</span>' for t in m.get("tags", []))
        kfs_html = "".join(
            f'''<div class="kf" onclick="openLightbox(this.querySelector('img').src, this.dataset.cap)" data-cap="{html.escape(kf["caption"])}">
              <img src="dynamic_demos/{html.escape(kf["file"])}?v={bust}" loading="lazy" alt="">
              <div class="kf-cap"><span class="kf-t">{kf["time_sec"]}s</span> {html.escape(kf["caption"])}</div>
            </div>'''
            for kf in m.get("keyframes", [])
        )
        cards_html.append(
            f'''<section class="card">
              <div class="card-head">
                <div>
                  <h2>{html.escape(m["title"])}</h2>
                  <p class="sub">{html.escape(m["subtitle"])}</p>
                </div>
                <div class="meta-pill">{m.get("duration_sec", 0)}s · {m.get("size_mb", 0)} MB</div>
              </div>
              <div class="tags">{tags_html}</div>
              <div class="video-wrap">
                <video controls preload="metadata" playsinline poster="dynamic_demos/{html.escape(m["keyframes"][0]["file"])}?v={bust}">
                  <source src="dynamic_demos/{html.escape(m["mp4"])}?v={bust}" type="video/mp4">
                </video>
              </div>
              <div class="kf-grid">{kfs_html}</div>
            </section>'''
        )

    page = f'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>超大自由拖拽地图 × 多阶段动态地图 实机录制演示</title>
<style>
  :root {{ --bg:#0b0f17; --card:#121926; --border:#233147; --text:#e6edf3; --muted:#8fa2bc; --accent:#38bdf8; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--text); font-family:system-ui,-apple-system,sans-serif; padding:28px 20px 60px; }}
  .wrap {{ max-width:1180px; margin:0 auto; }}
  header {{ display:flex; align-items:flex-end; justify-content:space-between; gap:16px; margin-bottom:24px; border-bottom:1px solid var(--border); padding-bottom:16px; flex-wrap:wrap; }}
  h1 {{ margin:0; font-size:22px; font-weight:700; }}
  .h-sub {{ margin:6px 0 0; color:var(--muted); font-size:13px; }}
  .nav-links a {{ color:var(--accent); text-decoration:none; font-size:13px; margin-left:14px; }}
  .nav-links a:hover {{ text-decoration:underline; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:14px; padding:20px; margin-bottom:24px; }}
  .card-head {{ display:flex; justify-content:space-between; align-items:flex-start; gap:12px; flex-wrap:wrap; }}
  .card h2 {{ margin:0; font-size:17px; }}
  .sub {{ margin:6px 0 0; color:var(--muted); font-size:13px; line-height:1.5; }}
  .meta-pill {{ padding:4px 10px; border-radius:999px; background:#0c1320; border:1px solid var(--border); color:#93c5fd; font-size:12px; white-space:nowrap; }}
  .tags {{ display:flex; flex-wrap:wrap; gap:6px; margin:12px 0 14px; }}
  .tag {{ font-size:11px; padding:3px 9px; border-radius:999px; background:#182438; border:1px solid #2b3e5c; color:#cbd5e1; }}
  .video-wrap {{ border-radius:10px; overflow:hidden; background:#05070c; border:1px solid #1e2a3d; }}
  video {{ width:100%; display:block; max-height:620px; background:#000; }}
  .kf-grid {{ display:grid; grid-template-columns:repeat(4, 1fr); gap:10px; margin-top:14px; }}
  @media (max-width:860px) {{ .kf-grid {{ grid-template-columns:repeat(2, 1fr); }} }}
  .kf {{ background:#0d131e; border:1px solid #202d42; border-radius:8px; overflow:hidden; cursor:zoom-in; transition:border-color .15s; }}
  .kf:hover {{ border-color:var(--accent); }}
  .kf img {{ width:100%; aspect-ratio:16/9; object-fit:cover; display:block; }}
  .kf-cap {{ padding:6px 8px; font-size:11px; color:#cbd5e1; line-height:1.35; }}
  .kf-t {{ color:var(--accent); font-weight:600; margin-right:4px; }}
  #lb {{ position:fixed; inset:0; background:rgba(4,7,12,.92); display:none; align-items:center; justify-content:center; flex-direction:column; gap:12px; z-index:99; padding:24px; }}
  #lb.open {{ display:flex; }}
  #lb img {{ max-width:94vw; max-height:84vh; border-radius:8px; border:1px solid var(--border); }}
  #lb-cap {{ color:#e2e8f0; font-size:14px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>超大自由拖拽地图 × 多阶段动态地图 · 实机视频演示</h1>
      <p class="h-sub">实机录制（1280×696 · 15fps MP4）</p>
    </div>
    <div class="nav-links">
      <a href="/editor/">打开地图编辑器</a>
      <a href="mechanics_demo.html">机制展厅</a>
    </div>
  </header>
  {"".join(cards_html)}
</div>
<div id="lb" onclick="this.classList.remove('open')">
  <img id="lb-img" src="" alt="">
  <div id="lb-cap"></div>
</div>
<script>
function openLightbox(src, cap) {{
  document.getElementById('lb-img').src = src;
  document.getElementById('lb-cap').textContent = cap || '';
  document.getElementById('lb').classList.add('open');
}}
window.addEventListener('keydown', e => {{ if (e.key === 'Escape') document.getElementById('lb').classList.remove('open'); }});
</script>
</body>
</html>
'''
    out_html = OUT_ROOT.parent / "dynamic_demos.html"
    out_html.write_text(page, encoding="utf-8")
    # Also write index.html inside dynamic_demos/ redirecting cleanly
    (OUT_ROOT / "index.html").write_text(
        '<meta http-equiv="refresh" content="0;url=../dynamic_demos.html">',
        encoding="utf-8",
    )
    print(f"[showcase] Wrote {out_html} ({len(metas)} demos)", flush=True)
    return out_html


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", choices=["1", "2", "3", "all"], default="all")
    ap.add_argument("--slot", default=None)
    ap.add_argument("--renderer", choices=["vulkan", "gl"], default="vulkan")
    ap.add_argument("--lp-threads", type=int, default=8)
    ap.add_argument("--build-html", action="store_true")
    args = ap.parse_args()

    if args.build_html:
        build_showcase_html()
        return 0

    if args.demo in ("1", "all"):
        record_demo_1(slot=args.slot or "demo_w1", renderer=args.renderer, lp_threads=args.lp_threads)
    if args.demo in ("2", "all"):
        record_demo_2(slot=args.slot or "demo_w2", renderer=args.renderer, lp_threads=args.lp_threads)
    if args.demo in ("3", "all"):
        record_demo_3(slot=args.slot or "demo_w3", renderer=args.renderer, lp_threads=args.lp_threads)
    build_showcase_html()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
