"""Deterministic Linux real-Unity MP4 recorder for ark-battle.

Captures real Unity GUI frames directly from Xvfb via libX11 `XGetImage` and pipes
raw `bgr0` frames (explicitly ignoring the premultiplied-alpha framebuffer byte so
Unity Spine pixels never turn transparent/white) into a single persistent `ffmpeg`
H.264 encoder, using single-render deterministic `step(step_sz, mode="fast")` stepping.
"""

from __future__ import annotations

import ctypes
import html as _html
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from typing import TYPE_CHECKING, Any, Callable

from PIL import Image

if TYPE_CHECKING:
    from arkbattle.session import BattleSession

_ZPIXMAP = 2
_ALL_PLANES = 0xFFFFFFFF


class _XImage(ctypes.Structure):
    _fields_ = [
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("xoffset", ctypes.c_int),
        ("format", ctypes.c_int),
        ("data", ctypes.c_void_p),
        ("byte_order", ctypes.c_int),
        ("bitmap_unit", ctypes.c_int),
        ("bitmap_bit_order", ctypes.c_int),
        ("bitmap_pad", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("bytes_per_line", ctypes.c_int),
        ("bits_per_pixel", ctypes.c_int),
        ("red_mask", ctypes.c_ulong),
        ("green_mask", ctypes.c_ulong),
        ("blue_mask", ctypes.c_ulong),
        ("obdata", ctypes.c_void_p),
    ]


_LIBX11: ctypes.CDLL | None = None


def _get_libx11() -> ctypes.CDLL:
    global _LIBX11
    if _LIBX11 is None:
        lib = ctypes.CDLL("libX11.so.6")
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        lib.XDefaultRootWindow.restype = ctypes.c_ulong
        lib.XGetImage.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_ulong,
            ctypes.c_int,
        ]
        lib.XGetImage.restype = ctypes.POINTER(_XImage)
        lib.XDestroyImage.argtypes = [ctypes.POINTER(_XImage)]
        lib.XDestroyImage.restype = ctypes.c_int
        lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        lib.XCloseDisplay.restype = ctypes.c_int
        _LIBX11 = lib
    return _LIBX11


def default_gui_lp_threads() -> int:
    """Default Lavapipe worker thread count tuned for headless CPU rendering."""
    cpus = os.cpu_count() or 8
    return max(4, min(24, cpus))


class X11FrameGrabber:
    """Zero-subprocess libX11 framebuffer grabber returning opaque `bgr0` pixels."""

    def __init__(
        self,
        display: str,
        *,
        x: int = 0,
        y: int = 24,
        width: int = 1280,
        height: int = 696,
    ):
        self.display = str(display)
        self.x = int(x)
        self.y = int(y)
        # H.264 yuv420p requires even dimensions
        self.width = int(width) & ~1
        self.height = int(height) & ~1
        if self.width <= 0 or self.height <= 0:
            raise ValueError(f"Invalid capture size: {self.width}x{self.height}")
        self._lib = _get_libx11()
        self._dpy = self._lib.XOpenDisplay(self.display.encode("utf-8"))
        if not self._dpy:
            raise RuntimeError(f"XOpenDisplay({self.display!r}) failed")
        self._root = self._lib.XDefaultRootWindow(self._dpy)

    def close(self) -> None:
        if getattr(self, "_dpy", None):
            try:
                self._lib.XCloseDisplay(self._dpy)
            finally:
                self._dpy = None

    def __enter__(self) -> X11FrameGrabber:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def grab_bgr0(self) -> bytes:
        if not self._dpy:
            raise RuntimeError("X11FrameGrabber is already closed")
        img = self._lib.XGetImage(
            self._dpy,
            self._root,
            self.x,
            self.y,
            self.width,
            self.height,
            _ALL_PLANES,
            _ZPIXMAP,
        )
        if not img:
            raise RuntimeError(
                f"XGetImage({self.display}, {self.x},{self.y} {self.width}x{self.height}) returned NULL"
            )
        try:
            row_stride = int(img.contents.bytes_per_line)
            tight_stride = self.width * 4
            raw = ctypes.string_at(img.contents.data, self.height * row_stride)
            if row_stride == tight_stride:
                return raw
            out = bytearray(self.height * tight_stride)
            for r in range(self.height):
                src_off = r * row_stride
                dst_off = r * tight_stride
                out[dst_off : dst_off + tight_stride] = raw[src_off : src_off + tight_stride]
            return bytes(out)
        finally:
            self._lib.XDestroyImage(img)

    def to_image(self, raw_bgr0: bytes | None = None) -> Image.Image:
        buf = raw_bgr0 if raw_bgr0 is not None else self.grab_bgr0()
        # Pillow "BGRX" reads 4-byte B,G,R,ignored into opaque RGB, ignoring Unity Spine alpha=0
        return Image.frombuffer("RGB", (self.width, self.height), buf, "raw", "BGRX", 0, 1).copy()

    def save_png(self, output_path: str | Path, raw_bgr0: bytes | None = None) -> Path:
        out = Path(output_path).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        self.to_image(raw_bgr0).save(out, format="PNG")
        return out


