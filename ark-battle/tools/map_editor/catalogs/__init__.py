"""Unified Catalog Services for the 4-Layer Map Editor."""
from __future__ import annotations

from pathlib import Path
import threading
from typing import Any

from map_editor._paths import CUSTOM_UNITS_ROOT, DEFAULT_THUMBS_ROOT, ensure_sys_paths
from map_editor.catalogs.affixes import (
    RUNE_KEY_BY_NAME,
    RUNE_KEY_METADATA,
    compile_crisis_contracts,
    find_crisis_stage,
    get_crisis_stages,
    load_affixes_catalog,
)
from map_editor.catalogs.custom_units import (
    PROFESSIONS,
    CustomEnemyIndex,
    discover_custom_enemies,
    list_custom_operators,
    normalize_profession,
    resolve_custom_asset_file,
)
from map_editor.catalogs.official_game import (
    get_default_icon_cache,
    get_enemy_detail,
    get_official_enemy_detail,
    get_operator_catalog,
    list_official_operators,
    load_official_enemies,
    load_stages_catalog,
    load_tiles_catalog,
    load_traps_catalog,
)
from map_editor.catalogs.theme_assets import (
    SURFACE_SLOT_LABELS,
    SURFACE_SLOT_ORDER,
    ThemeAssetCatalog,
)
from map_editor.catalogs.tile_skins import (
    SCANNED_DECOR_LABEL,
    SCANNED_DECOR_THEME_ID,
    TileSkinCatalog,
)
from map_editor.icon_cache import IconCache

ensure_sys_paths()

from custom_map_kit.functional_catalog import DEFAULT_THEME_PACKS_ROOT  # noqa: E402


