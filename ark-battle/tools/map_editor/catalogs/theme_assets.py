"""Theme pack assets: surfaces (847), waters (78), brushes, props, stage thumbnails, and cross-theme search."""
from __future__ import annotations

from collections.abc import Mapping
import copy
import io
import json
import math
from pathlib import Path
import re
import threading
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from map_editor._paths import (
    DEFAULT_THUMBS_ROOT,
    STAGE_SCENE_CACHE_ROOT,
    V2_IMAGES_DIR,
    ensure_sys_paths,
    safe_segment,
)
from map_editor.catalogs.tile_skins import (
    SCANNED_DECOR_LABEL,
    SCANNED_DECOR_THEME_ID,
    TileSkinCatalog,
    clean_asset_display_name,
)
from map_editor.io_utils import (
    absolutize_material_paths,
    read_json_if_exists,
    save_png_atomic,
)

ensure_sys_paths()

from custom_map_kit.functional_catalog import (  # noqa: E402
    COMMON_FUNCTIONAL_PACK_NAME,
    DEFAULT_THEME_PACKS_ROOT,
    MECHANICS_PRESET_FILENAME,
    _resolve_canonical_theme_id,
    list_waters,
)
from custom_map_kit.level_builder import TILE_DEFAULTS  # noqa: E402
from theme_adapters.official_theme_registry import OFFICIAL_THEMES, SHADOW_PROFILES  # noqa: E402
from theme_adapters.theme_lighting_presets import MOOD_PRESETS  # noqa: E402

SURFACE_SLOT_ORDER: tuple[str, ...] = (
    "highland_top",
    "highland_forbidden",
    "highland_cliff",
    "lowland_road",
    "lowland_floor",
    "outer_skirt",
    "pit",
)

SURFACE_SLOT_LABELS: dict[str, str] = {
    "highland_top": "高台顶面",
    "highland_forbidden": "不可部署高台",
    "highland_cliff": "高台峭壁",
    "lowland_road": "地面道路",
    "lowland_floor": "不可部署地面",
    "outer_skirt": "边缘底座",
    "pit": "深坑底部",
}

_CN_ASSET_SYNONYMS: dict[str, tuple[str, ...]] = {
    "阶梯": ("stair", "louti", "step", "ladder"),
    "楼梯": ("stair", "louti", "step", "ladder"),
    "台阶": ("stair", "step", "louti"),
    "门": ("door", "gate", "portal", "tel", "arch", "men"),
    "通道": ("door", "gate", "portal", "tel", "tunnel", "passage"),
    "传送": ("portal", "tel", "gate", "stair"),
    "柱": ("pillar", "column", "zhu", "obelisk", "totem", "post"),
    "树": ("tree", "branch", "trunk", "shu", "pine", "sakura", "wood"),
    "草": ("grass", "reed", "foliage", "bush", "shrub", "fern", "cao", "plant", "leaf"),
    "芦苇": ("reed", "grass", "foliage", "cao"),
    "墙": ("wall", "fence", "rail", "barrier", "qiang"),
    "栅栏": ("fence", "rail", "langan", "barricade", "wall"),
    "围栏": ("fence", "rail", "langan", "wall"),
    "栏杆": ("rail", "langan", "fence", "banister"),
    "桥": ("bridge", "qiao", "plank"),
    "灯": ("lamp", "light", "lantern", "deng", "torch", "brazier", "candle"),
    "箱": ("crate", "box", "barricade", "chest", "cargo", "container"),
    "障碍": ("crate", "box", "barricade", "roadblock", "obstacle"),
    "雕像": ("statue", "sculpture", "monument", "idol", "bust"),
    "石": ("stone", "rock", "boulder", "cliff", "slate", "marble"),
    "水": ("water", "fountain", "pool", "well", "canal"),
    "冰": ("ice", "snow", "frost", "glacier", "crystal"),
    "花": ("flower", "blossom", "petal", "lotus", "rose"),
    "屋": ("house", "building", "roof", "tower", "pavilion", "tent"),
    "建筑": ("building", "house", "tower", "roof", "castle", "church"),
    "玻璃": ("glass", "window", "crystal"),
    "车": ("car", "truck", "cart", "wagon", "train"),
    "船": ("boat", "ship", "dock", "pier", "anchor"),
    "火": ("fire", "flame", "brazier", "furnace", "lava", "magma"),
    "旗": ("flag", "banner", "pennant"),
}


def theme_display_meta(cid: str, pack_manifest: Mapping[str, Any] | None = None) -> tuple[str, str, str]:
    mf = pack_manifest or {}
    reg = OFFICIAL_THEMES.get(cid) or {}
    act_name = str(mf.get("activity_name") or reg.get("activity_name") or "").strip()
    off_name = str(mf.get("official_name") or reg.get("official_name") or "").strip()
    off_code = str(mf.get("official_code") or reg.get("official_code") or "").strip()
    if not act_name:
        act_name = off_name or off_code or "经典主题"
    if not off_name:
        off_name = act_name
    return act_name, off_name, off_code