class BattleVideoRecorder:
    """Streaming H.264 MP4 recorder attached to a live GUI `BattleSession`."""

    def __init__(
        self,
        session: BattleSession,
        output_mp4: str | Path,
        *,
        fps: int = 15,
        step_sz: int | None = None,
        step_mode: str = "realtime",
        crop_titlebar: bool = True,
        titlebar_height: int = 24,
        crf: int = 20,
        preset: str = "fast",
        keyframes: list[int] | dict[int, str] | None = None,
        keyframe_dir: str | Path | None = None,
        keyframe_prefix: str = "frame",
    ):
        if session.headless or not session.display:
            raise RuntimeError("BattleVideoRecorder requires a GUI BattleSession (headless=False)")
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("ffmpeg not found on PATH")

        self.session = session
        self.output_mp4 = Path(output_mp4).resolve()
        self.output_mp4.parent.mkdir(parents=True, exist_ok=True)
        self.fps = max(1, min(30, int(fps)))
        self.step_sz = int(step_sz) if step_sz is not None else max(1, round(30 / self.fps))
        self.step_mode = str(step_mode)
        self.crf = int(crf)
        self.preset = str(preset)

        win_w, win_h = getattr(session, "window_size", (1280, 720))
        y_off = int(titlebar_height) if crop_titlebar else 0
        cap_w = int(win_w) & ~1
        cap_h = max(2, (int(win_h) - y_off) & ~1)

        self._ffmpeg_bin = ffmpeg
        self._grabber = X11FrameGrabber(
            session.display,
            x=0,
            y=y_off,
            width=cap_w,
            height=cap_h,
        )
        self.width = self._grabber.width
        self.height = self._grabber.height

        self._keyframe_dir = Path(keyframe_dir).resolve() if keyframe_dir else self.output_mp4.parent
        self._keyframe_prefix = keyframe_prefix
        if isinstance(keyframes, dict):
            self._keyframe_map: dict[int, str] = {int(k): str(v) for k, v in keyframes.items()}
        elif keyframes:
            self._keyframe_map = {int(k): "" for k in keyframes}
        else:
            self._keyframe_map = {}

        self._saved_keyframes: list[dict[str, Any]] = []
        self._render_step_ms: list[float] = []
        self._grab_encode_ms: list[float] = []
        self.captured_frames = 0
        self.game_frames_recorded = 0
        self._t_start = time.monotonic()
        self._t_end: float | None = None
        self._closed = False
        self._capture_dt_locked = False
        # Lock Unity's deterministic capture clock (Time.captureDeltaTime = Time.fixedDeltaTime)
        # so software-rendered frame latency (e.g. 250-400ms Lavapipe/llvmpipe) never stretches
        # Time.deltaTime into 8x-10x fast-forward for ParticleSystems, Animators, and VFX.
        self.session.set_capture_delta_time(use_fixed_dt=True)
        self._capture_dt_locked = True

        self._proc = subprocess.Popen(
            [
                self._ffmpeg_bin,
                "-y",
                "-loglevel",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "bgr0",
                "-s",
                f"{self.width}x{self.height}",
                "-r",
                str(self.fps),
                "-i",
                "pipe:0",
                "-c:v",
                "libx264",
                "-preset",
                self.preset,
                "-crf",
                str(self.crf),
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(self.output_mp4),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

    def __enter__(self) -> BattleVideoRecorder:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def capture(self, *, save_png: str | Path | None = None, caption: str = "") -> int:
        """Grab current Unity framebuffer and encode 1 video frame."""
        if self._closed or self._proc.stdin is None:
            raise RuntimeError("BattleVideoRecorder is already closed")
        t0 = time.monotonic()
        raw = self._grabber.grab_bgr0()
        self._proc.stdin.write(raw)
        idx = self.captured_frames
        self.captured_frames += 1

        png_out: Path | None = None
        cap_text = caption
        if save_png is not None:
            png_out = self._grabber.save_png(save_png, raw)
        elif idx in self._keyframe_map:
            cap_text = cap_text or self._keyframe_map[idx]
            png_out = self._grabber.save_png(
                self._keyframe_dir / f"{self._keyframe_prefix}_{idx:03d}.png",
                raw,
            )
        if png_out is not None:
            self._saved_keyframes.append(
                {
                    "video_frame": idx,
                    "time_sec": round(idx / self.fps, 2),
                    "file": png_out.name,
                    "path": str(png_out),
                    "caption": cap_text,
                }
            )
        self._grab_encode_ms.append((time.monotonic() - t0) * 1000.0)
        return idx

    def step(
        self,
        game_frames: int,
        *,
        on_frame: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Advance `game_frames` (30Hz) and record each rendered video frame (`realtime` ticks DOTween/VFX)."""
        remaining = max(0, int(game_frames))
        start_captured = self.captured_frames
        while remaining > 0:
            chunk = min(self.step_sz, remaining)
            t0 = time.monotonic()
            self.session.step(frames=chunk, mode=self.step_mode, include_trace=False)
            self._render_step_ms.append((time.monotonic() - t0) * 1000.0)
            self.game_frames_recorded += chunk
            remaining -= chunk
            vidx = self.capture()
            if on_frame is not None:
                on_frame(vidx, self.game_frames_recorded)
        return {
            "recorded_video_frames": self.captured_frames - start_captured,
            "total_video_frames": self.captured_frames,
            "total_game_frames": self.game_frames_recorded,
        }

    def record_seconds(
        self,
        duration_sec: float,
        *,
        on_frame: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        return self.step(max(1, int(round(duration_sec * 30.0))), on_frame=on_frame)

    def close(self) -> dict[str, Any]:
        if not self._closed:
            self._closed = True
            stderr_msg = ""
            try:
                if self._proc.stdin is not None:
                    self._proc.stdin.close()
                    self._proc.stdin = None
                err_b = self._proc.stderr.read() if self._proc.stderr is not None else b""
                self._proc.wait(timeout=30)
                if err_b:
                    stderr_msg = err_b.decode("utf-8", errors="replace").strip()
            finally:
                if self._capture_dt_locked:
                    self._capture_dt_locked = False
                    self.session.set_capture_delta_time(0.0)
                self._grabber.close()
                self._t_end = time.monotonic()
            if self._proc.returncode != 0:
                raise RuntimeError(f"ffmpeg exited with {self._proc.returncode}: {stderr_msg}")
        return self.stats()

    def stats(self) -> dict[str, Any]:
        end_t = self._t_end if self._t_end is not None else time.monotonic()
        mp4_bytes = self.output_mp4.stat().st_size if self.output_mp4.is_file() else 0
        avg_render = (
            round(sum(self._render_step_ms) / len(self._render_step_ms), 1)
            if self._render_step_ms
            else 0.0
        )
        avg_grab = (
            round(sum(self._grab_encode_ms) / len(self._grab_encode_ms), 1)
            if self._grab_encode_ms
            else 0.0
        )
        renderer_label = getattr(self.session, "renderer", "vulkan")
        lp_threads = getattr(self.session, "lp_threads", default_gui_lp_threads())
        renderer_desc = (
            f"WineD3D Vulkan + Mesa Lavapipe ({lp_threads} threads, bgr0)"
            if renderer_label == "vulkan"
            else f"WineD3D OpenGL + llvmpipe ({lp_threads} threads, bgr0)"
        )
        return {
            "renderer": renderer_desc,
            "mp4": str(self.output_mp4),
            "mp4_name": self.output_mp4.name,
            "mp4_bytes": mp4_bytes,
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
            "step_sz": self.step_sz,
            "captured_frames": self.captured_frames,
            "game_frames_recorded": self.game_frames_recorded,
            "game_duration_sec": round(self.captured_frames / self.fps, 2),
            "record_wall_sec": round(end_t - self._t_start, 2),
            "avg_render_step_ms": avg_render,
            "avg_grab_encode_ms": avg_grab,
            "keyframes": list(self._saved_keyframes),
        }


def write_video_preview_html(
    out_dir: str | Path,
    report: dict[str, Any],
    *,
    title: str = "ArkBattle Linux 真 Unity 实机录制预览",
    subtitle: str = "",
    report_filename: str = "perf_report.json",
    html_filename: str = "index.html",
) -> tuple[Path, Path]:
    """Write `perf_report.json` and a responsive dark-mode HTML5 video player into `out_dir`."""
    dest = Path(out_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    report_path = dest / report_filename
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    mp4_name = report.get("mp4_name") or Path(str(report.get("mp4") or "preview.mp4")).name
    cache_bust = int(time.time())
    keyframes = report.get("keyframes") or []
    kf_html_parts = []
    for kf in keyframes:
        fname = _html.escape(str(kf.get("file") or ""))
        cap = _html.escape(
            str(kf.get("caption") or f"t ≈ {kf.get('time_sec', 0)}s (video frame #{kf.get('video_frame', 0)})")
        )
        kf_html_parts.append(f'      <div><img src="{fname}?v={cache_bust}" /><div class="cap">{cap}</div></div>')
    kf_section = ""
    if kf_html_parts:
        kf_section = (
            '  <div class="card">\n'
            '    <b>关键帧直出截图</b>\n'
            '    <div class="frames">\n'
            + "\n".join(kf_html_parts)
            + "\n    </div>\n  </div>\n"
        )

    esc_title = _html.escape(title)
    esc_sub = subtitle  # caller may pass formatted HTML or plain text
    esc_mp4 = _html.escape(mp4_name)
    esc_rep = _html.escape(report_filename)
    dim_label = f"{report.get('width', 1280)}×{report.get('height', 696)}"

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{esc_title}</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{
    margin: 0; padding: 20px; background: #0d1117; color: #e6edf3;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  }}
  .wrap {{ max-width: 1280px; margin: 0 auto; }}
  h1 {{ margin: 0 0 8px; font-size: 20px; }}
  .sub {{ color: #8b949e; font-size: 13px; margin-bottom: 16px; line-height: 1.5; }}
  .card {{
    background: #161b22; border: 1px solid #30363d; border-radius: 10px;
    padding: 16px; margin-bottom: 16px;
  }}
  video {{
    width: 100%; max-height: 72vh; background: #000; border-radius: 8px; display: block;
  }}
  .controls {{
    display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 12px;
  }}
  button, a.btn {{
    background: #21262d; color: #e6edf3; border: 1px solid #30363d;
    border-radius: 6px; padding: 6px 12px; font-size: 13px; cursor: pointer;
    text-decoration: none;
  }}
  button:hover, a.btn:hover {{ background: #30363d; }}
  button.active {{ background: #1f6feb; border-color: #388bfd; }}
  .grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 10px; margin-top: 10px;
  }}
  .stat {{
    background: #0d1117; border: 1px solid #21262d; border-radius: 8px; padding: 10px;
  }}
  .stat .k {{ color: #8b949e; font-size: 12px; }}
  .stat .v {{ font-size: 18px; font-weight: 600; margin-top: 2px; color: #58a6ff; }}
  .frames {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
    gap: 12px; margin-top: 10px;
  }}
  .frames img {{ width: 100%; border-radius: 6px; border: 1px solid #30363d; display: block; }}
  .cap {{ font-size: 12px; color: #8b949e; margin-top: 4px; }}
  pre {{
    background: #0d1117; padding: 10px; border-radius: 6px; overflow: auto;
    font-size: 12px; color: #c9d1d9; margin: 10px 0 0; max-height: 360px;
  }}
</style>
</head>
<body>
<div class="wrap">
  <h1>{esc_title}</h1>
  <div class="sub">{esc_sub}</div>

  <div class="card">
    <video id="vid" controls autoplay loop muted playsinline src="{esc_mp4}?v={cache_bust}"></video>
    <div class="controls">
      <span>倍速：</span>
      <button onclick="setRate(0.25, this)">0.25x 慢放</button>
      <button onclick="setRate(0.5, this)">0.5x</button>
      <button class="active" onclick="setRate(1.0, this)">1.0x 原速</button>
      <button onclick="setRate(1.5, this)">1.5x</button>
      <a class="btn" href="{esc_mp4}" download>下载 MP4</a>
    </div>
  </div>

  <div class="card">
    <b>录制性能数据</b>
    <div id="stats" class="grid"></div>
    <pre id="raw">Loading {esc_rep} ...</pre>
  </div>

{kf_section}</div>
<script>
const vid = document.getElementById('vid');
function setRate(r, btn) {{
  vid.playbackRate = r;
  document.querySelectorAll('.controls button').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
}}
fetch('{esc_rep}?t=' + Date.now()).then(r => r.json()).then(d => {{
  const mb = (d.mp4_bytes / (1024 * 1024)).toFixed(2);
  const items = [
    ['视频时长 / 帧率', `${{d.game_duration_sec}}s @ ${{d.fps}}fps (${{d.captured_frames}} 帧)`],
    ['MP4 大小', `${{mb}} MB ({dim_label} H.264)`],
    ['冷启动耗时', d.startup_sec != null ? `${{d.startup_sec}}s` : '—'],
    ['快进预热耗时', d.warmup_sec != null ? `${{d.warmup_sec}}s` : '—'],
    ['录制阶段耗时', `${{d.record_wall_sec}}s` + (d.total_wall_sec != null ? ` (总计 ${{d.total_wall_sec}}s)` : '')],
    ['单帧渲染 / 抓编', `${{d.avg_render_step_ms}}ms / ${{d.avg_grab_encode_ms}}ms`],
  ];
  document.getElementById('stats').innerHTML = items.map(
    ([k, v]) => `<div class="stat"><div class="k">${{k}}</div><div class="v">${{v}}</div></div>`
  ).join('');
  document.getElementById('raw').textContent = JSON.stringify(d, null, 2);
}});
</script>
</body>
</html>
"""
    html_path = dest / html_filename
    html_path.write_text(page, encoding="utf-8")
    return html_path, report_path


def run_battle_actions(
    session: BattleSession,
    actions: list[dict[str, Any]],
    *,
    recorder: BattleVideoRecorder | None = None,
) -> list[dict[str, Any]]:
    """Execute a sorted list of frame-scheduled actions (`deploy`, `skill`, `retreat`, `step`, `dp`).

    Each action dict has `frame` (absolute 30Hz battle frame) or `wait` (relative frames),
    plus `op`:
      - `deploy`: `{op: "deploy", char: "...", row: r, col: c, dir: "RIGHT"}`
      - `skill`: `{op: "skill", char: "..."}` (or `uid: N`)
      - `retreat`: `{op: "retreat", char: "..."}` (or `uid: N`)
      - `dp`: `{op: "dp", amount: 99}`
      - `sp`: `{op: "sp", char: "...", sp: 99}`
    """
    results: list[dict[str, Any]] = []
    for act in actions:
        if "frame" in act:
            cur_f = int(session.state().get("frame") or 0)
            delta = max(0, int(act["frame"]) - cur_f)
        else:
            delta = max(0, int(act.get("wait") or 0))
        if delta > 0:
            if recorder is not None:
                recorder.step(delta)
            else:
                session.step(frames=delta, mode="fast", include_trace=False)

        op = str(act.get("op") or "").lower()
        if op == "deploy":
            res = session.deploy(
                act["char"],
                int(act["row"]),
                int(act["col"]),
                str(act.get("dir") or "RIGHT"),
            )
            results.append({"op": op, "char": act["char"], "result": res})
        elif op == "skill":
            tgt = act.get("uid") if act.get("uid") is not None else act["char"]
            res = session.skill(tgt)
            results.append({"op": op, "target": tgt, "result": res})
        elif op in ("retreat", "withdraw"):
            tgt = act.get("uid") if act.get("uid") is not None else act["char"]
            res = session.withdraw(tgt)
            results.append({"op": op, "target": tgt, "result": res})
        elif op in ("dp", "cost"):
            res = session.set_cost(int(act["amount"]))
            results.append({"op": op, "amount": int(act["amount"]), "result": res})
        elif op == "sp":
            tgt = act.get("uid") if act.get("uid") is not None else act["char"]
            res = session.set_sp(tgt, float(act["sp"]))
            results.append({"op": op, "target": tgt, "sp": float(act["sp"]), "result": res})
        elif op in ("wait", "noop", ""):
            pass
        else:
            raise ValueError(f"Unsupported action op: {op!r}")
    return results


def record_battle_video(
    output_mp4: str | Path,
    *,
    session_kwargs: dict[str, Any],
    duration_sec: float = 10.0,
    fps: int = 15,
    window_size: tuple[int, int] = (1280, 720),
    renderer: str = "vulkan",
    lp_threads: int | None = None,
    warm: bool = False,
    warm_key: str | None = None,
    warmup_frames: int = 0,
    setup_fn: Callable[[BattleSession], None] | None = None,
    setup_actions: list[dict[str, Any]] | None = None,
    record_actions: list[dict[str, Any]] | None = None,
    on_frame: Callable[[BattleSession, int, int], None] | None = None,
    keyframes: list[int] | dict[int, str] | None = None,
    keyframe_prefix: str = "frame",
    title: str = "ArkBattle Linux 真 Unity 实机录制预览",
    subtitle: str = "",
    write_html: bool = True,
    extra_report_fn: Callable[[BattleSession], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """End-to-end helper: boot GUI BattleSession, run setup + fast warmup, record MP4 + HTML preview."""
    from arkbattle.session import BattleSession

    out_mp4 = Path(output_mp4).resolve()
    out_dir = out_mp4.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    t_total = time.monotonic()
    kwargs = dict(session_kwargs)
    kwargs["headless"] = False
    kwargs["window_size"] = window_size
    kwargs["renderer"] = renderer
    if warm:
        kwargs["warm"] = True
    if warm_key is not None:
        kwargs["warm_key"] = warm_key
    if lp_threads is not None:
        kwargs["lp_threads"] = lp_threads

    t_boot = time.monotonic()
    with BattleSession.start(**kwargs) as s:
        startup_sec = round(time.monotonic() - t_boot, 2)

        t_warm = time.monotonic()
        if setup_fn is not None:
            setup_fn(s)
        if setup_actions:
            run_battle_actions(s, setup_actions, recorder=None)
        if warmup_frames > 0:
            s.step(frames=int(warmup_frames), mode="fast", include_trace=False)
        warmup_sec = round(time.monotonic() - t_warm, 2)

        with s.record_video(
            out_mp4,
            fps=fps,
            keyframes=keyframes,
            keyframe_dir=out_dir,
            keyframe_prefix=keyframe_prefix,
        ) as rec:
            if record_actions:
                run_battle_actions(s, record_actions, recorder=rec)
            target_game_frames = max(1, int(round(duration_sec * 30.0)))
            remaining = max(0, target_game_frames - rec.game_frames_recorded)
            if remaining > 0:
                cb = (lambda vidx, gf: on_frame(s, vidx, gf)) if on_frame is not None else None
                rec.step(remaining, on_frame=cb)
            rec_stats = rec.close()

        extra: dict[str, Any] = {}
        if extra_report_fn is not None:
            extra = extra_report_fn(s) or {}
        else:
            cs = s.custom_snapshot()
            if cs.get("errors") or cs.get("enemies") or cs.get("operators"):
                extra["custom_errors"] = cs.get("errors") or []

        extra["warm_reused"] = bool(s.meta.get("warm_reused"))

    report: dict[str, Any] = {
        **rec_stats,
        "startup_sec": startup_sec,
        "warmup_sec": warmup_sec,
        "total_wall_sec": round(time.monotonic() - t_total, 2),
        **extra,
    }
    if write_html:
        html_path, report_path = write_video_preview_html(
            out_dir,
            report,
            title=title,
            subtitle=subtitle,
        )
        report["html_path"] = str(html_path)
        report["report_path"] = str(report_path)
    return report