class PreviewAssetService:
    """Thread-safe facade composing theme assets, tile skins, custom units, and official catalogs."""

    def __init__(
        self,
        *,
        theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
        thumbs_root: Path = DEFAULT_THUMBS_ROOT,
        icon_cache: IconCache | None = None,
        custom_units_root: Path = CUSTOM_UNITS_ROOT,
    ) -> None:
        self.theme_packs_root = Path(theme_packs_root).resolve()
        self.thumbs_root = Path(thumbs_root).resolve()
        self.custom_units_root = Path(custom_units_root).resolve()
        self.icon_cache = icon_cache if icon_cache is not None else IconCache()

        self.tile_skins = TileSkinCatalog(theme_packs_root=self.theme_packs_root)
        self.theme_assets = ThemeAssetCatalog(
            theme_packs_root=self.theme_packs_root,
            thumbs_root=self.thumbs_root,
            tile_skins=self.tile_skins,
        )
        self.custom_enemies = CustomEnemyIndex(custom_units_root=self.custom_units_root)
        self.skin_variants_root = self.tile_skins.skin_variants_root

        self._lock = threading.RLock()
        self._enemies_cache: list[dict[str, Any]] | None = None
        self._traps_cache: list[dict[str, Any]] | None = None
        self._tiles_cache: list[dict[str, Any]] | None = None
        self._stages_cache: list[dict[str, Any]] | None = None
        self._affixes_cache: dict[str, Any] | None = None

    def invalidate_all(self) -> None:
        """Clear all in-memory catalog caches (called after setup/theme-pack build completes)."""
        with self._lock:
            self._enemies_cache = None
            self._traps_cache = None
            self._tiles_cache = None
            self._stages_cache = None
            self._affixes_cache = None
        self.theme_assets.invalidate_all()
        if hasattr(self.tile_skins, "invalidate"):
            self.tile_skins.invalidate()

    # Theme Pack metadata, surfaces, waters, thumbnails & search
    def get_themes_summary(self) -> list[dict[str, Any]]:
        return self.theme_assets.get_themes_summary()

    def get_thumb_path(self, cid_raw: str) -> Path | None:
        return self.theme_assets.get_thumb_path(cid_raw)

    def get_theme_detail(self, cid_raw: str) -> dict[str, Any]:
        return self.theme_assets.get_theme_detail(cid_raw)

    def get_functional_catalog(self) -> dict[str, Any]:
        return self.theme_assets.get_functional_catalog()

    def get_presets(self) -> dict[str, Any]:
        return self.theme_assets.get_presets()

    def list_surfaces(self) -> list[dict[str, Any]]:
        return self.theme_assets.list_surfaces()

    def resolve_surface_spec(self, theme_id: str, slot: str) -> dict[str, Any]:
        return self.theme_assets.resolve_surface_spec(theme_id, slot)

    def get_surface_png_path(self, theme_id: str, slot_raw: str) -> Path | None:
        return self.theme_assets.get_surface_png_path(theme_id, slot_raw)

    def get_waters_catalog(self, *, theme: str | None = None) -> list[dict[str, Any]]:
        return self.theme_assets.get_waters_catalog(theme=theme)

    def get_brush_thumb_path(self, theme_id: str, brush_id_raw: str) -> Path | None:
        return self.theme_assets.get_brush_thumb_path(theme_id, brush_id_raw)

    def get_prop_thumb_path(self, theme_id: str, prop_id_raw: str) -> Path | None:
        return self.theme_assets.get_prop_thumb_path(theme_id, prop_id_raw)

    def get_stage_asset_thumb_path(self, cache_key_raw: str, subdir_raw: str, stem_raw: str) -> Path | None:
        return self.theme_assets.get_stage_asset_thumb_path(cache_key_raw, subdir_raw, stem_raw)

    def get_water_thumb_bytes(self, theme_id: str, idx_or_id_raw: str) -> bytes | None:
        return self.theme_assets.get_water_thumb_bytes(theme_id, idx_or_id_raw)

    def get_water_thumb_path(self, theme_id: str, idx_or_id_raw: str) -> Path | None:
        return self.theme_assets.get_water_thumb_path(theme_id, idx_or_id_raw)

    def get_tile_thumb_bytes(self, tile_key_raw: str) -> bytes | None:
        return self.theme_assets.get_tile_thumb_bytes(tile_key_raw)

    def get_tile_thumb_path(self, tile_key_raw: str) -> Path | None:
        return self.theme_assets.get_tile_thumb_path(tile_key_raw)

    def search_cross_theme_assets(
        self,
        *,
        kind: str = "all",
        q: str = "",
        theme: str = "",
        limit: int = 80,
    ) -> list[dict[str, Any]]:
        return self.theme_assets.search_cross_theme_assets(kind=kind, q=q, theme=theme, limit=limit)

    # Tile multi-skins & scanned decor props
    def get_tile_skins(self, tile_key: str | None = None) -> dict[str, Any]:
        return self.tile_skins.get_tile_skins(tile_key=tile_key)

    def get_ambiguous_tile_skins(
        self, tile_key: str | None = None, *, include_decided: bool = False
    ) -> dict[str, Any]:
        return self.tile_skins.get_ambiguous_tile_skins(tile_key=tile_key, include_decided=include_decided)

    def review_ambiguous_skin(
        self, candidate_id: str, action: str, tile_key: str | None = None
    ) -> dict[str, Any]:
        res = self.tile_skins.review_ambiguous_skin(candidate_id, action, tile_key=tile_key)
        self.theme_assets.invalidate_cross_theme_cache()
        return res

    def get_tile_skin_thumb_path(self, filename: str) -> Path | None:
        return self.tile_skins.get_tile_skin_thumb_path(filename)

    def resolve_tile_skin_rule(self, variant_id: str) -> dict[str, Any]:
        return self.tile_skins.resolve_tile_skin_rule(variant_id)

    def get_scanned_decor_props(self) -> list[dict[str, Any]]:
        return self.tile_skins.get_scanned_decor_props()

    def resolve_scanned_decor_prop(self, prop_id: str) -> dict[str, Any]:
        return self.tile_skins.resolve_scanned_decor_prop(prop_id)

    # Custom + Official game catalogs
    def get_custom_enemies_catalog(self) -> list[dict[str, Any]]:
        return self.custom_enemies.list_enemies()

    def get_custom_enemy_icon_path(self, enemy_id_raw: str) -> Path | None:
        return self.custom_enemies.get_icon_path(enemy_id_raw)

    def get_enemies_catalog(self) -> list[dict[str, Any]]:
        custom = self.custom_enemies.list_enemies()
        with self._lock:
            if self._enemies_cache is None:
                self._enemies_cache = load_official_enemies(self.icon_cache)
            official = self._enemies_cache
        if not custom:
            return list(official)
        custom_ids = {c["id"] for c in custom}
        return list(custom) + [o for o in official if o["id"] not in custom_ids]

    def get_enemy_detail(self, enemy_id: str, *, level: int = 0) -> dict[str, Any] | None:
        return get_enemy_detail(
            enemy_id,
            level=level,
            custom_enemies=self.custom_enemies.list_enemies(),
        )

    def get_traps_catalog(self) -> list[dict[str, Any]]:
        with self._lock:
            if self._traps_cache is None:
                self._traps_cache = load_traps_catalog(self.theme_packs_root, self.icon_cache)
            return self._traps_cache

    def get_tiles_catalog(self) -> list[dict[str, Any]]:
        with self._lock:
            if self._tiles_cache is None:
                self._tiles_cache = load_tiles_catalog(self.theme_packs_root)
            return self._tiles_cache

    def get_stages_catalog(self) -> list[dict[str, Any]]:
        with self._lock:
            if self._stages_cache is None:
                self._stages_cache = load_stages_catalog()
            return self._stages_cache

    def get_affixes_catalog(self) -> dict[str, Any]:
        with self._lock:
            if self._affixes_cache is None:
                self._affixes_cache = load_affixes_catalog()
            return self._affixes_cache

    def get_crisis_stages(self) -> list[dict[str, Any]]:
        return get_crisis_stages()


__all__ = [
    "CustomEnemyIndex",
    "DEFAULT_THUMBS_ROOT",
    "PROFESSIONS",
    "PreviewAssetService",
    "RUNE_KEY_BY_NAME",
    "RUNE_KEY_METADATA",
    "SCANNED_DECOR_LABEL",
    "SCANNED_DECOR_THEME_ID",
    "SURFACE_SLOT_LABELS",
    "SURFACE_SLOT_ORDER",
    "ThemeAssetCatalog",
    "TileSkinCatalog",
    "compile_crisis_contracts",
    "discover_custom_enemies",
    "find_crisis_stage",
    "get_crisis_stages",
    "get_default_icon_cache",
    "get_enemy_detail",
    "get_official_enemy_detail",
    "get_operator_catalog",
    "list_custom_operators",
    "list_official_operators",
    "load_affixes_catalog",
    "normalize_profession",
    "resolve_custom_asset_file",
]
