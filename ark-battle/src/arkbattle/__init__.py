"""arkbattle — Linux-native Arknights Battle Dynamic Verification Sandbox & Interactive SDK."""

from arkbattle.sandbox import load_stage_index, prepare_sandbox_battle, resolve_operator_spec, resolve_stage_spec
from arkbattle.session import (
    BattleSession,
    DevChannelClient,
    DevChannelError,
    list_warm_players,
    render_ascii_map,
    render_range_ascii_map,
    stop_warm_players,
    summarize_enemy_timeline,
)
from arkbattle.video import (
    BattleVideoRecorder,
    X11FrameGrabber,
    record_battle_video,
    write_video_preview_html,
)

__all__ = [
    "BattleSession",
    "BattleVideoRecorder",
    "DevChannelClient",
    "DevChannelError",
    "X11FrameGrabber",
    "list_warm_players",
    "load_stage_index",
    "prepare_sandbox_battle",
    "record_battle_video",
    "render_ascii_map",
    "render_range_ascii_map",
    "resolve_operator_spec",
    "resolve_stage_spec",
    "stop_warm_players",
    "summarize_enemy_timeline",
    "write_video_preview_html",
]