def _render_water_swatch_fallback(water_meta: Mapping[str, Any], size: int = 96) -> Image.Image:
    colors = water_meta.get("default_colors") if isinstance(water_meta.get("default_colors"), Mapping) else {}

    def _rgb(key: str, default: tuple[float, float, float]) -> np.ndarray:
        raw = colors.get(key)
        if isinstance(raw, (list, tuple)) and len(raw) >= 3:
            v = np.array([float(raw[0]), float(raw[1]), float(raw[2])], dtype=np.float32)
            if float(v.max()) > 0.02:
                return np.clip(v, 0.0, 1.0)
        return np.array(default, dtype=np.float32)

    deep = _rgb("_DeepWaterColor", _rgb("_Color", (0.08, 0.28, 0.42)))
    shallow = _rgb("_ShallowWaterColor", _rgb("_WaterColor", (0.24, 0.68, 0.78)))
    foam = _rgb("_FoamColor", (0.78, 0.90, 0.96))

    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / float(max(1, size - 1))
    grad = np.clip(0.65 * yy + 0.35 * xx, 0.0, 1.0)
    base = shallow[None, None, :] * (1.0 - grad[:, :, None]) + deep[None, None, :] * grad[:, :, None]
    wave = (
        0.5
        + 0.25 * np.sin((xx * 4.2 + yy * 2.1) * math.pi * 2.0)
        + 0.25 * np.cos((xx * 2.8 - yy * 5.0) * math.pi * 2.0)
    )
    caustic = np.clip((wave - 0.72) / 0.28, 0.0, 1.0) * 0.24
    shore = np.clip((0.14 - np.minimum(xx, yy)) / 0.14, 0.0, 1.0) * 0.45
    rgb = base * (1.0 - caustic[:, :, None] - shore[:, :, None]) + foam[None, None, :] * (
        caustic[:, :, None] + shore[:, :, None]
    )
    rgb_u8 = np.clip(np.round(rgb * 255.0), 0, 255).astype(np.uint8)
    alpha = np.full((size, size, 1), 245, dtype=np.uint8)
    return Image.fromarray(np.concatenate([rgb_u8, alpha], axis=2), mode="RGBA")


def _render_tile_swatch_fallback(tile_key: str, defs: Mapping[str, Any], size: int = 96) -> Image.Image:
    k = tile_key.lower()
    ht = int(defs.get("heightType", 0))
    bt = int(defs.get("buildableType", 0))
    pm = int(defs.get("passableMask", 3))

    if k == "tile_start":
        palette, accent = (165, 42, 48), (245, 108, 108)
    elif k == "tile_flystart":
        palette, accent = (145, 58, 118), (235, 130, 200)
    elif k == "tile_end":
        palette, accent = (38, 102, 188), (110, 186, 255)
    elif k == "tile_hole":
        palette, accent = (24, 28, 38), (95, 110, 140)
    elif "water" in k or "sea" in k or "puddle" in k:
        palette, accent = (36, 118, 152), (120, 210, 238)
    elif "pollution" in k or "toxic" in k or "mire" in k:
        palette, accent = (74, 58, 108), (168, 126, 224)
    elif "fire" in k or "volcano" in k or "volspread" in k or "furnace" in k:
        palette, accent = (148, 56, 36), (255, 158, 72)
    elif "ice" in k:
        palette, accent = (118, 178, 212), (218, 244, 255)
    elif "grass" in k or "reed" in k or "bamboo" in k or "leaf" in k:
        palette, accent = (62, 116, 68), (146, 208, 132)
    elif "healing" in k:
        palette, accent = (44, 132, 112), (112, 238, 204)
    elif "infection" in k:
        palette, accent = (142, 78, 32), (255, 178, 70)
    elif ht == 1 and bt == 0:
        palette, accent = (66, 72, 84), (110, 118, 134)
    elif ht == 1:
        palette, accent = (104, 112, 128), (186, 198, 218)
    elif pm == 0:
        palette, accent = (40, 44, 54), (82, 90, 108)
    else:
        palette, accent = (78, 86, 98), (144, 158, 178)

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = 6
    draw.rounded_rectangle(
        [pad, pad, size - pad - 1, size - pad - 1],
        radius=10,
        fill=(*palette, 255),
        outline=(*accent, 255),
        width=3,
    )
    inner = 18
    if ht == 1:
        draw.rectangle([inner, inner, size - inner - 1, size - inner - 1], outline=(*accent, 190), width=2)
    elif k in ("tile_start", "tile_end", "tile_flystart"):
        cx, cy = size // 2, size // 2
        r = 18
        draw.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=(*accent, 235))
    elif k == "tile_hole":
        draw.ellipse([22, 22, size - 23, size - 23], fill=(10, 12, 18, 255), outline=(*accent, 220), width=2)
    else:
        draw.ellipse([32, 32, size - 33, size - 33], fill=(*accent, 165))
    return img


