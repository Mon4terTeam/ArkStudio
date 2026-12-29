"""Resolve installed program files and independently writable user data for ark-battle (Linux-native)."""

from dataclasses import dataclass
from pathlib import Path
import json
import os
import sysconfig


CHECKOUT = Path(__file__).resolve().parents[3]
PROGRAM = CHECKOUT
INSTALLED = False
RELEASE = False


def settings_path():
    return (
        Path(os.environ["ARKSTUDIO_SETTINGS_PATH"])
        if "ARKSTUDIO_SETTINGS_PATH" in os.environ
        else PROGRAM / "state/settings.json"
    )


def state_root():
    if os.environ.get("ARKSTUDIO_STATE_ROOT"):
        return Path(os.environ["ARKSTUDIO_STATE_ROOT"]).resolve()
    path = settings_path()
    if path.is_file():
        configured = json.loads(path.read_text("utf-8")).get("state_root")
        if configured:
            return Path(configured).resolve()
    return (PROGRAM / "state").resolve()


@dataclass(frozen=True)
class RuntimePaths:
    state: Path
    dependencies: Path
    unity_runtime: Path | None


def resolve_runtime_paths(*, state=None, dependencies=None, unity_runtime=None):
    return RuntimePaths(
        Path(state).resolve() if state is not None else state_root(),
        Path(dependencies).resolve() if dependencies is not None else DEPENDENCIES,
        Path(unity_runtime).resolve() if unity_runtime is not None else None,
    )


def _detect_python_tools() -> Path:
    try:
        import UnityPy

        return Path(UnityPy.__file__).resolve().parent.parent
    except Exception:
        return Path(sysconfig.get_path("purelib")).resolve()


STATE = state_root()
DEPENDENCIES = (
    Path(os.environ["ARKSTUDIO_DEPENDENCIES"]).resolve()
    if "ARKSTUDIO_DEPENDENCIES" in os.environ
    else (PROGRAM / "dependencies").resolve()
)
PYTHON_TOOLS = _detect_python_tools()
CODEC_SOURCE = DEPENDENCIES / "lz4ak-native"


def _saved_client_candidates(state: Path) -> list[Path]:
    """Read saved official client roots from `<state>/sources.json` (active version first)."""
    sources_path = state / "sources.json"
    if not sources_path.is_file():
        return []
    try:
        saved = json.loads(sources_path.read_text("utf-8"))
    except Exception:
        return []
    if not isinstance(saved, dict):
        return []
    active = None
    registry_path = state / "game-versions.json"
    if registry_path.is_file():
        try:
            active = json.loads(registry_path.read_text("utf-8")).get("active")
        except Exception:
            active = None
    ordered_keys = list(dict.fromkeys(([active] if active else []) + list(saved.keys())))
    out: list[Path] = []
    for key in ordered_keys:
        raw = saved.get(key)
        if isinstance(raw, str) and raw.strip():
            out.append(Path(raw).expanduser())
    return out


