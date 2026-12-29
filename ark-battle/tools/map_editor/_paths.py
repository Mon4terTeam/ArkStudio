"""Canonical workspace, cache, and asset path definitions for the Map Editor backend."""
from __future__ import annotations

from pathlib import Path
import re
import sys

MAP_EDITOR_DIR = Path(__file__).resolve().parent
TOOLS_DIR = MAP_EDITOR_DIR.parent
ARK_BATTLE_ROOT = TOOLS_DIR.parent
REPO_ROOT = ARK_BATTLE_ROOT.parent
SRC_DIR = ARK_BATTLE_ROOT / "src"


def ensure_sys_paths() -> None:
    """Ensure ``ark-battle/src`` and ``ark-battle/tools`` are importable."""
    for p in (str(SRC_DIR), str(TOOLS_DIR)):
        if p not in sys.path:
            sys.path.insert(0, p)


ensure_sys_paths()

from arkstudio.core.runtime_paths import (  # noqa: E402
    default_client_ab_root,
    default_client_data_dir,
    resolve_client_data_file,
    state_root,
)

STATE_ROOT = state_root()
CLIENT_DATA_DIR = default_client_data_dir()
FALLBACK_CLIENT_DATA_DIR = (REPO_ROOT / "analysis" / "client_data").resolve()
DATA_DIR = (ARK_BATTLE_ROOT / "data").resolve()
CUSTOM_UNITS_ROOT = (ARK_BATTLE_ROOT / "custom_units").resolve()
CUSTOM_EXPORTS_ROOT = (CUSTOM_UNITS_ROOT / "exports").resolve()

TMP_QA_ROOT = (STATE_ROOT / "tmp_qa").resolve()
EDITOR_PROJECTS_DIR = (STATE_ROOT / "editor_projects").resolve()
EXPORT_BUNDLES_DIR = (ARK_BATTLE_ROOT / "exports" / "custom_map_bundles").resolve()
STAGE_SCENE_CACHE_ROOT = (STATE_ROOT / "stage_scene_cache").resolve()
DEFAULT_THUMBS_ROOT = (STATE_ROOT / "editor-cache" / "thumbs").resolve()
DEFAULT_ICONS_CACHE_ROOT = (STATE_ROOT / "editor-cache" / "icons").resolve()
DEFAULT_MERGED_MANIFESTS_DIR = (TMP_QA_ROOT / "editor_merged_manifests").resolve()
DEFAULT_PLAY_RUNTIME_DIR = (TMP_QA_ROOT / "editor_play").resolve()
CLIENT_AB_ROOT = default_client_ab_root("Windows")
HISTORICAL_AB_ROOT = (STATE_ROOT / "historical_ab" / "Windows").resolve()

STATIC_DIR = (MAP_EDITOR_DIR / "static").resolve()
WEB_DIST_DIR = (MAP_EDITOR_DIR / "web" / "dist").resolve()
V2_IMAGES_DIR = (
    ARK_BATTLE_ROOT
    / "exports"
    / "video_preview"
    / "custom_map_preview"
    / "custom_map_v2"
    / "images"
).resolve()

_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_\-\.]+$")
_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9_\-]+")


def client_data_file(filename: str) -> Path | None:
    """Resolve an extracted official client JSON table (preferring env/hotupdate overrides)."""
    found = resolve_client_data_file(filename)
    if found is not None:
        return found
    for base in (CLIENT_DATA_DIR, FALLBACK_CLIENT_DATA_DIR):
        cand = base / filename
        if cand.is_file():
            return cand
    return None


def rel_to_repo(path: Path, repo_root: Path = REPO_ROOT) -> str:
    """Return a POSIX path relative to ``repo_root`` when possible."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(Path(repo_root).resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def resolve_repo_manifest_path(raw_path: str | Path, *, repo_root: Path = REPO_ROOT) -> Path:
    """Resolve a manifest path and enforce strict containment inside ``repo_root``."""
    s = str(raw_path or "").strip()
    if not s or "\x00" in s:
        raise ValueError(f"无效的清单路径: {raw_path!r}")
    root = Path(repo_root).resolve()
    p = Path(s)
    if p.is_absolute():
        resolved = p.resolve()
    else:
        cand_repo = (root / p).resolve()
        cand_ab = (ARK_BATTLE_ROOT.resolve() / p).resolve()
        resolved = cand_repo if cand_repo.is_file() else (cand_ab if cand_ab.is_file() else cand_repo)
    if not resolved.is_relative_to(root):
        raise PermissionError(f"清单路径超出工作区范围: {raw_path!r}")
    if not resolved.is_file():
        raise FileNotFoundError(f"自定义清单不存在: {raw_path!r}")
    return resolved


def safe_segment(raw: str) -> str | None:
    """Validate a single URL path segment (stripping optional ``.png`` suffix)."""
    s = str(raw or "").strip()
    if s.lower().endswith(".png"):
        s = s[:-4]
    if not s or "/" in s or "\\" in s or ".." in s:
        return None
    if not _SAFE_SEGMENT_RE.match(s):
        return None
    return s


def sanitize_name(raw: str, default: str = "untitled") -> str:
    """Sanitize a project or export bundle stem into a safe filename."""
    cleaned = _SAFE_NAME_RE.sub("_", str(raw or "").strip()).strip("_")
    return (cleaned or default)[:64]