class ThemeAssetCatalog:
    """Theme Pack v2 metadata, surface patterns, waters, thumbnails, and cross-theme search."""

    def __init__(
        self,
        *,
        theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
        thumbs_root: Path = DEFAULT_THUMBS_ROOT,
        tile_skins: TileSkinCatalog,
    ) -> None:
        self.theme_packs_root = Path(theme_packs_root).resolve()
        self.thumbs_root = Path(thumbs_root).resolve()
        self.tile_skins = tile_skins
        self._lock = threading.RLock()

        self._themes_summary_cache: list[dict[str, Any]] | None = None
        self._cid_to_legacy_tag: dict[str, str] = {}
        self._surfaces_cache: list[dict[str, Any]] | None = None
        self._surface_defaults_cache: dict[str, dict[str, Any]] = {}
        self._waters_cache: list[dict[str, Any]] | None = None
        self._waters_by_theme: dict[str, list[dict[str, Any]]] | None = None
        self._stage_mat_index: dict[str, dict[str, dict[str, Any]]] = {}
        self._cross_theme_assets_cache: list[dict[str, Any]] | None = None

    def invalidate_cross_theme_cache(self) -> None:
        with self._lock:
            self._cross_theme_assets_cache = None

    def invalidate_all(self) -> None:
        """Clear all theme/surface/water/cross-theme caches (called after building theme packs)."""
        with self._lock:
            self._themes_summary_cache = None
            self._cid_to_legacy_tag.clear()
            self._surfaces_cache = None
            self._surface_defaults_cache.clear()
            self._waters_cache = None
            self._waters_by_theme = None
            self._stage_mat_index.clear()
            self._cross_theme_assets_cache = None

    def get_themes_summary(self) -> list[dict[str, Any]]:
        with self._lock:
            if self._themes_summary_cache is not None:
                return self._themes_summary_cache

            all_waters = list_waters(theme_packs_root=self.theme_packs_root)
            water_counts: dict[str, int] = {}
            for w in all_waters:
                cid_w = str(w.get("canonical_theme_id") or "")
                if cid_w:
                    water_counts[cid_w] = water_counts.get(cid_w, 0) + 1

            out: list[dict[str, Any]] = []
            for cid, meta in sorted(OFFICIAL_THEMES.items()):
                pack_dir = self.theme_packs_root / cid
                if not pack_dir.is_dir():
                    continue
                mf = read_json_if_exists(pack_dir / "pack_manifest.json", {})
                mp = read_json_if_exists(pack_dir / MECHANICS_PRESET_FILENAME, {})
                stats = mf.get("stats") or {}
                caps = mf.get("capabilities") or {}
                legacy_tag = str(mf.get("legacy_tag") or meta.get("legacy_tag") or "")
                self._cid_to_legacy_tag[cid] = legacy_tag

                w_cnt = water_counts.get(cid, 0)
                out.append(
                    {
                        "canonical_id": cid,
                        "official_code": str(mf.get("official_code") or meta.get("official_code") or ""),
                        "official_name": str(mf.get("official_name") or meta.get("official_name") or ""),
                        "activity_name": str(mf.get("activity_name") or meta.get("activity_name") or ""),
                        "stage_id": str(mf.get("stage_id") or meta.get("stage_id") or ""),
                        "legacy_tag": legacy_tag,
                        "tier": int(mp.get("tier", 0)),
                        "summary": str(mp.get("summary") or ""),
                        "has_water": bool(caps.get("has_water", False) or w_cnt > 0),
                        "water_count": w_cnt,
                        "brush_count": int(stats.get("brushes", 0)),
                        "prop_count": int(stats.get("props", 0)),
                        "highlight_camera_mode": str(mp.get("highlight_camera_mode") or "none"),
                        "requires_per_cell_ground_graphics": bool(
                            mp.get("requires_per_cell_ground_graphics", False)
                        ),
                        "thumbnail_url": f"/api/thumbs/{cid}.png",
                    }
                )
            if out:
                self._themes_summary_cache = out
            return out

    def get_thumb_path(self, cid_raw: str) -> Path | None:
        self.get_themes_summary()
        cid = _resolve_canonical_theme_id(cid_raw.removesuffix(".png"))
        ltag = self._cid_to_legacy_tag.get(cid)
        if not ltag:
            info = OFFICIAL_THEMES.get(cid)
            ltag = str(info.get("legacy_tag") or "") if info else ""
        if ltag:
            for suffix in ("_v2_shadows.png", "_vanilla.png"):
                p = V2_IMAGES_DIR / f"{ltag}{suffix}"
                if p.is_file():
                    return p
        return self.get_surface_png_path(cid, "highland_top") or self.get_surface_png_path(cid, "lowland_road")

    def get_theme_detail(self, cid_raw: str) -> dict[str, Any]:
        if str(cid_raw or "").strip() == SCANNED_DECOR_THEME_ID:
            return {
                "canonical_id": SCANNED_DECOR_THEME_ID,
                "manifest": {
                    "official_name": SCANNED_DECOR_LABEL,
                    "activity_name": SCANNED_DECOR_LABEL,
                    "official_code": "装饰补充",
                },
                "defaults": {},
                "lighting_preset": {},
                "mechanics_preset": {},
                "brushes": [],
                "props": self.tile_skins.get_scanned_decor_props(),
                "decals": [],
                "waters": [],
            }
        cid = _resolve_canonical_theme_id(cid_raw)
        pack_dir = self.theme_packs_root / cid
        if not pack_dir.is_dir() or not (pack_dir / "pack_manifest.json").is_file():
            raise FileNotFoundError(f"Theme pack not found: {cid_raw!r}")
        brushes_raw = read_json_if_exists(pack_dir / "catalogs" / "brushes.json", [])
        props_raw = read_json_if_exists(pack_dir / "catalogs" / "props.json", [])
        decals_raw = read_json_if_exists(pack_dir / "catalogs" / "decals.json", [])
        brushes_list = brushes_raw if isinstance(brushes_raw, list) else brushes_raw.get("brushes", [])
        props_list = props_raw if isinstance(props_raw, list) else props_raw.get("props", [])
        decals_list = decals_raw if isinstance(decals_raw, list) else decals_raw.get("decals", [])

        brushes_out: list[dict[str, Any]] = []
        for item in brushes_list:
            if not isinstance(item, dict):
                continue
            b = copy.deepcopy(item)
            bid = str(b.get("brush_id") or "")
            b["theme_id"] = cid
            if bid:
                b["thumb_url"] = f"/api/thumbs/brush/{cid}/{bid}.png"
            brushes_out.append(b)

        props_out: list[dict[str, Any]] = []
        for item in props_list:
            if not isinstance(item, dict):
                continue
            p = copy.deepcopy(item)
            pid = str(p.get("prop_id") or "")
            p["theme_id"] = cid
            if pid:
                p["thumb_url"] = f"/api/thumbs/prop/{cid}/{pid}.png"
            props_out.append(p)

        return {
            "canonical_id": cid,
            "manifest": read_json_if_exists(pack_dir / "pack_manifest.json", {}),
            "defaults": read_json_if_exists(pack_dir / "defaults.json", {}),
            "lighting_preset": read_json_if_exists(pack_dir / "lighting_preset.json", {}),
            "mechanics_preset": read_json_if_exists(pack_dir / MECHANICS_PRESET_FILENAME, {}),
            "brushes": brushes_out,
            "props": props_out,
            "decals": decals_list,
            "waters": self.get_waters_catalog(theme=cid),
        }

    def get_functional_catalog(self) -> dict[str, Any]:
        cat_path = self.theme_packs_root / COMMON_FUNCTIONAL_PACK_NAME / "functional_catalog.json"
        cat = read_json_if_exists(cat_path, {})
        if isinstance(cat, dict):
            cat = copy.deepcopy(cat)
            cat["tile_defaults"] = copy.deepcopy(TILE_DEFAULTS)
        return cat

    def get_presets(self) -> dict[str, Any]:
        return {
            "moods": copy.deepcopy(MOOD_PRESETS),
            "shadow_profiles": copy.deepcopy(SHADOW_PROFILES),
            "waters": self.get_waters_catalog(),
        }

    def _load_theme_defaults(self, cid: str) -> dict[str, Any]:
        with self._lock:
            cached = self._surface_defaults_cache.get(cid)
            if cached is not None:
                return cached
            doc = read_json_if_exists(self.theme_packs_root / cid / "defaults.json", {})
            self._surface_defaults_cache[cid] = doc
            return doc

    def list_surfaces(self) -> list[dict[str, Any]]:
        with self._lock:
            if self._surfaces_cache is not None:
                return copy.deepcopy(self._surfaces_cache)

            out: list[dict[str, Any]] = []
            for cid in sorted(OFFICIAL_THEMES.keys()):
                pack_dir = self.theme_packs_root / cid
                if not pack_dir.is_dir():
                    continue
                mf = read_json_if_exists(pack_dir / "pack_manifest.json", {})
                act_name, off_name, off_code = theme_display_meta(cid, mf)
                defaults = self._load_theme_defaults(cid)
                surfs = defaults.get("surfaces") if isinstance(defaults.get("surfaces"), Mapping) else {}
                for slot in SURFACE_SLOT_ORDER:
                    spec = surfs.get(slot)
                    if not isinstance(spec, Mapping):
                        continue
                    tex_rel = str(spec.get("texture_path") or "").strip()
                    if not tex_rel or not (pack_dir / tex_rel).is_file():
                        continue
                    out.append(
                        {
                            "theme_id": cid,
                            "slot": slot,
                            "slot_label": SURFACE_SLOT_LABELS.get(slot, slot),
                            "activity_name": act_name,
                            "official_name": off_name,
                            "official_code": off_code,
                            "url": f"/api/surfaces/{cid}/{slot}.png",
                        }
                    )
            self._surfaces_cache = out
            return copy.deepcopy(out)

    def resolve_surface_spec(self, theme_id: str, slot: str) -> dict[str, Any]:
        cid = _resolve_canonical_theme_id(str(theme_id or "").strip())
        slot_key = str(slot or "").strip()
        if slot_key not in SURFACE_SLOT_LABELS:
            raise ValueError(f"Unsupported surface slot: {slot!r}")
        pack_dir = (self.theme_packs_root / cid).resolve()
        if not pack_dir.is_dir():
            raise FileNotFoundError(f"Theme pack not found: {theme_id!r}")
        defaults = self._load_theme_defaults(cid)
        surfs = defaults.get("surfaces") if isinstance(defaults.get("surfaces"), Mapping) else {}
        raw = surfs.get(slot_key)
        if not isinstance(raw, Mapping):
            raise FileNotFoundError(f"Surface slot {slot_key!r} not found in theme {cid!r}")
        return absolutize_material_paths(raw, pack_dir)

    def get_surface_png_path(self, theme_id: str, slot_raw: str) -> Path | None:
        cid = _resolve_canonical_theme_id(str(theme_id or "").strip())
        slot = safe_segment(slot_raw)
        if not slot or slot not in SURFACE_SLOT_LABELS:
            return None
        pack_dir = (self.theme_packs_root / cid).resolve()
        if not pack_dir.is_dir():
            return None
        defaults = self._load_theme_defaults(cid)
        surfs = defaults.get("surfaces") if isinstance(defaults.get("surfaces"), Mapping) else {}
        spec = surfs.get(slot)
        if not isinstance(spec, Mapping):
            return None
        tex_rel = str(spec.get("texture_path") or "").strip()
        if not tex_rel:
            return None
        src_png = (pack_dir / tex_rel).resolve()
        if not src_png.is_file():
            return None

        tint = spec.get("tint")
        needs_tint = (
            isinstance(tint, (list, tuple))
            and len(tint) >= 3
            and any(abs(float(tint[i]) - 1.0) > 0.02 for i in range(3))
        )
        if not needs_tint:
            return src_png

        cached = self.thumbs_root / "surfaces" / cid / f"{slot}.png"
        if cached.is_file() and cached.stat().st_size > 0:
            return cached

        with self._lock:
            if cached.is_file() and cached.stat().st_size > 0:
                return cached
            im = Image.open(src_png).convert("RGB")
            if im.width > 128 or im.height > 128:
                im = im.resize((128, 128), Image.Resampling.LANCZOS)
            arr = np.asarray(im, dtype=np.float32)
            tvec = np.array([float(tint[0]), float(tint[1]), float(tint[2])], dtype=np.float32)
            tinted = np.clip(np.round(arr * tvec[None, None, :]), 0, 255).astype(np.uint8)
            return save_png_atomic(Image.fromarray(tinted, mode="RGB"), cached)

    def get_waters_catalog(self, *, theme: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if self._waters_cache is None:
                raw_waters = list_waters(theme_packs_root=self.theme_packs_root)
                by_theme: dict[str, list[dict[str, Any]]] = {}
                for w in raw_waters:
                    cid = str(w.get("canonical_theme_id") or "").strip()
                    if cid:
                        by_theme.setdefault(cid, []).append(copy.deepcopy(w))

                enriched_all: list[dict[str, Any]] = []
                enriched_by_theme: dict[str, list[dict[str, Any]]] = {}
                for cid in sorted(by_theme.keys()):
                    group = by_theme[cid]
                    act_name, off_name, off_code = theme_display_meta(cid)
                    theme_list: list[dict[str, Any]] = []
                    for idx, w in enumerate(group):
                        wid = str(w.get("water_id") or f"water_{idx}")
                        w["index"] = idx
                        w["water_key"] = f"{cid}:{wid}"
                        w["activity_name"] = act_name
                        w["official_name"] = off_name
                        w["official_code"] = off_code
                        w["label"] = (
                            f"{act_name} · 水面 {idx + 1}" if len(group) > 1 else f"{act_name} · 水面"
                        )
                        w["thumb_url"] = f"/api/thumbs/water/{cid}/{idx}.png"
                        theme_list.append(w)
                        enriched_all.append(w)
                    enriched_by_theme[cid] = theme_list

                self._waters_cache = enriched_all
                self._waters_by_theme = enriched_by_theme

            if theme is not None:
                cid = _resolve_canonical_theme_id(str(theme))
                return copy.deepcopy((self._waters_by_theme or {}).get(cid, []))
            return copy.deepcopy(self._waters_cache)

    def get_brush_thumb_path(self, theme_id: str, brush_id_raw: str) -> Path | None:
        cid = _resolve_canonical_theme_id(str(theme_id or "").strip())
        bid = safe_segment(brush_id_raw)
        if not bid:
            return None
        cached = self.thumbs_root / "brushes" / cid / f"{bid}.png"
        if cached.is_file() and cached.stat().st_size > 0:
            return cached
        from map_editor.arkm_thumb_renderer import render_arkm_item

        try:
            return render_arkm_item(
                cid,
                bid,
                kind="brush",
                theme_packs_root=self.theme_packs_root,
                out_root=self.thumbs_root,
            )
        except FileNotFoundError:
            return None

    def get_prop_thumb_path(self, theme_id: str, prop_id_raw: str) -> Path | None:
        raw_theme = str(theme_id or "").strip()
        if raw_theme == SCANNED_DECOR_THEME_ID:
            return self.tile_skins.get_scanned_decor_thumb_path(prop_id_raw)

        cid = _resolve_canonical_theme_id(raw_theme)
        pid = safe_segment(prop_id_raw)
        if not pid:
            return None
        cached = self.thumbs_root / "props" / cid / f"{pid}.png"
        if cached.is_file() and cached.stat().st_size > 0:
            return cached
        from map_editor.arkm_thumb_renderer import render_arkm_item

        try:
            return render_arkm_item(
                cid,
                pid,
                kind="prop",
                theme_packs_root=self.theme_packs_root,
                out_root=self.thumbs_root,
            )
        except FileNotFoundError:
            return None

    def get_stage_asset_thumb_path(self, cache_key_raw: str, subdir_raw: str, stem_raw: str) -> Path | None:
        ckey = safe_segment(cache_key_raw)
        subdir = safe_segment(subdir_raw)
        stem = safe_segment(stem_raw)
        if not ckey or subdir not in ("tiles", "props") or not stem:
            return None
        cached = self.thumbs_root / "stage_assets" / ckey / subdir / f"{stem}.png"
        if cached.is_file() and cached.stat().st_size > 0:
            return cached

        cache_dir = (STAGE_SCENE_CACHE_ROOT / ckey).resolve()
        mesh_rel = f"{subdir}/{stem}.arkm"
        mesh_path = (cache_dir / mesh_rel).resolve()
        if not mesh_path.is_file():
            return None

        with self._lock:
            if cached.is_file() and cached.stat().st_size > 0:
                return cached
            mat_idx = self._stage_mat_index.get(ckey)
            if mat_idx is None:
                mat_idx = {}
                mc = read_json_if_exists(cache_dir / "map_config.json", {})
                for ov in mc.get("cell_overrides") or []:
                    m = ov.get("mesh") if isinstance(ov, Mapping) else None
                    if isinstance(m, Mapping) and m.get("mesh_path"):
                        mat_idx.setdefault(str(m["mesh_path"]), dict(m.get("material") or {}))
                for pr in mc.get("props") or []:
                    if isinstance(pr, Mapping) and pr.get("mesh_path"):
                        mat_idx.setdefault(str(pr["mesh_path"]), dict(pr.get("material") or {}))
                self._stage_mat_index[ckey] = mat_idx

            from map_editor.arkm_thumb_renderer import render_arkm_to_image

            img = render_arkm_to_image(
                mesh_path,
                mat_idx.get(mesh_rel) or {},
                asset_root=cache_dir,
                kind="brush" if subdir == "tiles" else "prop",
                size=96,
                supersample=2,
            )
            return save_png_atomic(img, cached)

    def _resolve_water_thumb_entry(
        self, theme_id: str, idx_or_id_raw: str
    ) -> tuple[str, int, dict[str, Any]] | None:
        cid = _resolve_canonical_theme_id(str(theme_id or "").strip())
        seg = safe_segment(idx_or_id_raw)
        if seg is None:
            return None
        group = self.get_waters_catalog(theme=cid)
        if not group:
            return None
        if seg.isdigit():
            i = int(seg)
            return (cid, i, group[i]) if 0 <= i < len(group) else None
        seg_low = seg.lower()
        for w in group:
            if str(w.get("water_id") or "").lower() == seg_low:
                idx = int(w["index"])
                return cid, idx, group[idx]
        return None

    def _find_cached_water_thumb(self, cid: str, target_idx: int) -> Path | None:
        for cand in (
            self.thumbs_root / "waters" / f"{cid}_{target_idx}.png",
            self.thumbs_root / "waters" / cid / f"{target_idx}.png",
        ):
            if cand.is_file() and cand.stat().st_size > 0:
                return cand
        return None

    def get_water_thumb_bytes(self, theme_id: str, idx_or_id_raw: str) -> bytes | None:
        resolved = self._resolve_water_thumb_entry(theme_id, idx_or_id_raw)
        if resolved is None:
            return None
        cid, target_idx, meta = resolved
        cached = self._find_cached_water_thumb(cid, target_idx)
        if cached is not None:
            return cached.read_bytes()
        img = _render_water_swatch_fallback(meta, size=96)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def get_water_thumb_path(self, theme_id: str, idx_or_id_raw: str) -> Path | None:
        resolved = self._resolve_water_thumb_entry(theme_id, idx_or_id_raw)
        if resolved is None:
            return None
        return self._find_cached_water_thumb(resolved[0], resolved[1])

    def get_tile_thumb_bytes(self, tile_key_raw: str) -> bytes | None:
        tk = safe_segment(tile_key_raw)
        if not tk:
            return None
        cached = self.thumbs_root / "tiles" / f"{tk}.png"
        if cached.is_file() and cached.stat().st_size > 0:
            return cached.read_bytes()

        pack_dir = self.theme_packs_root / COMMON_FUNCTIONAL_PACK_NAME
        cat_path = pack_dir / "functional_catalog.json"
        if cat_path.is_file():
            cat = json.loads(cat_path.read_text(encoding="utf-8"))
            entry = (cat.get("b_class_3d_fallbacks") or {}).get(tk) or (
                cat.get("flat_decal_fallbacks") or {}
            ).get(tk)
            rule = entry.get("rule") if isinstance(entry, Mapping) else None
            mesh_spec: Mapping[str, Any] | None = None
            if isinstance(rule, Mapping):
                if isinstance(rule.get("mesh_variants"), list) and rule["mesh_variants"]:
                    mesh_spec = rule["mesh_variants"][0]
                elif isinstance(rule.get("overlay_mesh"), Mapping):
                    mesh_spec = rule["overlay_mesh"]
                elif isinstance(rule.get("mesh"), Mapping):
                    mesh_spec = rule["mesh"]
            if isinstance(mesh_spec, Mapping) and mesh_spec.get("mesh_path"):
                mesh_path = pack_dir / str(mesh_spec["mesh_path"])
                if mesh_path.is_file():
                    from map_editor.arkm_thumb_renderer import render_arkm_to_image

                    img = render_arkm_to_image(
                        mesh_path,
                        mesh_spec.get("material") or {},
                        asset_root=pack_dir,
                        kind="brush",
                        size=96,
                        supersample=2,
                    )
                    buf = io.BytesIO()
                    img.save(buf, format="PNG")
                    return buf.getvalue()

        if tk in TILE_DEFAULTS or tk.startswith("tile_"):
            defs = TILE_DEFAULTS.get(tk, {"heightType": 0, "buildableType": 1, "passableMask": 3})
            img = _render_tile_swatch_fallback(tk, defs, size=96)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
        return None

    def get_tile_thumb_path(self, tile_key_raw: str) -> Path | None:
        tk = safe_segment(tile_key_raw)
        if not tk:
            return None
        cached = self.thumbs_root / "tiles" / f"{tk}.png"
        return cached if (cached.is_file() and cached.stat().st_size > 0) else None

    def _ensure_cross_theme_assets_index_locked(self) -> list[dict[str, Any]]:
        if self._cross_theme_assets_cache is not None:
            return self._cross_theme_assets_cache

        items: list[dict[str, Any]] = []
        for cid in sorted(OFFICIAL_THEMES.keys()):
            pack_dir = self.theme_packs_root / cid
            if not pack_dir.is_dir():
                continue
            mf = read_json_if_exists(pack_dir / "pack_manifest.json", {})
            act_name, off_name, _off_code = theme_display_meta(cid, mf)
            theme_label = f"{act_name} · {off_name}" if (off_name and off_name != act_name) else act_name

            for kind_name, cat_file, id_field, url_prefix in (
                ("brush", "brushes.json", "brush_id", "/api/thumbs/brush"),
                ("prop", "props.json", "prop_id", "/api/thumbs/prop"),
            ):
                cpath = pack_dir / "catalogs" / cat_file
                if not cpath.is_file():
                    continue
                raw = json.loads(cpath.read_text(encoding="utf-8"))
                arr = raw if isinstance(raw, list) else raw.get(cat_file[:-5], [])
                for rec in arr:
                    if not isinstance(rec, Mapping):
                        continue
                    aid = str(rec.get(id_field) or "").strip()
                    if not aid:
                        continue
                    role = str(rec.get("role") or "").strip()
                    name = clean_asset_display_name(aid, role, str(rec.get("name") or ""))
                    sz_raw = rec.get("size")
                    size_val = (
                        [round(float(x), 3) for x in sz_raw[:3]]
                        if isinstance(sz_raw, (list, tuple)) and len(sz_raw) >= 3
                        else None
                    )
                    items.append(
                        {
                            "kind": kind_name,
                            "theme_id": cid,
                            "theme_label": theme_label,
                            "asset_id": aid,
                            "name": name,
                            "role": role,
                            "size": size_val,
                            "thumb_url": f"{url_prefix}/{cid}/{aid}.png",
                            "_hay_id": f"{aid.lower()} {role.lower()} {name.lower()}",
                            "_hay_theme": f"{theme_label.lower()} {cid.lower()}",
                        }
                    )

        for dp in self.tile_skins.get_scanned_decor_props():
            aid = dp["prop_id"]
            src_go = dp.get("source_go") or ""
            src_act = dp.get("source_activity") or ""
            src_code = dp.get("source_stage_code") or ""
            src_name = dp.get("source_stage_name") or ""
            items.append(
                {
                    "kind": "prop",
                    "theme_id": SCANNED_DECOR_THEME_ID,
                    "theme_label": SCANNED_DECOR_LABEL,
                    "asset_id": aid,
                    "name": dp["name"],
                    "role": dp["role"],
                    "size": dp.get("size"),
                    "thumb_url": dp["thumb_url"],
                    "_hay_id": f"{aid.lower()} {src_go.lower()} {dp['name'].lower()} {src_code.lower()}",
                    "_hay_theme": f"{SCANNED_DECOR_LABEL.lower()} {SCANNED_DECOR_THEME_ID} {src_act.lower()} {src_name.lower()}",
                }
            )

        self._cross_theme_assets_cache = items
        return items

    @staticmethod
    def _expand_query_token(tok: str) -> list[str]:
        low = tok.strip().lower()
        if not low:
            return []
        terms: list[str] = [low]
        for cn_key, en_syns in _CN_ASSET_SYNONYMS.items():
            if cn_key in low:
                for s in en_syns:
                    if s not in terms:
                        terms.append(s)
        return terms

    def search_cross_theme_assets(
        self,
        *,
        kind: str = "all",
        q: str = "",
        theme: str = "",
        limit: int = 80,
    ) -> list[dict[str, Any]]:
        norm_kind = str(kind or "all").strip().lower()
        if norm_kind not in ("all", "brush", "prop"):
            norm_kind = "all"
        eff_limit = max(1, min(200, int(limit or 80)))
        theme_raw = str(theme or "").strip()
        theme_cid = (
            SCANNED_DECOR_THEME_ID
            if theme_raw == SCANNED_DECOR_THEME_ID
            else (_resolve_canonical_theme_id(theme_raw) if theme_raw else "")
        )
        theme_low = theme_raw.lower()
        tokens = [t for t in re.split(r"[\s,;/]+", str(q or "").strip()) if t]
        expanded = [self._expand_query_token(t) for t in tokens]

        with self._lock:
            all_items = self._ensure_cross_theme_assets_index_locked()

        scored: list[tuple[int, dict[str, Any]]] = []
        for it in all_items:
            if norm_kind != "all" and it["kind"] != norm_kind:
                continue
            if theme_raw and it["theme_id"] != theme_cid and theme_low not in it["_hay_theme"]:
                continue

            rank = 0
            if expanded:
                hay_id = it["_hay_id"]
                hay_all = f"{hay_id} {it['_hay_theme']}"
                matched_all = True
                for alts in expanded:
                    if any(a in hay_id for a in alts):
                        rank += 0
                    elif any(a in hay_all for a in alts):
                        rank += 2
                    else:
                        matched_all = False
                        break
                if not matched_all:
                    continue
            scored.append((rank, it))

        if expanded:
            scored.sort(key=lambda pair: (pair[0], pair[1]["theme_id"], pair[1]["asset_id"]))

        return [
            {
                "kind": it["kind"],
                "theme_id": it["theme_id"],
                "theme_label": it["theme_label"],
                "asset_id": it["asset_id"],
                "name": it["name"],
                "role": it["role"],
                "size": it["size"],
                "thumb_url": it["thumb_url"],
            }
            for _rank, it in scored[:eff_limit]
        ]