def resolve_client_dir(
    explicit: str | Path | None = None,
    *,
    state: Path | None = None,
) -> Path | None:
    """Resolve the user's official Arknights PC client directory without hardcoding assumptions.

    Resolution order:
      1. Explicit argument
      2. Environment variables (`ARKSTUDIO_CLIENT_DIR`, `ARKSTUDIO_PC_CLIENT`, `ARK_CLIENT_DIR`)
      3. Saved paths registered in `<state>/sources.json` (via `ark-battle setup --client`)
      4. Windows launcher registry (on Windows only)
      5. Workspace-local convenience dirs (`../game/Arknights`, `client-view`) if they exist
    """
    if explicit is not None and str(explicit).strip():
        cand = Path(explicit).expanduser().resolve()
        if cand.is_dir():
            return cand
        return None

    for env_key in ("ARKSTUDIO_CLIENT_DIR", "ARKSTUDIO_PC_CLIENT", "ARK_CLIENT_DIR"):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            cand = Path(raw).expanduser().resolve()
            if cand.is_dir():
                return cand

    cfg_path = settings_path()
    if cfg_path.is_file():
        try:
            configured_client = json.loads(cfg_path.read_text("utf-8")).get("client_dir")
            if isinstance(configured_client, str) and configured_client.strip():
                cand = Path(configured_client).expanduser().resolve()
                if cand.is_dir():
                    return cand
        except Exception:
            pass

    effective_state = Path(state).resolve() if state is not None else state_root()
    for cand in _saved_client_candidates(effective_state):
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved.is_dir():
            return resolved

    if os.name == "nt":
        try:
            from arkstudio.materials.discovery import registered_game_directories

            for cand in registered_game_directories():
                if cand.is_dir():
                    return cand.resolve()
        except Exception:
            pass

    for fallback in (PROGRAM.parent / "game" / "Arknights", PROGRAM / "client-view"):
        try:
            resolved = fallback.resolve()
        except OSError:
            continue
        if resolved.is_dir():
            return resolved
    return None


def resolve_client_ab_root(
    explicit: str | Path | None = None,
    *,
    platform: str = "Windows",
    state: Path | None = None,
) -> Path | None:
    """Resolve `Arknights_Data/StreamingAssets/AB/<platform>` from explicit path, env, or client dir."""
    if explicit is not None and str(explicit).strip():
        cand = Path(explicit).expanduser().resolve()
        return cand if cand.is_dir() else None

    for env_key in ("ARKSTUDIO_AB_ROOT", "ARK_AB_ROOT"):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            cand = Path(raw).expanduser().resolve()
            if cand.is_dir():
                return cand

    client = resolve_client_dir(state=state)
    if client is not None:
        ab_dir = client / "Arknights_Data" / "StreamingAssets" / "AB" / platform
        if ab_dir.is_dir():
            return ab_dir.resolve()
    return None


def default_client_ab_root(platform: str = "Windows") -> Path:
    """Return resolved AB root, or a non-failing placeholder Path if no client is configured yet."""
    resolved = resolve_client_ab_root(platform=platform)
    if resolved is not None:
        return resolved
    return (
        PROGRAM.parent / "game" / "Arknights" / "Arknights_Data" / "StreamingAssets" / "AB" / platform
    ).resolve()


def _client_data_candidates(explicit: str | Path | None = None) -> list[Path]:
    cands: list[Path] = []
    if explicit is not None and str(explicit).strip():
        cands.append(Path(explicit).expanduser().resolve())
    for env_key in ("ARKSTUDIO_CLIENT_DATA_DIR", "ARK_CLIENT_DATA_DIR"):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            cands.append(Path(raw).expanduser().resolve())
    repo_root = PROGRAM.parent
    cands.extend(
        [
            (state_root() / "client_data").resolve(),
            (repo_root / "analysis" / "hotupdate" / "current" / "client_data").resolve(),
            (repo_root / "analysis" / "current" / "client_data").resolve(),
            (repo_root / "analysis" / "client_data").resolve(),
        ]
    )
    return list(dict.fromkeys(cands))


def resolve_client_data_dir(explicit: str | Path | None = None) -> Path | None:
    """Resolve extracted official client JSON tables directory (`stage_table.json`, etc.)."""
    for cand in _client_data_candidates(explicit):
        if cand.is_dir():
            return cand
    return None


def default_client_data_dir() -> Path:
    """Return resolved client_data dir, or a placeholder Path if not yet extracted."""
    resolved = resolve_client_data_dir()
    if resolved is not None:
        return resolved
    return (PROGRAM.parent / "analysis" / "client_data").resolve()


def resolve_client_data_file(
    filename: str,
    *,
    explicit_dir: str | Path | None = None,
) -> Path | None:
    """Locate an extracted official client JSON table file across configured data dirs."""
    for base in _client_data_candidates(explicit_dir):
        cand = base / filename
        if cand.is_file():
            return cand
    return None
